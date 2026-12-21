"""Reference-pass contact supplement candidates and their formal review loop.

Candidate discovery never rewrites the contact tri-state. It only retains
frame-aligned wrist/ankle evidence for agent review. A later apply step sends
approved, centred regions through the existing GRIP session editor.
"""
from __future__ import annotations

import argparse
import copy
import math
import sys
from pathlib import Path

import grip_common as common
import grip_contacts
import grip_analyze
import grip_reveal


STABLE_WINDOW_S = 0.30
STABLE_RANGE = 0.06


def read_products(holds_path, biomech_path, contacts_path, phases_path, evidence_path):
    holds = common.read_json(holds_path)
    biomech = common.read_json(biomech_path)
    records = common.read_jsonl(contacts_path)
    phases = common.read_json(phases_path)
    evidence = common.read_json(evidence_path)
    if holds.get("schema") != common.HOLDS_SCHEMA:
        raise common.InputError(f"{holds_path} is not a {common.HOLDS_SCHEMA} product")
    if biomech.get("schema") != common.BIOMECH_SCHEMA:
        raise common.InputError(f"{biomech_path} is not a {common.BIOMECH_SCHEMA} product")
    if not records or records[0].get("schema") != common.CONTACTS_SCHEMA:
        raise common.InputError(f"{contacts_path} is not a {common.CONTACTS_SCHEMA} JSONL product")
    if evidence.get("schema") != "climbing_phase_evidence_v1":
        raise common.InputError(f"{evidence_path} is not a climbing_phase_evidence_v1 product")
    errors = common.schema_errors(common.load_schema("phase_evidence.schema.json"), evidence)
    if errors:
        raise common.InputError("invalid phase evidence: " + "; ".join(errors))
    intervals = grip_reveal.reviewed_climbing_intervals(phases)
    if len(intervals) != 1:
        raise common.InputError("supplement candidates need one reference climbing interval")
    if phases["media"] != evidence["media"]:
        raise common.InputError("phase evidence media does not match phases.json")
    meta, frames = records[0], records[1:]
    if biomech.get("n_frames") != len(biomech.get("frames") or []) or len(frames) != len(biomech["frames"]):
        raise common.InputError("biomech and contacts frame counts do not match")
    for expected, (bio, contact) in enumerate(zip(biomech["frames"], frames)):
        if bio.get("i") != expected or contact.get("i") != expected or abs(bio["t"] - contact["t"]) > 1e-6:
            raise common.InputError(f"biomech and contacts disagree at frame {expected}")
    if (meta.get("width"), meta.get("height")) != (holds.get("width"), holds.get("height")):
        raise common.InputError("holds and contacts are not the same picture")
    if (phases["media"]["width"], phases["media"]["height"]) != (holds["width"], holds["height"]):
        raise common.InputError("phases media and holds are not the same picture")
    motion_path = (meta.get("source") or {}).get("motion")
    if motion_path:
        motion_meta, motion_frames = grip_contacts.load_motion(motion_path, holds["width"], holds["height"])
        if motion_meta["n_frames"] != biomech["n_frames"]:
            raise common.InputError("camera motion and biomech frame counts do not match")
        biomech = copy.deepcopy(biomech)
        for i, frame in enumerate(biomech["frames"]):
            for tip in (frame.get("limbs") or {}).values():
                if tip.get("xy") is not None:
                    tip["xy"] = grip_contacts.to_reference(grip_contacts.motion_shift(motion_frames, i), tip["xy"])
    return holds, biomech, meta, frames, phases, evidence, intervals[0]


def median(values):
    ordered = sorted(values)
    middle = len(ordered) // 2
    return (ordered[middle - 1] + ordered[middle]) / 2 if len(ordered) % 2 == 0 else ordered[middle]


def candidate_record(kind, phase, limb, rows, evidence_by_frame, matched_hold_id=None):
    indices = [row["bio"]["i"] for row in rows]
    positions = [row["xy"] for row in rows]
    tip = [round(median([xy[0] for xy in positions]), 3),
           round(median([xy[1] for xy in positions]), 3)]
    evidence_frames = [dict(evidence_by_frame[i], cues=list(evidence_by_frame[i].get("cues") or []))
                       for i in indices if i in evidence_by_frame]
    return {
        "candidate_id": f"{phase['id']}:{limb}:{indices[0]}-{indices[-1]}:{kind}",
        "kind": kind, "phase_id": phase["id"], "limb": limb,
        "frame_indices": indices, "t": rows[0]["bio"]["t"], "t_end": rows[-1]["bio"]["t"],
        "observed_tip": tip, "confirmed_center": None, "matched_hold_id": matched_hold_id,
        "evidence": [{"i": row["bio"]["i"], "t": row["bio"]["t"], "xy": list(row["xy"]),
                      "support": bool((row["bio"].get("support") or {}).get(limb)),
                      "contact": dict(row["contact"][limb])} for row in rows],
        "evidence_frames": evidence_frames, "review_status": "pending",
    }


