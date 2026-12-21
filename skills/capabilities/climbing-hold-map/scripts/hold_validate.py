"""check: quality gates for the hold-map products (and the holds.json written from a map).

Behind `run.py check`:

    python scripts/run.py check map       <hold_map.json>
    python scripts/run.py check numbering <numbering.json> --holds <holds.json>
    python scripts/run.py check task      <review_task.json>
    python scripts/run.py check decision  <review_decision.json> --task <review_task.json>
    python scripts/run.py check motion    <motion.jsonl>
    python scripts/run.py check detections <detections.jsonl>
    python scripts/run.py check holds     <holds.json>      (climbing-grip-contact's own schema)

Every product is validated against its contract first; then the facts a schema
cannot express are checked: ids ascend and are unique, every hold's observations
name frames of the map, clusters count their holds, numbering covers holds that
exist with contiguous line numbers, a decision quotes the packet it was made for.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import hold_common as common


def check_map(doc):
    errors = common.schema_errors(common.load_schema("hold_map.schema.json"), doc)
    if errors or not isinstance(doc, dict):
        return errors
    ids = [h["id"] for h in doc["holds"]]
    if ids != sorted(ids) or len(set(ids)) != len(ids):
        errors.append("map: hold ids must ascend and be unique")
    frame_ids = {f["i"] for f in doc["frames"]}
    for h in doc["holds"]:
        for o in h["observations"]:
            if o["frame_i"] not in frame_ids:
                               errors.append(f"map: hold {h['id']} was observed on frame {o['frame_i']}, which the map does not list")
        if h["state"] != "erased" and h["cluster"] is not None and h["cluster"] not in {c["id"] for c in doc["clusters"]}:
            errors.append(f"map: hold {h['id']} belongs to cluster {h['cluster']}, which the map does not list")
        if h["usable"] != (h["area"] >= doc["params"]["min_area"]):
            errors.append(f"map: hold {h['id']} usable does not follow from area and params.min_area")
    for c in doc["clusters"]:
        counted = sum(1 for h in doc["holds"] if h["state"] == "kept" and h["cluster"] == c["id"])
        if c["n_holds"] != counted:
            errors.append(f"map: cluster {c['id']} lists {c['n_holds']} holds, {counted} are kept in it")
    orphan_ids = {o["hold_id"] for o in doc["orphans"] if o["resolved"]}
    if not orphan_ids <= set(ids):
        errors.append("map: a resolved orphan names a hold that is not on the map")
    return errors


def check_holds(doc):
    """holds.json against climbing-grip-contact's schema (found as a sibling capability)."""
    path = Path(__file__).resolve().parents[2] / "climbing-grip-contact" / "contracts" / "holds.schema.json"
    if not path.is_file():
        return ["holds: climbing-grip-contact's holds.schema.json is not next to this skill; only the map gate can check holds"]
    errors = common.schema_errors(common.read_json(path), doc)
    if errors or not isinstance(doc, dict):
        return errors
    if doc["n_holds"] != len(doc["holds"]):
        errors.append(f"holds: n_holds {doc['n_holds']} != {len(doc['holds'])} entries")
    return errors


def check_numbering(doc, holds_doc):
    errors = common.schema_errors(common.load_schema("numbering.schema.json"), doc)
    if errors or not isinstance(doc, dict):
        return errors
    known = {h["id"] for h in holds_doc["holds"]} if holds_doc else None
    entry_ids = [e["hold_id"] for e in doc["entries"]]
    if sorted(entry_ids) != doc["route_hold_ids"]:
        errors.append("numbering: entries and route_hold_ids are not the same set of holds")
    numbers = [e["line_no"] for e in doc["entries"]]
    if numbers != sorted(numbers) or sorted(set(numbers)) != list(range(1, doc["max_line_no"] + 1)):
        errors.append("numbering: line numbers must run 1..max_line_no in order")
    for e in doc["entries"]:
        if known is not None and e["hold_id"] not in known:
            errors.append(f"numbering: hold {e['hold_id']} is not in holds.json")
        if e["label"] != str(e["line_no"]):
            errors.append(f"numbering: hold {e['hold_id']} label {e['label']!r} is not its line number")
        if (e["contact_order"] is None) != (e["hold_id"] in doc["untouched_hold_ids"]):
            errors.append(f"numbering: hold {e['hold_id']} contact order and untouched list disagree")
    if known is not None and doc["image_size"] != [holds_doc["width"], holds_doc["height"]]:
        errors.append("numbering: image_size differs from holds.json")
    return errors


