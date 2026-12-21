"""reveal: colour candidates ∩ contacts -> reveal.json (the line, for the read-the-route segment).

Behind `run.py reveal`:

    python scripts/run.py reveal holds.json contacts.jsonl -o reveal.json --color 黑 --phases phases.json
    python scripts/run.py reveal … --cluster 2,7        # GRIP cluster ids instead of a colour word
    python scripts/run.py reveal … --color all          # spray wall: every colour is a candidate
    python scripts/run.py reveal … --t0 3 --t1 10       # one attempt of several in the video: source seconds

The line is decided twice over: a hold belongs to it only if GRIP put it in a
colour cluster of the route colour (a colour candidate) AND the main climber
had a limb on it for at least --min-frames frames (contact-confirmed). Neither
half alone is the line: a colour that was never touched is a candidate on the
wall, a hold of another colour that was touched is a real touch off the line.
The read-the-route segment keeps exactly this intersection in colour on a grey
background and lets its laser light up nothing else.

With --t0/--t1 only the contact frames inside the window [t0, t1] count; the
event times stay absolute source seconds. The window is recorded in
params.window (null = the whole clip).

With --phases, the same existing confirmation rule runs only inside the reviewed
reference pass (or the minimal loop's single interval) and writes reveal v2.
Reveal v2 counts unique direct-contact video frames and requires one limb on
--min-frames consecutive frames, or an approved short-contact review.
  Without --phases the whole-clip climbing_reveal_v1 remains a legacy product; new
route cards and collection progress badges reject it. Supplemental holds are
accepted only through an approved supplement apply report.

When --t0/--t1 and --phases are both given, the inclusive window further bounds
the reviewed half-open phase interval; generation and check apply both filters.
"""
from __future__ import annotations

import argparse
import re
import sys

import grip_common as common

LIMBS = common.LIMBS
MIN_FRAMES = 4                     # frames of contact before a hold counts as climbed on


def name_matches(name, token):
    """A colour word matches a GRIP cluster name: a Latin word as a whole word
    ("red" matches "红 red ①", "lack" does not), anything else as a substring."""
    low = name.lower()
    if re.fullmatch(r"[a-z0-9 ]+", token):
        return re.search(r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])", low) is not None
    return token in low


def select_clusters(holds_doc, color=None, cluster=None):
    """(cluster ids, selection record): --cluster, then --color, then the
    selection stored in the GRIP session; a spray wall takes every colour."""
    clusters = sorted(holds_doc.get("clusters") or [], key=lambda c: c["id"])
    listed = ", ".join("%s (%d)" % (c["name"], c["n_holds"]) for c in clusters) or "none"
    if cluster:
        try:
            wanted = sorted({int(part) for part in str(cluster).split(",") if part.strip()})
        except ValueError:
            raise common.InputError(f"--cluster takes GRIP cluster ids like 2 or 2,7, got {cluster!r}") from None
        unknown = [cid for cid in wanted if cid not in {c["id"] for c in clusters}]
        if unknown:
            raise common.InputError(f"--cluster {cluster}: no such colour cluster {unknown}; the clusters are: {listed}")
        return wanted, {"by": "cluster", "value": wanted}
    if color:
        token = color.strip().lower()
        if token == "all":
            return [c["id"] for c in clusters], {"by": "all", "value": None}
        matched = [c["id"] for c in clusters if name_matches(c["name"], token)]
        if not matched:
            raise common.InputError(f"no colour cluster matches {color!r}; the clusters are: {listed} "
                                    f"(or --color all on a spray wall)")
        return matched, {"by": "color", "value": color.strip()}
    selected = (holds_doc.get("source") or {}).get("selected_cluster")
    if isinstance(selected, int) and selected in {c["id"] for c in clusters}:
        return [selected], {"by": "session", "value": selected}
    raise common.InputError("no line chosen: pass --color <颜色> (or --cluster <id>, or --color all), "
                            f"or select the line in the GRIP session; the clusters are: {listed}")