def stable_missing_candidates(biomech, contacts, phase, evidence):
    eligible = [(bio, contact) for bio, contact in zip(biomech["frames"], contacts)
                if phase["t0"] <= contact["t"] < phase["t1"]]
    if not eligible:
        return []
    fps, torso = float(biomech["fps"]), float(biomech["torso_px"])
    window = max(2, int(round(STABLE_WINDOW_S * fps)))
    reach = STABLE_RANGE * torso
    evidence_by_frame = {frame["i"]: frame for frame in evidence["frames"]}
    candidates = []
    for limb in common.LIMBS:
        unmatched, positions = [], []
        for bio, contact in eligible:
            item = contact[limb]
            xy = (bio.get("limbs") or {}).get(limb, {}).get("xy")
            keep = ((item["status"] == "off" and item["reason"] == "away")
                    or (item["status"] == "on" and item["reason"] == "dwell")) and xy is not None
            unmatched.append(keep)
            positions.append(xy if keep else None)
        for start, end in grip_contacts.parked_runs(unmatched, positions, window, reach):
            rows = [{"bio": bio, "contact": contact, "xy": (bio["limbs"][limb]["xy"])}
                    for bio, contact in eligible[start:end + 1]]
            candidates.append(candidate_record("missing_hold", phase, limb, rows, evidence_by_frame))
    return sorted(candidates, key=lambda c: (c["t"], common.LIMBS.index(c["limb"]), c["candidate_id"]))


def suspicious_candidates(biomech, contacts, phase, evidence):
    """Contour/motion/pass-through doubts become review evidence, never automatic on."""
    evidence_by_frame = {frame["i"]: frame for frame in evidence["frames"]}
    found = []
    for limb in common.LIMBS:
        rows = []
        for bio, contact in zip(biomech["frames"], contacts):
            item = contact[limb]
            xy = (bio.get("limbs") or {}).get(limb, {}).get("xy")
            suspicious = item["reason"] in ("contour_gap", "ambiguous_motion", "pass_through")
            if phase["t0"] <= contact["t"] < phase["t1"] and suspicious and xy is not None:
                rows.append({"bio": bio, "contact": contact, "xy": xy})
                continue
            if rows:
                found.append(candidate_record("suspicious_contact", phase, limb, rows, evidence_by_frame,
                                              rows[-1]["contact"][limb].get("nearest_hold_id")))
                rows = []
        if rows:
            found.append(candidate_record("suspicious_contact", phase, limb, rows, evidence_by_frame,
                                          rows[-1]["contact"][limb].get("nearest_hold_id")))
    return found


def matched_contact_candidates(biomech, meta, contacts, phase, evidence):
    """Every direct matched run can be reviewed in/out; support-latched outliers also flag mismatch."""
    evidence_by_frame = {frame["i"]: frame for frame in evidence["frames"]}
    torso = float(biomech["torso_px"])
    found = []

    def flush(rows, hold_id, threshold):
        if not rows:
            return
        limb = rows[0]["limb"]
        distances = [row["contact"][limb]["edge_d"] for row in rows if row["contact"][limb]["edge_d"] is not None]
        mismatch = bool(distances) and median(distances) > threshold and any(row["bio"]["support"][limb] for row in rows)
        found.append(candidate_record("neighbor_mismatch" if mismatch else "route_contact", phase, limb, rows,
                                      evidence_by_frame, hold_id))

    for limb in common.LIMBS:
        rows, hold_id = [], None
        threshold = float(meta["params"]["enter_foot" if limb in ("lf", "rf") else "enter_hand"]) * torso
        for bio, contact in zip(biomech["frames"], contacts):
            item = contact[limb]
            xy = (bio.get("limbs") or {}).get(limb, {}).get("xy")
            same = (phase["t0"] <= contact["t"] < phase["t1"] and item["status"] == "on"
                    and item["reason"] in ("grip", "human_label") and isinstance(item.get("hold_id"), int)
                    and xy is not None)
            if same and (hold_id is None or item["hold_id"] == hold_id):
                hold_id = item["hold_id"]
                rows.append({"bio": bio, "contact": contact, "xy": xy, "limb": limb})
                continue
            flush(rows, hold_id, threshold)
            rows = []
            hold_id = None
            if same:
                hold_id = item["hold_id"]
                rows = [{"bio": bio, "contact": contact, "xy": xy, "limb": limb}]
        flush(rows, hold_id, threshold)
    return found


