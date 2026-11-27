# -*- coding: utf-8 -*-
"""make_refs.py — MAGI-2 reference media for every shot in shots.json.

Per shot: a 9:16 1080p H.264 clip of the shot's reference window (no audio),
plus two keyframes of the crux (peak + window start) shared by all shots.
Everything stays inside the model's media constraints: mp4, <= 30 s, <= 200 MB.

The source is only read by ffmpeg here (shared read is safe on a network share);
do not open it with other processes while this runs.

Usage:
  python make_refs.py --shots anim/<id>/shots.json --video <source> --out-dir refs/<id> [--crf 18]
"""
import argparse
import json
import subprocess
from pathlib import Path


def ff(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise SystemExit("ffmpeg failed (%d): %s\n%s" % (r.returncode, cmd[:4], r.stderr[-1500:]))
    return r


def duration_of(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                        "default=nw=1:nk=1", str(path)], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", required=True)
    ap.add_argument("--video", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--crf", type=int, default=18)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    doc = json.loads(Path(a.shots).read_text(encoding="utf-8"))
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    vf = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"   # rotation is auto-applied

    # keyframes: peak and window start (scene/look reference for every shot)
    t0, t_peak = doc["window"][0], doc.get("t_peak")
    keys = [("key_start.jpg", t0 + 0.3)]
    if t_peak is not None:
        keys.append(("key_peak.jpg", t_peak))
    for name, t in keys:
        p = out / name
        if p.exists() and not a.force:
            continue
        ff(["ffmpeg", "-v", "error", "-y", "-ss", "%.3f" % t, "-i", a.video, "-frames:v", "1",
            "-vf", vf, "-q:v", "2", str(p)])
        print("keyframe", p.name, "@%.2fs" % t)

    manifest = {"schema": "climbing_gen_angle_refs_v1", "keys": [k for k, _ in keys], "clips": {}}
    for s in doc["shots"]:
        p = out / ("%s.mp4" % s["role"])
        a0, b0 = s["ref"]
        if not p.exists() or a.force:
            ff(["ffmpeg", "-v", "error", "-y", "-ss", "%.3f" % a0, "-to", "%.3f" % b0, "-i", a.video,
                "-vf", vf, "-c:v", "libx264", "-preset", "fast", "-crf", str(a.crf), "-pix_fmt", "yuv420p",
                "-an", "-movflags", "+faststart", str(p)])
        dur, size = duration_of(p), p.stat().st_size
        if dur is None or not 2.0 <= dur <= 30.0:
            raise SystemExit("%s: reference clip duration %.2fs outside 2-30s" % (p.name, dur or 0))
        if size > 200_000_000:
            raise SystemExit("%s: reference clip %.1f MB exceeds 200 MB" % (p.name, size / 1e6))
        manifest["clips"][s["role"]] = {"file": p.name, "src": [a0, b0], "duration_s": round(dur, 3),
                                        "bytes": size}
        print("%-9s %-13s -> %s  %.2fs %.1f MB" % (s["role"], s["ref"], p.name, dur, size / 1e6))
    (out / "refs.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote", out / "refs.json")


if __name__ == "__main__":
    main()