def contact_hits(frames, unique_frames=False, excluded=None):
    """Per GRIP hold a limb was on: limbs, frames, first and last time."""
    hits = {}
    excluded = excluded or set()
    for frame in frames:
        for limb in LIMBS:
            e = frame[limb]
            if e.get("status") == "on" and isinstance(e.get("hold_id"), int):
                if (frame["i"], limb, e["hold_id"]) in excluded or (frame["i"], limb, None) in excluded:
                    continue
                if unique_frames and e.get("reason") == "bridge":
                    continue
                hit = hits.setdefault(e["hold_id"], {"limbs": set(), "n": 0, "t": frame["t"],
                                                     "t_end": frame["t"], "seen": set(), "by_limb": {}})
                hit["limbs"].add(limb)
                hit["by_limb"].setdefault(limb, {})[frame["i"]] = frame["t"]
                if not unique_frames or frame["i"] not in hit["seen"]:
                    hit["n"] += 1
                hit["seen"].add(frame["i"])
                hit["t_end"] = frame["t"]
    return hits


def supplement_effects(supplements_doc):
    """Approved route-ins and exact old-contact exclusions from an apply report."""
    route_in, excluded = {}, set()
    if supplements_doc is None:
        return route_in, excluded
    for decision in supplements_doc["decisions"]:
        candidate = decision["candidate"]
        old_hold = candidate.get("matched_hold_id")
        if decision["route"] == "out":
            for i in candidate["frame_indices"]:
                excluded.add((i, candidate["limb"], old_hold))
        elif decision["route"] == "in":
            route_in.setdefault(decision["hold_id"], decision)
            if old_hold is not None and old_hold != decision["hold_id"]:
                for i in candidate["frame_indices"]:
                    excluded.add((i, candidate["limb"], old_hold))
    return route_in, excluded


def remap_reviewed_contacts(frames, supplements_doc):
    """Move only reviewed direct-on evidence to another existing hold; never upgrade unknown."""
    remapped = supplement_remapping(supplements_doc)
    if not remapped:
        return frames
    result = []
    for original in frames:
        frame = original
        for limb in LIMBS:
            entry = original[limb]
            target = remapped.get((original["i"], limb, entry.get("hold_id")))
            if target is None or entry.get("status") != "on" or entry.get("reason") not in ("grip", "human_label"):
                continue
            if frame is original:
                frame = dict(original)
            frame[limb] = dict(entry, hold_id=target)
        result.append(frame)
    return result


def supplement_remapping(supplements_doc):
    """Exact original contact keys moved to another hold by approved reviews."""
    remapped = {}
    if supplements_doc is not None:
        for decision in supplements_doc["decisions"]:
            candidate = decision["candidate"]
            old_hold = candidate.get("matched_hold_id")
            new_hold = decision["hold_id"]
            if decision["route"] != "in" or old_hold is None or old_hold == new_hold:
                continue
            for i in candidate["frame_indices"]:
                remapped[(i, candidate["limb"], old_hold)] = new_hold
    return remapped