def candidates(holds_path, biomech_path, contacts_path, phases_path, evidence_path, out):
    holds, biomech, meta, contacts, phases, evidence, phase = read_products(
        holds_path, biomech_path, contacts_path, phases_path, evidence_path)
    found = stable_missing_candidates(biomech, contacts, phase, evidence)
    found += suspicious_candidates(biomech, contacts, phase, evidence)
    found += matched_contact_candidates(biomech, meta, contacts, phase, evidence)
    found.sort(key=lambda c: (c["t"], common.LIMBS.index(c["limb"]), c["candidate_id"]))
    document = {
        "schema": common.SUPPLEMENT_CANDIDATES_SCHEMA, "media": phases["media"],
        "source": {"holds": str(holds_path), "biomech": str(biomech_path), "contacts": str(contacts_path),
                   "phases": str(phases_path), "evidence": str(evidence_path)},
        "identity": {"holds_sha256": common.sha256_file(holds_path),
                     "biomech_sha256": common.sha256_file(biomech_path),
                     "contacts_sha256": common.sha256_file(contacts_path),
                     "phases_sha256": common.sha256_file(phases_path),
                     "evidence_sha256": common.sha256_file(evidence_path)},
        "phase_scope": {"interval_ids": [phase["id"]], "intervals": [phase]},
        "params": {"stable_window_s": STABLE_WINDOW_S, "stable_range": STABLE_RANGE},
        "candidates": found,
        "degradation": None if all(c["evidence_frames"] for c in found) else "missing_evidence_frames",
    }
    if meta["source"].get("motion"):
        document["source"]["motion"] = meta["source"]["motion"]
    errors = common.schema_errors(common.load_schema("supplement-candidates.schema.json"), document)
    if errors:
        raise common.ToolError("supplement candidates violate their contract: " + "; ".join(errors[:3]))
    common.write_json(out, document, indent=1)
    return document


def grip_addition(grip_cli, holds, review):
    """Use the established GRIP session editor; never invent a mask from a review bbox."""
    source = holds["source"]
    session = Path(source["session"])
    image = Path(source["image"])
    if not (session / "state.json").is_file() or not image.is_file():
        raise common.InputError("the holds source GRIP session and its original image must still exist")
    cx, cy = [float(v) for v in review["center"]]
    geometry_type = review.get("geometry_type", "pixels")
    if geometry_type == "center":
        radius = float(review["center_radius"])
        if not math.isfinite(radius) or radius <= 0:
            raise common.InputError("confirmed center radius must be finite and positive")
        x0, y0, x1, y1 = cx - radius, cy - radius, cx + radius, cy + radius
    else:
        x0, y0, x1, y1 = [float(v) for v in review["bbox"]]
    width, height = float(holds["width"]), float(holds["height"])
    if not all(math.isfinite(v) for v in (x0, y0, x1, y1, cx, cy)):
        raise common.InputError("confirmed supplement geometry must be finite")
    if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height and x0 <= cx <= x1 and y0 <= cy <= y1):
        raise common.InputError("confirmed center must lie inside a bbox within the holds frame")
    before = {hold["id"] for hold in common.read_json(session / "state.json").get("holds") or []}
    spec = ",".join("%.4f" % value for value in (x0 / width, y0 / height, x1 / width, y1 / height))
    summary = grip_analyze.run_grip(grip_analyze.resolve_grip_cli(grip_cli),
                                    ["edit", "--session", str(session), "--add", spec])
    state = common.read_json(session / "state.json")
    document = grip_analyze.build_holds(state, summary, image, session, common.sha256_file(image),
                                       min_area=source["params"]["min_area"])
    fresh = [hold for hold in document["holds"]
             if hold["id"] not in before
             and (geometry_type != "pixels" or (hold["usable"] and hold["outline_source"] == "pixels"))
             and x0 <= hold["x"] <= x1 and y0 <= hold["y"] <= y1]
    if len(fresh) != 1:
        requirement = "usable pixel-outlined" if geometry_type == "pixels" else "stable"
        raise common.InputError(f"GRIP edit --add must produce exactly one {requirement} hold at the "
                                f"confirmed center; got {len(fresh)}")
    added = fresh[0]
    if geometry_type != "pixels":
        added = dict(added)
        added.update(x=cx, y=cy, bbox=[x0, y0, x1, y1], contours=[], outline_source=geometry_type)
        if geometry_type == "center":
            added.update(center_radius=radius, center_radius_source="agent_review")
            added["area"] = math.pi * radius * radius
        else:
            added["area"] = (x1 - x0) * (y1 - y0)
        added["usable"] = added["area"] >= source["params"]["min_area"]
        document["holds"] = [added if hold["id"] == added["id"] else hold for hold in document["holds"]]
    return document, added


