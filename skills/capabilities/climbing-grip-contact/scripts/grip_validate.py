"""Quality gates for the grip-contact products, behind `run.py check`.

    python scripts/run.py check holds    holds.json      [--max-unusable 0.9]
    python scripts/run.py check contacts contacts.jsonl   [--holds holds.json --min-pose 0.5]
    python scripts/run.py check reveal   reveal.json      [--holds holds.json --contacts contacts.jsonl]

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

MIN_HOLDS = 10      # fewer usable holds than this means GRIP saw the wrong thing (a person, the floor, a close-up)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="run.py check", description="产物质量门禁：check <产物> <路径>。")
    sub = parser.add_subparsers(dest="product", required=True)
    holds = sub.add_parser("holds", help="岩点清单 holds.json")
    holds.add_argument("path")
    holds.add_argument("--min-holds", type=int, default=MIN_HOLDS, help=f"至少多少个可用岩点（默认 {MIN_HOLDS}）")
    args = parser.parse_args(argv)
    try:
        if args.product == "holds":
            doc = common.read_json(args.path)
            errs = validate_holds(doc)
            usable = sum(h.get("usable") is True for h in doc.get("holds") or []) if isinstance(doc, dict) else 0
            if usable < args.min_holds:
                errs.append(f"holds: only {usable} usable holds < {args.min_holds}: GRIP did not see the wall "
                            "(wrong frame, the climber covering it, or a close-up)")
            label, summary = "holds", f"{len(doc.get('holds') or [])} holds, {usable} usable, {len(doc.get('clusters') or [])} clusters"
    except common.InputError as exc:
        print(f"run.py check: {exc}", file=sys.stderr)
        return 2
    except common.ToolError as exc:
        print(f"run.py check: {exc}", file=sys.stderr)
        return 3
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