def validate_supplement_identity(supplements_doc, holds_path, phases_path):
    if supplements_doc.get("schema") != common.SUPPLEMENT_APPLY_SCHEMA:
        raise common.InputError(f"supplements is not a {common.SUPPLEMENT_APPLY_SCHEMA} product")
    errors = common.schema_errors(common.load_schema("supplement-apply.schema.json"), supplements_doc)
    if errors:
        raise common.InputError("invalid supplement apply report: " + "; ".join(errors[:3]))
    phases = common.read_json(phases_path)
    if supplements_doc.get("media") != phases.get("media"):
        raise common.InputError("supplement apply media does not match phases.json")
    expected = {"holds_sha256": common.sha256_file(holds_path), "phases_sha256": common.sha256_file(phases_path)}
    if any(supplements_doc["identity"].get(key) != value for key, value in expected.items()):
        raise common.InputError("supplement apply identity does not match current holds/phases bytes")
    intervals = reviewed_climbing_intervals(phases)
    if supplements_doc.get("phase_scope", {}).get("intervals") != intervals:
        raise common.InputError("supplement apply phase scope does not match the current reference climb")
    reviewed_sources = {}
    for name, schema_name in (("candidates", "supplement-candidates.schema.json"),
                              ("reviews", "supplement-reviews.schema.json")):
        path = supplements_doc["source"][name]
        if common.sha256_file(path) != supplements_doc["identity"][name + "_sha256"]:
            raise common.InputError(f"supplement apply identity does not match current {name} bytes")
        reviewed_sources[name] = common.read_json(path)
        errors = common.schema_errors(common.load_schema(schema_name), reviewed_sources[name])
        if errors:
            raise common.InputError(f"supplement apply source {name} is invalid: " + "; ".join(errors[:3]))
    candidates_doc = reviewed_sources["candidates"]
    reviews_doc = reviewed_sources["reviews"]
    candidates = {candidate["candidate_id"]: candidate for candidate in candidates_doc["candidates"]}
    approved = {review["candidate_id"]: review for review in reviews_doc["reviews"]
                if review["agent_review"]["status"] == "approved"}
    if {decision["candidate_id"] for decision in supplements_doc["decisions"]} != set(approved):
        raise common.InputError("supplement apply decisions do not match the approved reviews")
    holds = {hold["id"]: hold for hold in common.read_json(holds_path)["holds"]}
    for decision in supplements_doc["decisions"]:
        candidate_id = decision["candidate_id"]
        review = approved[candidate_id]
        same_review = (decision["candidate"] == candidates.get(candidate_id)
                       and decision["agent_review"] == review["agent_review"]
                       and decision["route"] == review["route"]
                       and decision["evidence_frames"] == review["evidence_frames"]
                       and (review["hold_id"] is None or review["hold_id"] == decision["hold_id"]))
        if not same_review:
            raise common.InputError(f"supplement apply {candidate_id} does not match the reviewed decision")
        if decision["route"] == "in":
            hold = holds.get(decision["hold_id"])
            if hold is None or decision["geometry_type"] != hold["outline_source"]:
                raise common.InputError(f"supplement apply {candidate_id} geometry does not match current holds")
            if decision["geometry_type"] == "center" and any(
                    decision.get(field) != hold[field] for field in ("center_radius", "center_radius_source")):
                raise common.InputError(f"supplement apply {candidate_id} geometry does not match current holds")


def in_window(frames, window):
    """The frames whose time lies inside [t0, t1]; all of them without a window."""
    if window is None:
        return frames
    return [frame for frame in frames if window[0] <= frame["t"] <= window[1]]


def automatic_confirmation(hit, min_frames):
    """The first run reaching the bar, choosing the earliest limb on a tie."""
    best = None
    for limb in LIMBS:
        frames = hit["by_limb"].get(limb, {})
        run, previous = 0, None
        for i, t in sorted(frames.items()):
            run = run + 1 if previous is not None and i == previous + 1 else 1
            if run >= min_frames:
                candidate = {"confirmed_t": t, "limb": limb}
                if best is None or candidate["confirmed_t"] < best["confirmed_t"]:
                    best = candidate
                break
            previous = i
    return best


def contact_runs(hit):
    """Every same-limb consecutive direct-on run, in stable limb/time order."""
    for limb in LIMBS:
        frames = sorted(hit["by_limb"].get(limb, {}).items())
        start = 0
        for index in range(1, len(frames) + 1):
            if index < len(frames) and frames[index][0] == frames[index - 1][0] + 1:
                continue
            yield limb, frames[start:index]
            start = index


def short_contact_candidates(hits, min_frames, phase_id):
    """One review candidate per insufficient run, even beside a qualified run."""
    candidates = []
    for hid, hit in hits.items():
        for limb, run in contact_runs(hit):
            if len(run) >= min_frames:
                continue
            indices = [i for i, _ in run]
            candidates.append({
                "candidate_id": f"{phase_id}:{hid}:{limb}:{indices[0]}-{indices[-1]}",
                "hold_id": hid, "phase_id": phase_id, "limb": limb,
                "frame_indices": indices, "t": run[0][1], "t_end": run[-1][1],
                "n_frames": len(indices), "review_status": "pending",
            })
    return sorted(candidates, key=lambda c: (c["t"], c["hold_id"], LIMBS.index(c["limb"]), c["candidate_id"]))


