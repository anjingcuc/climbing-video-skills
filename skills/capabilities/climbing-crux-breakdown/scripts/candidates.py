#!/usr/bin/env python3
"""Generate reviewable crux candidates from pose techniques and contact evidence."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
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


def user_candidates(directives: list[dict], path: Path) -> list[dict]:
    result = []
    safe = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
    for index, item in enumerate(directives):
        if not isinstance(item, dict) or not safe.fullmatch(item.get("id", "")) or not safe.fullmatch(item.get("tech", "")):
            raise ContractError(f"directives[{index}] 需要安全的小写 id 与 tech")
        t0, t1 = item.get("t0"), item.get("t1")
        if not isinstance(t0, (int, float)) or not isinstance(t1, (int, float)) or not 0 <= t0 < t1:
            raise ContractError(f"directives[{index}] 需要 0 <= t0 < t1")
        peak = item.get("t_peak", (t0 + t1) / 2)
        if not isinstance(peak, (int, float)) or not t0 <= peak <= t1:
            raise ContractError(f"directives[{index}].t_peak 必须在窗口内")
        result.append({
            "id": f"cand_{item['id']}", "tech": item["tech"], "origin": "user",
            "directive_id": item["id"], "t0": t0, "t1": t1, "t_peak": peak,
            "evidence": {"note": item.get("note", "用户指定")},
            "evidence_refs": [{"artifact": "user", "path": str(path), "pointer": f"/{index}"}],
        })
    return result


def contact_candidates(records: list[dict], contacts_path: Path) -> list[dict]:
    """Only a completed on -> explicit off -> on chain proposes a transition."""
    result = []
    fps = records[0]["fps"]
    for limb in ("lh", "rh", "lf", "rf"):
        last_on = False
        run = None
        for frame in records[1:]:
            status = frame[limb]["status"]
            if status == "on":
                if run is not None and run["off_frames"]:
                    t0, t1 = run["t0"], frame["t"]
                    result.append({
                        "id": f"cand_contact_transition_{limb}_{round(t0 * 1000):07d}",
                        "tech": "contact_transition",
                        "origin": "candidate",
                        "t0": t0,
                        "t1": t1,
                        "t_peak": round((t0 + t1) / 2, 6),
                        "evidence": {
                            "limb": limb,
                            "off_frames": run["off_frames"],
                            "unknown_frames": run["unknown_frames"],
                            "off_s": run["off_frames"] / fps,
                        },
                        "evidence_refs": [{
                            "artifact": "contacts",
                            "path": str(contacts_path),
                            "pointer": f"line:{run['start_i'] + 2}/{limb}",
                        }],
                    })
                run = None
                last_on = True
            elif status == "off":
                if last_on or run is not None:
                    if run is None:
                        run = {"start_i": frame["i"], "t0": frame["t"], "off_frames": 0, "unknown_frames": 0}
                    run["off_frames"] += 1
                last_on = False
            else:
                if run is not None:
                    run["unknown_frames"] += 1
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--techniques", required=True, type=Path)
    parser.add_argument("--contacts", required=True, type=Path)
    parser.add_argument("--directives", type=Path, help="用户指定难点数组；仍须几何复核与用户确认")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        techniques = load_json(args.techniques, "climbing-pose-tracking", "techniques")
        contacts = load_jsonl(args.contacts, "climbing-grip-contact", "contacts")
        directives = load_json(args.directives) if args.directives else []
        if not isinstance(directives, list):
            raise ContractError("--directives 必须是 JSON 数组")
        candidate_items = pose_candidates(techniques, args.techniques) + contact_candidates(contacts, args.contacts)
        if args.directives:
            candidate_items += user_candidates(directives, args.directives)
        candidates = sorted(candidate_items, key=lambda item: (item["t_peak"], item["id"]))
        payload = {
            "schema": "climbing_crux_candidates_v1",
            "sources": {"techniques": str(args.techniques), "contacts": str(args.contacts)},
            "user_directed": directives,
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
