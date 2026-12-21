"""Generate phase candidates, then apply agent reviews and select one reference pass.

    python scripts/run.py phases biomech.json contacts.jsonl -o phases.json \
        --evidence phase_evidence.json [--reviews phase_reviews.json]

The evidence file owns the media descriptor and cites real frames. Sparse cues
mark readline/off-wall/terminal/landing observations; they do not turn an
unsupported contact into climbing. A seed needs an integer hold contact plus
the climbing flag, or an explicit weight_start cue plus support on that limb.
Consequently a foot may remain on the mat at the start. Short gaps and
continuous climbing frames bridge dynamic motion; only reviewed terminal or
off-wall evidence ends a candidate, never downward motion or no-support alone.
"""
from __future__ import annotations

import argparse
import math
import sys

import grip_common as common
import grip_reveal

PHASE_EVIDENCE_SCHEMA = "climbing_phase_evidence_v1"
RULE_ORDER = ["valid_hold_count", "upward_coverage", "top_then_landing", "earlier_t0"]


def pending_review():
    return {"status": "pending", "note": "awaiting agent review of the cited evidence"}


def in_scope(frame, t0, t1):
    return t0 <= frame["t"] < t1


def evidence_in(frames, t0, t1):
    return [frame for frame in frames if in_scope(frame, t0, t1)]


def frames_with_cue(frames, cue):
    return [frame for frame in frames if cue in frame["cues"]]


def load_inputs(biomech_path, contacts_path, evidence_path):
    biomech = common.read_json(biomech_path)
    evidence = common.read_json(evidence_path)
    records = common.read_jsonl(contacts_path)
    if biomech.get("schema") != common.BIOMECH_SCHEMA:
        raise common.InputError(f"biomech is not a {common.BIOMECH_SCHEMA} product")
    if evidence.get("schema") != PHASE_EVIDENCE_SCHEMA:
        raise common.InputError(f"evidence is not a {PHASE_EVIDENCE_SCHEMA} product")
    errors = common.schema_errors(common.load_schema("phase_evidence.schema.json"), evidence)
    if errors:
        raise common.InputError("invalid phase evidence: " + "; ".join(errors))
    if not records or records[0].get("schema") != common.CONTACTS_SCHEMA:
        raise common.InputError(f"contacts does not start with {common.CONTACTS_SCHEMA} meta")
    bio_frames, contacts = biomech.get("frames") or [], records[1:]
    if not bio_frames or len(bio_frames) != len(contacts) or biomech.get("n_frames") != len(bio_frames):
        raise common.InputError("biomech and contacts must contain the same non-zero number of frames")
    fps = float(biomech["fps"])
    media = evidence["media"]
    if not math.isclose(float(media["fps"]), fps, rel_tol=0.01, abs_tol=1e-6) \
            or not math.isclose(float(records[0]["fps"]), fps, rel_tol=0.01, abs_tol=1e-6):
        raise common.InputError("biomech, contacts and evidence media must use compatible fps "
                                "(a nominal analysis rate may differ slightly from container timing)")
    if (records[0]["width"], records[0]["height"]) != (media["width"], media["height"]):
        raise common.InputError("contacts and evidence media must use the same display size")
    evidence_frames = sorted(evidence["frames"], key=lambda frame: (frame["t"], frame["i"], frame["path"]))
    if len({(frame["i"], frame["path"]) for frame in evidence_frames}) != len(evidence_frames):
        raise common.InputError("evidence frame i/path pairs must be unique")
    for i, (bio, contact) in enumerate(zip(bio_frames, contacts)):
        if bio["i"] != i or contact["i"] != i or abs(float(bio["t"]) - float(contact["t"])) > 1e-6:
            raise common.InputError("biomech and contacts frame indices/times must align")
    if evidence_frames and evidence_frames[-1]["t"] > media["duration"] + 1e-6:
        raise common.InputError("evidence frame lies after media.duration")
    return biomech, records[0], contacts, evidence, evidence_frames


def contacted_limbs(contact):
    return [limb for limb in common.LIMBS
            if contact[limb].get("status") == "on" and isinstance(contact[limb].get("hold_id"), int)]