def qualified_contact_hits(hits, review_candidates, min_frames):
    """Aggregate only automatic runs and individually approved short runs."""
    approved = {(candidate["hold_id"], candidate["limb"], candidate["frame_indices"][0],
                 candidate["frame_indices"][-1])
                for candidate in review_candidates if candidate["review_status"] == "approved"}
    qualified = {}
    for hid, hit in hits.items():
        for limb, run in contact_runs(hit):
            indices = [i for i, _ in run]
            if len(run) < min_frames and (hid, limb, indices[0], indices[-1]) not in approved:
                continue
            target = qualified.setdefault(hid, {"limbs": set(), "n": 0, "t": run[0][1],
                                                "t_end": run[-1][1], "seen": set(), "by_limb": {}})
            target["limbs"].add(limb)
            target["by_limb"].setdefault(limb, {}).update(run)
            target["seen"].update(indices)
            target["t"] = min(target["t"], run[0][1])
            target["t_end"] = max(target["t_end"], run[-1][1])
    for hit in qualified.values():
        hit["n"] = len(hit["seen"])
    return qualified


AUDIT_REASON_ORDER = ["phase_scope", "route_out", "bridge", "pending_short_contact",
                      "rejected_short_contact", "other_color"]


def build_filter_audit(frames, phases_doc, intervals, window, supplements_doc,
                       review_candidates, qualified_hits, reveal):
    """Account for every raw integer-hold on record excluded from final events."""
    _, excluded = supplement_effects(supplements_doc)
    remapped = supplement_remapping(supplements_doc)
    candidate_status = {}
    for candidate in review_candidates:
        for i in candidate["frame_indices"]:
            candidate_status[(candidate["hold_id"], candidate["limb"], i)] = candidate["review_status"]
    qualified_keys = {(hid, limb, i) for hid, hit in qualified_hits.items()
                      for limb, records in hit["by_limb"].items() for i in records}
    phase_order = [item["id"] for item in phases_doc["intervals"]] + ["unscoped"]
    groups = {}
    before_frames, after_frames = set(), set()
    before_count = after_count = 0
    for frame in frames:
        phase = next((item for item in phases_doc["intervals"]
                      if item["t0"] <= frame["t"] < item["t1"]), None)
        phase_id = phase["id"] if phase is not None else "unscoped"
        phase_kind = phase["kind"] if phase is not None else "unknown"
        scoped = any(item["t0"] <= frame["t"] < item["t1"] for item in intervals) \
            and (window is None or window[0] <= frame["t"] <= window[1])
        for limb in LIMBS:
            entry = frame[limb]
            original_hid = entry.get("hold_id")
            if entry.get("status") != "on" or not isinstance(original_hid, int):
                continue
            before_count += 1
            before_frames.add((original_hid, frame["i"]))
            original_key = (frame["i"], limb, original_hid)
            hid = remapped.get(original_key, original_hid)
            qualified_key = (hid, limb, frame["i"])
            if qualified_key in qualified_keys and hid in reveal:
                after_count += 1
                after_frames.add((hid, frame["i"]))
                continue
            if not scoped:
                reason = "phase_scope"
            elif original_key in excluded:
                reason = "route_out"
            elif entry.get("reason") == "bridge":
                reason = "bridge"
            elif qualified_key in qualified_keys:
                reason = "other_color"
            else:
                status = candidate_status.get(qualified_key)
                if status not in ("pending", "rejected"):
                    raise common.InputError(f"cannot audit unqualified contact {qualified_key}: no short candidate")
                reason = status + "_short_contact"
            key = (hid, phase_id, phase_kind, reason)
            group = groups.setdefault(key, {"contacts": 0, "frames": set(), "limbs": set(),
                                            "t": frame["t"], "t_end": frame["t"]})
            group["contacts"] += 1
            group["frames"].add(frame["i"])
            group["limbs"].add(limb)
            group["t"] = min(group["t"], frame["t"])
            group["t_end"] = max(group["t_end"], frame["t"])
    excluded_holds = []
    for (hid, phase_id, phase_kind, reason), group in groups.items():
        excluded_holds.append({"hold_id": hid, "phase_id": phase_id, "phase_kind": phase_kind,
                               "reason": reason, "limbs": [limb for limb in LIMBS if limb in group["limbs"]],
                               "n_contacts": group["contacts"], "n_frames": len(group["frames"]),
                               "t": group["t"], "t_end": group["t_end"]})
    excluded_holds.sort(key=lambda item: (item["hold_id"], item["t"], item["phase_id"], item["reason"]))

    def totals(key_fields):
        result = {}
        for (hid, phase_id, phase_kind, reason), group in groups.items():
            values = {"phase_id": phase_id, "phase_kind": phase_kind, "reason": reason}
            key = tuple(values[field] for field in key_fields)
            total = result.setdefault(key, {"contacts": 0, "frames": set()})
            total["contacts"] += group["contacts"]
            total["frames"].update((hid, i) for i in group["frames"])
        return result

    by_phase = totals(("phase_id", "phase_kind"))
    phase_rows = [{"phase_id": phase_id, "phase_kind": kind, "contacts": values["contacts"],
                   "unique_hold_frames": len(values["frames"])}
                  for (phase_id, kind), values in by_phase.items()]
    phase_rows.sort(key=lambda item: phase_order.index(item["phase_id"]))
    by_reason = totals(("reason",))
    reason_rows = [{"reason": reason, "contacts": values["contacts"],
                    "unique_hold_frames": len(values["frames"])}
                   for (reason,), values in by_reason.items()]
    reason_rows.sort(key=lambda item: AUDIT_REASON_ORDER.index(item["reason"]))
    if before_count - after_count != sum(row["contacts"] for row in reason_rows):
        raise common.InputError("internal filter audit does not account for every contact record")
    return {"contacts_before": before_count, "contacts_after": after_count,
            "unique_hold_frames_before": len(before_frames), "unique_hold_frames_after": len(after_frames),
            "excluded_by_phase": phase_rows, "excluded_by_reason": reason_rows,
            "excluded_holds": excluded_holds}