def check_task(doc):
    return common.schema_errors(common.load_schema("review_task.schema.json"), doc)


def check_decision(doc, task):
    errors = common.schema_errors(common.load_schema("review_decision.schema.json"), doc)
    if errors or not isinstance(doc, dict) or not isinstance(task, dict):
        return errors
    if doc["review_id"] != task.get("review_id"):
        errors.append("decision: review_id does not match the packet")
    if doc["packet_sha256"] != task.get("_sha256"):
        errors.append("decision: packet_sha256 does not match review_task.json")
    holds = {h["id"] for h in task.get("holds") or []}
    clusters = {c["id"] for c in task.get("clusters") or []}
    tiles = {t["id"] for t in task.get("tiles") or []}
    decisions = doc["decisions"]
    for key in ("erase", "remove", "restore"):
        errors += [f"decision: {key} names hold {i['hold_id']} that the packet does not list" for i in decisions[key] if i["hold_id"] not in holds]
    errors += [f"decision: reassign names hold {i['hold_id']} or cluster {i['cluster']} the packet does not list"
               for i in decisions["reassign"] if i["hold_id"] not in holds or i["cluster"] not in clusters]
    errors += [f"decision: add names tile {i['tile']} the packet does not list" for i in decisions["add"] if i["tile"] not in tiles]
    for a, b in decisions["merge_clusters"]:
        if a not in clusters or b not in clusters or a == b:
            errors.append(f"decision: merge_clusters {a}, {b} do not name two clusters of the packet")
    return errors


def check_records(path, schema_name, label):
    schema = common.load_schema(schema_name)
    errors = []
    for number, record in enumerate(common.read_jsonl(path), 1):
        found = common.schema_errors(schema, record)
        errors += [f"{label} line {number}: {e}" for e in found]
        if number == 1 and record.get("kind") != "meta":
            errors.append(f"{label}: the first record must be the meta record")
        if number > 1 and record.get("kind") != "frame":
            errors.append(f"{label} line {number}: only the first record may be the meta record")
    ids = [r["i"] for r in common.read_jsonl(path)[1:]]
    if ids != sorted(ids) or len(set(ids)) != len(ids):
        errors.append(f"{label}: frame records must be unique and in ascending order")
    return errors


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="run.py check", description="岩点图产物的质量门禁")
    parser.add_argument("what", choices=("map", "numbering", "task", "decision", "motion", "detections", "holds"))
    parser.add_argument("path")
    parser.add_argument("--holds", default=None, help="numbering 门禁要对照的 holds.json")
    parser.add_argument("--task", default=None, help="decision 门禁要对照的 review_task.json")
    args = parser.parse_args(argv)
    try:
        if args.what in ("motion", "detections"):
            errors = check_records(args.path, f"{args.what}.schema.json", args.what)
        else:
            doc = common.read_json(args.path)
            if args.what == "map":
                errors = check_map(doc)
            elif args.what == "holds":
                errors = check_holds(doc)
            elif args.what == "numbering":
                errors = check_numbering(doc, common.read_json(args.holds) if args.holds else None)
            elif args.what == "task":
                errors = check_task(doc)
            else:
                if not args.task:
                    raise common.InputError("check decision needs --task <review_task.json>")
                task = common.read_json(args.task)
                task["_sha256"] = common.sha256_file(args.task)
                errors = check_decision(doc, task)
    except common.InputError as exc:
        print(f"run.py check: {exc}", file=sys.stderr)
        return 2
    except common.ToolError as exc:
        print(f"run.py check: {exc}", file=sys.stderr)
        return 3
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        print(f"run.py check: malformed product ({exc!r})", file=sys.stderr)
        return 2
    if errors:
        for error in errors:
            print(f"FAIL {error}")
        return 1
    summary = ""
    if args.what == "map":
        summary = f"{sum(1 for h in doc['holds'] if h['state'] == 'kept')} kept of {len(doc['holds'])} holds, {len(doc['triggers'])} triggers"
    elif args.what == "numbering":
        summary = f"{len(doc['route_hold_ids'])} holds, {doc['max_line_no']} line numbers"
    elif args.what == "holds":
        summary = f"{doc['n_holds']} holds, {len(doc['clusters'])} clusters"
    print(f"OK {args.what}: {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
