"""Quality gates for the grip-contact products, behind `run.py check`.

    python scripts/run.py check holds    holds.json      [--max-unusable 0.9]
    python scripts/run.py check contacts contacts.jsonl   [--holds holds.json --min-pose 0.5]
    python scripts/run.py check reveal   reveal.json      [--holds holds.json --contacts contacts.jsonl
                                                          --phases phases.json --contact-reviews reviews.json
                                                          --supplements supplement_apply.json]

Structure is the job of the schemas in contracts/. These checks own what a
schema cannot express across records - totals that agree with the entries, ids
that resolve, sets that are what they claim to be - and the bars a clip must
clear before other skills may trust a product. Exit 0 when everything passes;
every failure is one FAIL line.
"""
from __future__ import annotations

import argparse
import sys

import grip_common as common
import grip_reveal

MIN_HOLDS = 10      # fewer usable holds than this means GRIP saw the wrong thing (a person, the floor, a close-up)
MIN_POSE = 0.5      # the climber must be in at least this share of the frames for contacts to mean anything


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="run.py check", description="产物质量门禁：check <产物> <路径>。")
    sub = parser.add_subparsers(dest="product", required=True)
    holds = sub.add_parser("holds", help="岩点清单 holds.json")
    holds.add_argument("path")
    holds.add_argument("--min-holds", type=int, default=MIN_HOLDS, help=f"至少多少个可用岩点（默认 {MIN_HOLDS}）")
    contacts = sub.add_parser("contacts", help="逐肢接触三态 contacts.jsonl")
    contacts.add_argument("path")
    contacts.add_argument("--holds", help="holds.json：核对接触到的岩点 id 都是它的可用岩点")
    contacts.add_argument("--min-pose", type=float, default=MIN_POSE,
                          help=f"有姿态的帧至少占多少（默认 {MIN_POSE}）")
    reveal = sub.add_parser("reveal", help="线路 reveal reveal.json")
    reveal.add_argument("path")
    reveal.add_argument("--holds", help="holds.json：核对 reveal 集正好是颜色候选 ∩ 接触确认")
    reveal.add_argument("--contacts", help="contacts.jsonl：核对每个事件的接触时刻与帧数")
    reveal.add_argument("--phases", help="climbing_climb_phases_v1：v2 必需，与 contacts 使用同一真实攀爬范围")
    reveal.add_argument("--contact-reviews", help="climbing_contact_reviews_v1：v2 使用短接触复核时必需")
    reveal.add_argument("--supplements", help="climbing_supplement_apply_v1：v2 使用补点/归属复核时必需")
    args = parser.parse_args(argv)
    try:
        if args.product == "holds":
            doc = common.read_json(args.path)
            errs = validate_holds(doc)
            usable = sum(h.get("usable") is True for h in doc.get("holds") or []) if isinstance(doc, dict) else 0
            if usable < args.min_holds:
                errs.append(f"holds: only {usable} usable holds < {args.min_holds}: GRIP did not see the wall "
                            "(wrong frame, the climber covering it, or a close-up)")
            label = "holds"
            summary = f"{len(doc.get('holds') or [])} holds, {usable} usable, {len(doc.get('clusters') or [])} clusters"
        elif args.product == "contacts":
            meta, *frames = common.read_jsonl(args.path)
            errs = validate_contacts(meta, frames, common.read_json(args.holds) if args.holds else None, args.min_pose)
            stats = meta.get("stats") if isinstance(meta, dict) else None
            label = "contacts"
            summary = f"{len(frames)} frames, {stats.get('pose_frames') if stats else '?'} with pose"
        else:
            doc = common.read_json(args.path)
            holds_doc = common.read_json(args.holds) if args.holds else None
            records = common.read_jsonl(args.contacts) if args.contacts else ([], None)
            meta, frames = (records[0], records[1:]) if args.contacts else (None, None)
            phases_doc = common.read_json(args.phases) if args.phases else None
            reviews_doc = common.read_json(args.contact_reviews) if args.contact_reviews else None
            supplements_doc = common.read_json(args.supplements) if args.supplements else None
            if doc.get("schema") == common.REVEAL_SCHEMA:
                missing = [flag for flag, value in (("--holds", args.holds), ("--contacts", args.contacts),
                                                     ("--phases", args.phases)) if not value]
                has_review_source = "contact_reviews" in doc.get("source", {})
                if has_review_source and not args.contact_reviews:
                    missing.append("--contact-reviews")
                if "supplements" in doc.get("source", {}) and not args.supplements:
                    missing.append("--supplements")
                if missing:
                    raise common.InputError("reveal v2 check needs " + ", ".join(missing) +
                                            ": recompute every event from the same inputs and reviewed scope")
                if args.contact_reviews and not has_review_source:
                    raise common.InputError("reveal v2 does not declare --contact-reviews in source/identity")
            if doc.get("schema") == common.LEGACY_REVEAL_SCHEMA and phases_doc is not None:
                raise common.InputError("legacy climbing_reveal_v1 has no phase scope; leave --phases off")
            if doc.get("schema") == common.LEGACY_REVEAL_SCHEMA and reviews_doc is not None:
                raise common.InputError("legacy climbing_reveal_v1 has no short-contact review; leave --contact-reviews off")
            if doc.get("schema") == common.LEGACY_REVEAL_SCHEMA and supplements_doc is not None:
                raise common.InputError("legacy climbing_reveal_v1 has no supplement review; leave --supplements off")
            if doc.get("schema") == common.REVEAL_SCHEMA and args.supplements and "supplements" not in doc.get("source", {}):
                raise common.InputError("reveal v2 does not declare --supplements in source/identity")
            if reviews_doc is not None:
                grip_reveal.validate_contact_review_identity(reviews_doc, args.contacts, args.phases)
            if supplements_doc is not None:
                grip_reveal.validate_supplement_identity(supplements_doc, args.holds, args.phases)
            errs = validate_reveal(doc, holds_doc, meta, frames, phases_doc, reviews_doc, supplements_doc)
            if doc.get("schema") == common.REVEAL_SCHEMA:
                for key, path in (("holds_sha256", args.holds), ("contacts_sha256", args.contacts),
                                  ("phases_sha256", args.phases), ("contact_reviews_sha256", args.contact_reviews),
                                  ("supplements_sha256", args.supplements)):
                    if path and doc["identity"][key] != common.sha256_file(path):
                        errs.append(f"reveal: identity.{key} does not match the current input bytes")
            label = "reveal"
            summary = (f"{doc['counts']['reveal']} of {doc['counts']['candidates']} route candidates revealed"
                       if isinstance(doc, dict) and "counts" in doc else "?")
    except common.InputError as exc:
        print(f"run.py check: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"run.py check: cannot read supplement evidence: {exc}", file=sys.stderr)
        return 2
    except common.ToolError as exc:
        print(f"run.py check: {exc}", file=sys.stderr)
        return 3
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        print(f"run.py check: malformed product ({exc!r})", file=sys.stderr)
        return 2
    if errs:
        for err in errs:
            print(f"FAIL {err}")
        return 1
    print(f"OK {label}: {summary}")
    return 0


def validate_holds(doc):
    """Totals agree, every hold's cluster exists, boxes lie inside the frame, usable follows from the area."""
    errs = common.schema_errors(common.load_schema("holds.schema.json"), doc)
    holds, clusters = doc.get("holds") or [], doc.get("clusters") or []
    if errs or not isinstance(doc, dict):
        return errs
    width, height = doc["width"], doc["height"]
    min_area = doc["source"]["params"]["min_area"]
    if doc["n_holds"] != len(holds):
        errs.append(f"holds: n_holds {doc['n_holds']} != {len(holds)} entries")
    by_cluster = {c["id"]: c for c in clusters}
    counted = {cid: 0 for cid in by_cluster}
    seen = None
    for hold in holds:
        if seen is not None and hold["id"] <= seen:
            errs.append(f"holds: hold ids must ascend, {hold['id']} follows {seen}")
        seen = hold["id"]
        cluster = by_cluster.get(hold["cluster"])
        if cluster is None:
            errs.append(f"holds: hold {hold['id']} belongs to cluster {hold['cluster']}, which is not listed")
        else:
            counted[hold["cluster"]] += 1
            if hold["color_hex"] != cluster["color_hex"]:
                errs.append(f"holds: hold {hold['id']} colour {hold['color_hex']} != its cluster's {cluster['color_hex']}")
        x0, y0, x1, y1 = hold["bbox"]
        if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
            errs.append(f"holds: hold {hold['id']} bbox {hold['bbox']} lies outside the {width}x{height} frame")
        if hold["usable"] != (hold["area"] >= min_area):
            errs.append(f"holds: hold {hold['id']} usable={hold['usable']} does not follow from area {hold['area']} and min_area {min_area}")
    for cid, cluster in by_cluster.items():
        if cluster["n_holds"] != counted[cid]:
            errs.append(f"holds: cluster {cid} lists {cluster['n_holds']} holds, {counted[cid]} are in the list")
    if doc["source"]["size"]["full"] != [width, height]:
        errs.append(f"holds: source.size.full {doc['source']['size']['full']} != frame {width}x{height}")
    analysis = doc["source"]["size"]["analysis"]
    if max(analysis) > doc["source"]["params"]["max_dim"] or min(analysis) <= 0:
        errs.append(f"holds: analysis size {analysis} exceeds max_dim {doc['source']['params']['max_dim']}")
    return errs


def validate_contacts(meta, frames, holds_doc=None, min_pose=0.5):
    """Every line conforms, lines are in order, hold ids resolve, an anchor is
    used only by its own limb within its span, stats tally, the climber is seen enough."""
    validator = common.schema_validator(common.load_schema("contacts.schema.json"))
    errs = [f"contacts: {m}" for m in (f"{'/'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message}"
                                        for e in validator.iter_errors(meta))]
    for i, frame in enumerate(frames):
        if frame.get("kind") != "frame" or frame.get("i") != i:
            errs.append(f"contacts: line {i + 2} is not frame {i} (kind {frame.get('kind')!r}, i {frame.get('i')!r})")
        errs += [f"contacts: line {i + 2}: {m}" for m in (f"{'/'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message}"
                                                          for e in validator.iter_errors(frame))]
    if errs or meta.get("kind") != "meta":
        return errs
    if meta["n_frames"] != len(frames):
        errs.append(f"contacts: meta n_frames {meta['n_frames']} != {len(frames)} frame lines")
    usable = {h["id"] for h in holds_doc["holds"] if h["usable"]} if holds_doc else None
    anchors = {a["id"]: a for a in meta["anchors"]}
    counts = {c: {"on": 0, "off": 0, "unknown": 0} for c in common.LIMBS}
    ground, dwell, pose_frames = {"lf": 0, "rf": 0}, {"lf": 0, "rf": 0}, 0
    for i, frame in enumerate(frames):
        pose_frames += bool(frame["pose"])
        for limb, e in ((c, frame[c]) for c in common.LIMBS):
            counts[limb][e["status"]] += 1
            if limb in ground:
                ground[limb] += e["reason"] == "ground"
                dwell[limb] += e["reason"] == "dwell"
            hid = e["hold_id"]
            if isinstance(hid, int) and usable is not None and hid not in usable:
                errs.append(f"contacts: frame {i}: {limb} is on hold {hid}, which is not a usable hold of holds.json")
            if isinstance(hid, str) and hid.startswith("inf_"):
                anchor = anchors.get(hid)
                if anchor is None:
                    errs.append(f"contacts: frame {i}: {limb} is on anchor {hid}, which the meta record does not list")
                elif anchor["limb"] != limb:
                    errs.append(f"contacts: frame {i}: {limb} is on anchor {hid}, which belongs to {anchor['limb']}")
                elif not anchor["t0"] - 1e-6 <= frame["t"] <= anchor["t1"] + 1e-6:
                    errs.append(f"contacts: frame {i} (t={frame['t']}) is on anchor {hid} outside its span {anchor['t0']}-{anchor['t1']}")
            if hid == "ground" and limb not in ground:
                errs.append(f"contacts: frame {i}: {limb} has no ground")
            near = e["nearest_hold_id"]
            if near is not None and usable is not None and near not in usable:
                errs.append(f"contacts: frame {i}: {limb} names nearest hold {near}, which is not a usable hold of holds.json")
    stats = meta["stats"]
    if stats["pose_frames"] != pose_frames:
        errs.append(f"contacts: stats.pose_frames {stats['pose_frames']} != {pose_frames} frames with a pose")
    for limb in common.LIMBS:
        if stats["limbs"][limb] != counts[limb]:
            errs.append(f"contacts: stats.limbs.{limb} {stats['limbs'][limb]} != counted {counts[limb]}")
    if stats["ground_frames"] != ground:
        errs.append(f"contacts: stats.ground_frames {stats['ground_frames']} != counted {ground}")
    if stats["dwell_frames"] != dwell:
        errs.append(f"contacts: stats.dwell_frames {stats['dwell_frames']} != counted {dwell}")
    for anchor in meta["anchors"]:
        if anchor["t0"] > anchor["t1"]:
            errs.append(f"contacts: anchor {anchor['id']} ends before it begins ({anchor['t0']} > {anchor['t1']})")
    if frames and pose_frames / len(frames) < min_pose:
        errs.append(f"contacts: only {pose_frames / len(frames):.0%} of the frames have a pose < {min_pose:.0%}: "
                    "the climber is absent for most of the clip (another track, or the track broke in two)")
    return errs


def validate_reveal(doc, holds_doc=None, meta=None, frames=None, phases_doc=None, contact_reviews_doc=None,
                    supplements_doc=None):
    """On its own: the set and the events name the same holds, in order, counts
    agree. With holds.json: every revealed hold is a colour candidate and every
    candidate is revealed or listed as unconfirmed. With contacts.jsonl: the
    set is exactly colour candidates ∩ contact-confirmed holds inside the
    recorded window, and every event time is the contact's."""
    errs = common.schema_errors(common.load_schema("reveal.schema.json"), doc)
    if errs:
        return errs
    ids, events = doc["reveal_hold_ids"], doc["events"]
    window = doc["params"].get("window")
    if window is not None and not window[0] < window[1]:
        errs.append(f"reveal: window {window} must be [t0, t1] with t0 < t1")
    intervals = None
    if doc["schema"] == common.REVEAL_SCHEMA:
        scope_ids = doc["phase_scope"]["interval_ids"]
        if scope_ids != [item["id"] for item in doc["phase_scope"]["intervals"]]:
            errs.append("reveal: phase_scope interval_ids do not mirror the reviewed intervals")
        for k, event in enumerate(events, 1):
            if event["phase_id"] not in scope_ids:
                errs.append(f"reveal: event {k} names phase {event['phase_id']}, outside the reviewed scope")
        if phases_doc is not None:
            intervals = grip_reveal.reviewed_climbing_intervals(phases_doc)
            if doc["phase_scope"]["intervals"] != intervals:
                errs.append("reveal: phase_scope does not match the reference/approved climbing interval in phases.json")
            if doc["media"] != phases_doc["media"] or doc["identity"]["media_sha256"] != phases_doc["media"]["sha256"]:
                errs.append("reveal: media identity does not match phases.json")
            if doc.get("reference") != phases_doc.get("reference"):
                errs.append("reveal: reference snapshot does not match phases.json")
    if ids != sorted(set(ids)):
        errs.append("reveal: reveal_hold_ids must ascend without repeats")
    named = [e["hold_id"] for e in events]
    errs += [f"reveal: hold {hid} is in reveal_hold_ids but has no event" for hid in sorted(set(ids) - set(named))]
    errs += [f"reveal: event {k} names hold {e['hold_id']}, which reveal_hold_ids does not list"
             for k, e in enumerate(events, 1) if e["hold_id"] not in ids]
    for k, e in enumerate(events, 1):
        if e["order"] != k:
            errs.append(f"reveal: event {k} has order {e['order']}")
        if e["t"] > e["t_end"]:
            errs.append(f"reveal: event {k} ends before it begins ({e['t']} > {e['t_end']})")
    if [e["t"] for e in events] != sorted(e["t"] for e in events):
        errs.append("reveal: events are not in the order of first contact")
    counts = doc["counts"]
    if counts["reveal"] != len(ids):
        errs.append(f"reveal: counts.reveal {counts['reveal']} != {len(ids)} holds revealed")
    if counts["contacted"] != len(ids) + len(doc["contacted_other_color"]):
        errs.append(f"reveal: counts.contacted {counts['contacted']} != {len(ids)} revealed + "
                    f"{len(doc['contacted_other_color'])} touched of other colours")
    overlap = sorted(set(ids) & set(doc["unconfirmed_hold_ids"]))
    if overlap:
        errs.append(f"reveal: holds {overlap} are both revealed and unconfirmed")
    cluster_ids = {c["id"] for c in doc["clusters"]}
    reviewed_route, excluded = grip_reveal.supplement_effects(supplements_doc)
    candidates = None
    if holds_doc is not None:
        by_id = {h["id"]: h for h in holds_doc["holds"]}
        source = {c["id"]: c for c in holds_doc["clusters"]}
        for c in doc["clusters"]:
            if c["id"] not in source:
                errs.append(f"reveal: colour cluster {c['id']} is not in holds.json")
            elif (c["name"], c["n_holds"]) != (source[c["id"]]["name"], source[c["id"]]["n_holds"]):
                errs.append(f"reveal: cluster {c['id']} is named {c['name']!r} with {c['n_holds']} holds here, "
                            f"{source[c['id']]['name']!r} with {source[c['id']]['n_holds']} in holds.json")
        candidates = {hid for hid, h in by_id.items() if h["cluster"] in cluster_ids} | set(reviewed_route)
        if counts["candidates"] != len(candidates):
            errs.append(f"reveal: counts.candidates {counts['candidates']} != {len(candidates)} holds of the selected clusters")
        errs += [f"reveal: hold {hid} is revealed but is not a colour candidate"
                 for hid in ids if hid not in candidates]
        errs += [f"reveal: unconfirmed hold {hid} is not a colour candidate"
                 for hid in doc["unconfirmed_hold_ids"] if hid not in candidates]
        errs += [f"reveal: colour candidate {hid} is neither revealed nor listed as unconfirmed"
                 for hid in sorted(candidates - set(ids) - set(doc["unconfirmed_hold_ids"]))]
        for touch in doc["contacted_other_color"]:
            if touch["hold_id"] not in by_id:
                errs.append(f"reveal: touched hold {touch['hold_id']} is not in holds.json")
            elif by_id[touch["hold_id"]]["cluster"] != touch["cluster"]:
                errs.append(f"reveal: touched hold {touch['hold_id']} is listed under cluster {touch['cluster']} "
                            f"but belongs to {by_id[touch['hold_id']]['cluster']} in holds.json")
        for k, e in enumerate(events, 1):
            hold = by_id.get(e["hold_id"], {})
            for field in ("x", "y", "bbox", "color_hex"):
                if hold and e[field] != hold[field]:
                    errs.append(f"reveal: event {k} for hold {e['hold_id']} carries {field} {e[field]!r}, "
                                f"holds.json says {hold[field]!r}")
            if doc["schema"] == common.REVEAL_SCHEMA and hold:
                supplement = reviewed_route.get(e["hold_id"])
                expected_source = {"contact_source": "agent_review" if supplement is not None else "contacts",
                                   "hold_source": supplement["hold_source"] if supplement is not None else "grip",
                                   "geometry_type": hold["outline_source"]}
                if hold["outline_source"] == "center":
                    expected_source.update(center_radius=hold["center_radius"],
                                           center_radius_source=hold["center_radius_source"])
                if any(e.get(key) != value for key, value in expected_source.items()):
                    errs.append(f"reveal: event {k} source/geometry does not match holds and supplement review")
                if e.get("supplement_candidate_id") != (supplement["candidate_id"] if supplement is not None else None):
                    errs.append(f"reveal: event {k} supplement candidate identity does not match the apply report")
    if meta is not None and frames is not None:
        eligible = grip_reveal.qualified_frames(frames, intervals) if intervals is not None else frames
        eligible = grip_reveal.in_window(eligible, window)   # the same optional bound used by generation
        eligible = grip_reveal.remap_reviewed_contacts(eligible, supplements_doc)
        hits = grip_reveal.contact_hits(eligible, unique_frames=intervals is not None, excluded=excluded)
        min_frames = doc["params"]["min_frames"]
        automatic = {hid: grip_reveal.automatic_confirmation(hit, min_frames) for hid, hit in hits.items()} \
            if intervals is not None else {}
        review_candidates, reviewed = ([], {})
        if intervals is not None:
            review_candidates = grip_reveal.short_contact_candidates(hits, min_frames, intervals[0]["id"])
            review_candidates, reviewed = grip_reveal.apply_contact_reviews(contact_reviews_doc, review_candidates, phases_doc)
            if doc.get("contact_review_candidates") != review_candidates:
                errs.append("reveal: contact_review_candidates do not match the current contacts and agent reviews")
            hits = grip_reveal.qualified_contact_hits(hits, review_candidates, min_frames)
            expected_audit = grip_reveal.build_filter_audit(
                frames, phases_doc, intervals, window, supplements_doc, review_candidates, hits,
                doc["reveal_hold_ids"])
            if doc.get("filter_audit") != expected_audit:
                errs.append("reveal: filter_audit does not match the current contacts, phases, reviews and route selection")
        for k, e in enumerate(events, 1):
            hit = hits.get(e["hold_id"])
            if hit is None:
                errs.append(f"reveal: event {k} for hold {e['hold_id']} has no contact in contacts.jsonl")
                continue
            if abs(hit["t"] - e["t"]) > 1e-6:
                errs.append(f"reveal: event for hold {e['hold_id']} starts at {e['t']}, but its first contact is at {hit['t']}")
            if abs(hit["t_end"] - e["t_end"]) > 1e-6:
                errs.append(f"reveal: event for hold {e['hold_id']} ends at {e['t_end']}, but its last contact is at {hit['t_end']}")
            if hit["n"] != e["n_frames"]:
                errs.append(f"reveal: event for hold {e['hold_id']} counts {e['n_frames']} frames, contacts have {hit['n']}")
            if [c for c in common.LIMBS if c in hit["limbs"]] != e["limbs"]:
                errs.append(f"reveal: event for hold {e['hold_id']} names limbs {e['limbs']}, contacts say {sorted(hit['limbs'])}")
            if intervals is not None:
                confirmation = automatic.get(e["hold_id"])
                if confirmation is not None:
                    expected_time = confirmation["confirmed_t"]
                    expected_method = {"method": "automatic", "limb": confirmation["limb"]}
                elif e["hold_id"] in reviewed:
                    expected_time = reviewed[e["hold_id"]]["confirmed_t"]
                    expected_method = {"method": "agent_review",
                                       "candidate_id": reviewed[e["hold_id"]]["candidate_id"]}
                else:
                    errs.append(f"reveal: event for hold {e['hold_id']} has no automatic or approved short-contact confirmation")
                    continue
                if "confirmed_t" not in e:
                    errs.append(f"reveal: event for hold {e['hold_id']} has no confirmed_t")
                elif abs(expected_time - e["confirmed_t"]) > 1e-6:
                    errs.append(f"reveal: event for hold {e['hold_id']} confirms at {e['confirmed_t']}, "
                                f"but its confirmation completes at {expected_time}")
                if e.get("confirmation") != expected_method:
                    errs.append(f"reveal: event for hold {e['hold_id']} has confirmation {e.get('confirmation')}, "
                                f"expected {expected_method}")
        confirmed = (({hid for hid, confirmation in automatic.items() if confirmation is not None} | set(reviewed))
                     if intervals is not None else {hid for hid, hit in hits.items() if hit["n"] >= min_frames})
        for hid in doc["unconfirmed_hold_ids"]:
            if hid in confirmed:
                errs.append(f"reveal: unconfirmed hold {hid} has automatic or approved short-contact confirmation: "
                            "it should be revealed")
        if candidates is not None:
            expected = sorted(candidates & confirmed)
            if ids != expected:
                errs.append(f"reveal: reveal_hold_ids {ids} are not colour candidates ∩ contact-confirmed holds ({expected})")
        for touch in doc["contacted_other_color"]:
            if touch["hold_id"] not in confirmed:
                errs.append(f"reveal: touched hold {touch['hold_id']} has no automatic or approved short-contact confirmation")
    return errs