def apply_contact_reviews(reviews_doc, candidates, phases_doc):
    """Mirror agent decisions onto current candidates and return approvals by hold."""
    if reviews_doc is None:
        return candidates, {}
    if reviews_doc.get("schema") != common.CONTACT_REVIEWS_SCHEMA:
        raise common.InputError(f"contact reviews is not a {common.CONTACT_REVIEWS_SCHEMA} product")
    errors = common.schema_errors(common.load_schema("contact-reviews.schema.json"), reviews_doc)
    if errors:
        raise common.InputError("invalid contact reviews: " + "; ".join(errors))
    if reviews_doc["media"] != phases_doc["media"]:
        raise common.InputError("contact reviews media does not match phases.json")
    by_id = {candidate["candidate_id"]: candidate for candidate in candidates}
    seen, approved = set(), {}
    for review in reviews_doc["reviews"]:
        candidate_id = review["candidate_id"]
        if candidate_id in seen:
            raise common.InputError(f"duplicate contact review for candidate {candidate_id}")
        seen.add(candidate_id)
        candidate = by_id.get(candidate_id)
        if candidate is None:
            raise common.InputError(f"contact review names unknown or no longer short candidate {candidate_id}")
        evidence_ids = [frame["i"] for frame in review["evidence_frames"]]
        if not set(evidence_ids).issubset(candidate["frame_indices"]):
            raise common.InputError(f"contact review {candidate_id} uses evidence outside its candidate frames")
        candidate["review_status"] = review["agent_review"]["status"]
        candidate["agent_review"] = review["agent_review"]
        if candidate["review_status"] == "approved":
            current = approved.get(candidate["hold_id"])
            if current is None or (candidate["t_end"], candidate_id) < (current["confirmed_t"], current["candidate_id"]):
                approved[candidate["hold_id"]] = {"confirmed_t": candidate["t_end"], "candidate_id": candidate_id}
    return candidates, approved


def validate_contact_review_identity(reviews_doc, contacts_path, phases_path):
    """A short-contact decision is valid only for the exact evidence it reviewed."""
    expected = {"contacts_sha256": common.sha256_file(contacts_path),
                "phases_sha256": common.sha256_file(phases_path)}
    if reviews_doc["identity"] != expected:
        raise common.InputError("contact reviews identity does not match the current contacts/phases bytes")


