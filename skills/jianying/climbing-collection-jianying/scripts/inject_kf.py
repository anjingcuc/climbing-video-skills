# -*- coding: utf-8 -*-
"""inject_kf.py — native keyframes for the per-segment progress fills.

For each bar-fill clip (route N's window): the opaque strip grows from
its segment's left edge across the window. Center-anchored scaleX s is
compensated by position dx = (x0 - cx) * (1 - s) so the LEFT edge stays
pinned; both are linear in time -> 2 keyframes each.
NEVER write KFTypeAlpha (real-machine black-screen evidence, T5).

Usage: python inject_kf.py <draft_dir> <project_dir>
"""
import json
import sys
import uuid
from pathlib import Path

W = 1080
PAD = 48
CX = W / 2


def hex_id():
    return str(uuid.uuid4()).upper()


def seg_geometry(tl):
    total = tl["total"] - tl["content_start"]
    xs, x = [], PAD
    for r in tl["routes"]:
        w = (r["end"] - r["start"]) / total * (W - 2 * PAD)
        xs.append((x, x + w - 1.5))
        x += w
    return xs


def kf(time_us, value):
    return {"curveType": "Line", "graphID": "",
            "left_control": {"x": 0.0, "y": 0.0},
            "right_control": {"x": 0.0, "y": 0.0},
            "id": hex_id(), "time_offset": int(time_us),
            "values": [round(float(value), 6)]}


def main(draft_dir, project_dir):
    tl = json.loads((Path(project_dir) / "data" / "timeline.json").read_text(
        encoding="utf-8"))
    total = tl["total"] - tl["content_start"]
    xs, x = [], PAD
    for r in tl["routes"]:
        w = (r["end"] - r["start"]) / total * (W - 2 * PAD)
        xs.append((x, x + w - 1.5))
        x += w

    p = Path(draft_dir) / "draft_content.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    fill_track = next(t for t in d["tracks"] if t.get("name") == "bar-fill")
    for k, seg in enumerate(fill_track["segments"]):
        x0 = xs[k][0]
        span_us = seg["target_timerange"]["duration"]
        dx0 = (x0 - CX) / (W / 2)
        seg["common_keyframes"].extend([
            {"id": hex_id(), "material_id": "",
             "property_type": "KFTypeScaleX",
             "keyframe_list": [kf(0, 0.001), kf(span_us, 1.0)]},
            {"id": hex_id(), "material_id": "",
             "property_type": "KFTypePositionX",
             "keyframe_list": [kf(0, dx0), kf(span_us, 0.0)]},
        ])
        seg["uniform_scale"]["on"] = False
    p.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")) + "\n",
                 encoding="utf-8")
    info = Path(draft_dir) / "draft_info.json"
    info.write_text(json.dumps(d, ensure_ascii=False,
                               separators=(",", ":")) + "\n", encoding="utf-8")
    print("injected KFs into %d fills" % len(fill_track["segments"]))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
