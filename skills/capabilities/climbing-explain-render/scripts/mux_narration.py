# -*- coding: utf-8 -*-
"""mux_narration.py — mux narration_track.wav into the rendered animation
MP4 (video stream copied, audio AAC 192k; this is generated media, NOT a
source-footage transcode). Output lands in <anim_dir>/final.mp4, the ready
segment media consumed by run.py's contract finalizer.

Usage: python mux_narration.py <anim_dir>   (climb env python is fine)
"""
import json
import subprocess
import sys
from pathlib import Path


def main():
    d = Path(sys.argv[1])
    track = d / "narration_track.wav"
    if not track.exists():
        raise SystemExit("no narration_track.wav in %s — nothing to mux" % d)
    renders = sorted((d / "renders").glob("*.mp4"),
                     key=lambda x: x.stat().st_mtime)
    if not renders:
        raise SystemExit("no renders/*.mp4 in %s" % d)
    src = renders[-1]
    out = d / "final.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-i", str(track),
         "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
         "-c:a", "aac", "-b:a", "192k", "-shortest", str(out)],
        capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("mux failed: %s" % r.stderr[-500:])
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    expected = float(meta["duration_s"])
    if any(not c.get("wav") or not Path(c["wav"]).exists() or
           not c.get("dur") or c["dur"] <= 0 or c["end"] > expected + 0.02
           for c in meta.get("cues", []) if c.get("text")):
        raise SystemExit("narration cue gate failed in meta.json")
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration:stream=codec_type", "-of", "json", str(out)],
        capture_output=True, text=True, check=True)
    info = json.loads(probe.stdout)
    actual = float(info.get("format", {}).get("duration", 0))
    has_audio = any(s.get("codec_type") == "audio"
                    for s in info.get("streams", []))
    if not has_audio or abs(actual - expected) > 0.2:
        raise SystemExit("final media gate failed: audio=%s duration=%.3f "
                         "expected=%.3f" % (has_audio, actual, expected))
    print("final: %s (audio=OK duration=%.2fs cues=%d)" %
          (out, actual, len(meta.get("cues", []))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