def seed_frames(biomech, contacts, evidence_frames):
    weight_cues = {frame["i"] for frame in frames_with_cue(evidence_frames, "weight_start")}
    blocked = [frame["t"] for cue in ("off_wall", "terminal_descent")
               for frame in frames_with_cue(evidence_frames, cue)]
    terminal_starts = [frame["t"] for frame in frames_with_cue(evidence_frames, "terminal_descent")]
    departures = sorted(frame["t"] for cue in ("landing", "off_wall")
                        for frame in frames_with_cue(evidence_frames, cue))
    terminal_ranges = [(start, next((t for t in departures if t > start), float("inf")))
                       for start in terminal_starts]
    seeds = []
    for i, (bio, contact) in enumerate(zip(biomech["frames"], contacts)):
        limbs = contacted_limbs(contact)
        supported = any((bio.get("support") or {}).get(limb) is True for limb in limbs)
        in_terminal = any(start <= bio["t"] < end for start, end in terminal_ranges)
        if limbs and (bio.get("climbing") is True or (supported and i in weight_cues)) \
                and not in_terminal and not any(abs(bio["t"] - t) <= 1e-6 for t in blocked):
            seeds.append(i)
    return seeds, blocked


def climbing_spans(biomech, contacts, evidence_frames):
    """A flag gap alone is not a new attempt; observed off-wall/terminal cues are."""
    seeds, blocked = seed_frames(biomech, contacts, evidence_frames)
    if not seeds:
        return []
    fps = float(biomech["fps"])
    step = 1.0 / fps
    frames = biomech["frames"]
    groups = [[seeds[0]]]
    for i in seeds[1:]:
        previous = groups[-1][-1]
        t0, t1 = frames[previous]["t"], frames[i]["t"]
        crossed = any(t0 - 1e-6 < t <= t1 + 1e-6 for t in blocked)
        if not crossed:
            groups[-1].append(i)
        else:
            groups.append([i])
    spans = []
    for group in groups:
        start, last = group[0], group[-1]
        end = last + 1
        while end < len(frames) and frames[end].get("climbing") is True \
                and not any(abs(frames[end]["t"] - t) <= 1e-6 for t in blocked):
            end += 1
        t0 = frames[start]["t"]
        t1 = frames[end - 1]["t"] + step
        later_blocks = [t for t in blocked if t0 - 1e-6 < t < t1 - 1e-6]
        if later_blocks:
            t1 = min(later_blocks)
        if t1 > t0:
            spans.append((t0, t1))
    return spans


def interval_record(kind, number, t0, t1, evidence):
    prefix = "climb" if kind == "climbing" else kind
    return {"id": f"{prefix}_{number:03d}", "kind": kind, "t0": round(t0, 6), "t1": round(t1, 6),
            "source": "biomech+contacts+phase-evidence", "evidence_frames": evidence,
            "agent_review": pending_review()}


def gap_records(t0, t1, evidence_frames, before_first=False):
    """Classify a gap only from cited observations; landing ends terminal descent."""
    evidence = evidence_in(evidence_frames, t0, t1)
    if not evidence or t1 <= t0:
        return []
    terminal = frames_with_cue(evidence, "terminal_descent")
    landing = frames_with_cue(evidence, "landing")
    if terminal:
        # top/fall/give_up are outcome evidence, not proof of sustained descent.
        start = min(frame["t"] for frame in terminal)
        end = min((frame["t"] for frame in landing if frame["t"] >= start), default=t1)
        records = []
        if start > t0:
            prefix = evidence_in(evidence, t0, start)
            if prefix:
                kind = "off_wall" if frames_with_cue(prefix, "off_wall") else "unknown"
                records.append((kind, t0, start, prefix))
        terminal_evidence = evidence_in(evidence, start, end)
        if not terminal_evidence and start in [frame["t"] for frame in evidence]:
            terminal_evidence = [frame for frame in evidence if frame["t"] == start]
        if end > start and terminal_evidence:
            records.append(("terminal_descent", start, end, terminal_evidence))
        if end < t1:
            off = [frame for frame in evidence if frame["t"] >= end]
            if off:
                records.append(("off_wall", end, t1, off))
        return records
    if frames_with_cue(evidence, "off_wall") or frames_with_cue(evidence, "landing"):
        kind = "off_wall"
    elif before_first and frames_with_cue(evidence, "readline"):
        kind = "readline"
    else:
        kind = "unknown"
    return [(kind, t0, t1, evidence)]