def reviewed_climbing_intervals(phases_doc):
    """The reviewed reference pass, or the one reviewed interval from #43."""
    if phases_doc.get("schema") != common.PHASES_SCHEMA:
        raise common.InputError(f"phases is not a {common.PHASES_SCHEMA} product")
    errors = common.schema_errors(common.load_schema("phases.schema.json"), phases_doc)
    if errors:
        raise common.InputError("invalid phases: " + "; ".join(errors))
    for item in phases_doc["intervals"]:
        if item["t1"] <= item["t0"]:
            raise common.InputError(f"phase {item['id']} has t1 <= t0 ({item['t1']} <= {item['t0']})")
    intervals = [item for item in phases_doc["intervals"]
                 if item["kind"] == "climbing" and item["agent_review"]["status"] == "approved"]
    reference = phases_doc.get("reference")
    if reference is not None:
        selected = [item for item in intervals if item["id"] == reference["interval_id"]]
        if len(selected) != 1 or reference["agent_review"]["status"] != "approved":
            raise common.InputError("reference.interval_id must name one approved climbing interval with an approved review")
        return selected
    if len(intervals) != 1:
        raise common.InputError("reveal v2 needs exactly one agent-reviewed climbing interval; "
                                f"got {len(intervals)} (run phases with reviews to select a reference pass)")
    return intervals


def qualified_frames(frames, intervals):
    """Only frames inside the reviewed real-climbing scope; generation and check share this."""
    return [frame for frame in frames
            if any(item["t0"] <= frame["t"] < item["t1"] for item in intervals)]


def compute(holds_doc, meta, frames, selection, cluster_ids, min_frames=MIN_FRAMES, window=None,
            phases_doc=None, contact_reviews_doc=None, supplements_doc=None):
    """The reveal document for one colour of one climb."""
    width, height = int(holds_doc["width"]), int(holds_doc["height"])
    if (meta.get("width"), meta.get("height")) != (width, height):
        raise common.InputError(f"the contacts were measured on a {meta.get('width')}x{meta.get('height')} frame but the "
                                f"holds frame is {width}x{height}: not the same picture")
    if phases_doc is not None:
        media = phases_doc["media"]
        if (media["width"], media["height"]) != (width, height):
            raise common.InputError(f"phases media is {media['width']}x{media['height']} but the holds/contacts "
                                    f"frame is {width}x{height}: not the same media")
    by_id = {h["id"]: h for h in holds_doc["holds"]}
    stray = sorted(set(contact_hits(frames)) - set(by_id))     # the whole ledger, whatever the window
    if stray:
        raise common.InputError(f"contacts name holds {stray} which holds.json does not list: not the same wall")
    reviewed_route, excluded = supplement_effects(supplements_doc)
    candidates = {hid for hid, h in by_id.items() if h["cluster"] in cluster_ids} | set(reviewed_route)
    intervals = reviewed_climbing_intervals(phases_doc) if phases_doc is not None else None
    eligible = qualified_frames(frames, intervals) if intervals is not None else frames
    eligible = in_window(eligible, window)
    eligible = remap_reviewed_contacts(eligible, supplements_doc)
    hits = contact_hits(eligible, unique_frames=intervals is not None, excluded=excluded)
    automatic = {hid: automatic_confirmation(hit, min_frames) for hid, hit in hits.items()} \
        if intervals is not None else {}
    review_candidates, reviewed = ([], {})
    if intervals is not None:
        review_candidates = short_contact_candidates(hits, min_frames, intervals[0]["id"])
        review_candidates, reviewed = apply_contact_reviews(contact_reviews_doc, review_candidates, phases_doc)
        hits = qualified_contact_hits(hits, review_candidates, min_frames)
    confirmed = ({hid for hid, confirmation in automatic.items() if confirmation is not None} | set(reviewed)
                 if intervals is not None else {hid for hid, hit in hits.items() if hit["n"] >= min_frames})
    reveal = sorted(candidates & confirmed)
    events = []
    for order, hid in enumerate(sorted(reveal, key=lambda h: (hits[h]["t"], h)), 1):
        hit, hold = hits[hid], by_id[hid]
        event = {"order": order, "hold_id": hid, "t": hit["t"], "t_end": hit["t_end"],
                 "limbs": [c for c in LIMBS if c in hit["limbs"]], "n_frames": hit["n"],
                 "x": hold["x"], "y": hold["y"], "bbox": hold["bbox"], "color_hex": hold["color_hex"]}
        if intervals is not None:
            event["phase_id"] = intervals[0]["id"]
            supplement = reviewed_route.get(hid)
            event["contact_source"] = "agent_review" if supplement is not None else "contacts"
            event["hold_source"] = supplement["hold_source"] if supplement is not None else "grip"
            event["geometry_type"] = hold["outline_source"]
            if hold["outline_source"] == "center":
                event["center_radius"] = hold["center_radius"]
                event["center_radius_source"] = hold["center_radius_source"]
            if supplement is not None:
                event["supplement_candidate_id"] = supplement["candidate_id"]
            if automatic.get(hid) is not None:
                event["confirmed_t"] = automatic[hid]["confirmed_t"]
                event["confirmation"] = {"method": "automatic", "limb": automatic[hid]["limb"]}
            else:
                event["confirmed_t"] = reviewed[hid]["confirmed_t"]
                event["confirmation"] = {"method": "agent_review", "candidate_id": reviewed[hid]["candidate_id"]}
        events.append(event)
    document = {
        "schema": common.REVEAL_SCHEMA if phases_doc is not None else common.LEGACY_REVEAL_SCHEMA,
        "selection": selection,
        "clusters": [{"id": c["id"], "name": c["name"], "n_holds": c["n_holds"]}
                     for c in sorted(holds_doc["clusters"], key=lambda c: c["id"]) if c["id"] in cluster_ids],
        "source": None, "image_size": [width, height],
        "params": {"min_frames": min_frames, "window": list(window) if window is not None else None},
        "counts": {"candidates": len(candidates), "contacted": len(confirmed), "reveal": len(reveal)},
        "reveal_hold_ids": reveal, "events": events,
        "unconfirmed_hold_ids": sorted(candidates - confirmed),
        "contacted_other_color": [{"hold_id": hid, "cluster": by_id[hid]["cluster"],
                                   "limbs": [c for c in LIMBS if c in hits[hid]["limbs"]], "n_frames": hits[hid]["n"]}
                                  for hid in sorted(confirmed - candidates)],
    }
    if phases_doc is not None:
        document["media"] = phases_doc["media"]
        document["phase_scope"] = {"interval_ids": [item["id"] for item in intervals],
                                   "intervals": intervals}
        if phases_doc.get("reference") is not None:
            document["reference"] = phases_doc["reference"]
        document["contact_review_candidates"] = review_candidates
        document["filter_audit"] = build_filter_audit(
            frames, phases_doc, intervals, window, supplements_doc, review_candidates, hits, reveal)
    return document


