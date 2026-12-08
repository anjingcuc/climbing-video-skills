#!/usr/bin/env python3
"""Geometrically review crux candidates against pose, holds and contact contracts."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

from crux_common import ContractError, load_json, load_jsonl, validator, write_json


LIMBS = ("lh", "rh", "lf", "rf")


def in_window(frame: dict, candidate: dict) -> bool:
    return candidate["t0"] <= frame["t"] <= candidate["t1"]


def dyno_event_sufficient(air_s, rise) -> bool:
    """Validate the evidence with pose-tracking's event contract, not a second gate."""
    if air_s is None or rise is None:
        return False
    document = {
        "schema": "climbing_techniques_v1",
        "source": {"biomech": "candidate evidence", "main_track_id": 0},
        "fps": 30.0, "torso_px": 1.0, "from_t": 0.0, "phases": [],
        "events": [{"name": "dyno", "t": 0.0, "side": "", "conf": 1.0,
                    "air_s": air_s, "rise": rise}],
    }
    return validator("climbing-pose-tracking", "techniques").is_valid(document)


def review_candidate(candidate: dict, biomech: dict, holds: dict, contacts: list[dict],
                     paths: dict[str, Path]) -> dict:
    pose_frames = [f for f in biomech["frames"] if in_window(f, candidate) and f.get("com") is not None]
    contact_frames = [f for f in contacts[1:] if in_window(f, candidate)]
    hold_by_id = {item["id"]: item for item in holds["holds"]}
    route_hold_ids = set()
    invalid_hold_ids = set()
    unknown_frames = 0
    both_feet_off_frames = 0
    for frame in contact_frames:
        for limb in LIMBS:
            item = frame[limb]
            if item["status"] == "unknown":
                unknown_frames += 1
            if item["status"] == "on" and isinstance(item["hold_id"], int):
                hold_id = item["hold_id"]
                if hold_id in hold_by_id and hold_by_id[hold_id]["usable"]:
                    route_hold_ids.add(hold_id)
                else:
                    invalid_hold_ids.add(hold_id)
        if all(frame[foot]["status"] == "off" for foot in ("lf", "rf")):
            both_feet_off_frames += 1
    dyno = None
    if candidate["tech"] == "dyno":
        air_s = candidate["evidence"].get("air_s")
        rise = candidate["evidence"].get("rise")
        dyno = {
            "air_s": air_s,
            "rise": rise,
            "gate": "techniques.events.air_s/rise",
            "sufficient": dyno_event_sufficient(air_s, rise),
        }
    ready = bool(pose_frames and contact_frames and route_hold_ids and not invalid_hold_ids)
    if dyno is not None:
        ready = ready and dyno["sufficient"]
    reviewed = dict(candidate)
    reviewed["review"] = {
        "status": "ready" if ready else "insufficient_evidence",
        "pose_frames": len(pose_frames),
        "contact_frames": len(contact_frames),
        "unknown_frames": unknown_frames,
        "both_feet_off_frames": both_feet_off_frames,
        "route_hold_ids": sorted(route_hold_ids),
        "invalid_hold_ids": sorted(invalid_hold_ids),
    }
    if dyno is not None:
        reviewed["review"]["dyno"] = dyno
    refs = list(candidate["evidence_refs"])
    for artifact, pointer in (("biomech", "/frames"), ("holds", "/holds"), ("contacts", "lines:2-end")):
        if not any(ref["artifact"] == artifact for ref in refs):
            refs.append({"artifact": artifact, "path": str(paths[artifact]), "pointer": pointer})
    reviewed["evidence_refs"] = refs
    return reviewed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidates", required=True, type=Path)
    parser.add_argument("--biomech", required=True, type=Path)
    parser.add_argument("--holds", required=True, type=Path)
    parser.add_argument("--contacts", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        payload = load_json(args.candidates)
        if payload.get("schema") != "climbing_crux_candidates_v1" or not isinstance(payload.get("candidates"), list):
            raise ContractError("candidates 必须是 climbing_crux_candidates_v1 且含 candidates 数组")
        biomech = load_json(args.biomech, "climbing-pose-tracking", "biomech")
        holds = load_json(args.holds, "climbing-grip-contact", "holds")
        contacts = load_jsonl(args.contacts, "climbing-grip-contact", "contacts")
        meta = contacts[0]
        if (meta["width"], meta["height"]) != (holds["width"], holds["height"]):
            raise ContractError("contacts 与 holds 的画面尺寸不一致")
        paths = {"biomech": args.biomech, "holds": args.holds, "contacts": args.contacts}
        payload["sources"].update({name: str(path) for name, path in paths.items()})
        payload["schema"] = "climbing_crux_review_v1"
        payload["candidates"] = [
            review_candidate(candidate, biomech, holds, contacts, paths)
            for candidate in payload["candidates"]
        ]
        write_json(args.output, payload)
    except (ContractError, KeyError, TypeError) as exc:
        print(f"review failed: {exc}", file=sys.stderr)
        return 2
    ready = sum(item["review"]["status"] == "ready" for item in payload["candidates"])
    print(f"OK review: {ready}/{len(payload['candidates'])} ready -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