def candidate_intervals(biomech, contacts, evidence, evidence_frames):
    duration = float(evidence["media"]["duration"])
    spans = climbing_spans(biomech, contacts, evidence_frames)
    climbs = []
    missing_evidence = []
    for t0, t1 in spans:
        cited = evidence_in(evidence_frames, t0, t1)
        if cited:
            climbs.append(("climbing", t0, t1, cited))
        else:
            missing_evidence.append([t0, t1])
    raw = list(climbs)
    previous = 0.0
    for index, (_, t0, t1, _) in enumerate(climbs):
        raw += gap_records(previous, t0, evidence_frames, before_first=index == 0)
        previous = t1
    raw += gap_records(previous, duration, evidence_frames)
    raw.sort(key=lambda item: (item[1], item[2], item[0]))
    counters = {}
    intervals = []
    for kind, t0, t1, cited in raw:
        counters[kind] = counters.get(kind, 0) + 1
        intervals.append(interval_record(kind, counters[kind], t0, t1, cited))
    return intervals, missing_evidence


def valid_hold_count(contacts, t0, t1, min_frames):
    """Automatically confirmed holds, using reveal's direct unique-frame run rule."""
    scoped = [frame for frame in contacts if in_scope(frame, t0, t1)]
    hits = grip_reveal.contact_hits(scoped, unique_frames=True)
    return sum(grip_reveal.automatic_confirmation(hit, min_frames) is not None for hit in hits.values())


def ranking(biomech, contacts, intervals, evidence_frames, min_frames):
    climbs = sorted((item for item in intervals if item["kind"] == "climbing"), key=lambda item: item["t0"])
    ranked = []
    for index, item in enumerate(climbs):
        t0, t1 = item["t0"], item["t1"]
        valid = valid_hold_count(contacts, t0, t1, min_frames)
        com = [frame["com"] for frame in biomech["frames"] if in_scope(frame, t0, t1) and frame.get("com")]
        coverage = None
        if com:
            coverage = round(max(0.0, com[0][1] - min(point[1] for point in com)) / float(biomech["torso_px"]), 6)
        next_start = climbs[index + 1]["t0"] if index + 1 < len(climbs) else float("inf")
        outcome_frames = [frame for frame in evidence_frames if t0 <= frame["t"] < next_start]
        top = next(iter(frames_with_cue(outcome_frames, "top")), None)
        landing = next(iter(frames_with_cue(outcome_frames, "landing")), None)
        reasons = []
        if item["agent_review"]["status"] != "approved":
            reasons.append("agent_review_not_approved")
        if valid == 0:
            reasons.append("no_valid_integer_hold")
        if coverage is None:
            reasons.append("missing_com_coverage")
        ranked.append({"interval_id": item["id"], "eligible": not reasons, "reasons": reasons,
                       "valid_hold_count": valid, "upward_coverage": coverage,
                       "top_evidence": top, "landing_evidence": landing,
                       "outcome_score": (2 if top else 0) + (1 if landing else 0), "t0": t0})
    return ranked


def apply_reviews(document, reviews):
    if reviews is None:
        document["degradation"] = {"reason": "agent_review_required", "note": "候选未复核，不选择参考攀爬遍"}
        return document
    supplied = reviews.get("intervals")
    if not isinstance(supplied, dict):
        raise common.InputError("reviews.intervals must be an object keyed by interval id")
    by_id = {item["id"]: item for item in document["intervals"]}
    unknown = sorted(set(supplied) - set(by_id))
    if unknown:
        raise common.InputError(f"reviews name unknown intervals: {unknown}")
    for interval_id, agent_review in supplied.items():
        by_id[interval_id]["agent_review"] = agent_review
    if any(item["agent_review"].get("status") == "pending" for item in document["intervals"]):
        document["degradation"] = {"reason": "agent_review_required", "note": "仍有 pending 区间，不选择参考攀爬遍"}
        return document
    if any(item["kind"] != "climbing" and item["agent_review"].get("status") != "approved"
           for item in document["intervals"]):
        document["degradation"] = {"reason": "non_climbing_review_rejected",
                                   "note": "非攀爬候选的边界被否决；需修正证据后重新生成"}
        return document
    return document