def apply_reviews(candidates_path, reviews_path, out_holds, out, grip_cli=None):
    """Validate agent decisions; new geometry is added by the GRIP session path below."""
    candidates_doc = common.read_json(candidates_path)
    reviews_doc = common.read_json(reviews_path)
    if candidates_doc.get("schema") != common.SUPPLEMENT_CANDIDATES_SCHEMA:
        raise common.InputError(f"{candidates_path} is not a {common.SUPPLEMENT_CANDIDATES_SCHEMA} product")
    if reviews_doc.get("schema") != common.SUPPLEMENT_REVIEWS_SCHEMA:
        raise common.InputError(f"{reviews_path} is not a {common.SUPPLEMENT_REVIEWS_SCHEMA} product")
    for label, schema_name, document in (("candidates", "supplement-candidates.schema.json", candidates_doc),
                                         ("reviews", "supplement-reviews.schema.json", reviews_doc)):
        errors = common.schema_errors(common.load_schema(schema_name), document)
        if errors:
            centre_hint = ("; an approved new route=in candidate needs a confirmed center and bbox"
                           if label == "reviews" and any(r.get("route") == "in" and r.get("hold_id") is None
                                                         and (r.get("center") is None or r.get("bbox") is None)
                                                         for r in reviews_doc.get("reviews") or []) else "")
            raise common.InputError(f"invalid supplement {label}{centre_hint}: " + "; ".join(errors[:3]))
    if reviews_doc.get("identity", {}).get("candidates_sha256") != common.sha256_file(candidates_path):
        raise common.InputError("supplement reviews candidates_sha256 does not match the current candidate bytes")
    if reviews_doc.get("media") != candidates_doc.get("media"):
        raise common.InputError("supplement reviews media does not match the candidates")
    source = candidates_doc["source"]
    for key in ("holds", "contacts", "phases"):
        expected = candidates_doc["identity"][key + "_sha256"]
        if common.sha256_file(source[key]) != expected:
            raise common.InputError(f"candidate input {key} changed: generate and review a fresh candidate queue")
    holds = common.read_json(source["holds"])
    existing = {hold["id"]: hold for hold in holds["holds"]}
    candidates_by_id = {candidate["candidate_id"]: candidate for candidate in candidates_doc["candidates"]}
    if len(candidates_by_id) != len(candidates_doc["candidates"]):
        raise common.InputError("supplement candidate ids must be unique")
    seen, decisions = set(), []
    for review in reviews_doc["reviews"]:
        candidate_id = review["candidate_id"]
        if candidate_id in seen or candidate_id not in candidates_by_id:
            raise common.InputError(f"supplement review names a duplicate or unknown candidate {candidate_id}")
        seen.add(candidate_id)
        candidate = candidates_by_id[candidate_id]
        evidence_by_id = {frame["i"]: frame for frame in candidate["evidence_frames"]}
        if not review["evidence_frames"]:
            raise common.InputError(f"supplement review {candidate_id} needs evidence frames")
        if any(frame not in evidence_by_id.values() for frame in review["evidence_frames"]):
            raise common.InputError(f"supplement review {candidate_id} uses evidence outside its candidate")
        agent_review = review["agent_review"]
        if agent_review["status"] != "approved":
            continue
        route = review["route"]
        if route not in ("in", "out"):
            raise common.InputError(f"supplement review {candidate_id} has route {route!r}, expected in or out")
        target = review.get("hold_id")
        if route == "out":
            if target is not None or review.get("center") is not None or review.get("bbox") is not None:
                raise common.InputError(f"route=out review {candidate_id} must not add or assign geometry")
            decisions.append({"candidate_id": candidate_id, "candidate": candidate, "route": "out",
                              "hold_id": None, "hold_source": "none", "contact_source": "agent_review",
                              "geometry_type": "none", "agent_review": agent_review,
                              "evidence_frames": review["evidence_frames"]})
            continue
        if target is None:
            geometry_type = review.get("geometry_type", "pixels")
            if review.get("center") is None or (geometry_type != "center" and review.get("bbox") is None):
                raise common.InputError(f"approved new route=in candidate {candidate_id} needs a confirmed center "
                                        "and confirmed region/radius as applicable; the observed wrist/ankle tip "
                                        "is not a confirmed center")
            holds, added = grip_addition(grip_cli, holds, review)
            target = added["id"]
            existing[target] = added
            decision = {"candidate_id": candidate_id, "candidate": candidate, "route": "in",
                        "hold_id": target, "hold_source": "grip_edit_add", "contact_source": "agent_review",
                        "geometry_type": added["outline_source"], "agent_review": agent_review,
                        "evidence_frames": review["evidence_frames"]}
            if added["outline_source"] == "center":
                decision.update(center_radius=added["center_radius"],
                                center_radius_source=added["center_radius_source"])
            decisions.append(decision)
            continue
        if target not in existing:
            raise common.InputError(f"supplement review {candidate_id} assigns unknown hold {target}")
        if review.get("center") is not None or review.get("bbox") is not None:
            raise common.InputError(f"existing-hold review {candidate_id} must not supply replacement geometry")
        hold = existing[target]
        decision = {"candidate_id": candidate_id, "candidate": candidate, "route": "in",
                    "hold_id": target, "hold_source": "grip", "contact_source": "agent_review",
                    "geometry_type": hold["outline_source"], "agent_review": agent_review,
                    "evidence_frames": review["evidence_frames"]}
        if hold["outline_source"] == "center":
            decision.update(center_radius=hold["center_radius"],
                            center_radius_source=hold["center_radius_source"])
        decisions.append(decision)
    common.write_json(out_holds, holds, indent=1)
    report = {"schema": common.SUPPLEMENT_APPLY_SCHEMA, "media": candidates_doc["media"],
              "source": {"candidates": str(candidates_path), "reviews": str(reviews_path),
                         "holds": str(out_holds), "phases": source["phases"]},
              "identity": {"candidates_sha256": common.sha256_file(candidates_path),
                           "reviews_sha256": common.sha256_file(reviews_path),
                           "holds_sha256": common.sha256_file(out_holds),
                           "phases_sha256": candidates_doc["identity"]["phases_sha256"],
                           "source_contacts_sha256": candidates_doc["identity"]["contacts_sha256"]},
              "phase_scope": candidates_doc["phase_scope"], "decisions": decisions}
    errors = common.schema_errors(common.load_schema("supplement-apply.schema.json"), report)
    if errors:
        raise common.ToolError("supplement apply report violates its contract: " + "; ".join(errors[:3]))
    common.write_json(out, report, indent=1)
    return report


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="run.py supplements",
                                     description="参考攀爬遍的 GRIP 漏点/可疑接触候选与复核闭环")
    sub = parser.add_subparsers(dest="command", required=True)
    cand = sub.add_parser("candidates", help="生成带逐帧证据的候选；不改写 contacts")
    cand.add_argument("holds")
    cand.add_argument("biomech")
    cand.add_argument("contacts")
    cand.add_argument("--phases", required=True)
    cand.add_argument("--evidence", required=True, help="climbing_phase_evidence_v1 证据帧清单")
    cand.add_argument("-o", "--out", required=True)
    apply_parser = sub.add_parser("apply", help="应用 agent_review；新点必须经 GRIP edit --add 切出")
    apply_parser.add_argument("candidates")
    apply_parser.add_argument("--reviews", required=True)
    apply_parser.add_argument("--out-holds", required=True)
    apply_parser.add_argument("--grip-cli", default=None)
    apply_parser.add_argument("-o", "--out", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "candidates":
            doc = candidates(args.holds, args.biomech, args.contacts, args.phases, args.evidence, args.out)
        else:
            doc = apply_reviews(args.candidates, args.reviews, args.out_holds, args.out, args.grip_cli)
    except common.InputError as exc:
        print(f"run.py supplements {args.command}: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"run.py supplements {args.command}: cannot read input: {exc}", file=sys.stderr)
        return 2
    except common.ToolError as exc:
        print(f"run.py supplements {args.command}: {exc}", file=sys.stderr)
        return 3
    except (AttributeError, KeyError, TypeError, ValueError, IndexError) as exc:
        print(f"run.py supplements {args.command}: malformed input ({exc!r})", file=sys.stderr)
        return 2
    count = len(doc["candidates"]) if args.command == "candidates" else len(doc["decisions"])
    print(f"supplements {args.command}: {count} {args.command} -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
