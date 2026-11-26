# -*- coding: utf-8 -*-
"""Restore exact GRIP own_pixels outlines into an existing route without changing contacts."""
from __future__ import annotations
import argparse
import json
from pathlib import Path

from grip_route import grip_hold_contours


def enrich(route: dict, state: dict) -> dict:
    sx, sy = state["fw"] / state["aw"], state["fh"] / state["ah"]
    source = {h["id"]: h for h in state["holds"]}
    out = dict(route)
    for key in ("holds", "candidate_holds"):
        values = []
        for old in route.get(key, []):
            h = dict(old)
            raw = source.get(h.get("id"), {})
            outlines = grip_hold_contours(raw, state["aw"], state["ah"], sx, sy)
            h["contour"] = outlines[0] if outlines else None
            h["contours"] = outlines
            h["outline_source"] = "GRIP own_pixels + OpenCV external contour" if outlines else "bbox_fallback"
            values.append(h)
        out[key] = values
    out["geometry_schema"] = "grip_route_v3_contours"
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("route")
    ap.add_argument("--grip-session", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    route = json.loads(Path(args.route).read_text(encoding="utf-8"))
    state = json.loads(Path(args.grip_session).read_text(encoding="utf-8"))
    result = enrich(route, state)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    count = sum(bool(h.get("contour")) for h in result.get("holds", []))
    print(f"GRIP contours: {count}/{len(result.get('holds', []))} confirmed holds -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