def select_reference(document, reviews):
    if "degradation" in document:
        return
    eligible = [item for item in document["_ranking"] if item["eligible"]]
    if not eligible:
        document["degradation"] = {"reason": "no_eligible_reference_pass",
                                   "note": "没有经复核且证据足够的真实攀爬遍；本线路降级"}
        return
    ordered = sorted(eligible, key=lambda item: (-item["valid_hold_count"], -item["upward_coverage"],
                                                 -item["outcome_score"], item["t0"], item["interval_id"]))
    winner = ordered[0]
    if len(ordered) == 1:
        decision = "only_eligible=True"
    else:
        runner = ordered[1]
        decision = f"interval_id={winner['interval_id']}<{runner['interval_id']}"
        for field, key in (("valid_hold_count", "valid_hold_count"),
                           ("upward_coverage", "upward_coverage"),
                           ("top_then_landing", "outcome_score")):
            if winner[key] != runner[key]:
                decision = f"{field}={winner[key]}>{runner[key]}"
                break
        else:
            decision = f"earlier_t0={winner['t0']}<{runner['t0']}"
    requested = (reviews.get("reference") or {})
    agent_review = requested.get("agent_review") or {}
    if requested.get("interval_id") != winner["interval_id"]:
        raise common.InputError(f"reviewed reference {requested.get('interval_id')!r} does not follow the stable rule order; "
                                f"expected {winner['interval_id']}")
    if agent_review.get("status") != "approved":
        document["degradation"] = {"reason": "reference_review_required", "note": "唯一参考攀爬遍尚未批准"}
        return
    selected = next(item for item in document["intervals"] if item["id"] == winner["interval_id"])
    cited = list(selected["evidence_frames"])
    cited += [frame for frame in (winner["top_evidence"], winner["landing_evidence"]) if frame is not None]
    unique = {(frame["i"], frame["path"]): frame for frame in cited}
    document["reference"] = {
        "interval_id": winner["interval_id"], "rule_order": RULE_ORDER,
        "reason": f"{winner['interval_id']} 胜出（{decision}）；有效岩点数→向上覆盖→登顶/落地证据→更早一遍",
        "ranking": document["_ranking"],
        "evidence_frames": sorted(unique.values(), key=lambda frame: (frame["t"], frame["i"], frame["path"])),
        "agent_review": agent_review,
    }


def run(biomech_path, contacts_path, out, evidence_path, reviews_path=None, min_frames=4):
    if min_frames < 1:
        raise common.InputError("--min-frames must be at least 1")
    biomech, meta, contacts, evidence, evidence_frames = load_inputs(biomech_path, contacts_path, evidence_path)
    intervals, missing = candidate_intervals(biomech, contacts, evidence, evidence_frames)
    document = {"schema": common.PHASES_SCHEMA, "media": evidence["media"], "intervals": intervals,
                "inputs": {name: {"path": str(path), "sha256": common.sha256_file(path)}
                           for name, path in (("biomech", biomech_path), ("contacts", contacts_path),
                                              ("evidence", evidence_path))}}
    reviews = common.read_json(reviews_path) if reviews_path else None
    apply_reviews(document, reviews)
    document["_ranking"] = ranking(biomech, contacts, intervals, evidence_frames, min_frames)
    if missing:
        document["degradation"] = {"reason": "missing_climbing_evidence",
                                   "note": f"检测到 {len(missing)} 个无证据帧的攀爬候选；未伪造区间"}
    select_reference(document, reviews)
    document["candidate_audit"] = {"ranking": document.pop("_ranking"), "missing_evidence_spans": missing}
    errors = common.schema_errors(common.load_schema("phases.schema.json"), document)
    if errors:
        raise common.InputError("generated invalid phases: " + "; ".join(errors))
    common.write_json(out, document, indent=1)
    return document


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="run.py phases", description="biomech + contacts + 证据帧 → 阶段候选与唯一参考攀爬遍")
    parser.add_argument("biomech")
    parser.add_argument("contacts")
    parser.add_argument("-o", "--out", required=True)
    parser.add_argument("--evidence", required=True, help="climbing_phase_evidence_v1：媒体与带 cues 的证据帧")
    parser.add_argument("--reviews", help="逐区间 agent_review 与 reference.interval_id/agent_review")
    parser.add_argument("--min-frames", type=int, default=4,
                        help="参考遍有效岩点的同肢连续直接 on 唯一帧门，与 reveal 自动确认一致（默认 %(default)s）")
    args = parser.parse_args(argv)
    try:
        document = run(args.biomech, args.contacts, args.out, args.evidence, args.reviews, args.min_frames)
    except common.InputError as exc:
        print(f"run.py phases: {exc}", file=sys.stderr)
        return 2
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        print(f"run.py phases: malformed input ({exc!r})", file=sys.stderr)
        return 2
    if document.get("reference"):
        print(f"phases: reference={document['reference']['interval_id']} -> {args.out}")
    else:
        print(f"phases: degraded ({document['degradation']['reason']}) -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
