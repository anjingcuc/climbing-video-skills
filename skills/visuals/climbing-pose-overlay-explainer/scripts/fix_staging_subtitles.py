# -*- coding: utf-8 -*-
"""fix_staging_subtitles.py — branch-local staging post-fix.

The shared build_draft.py places animation captions at Y_ANIM = -845, which
the course-compose writer turns into transform.y = -0.8 + (-845/960) = -1.68:
BELOW the bottom edge of the canvas (verified in the previous branch's draft:
11 of 35 cues at y=-1.68). It went unnoticed there because the narration text
was baked into the Three.js renders. This branch keeps narration on the native
track (no baked sentences), so the cues must be visible.

This script moves every Subtitles segment that falls inside an animation clip
to a visible line (default 88 % => y = -0.76) in draft_content.json AND
draft_info.json. Timing, text and the source-footage cues are untouched.

Usage:
  python fix_staging_subtitles.py <work_dir> [--y -0.76]
"""
import argparse
import json
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("work")
    ap.add_argument("--y", type=float, default=-0.76)
    ap.add_argument("--staging", default="draft-test")
    a = ap.parse_args()
    work = Path(a.work)
    tl = json.loads((work / "draft-timeline.json").read_text(encoding="utf-8"))
    fps = float(tl["fps"])
    anim_files = {f["id"] for f in tl["files"] if f["id"].startswith("anim")}
    # clip start/end are FRAMES; target_timerange is MICROSECONDS
    anim_spans = [(c["start"], c["end"]) for c in tl["video"][0]["clips"] if c["file_id"] in anim_files]
    spans_us = [(lo / fps * 1e6, hi / fps * 1e6) for lo, hi in anim_spans]
    fixed = 0
    for name in ("draft_content.json", "draft_info.json"):
        p = work / a.staging / name
        d = json.loads(p.read_text(encoding="utf-8"))
        for tr in d.get("tracks", []):
            if tr.get("type") != "text":
                continue
            for s in tr.get("segments", []):
                st = s["target_timerange"]["start"]
                if any(lo <= st < hi for lo, hi in spans_us):
                    s["clip"]["transform"]["y"] = a.y
                    fixed += 1
        p.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("anim clips (s):", [(round(lo / fps, 2), round(hi / fps, 2)) for lo, hi in anim_spans])
    print("moved %d text segments (x2 files) to y=%.2f" % (fixed // 2, a.y))


if __name__ == "__main__":
    main()