def run(holds_path, contacts_path, out, color=None, cluster=None, min_frames=MIN_FRAMES, window=None,
        phases=None, contact_reviews=None, supplements=None):
    """Read the inputs, write reveal.json, return the document."""
    holds_doc = common.read_json(holds_path)
    if holds_doc.get("schema") != common.HOLDS_SCHEMA:
        raise common.InputError(f"{holds_path} is not a {common.HOLDS_SCHEMA} product")
    records = common.read_jsonl(contacts_path)
    if not records or records[0].get("schema") != common.CONTACTS_SCHEMA:
        raise common.InputError(f"{contacts_path} does not start with the meta record of {common.CONTACTS_SCHEMA}")
    if min_frames < 1:
        raise common.InputError(f"--min-frames must be at least 1, got {min_frames}")
    if window is not None:
        t0, t1 = window
        if t0 is None or t1 is None:
            raise common.InputError("--t0 and --t1 go together: give both bounds of the analysis window (source seconds)")
        if not (t0 >= 0 and t1 > t0):
            raise common.InputError(f"--t0/--t1 must satisfy 0 <= t0 < t1 (source seconds), got {t0} .. {t1}")
    cluster_ids, selection = select_clusters(holds_doc, color, cluster)
    phases_doc = common.read_json(phases) if phases is not None else None
    if contact_reviews is not None and phases_doc is None:
        raise common.InputError("--contact-reviews needs --phases; legacy reveal v1 has no short-contact review")
    if supplements is not None and phases_doc is None:
        raise common.InputError("--supplements needs --phases; legacy reveal v1 has no supplement review scope")
    reviews_doc = common.read_json(contact_reviews) if contact_reviews is not None else None
    supplements_doc = common.read_json(supplements) if supplements is not None else None
    if supplements_doc is not None:
        validate_supplement_identity(supplements_doc, holds_path, phases)
    if reviews_doc is not None:
        validate_contact_review_identity(reviews_doc, contacts_path, phases)
    doc = compute(holds_doc, records[0], records[1:], selection, cluster_ids, min_frames,
                  window=window, phases_doc=phases_doc, contact_reviews_doc=reviews_doc,
                  supplements_doc=supplements_doc)
    doc["source"] = {"holds": str(holds_path), "contacts": str(contacts_path)}
    if phases_doc is not None:
        doc["source"]["phases"] = str(phases)
        doc["identity"] = {"media_sha256": phases_doc["media"]["sha256"],
                           "holds_sha256": common.sha256_file(holds_path),
                           "contacts_sha256": common.sha256_file(contacts_path),
                           "phases_sha256": common.sha256_file(phases)}
        if contact_reviews is not None:
            doc["source"]["contact_reviews"] = str(contact_reviews)
            doc["identity"]["contact_reviews_sha256"] = common.sha256_file(contact_reviews)
        if supplements is not None:
            doc["source"]["supplements"] = str(supplements)
            doc["identity"]["supplements_sha256"] = common.sha256_file(supplements)
    common.write_json(out, doc, indent=1)
    return doc


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(
        prog="run.py reveal",
        description="岩点 + 接触 + 复核 -> reveal.json：参考遍有效接触与线路归属（供读线段）。")
    parser.add_argument("holds", help="holds.json（本技能的岩点清单）")
    parser.add_argument("contacts", help="contacts.jsonl（本技能的接触三态）")
    parser.add_argument("-o", "--out", required=True, help="reveal.json 的路径")
    parser.add_argument("--color", default=None,
                        help="线路颜色，中文或英文（黑 / black / red …；一个颜色被拆成几簇时全取）；all = 每种颜色都是候选")
    parser.add_argument("--cluster", default=None, help="直接给 GRIP 颜色簇 id（多个用逗号分开），优先于 --color")
    parser.add_argument("--min-frames", type=int, default=MIN_FRAMES,
                        help=f"v2 同一肢体连续直接接触多少唯一视频帧才自动确认（默认 {MIN_FRAMES}；v1 保留旧累计口径）")
    parser.add_argument("--t0", type=float, default=None,
                        help="可选分析窗口起点（源片秒）：一条视频多次尝试时，只有 --t0 <= t <= --t1 的接触帧算数")
    parser.add_argument("--t1", type=float, default=None, help="可选分析窗口终点（源片秒），与 --t0 一起给")
    parser.add_argument("--phases", default=None,
                        help="已复核 climbing_climb_phases_v1；多遍时只从 reference.interval_id 生成 reveal v2")
    parser.add_argument("--contact-reviews", default=None,
                        help="climbing_contact_reviews_v1：当前短接触候选的智能体复核；需与 --phases 同用")
    parser.add_argument("--supplements", default=None,
                        help="climbing_supplement_apply_v1：补点/归属复核结果；需与 --phases 同用")
    args = parser.parse_args(argv)
    window = (args.t0, args.t1) if args.t0 is not None or args.t1 is not None else None
    try:
        doc = run(args.holds, args.contacts, args.out, args.color, args.cluster, args.min_frames,
                  window=window, phases=args.phases, contact_reviews=args.contact_reviews,
                  supplements=args.supplements)
    except common.InputError as exc:
        print(f"run.py reveal: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"run.py reveal: cannot read supplement evidence: {exc}", file=sys.stderr)
        return 2
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        print(f"run.py reveal: malformed input ({exc!r})", file=sys.stderr)
        return 2
    names = " + ".join(c["name"] for c in doc["clusters"])
    print("reveal: %d of %d route candidates revealed (%s); %d touched of other colours%s -> %s"
          % (doc["counts"]["reveal"], doc["counts"]["candidates"], names,
             len(doc["contacted_other_color"]),
             "; window %g-%g s" % tuple(window) if window is not None else "", args.out))
    if not doc["reveal_hold_ids"]:
        print("warning: no hold of the line was touched: check the colour, the holds and the main track "
              "before reading a route into this", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
