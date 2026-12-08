#!/usr/bin/env python3
"""Generate reviewable crux candidates from pose techniques and contact evidence."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

from crux_common import ContractError, load_json, load_jsonl, write_json


def candidate_id(tech: str, moment: float, serial: int) -> str:
    return f"cand_{tech}_{round(moment * 1000):07d}_{serial:02d}"


def pose_candidates(techniques: dict, techniques_path: Path) -> list[dict]:
    result = []
    serial = 0
    for collection, is_phase in (("phases", True), ("events", False)):
        for index, item in enumerate(techniques[collection]):
            serial += 1
            if is_phase:
                t0, t1 = item["t0"], item["t1"]
                peak = (t0 + t1) / 2
            else:
                peak = item["t"]
                pad = max(0.75, item.get("air_s", 0.0) / 2 + 0.5)
                t0, t1 = max(techniques["from_t"], peak - pad), peak + pad
            evidence = {"side": item["side"], "conf": item["conf"]}
            if item["name"] == "dyno":
                evidence.update({"air_s": item["air_s"], "rise": item["rise"]})
            result.append({
                "id": candidate_id(item["name"], peak, serial),
                "tech": item["name"],
                "origin": "candidate",
                "t0": round(t0, 6),
                "t1": round(t1, 6),
                "t_peak": round(peak, 6),
                "evidence": evidence,
                "evidence_refs": [{
                    "artifact": "techniques",
                    "path": str(techniques_path),
                    "pointer": f"/{collection}/{index}",
                }],
            })
    return sorted(result, key=lambda item: (item["t_peak"], item["id"]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--techniques", required=True, type=Path)
    parser.add_argument("--contacts", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        techniques = load_json(args.techniques, "climbing-pose-tracking", "techniques")
        load_jsonl(args.contacts, "climbing-grip-contact", "contacts")
        candidates = pose_candidates(techniques, args.techniques)
        payload = {
            "schema": "climbing_crux_candidates_v1",
            "sources": {"techniques": str(args.techniques), "contacts": str(args.contacts)},
            "user_directed": [],
            "candidates": candidates,
        }
        write_json(args.output, payload)
    except ContractError as exc:
        print(f"candidates failed: {exc}", file=sys.stderr)
        return 2
    print(f"OK candidates: {len(candidates)} -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
