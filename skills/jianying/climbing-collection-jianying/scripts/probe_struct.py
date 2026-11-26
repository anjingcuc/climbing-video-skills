# -*- coding: utf-8 -*-
"""struct.py — probe videos + speech-run / silence / marker analysis.

Usage: python struct.py <videos_dir> <work_dir>
Reads words_<stem>.json (realigned), writes probe.json + struct_<stem>.json.
Markers: end/climb2/retry/start/descend regex hits per segment.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

MARKERS = [
    ("end", re.compile(r"结束|完攀|搞定|到顶")),
    ("climb2", re.compile(r"第二遍|再来一遍|再爬一遍|流畅的爬|流畅一点|快速的爬|复习")),
    ("retry", re.compile(r"再来一下|重新|试一下|再试")),
    ("start", re.compile(r"起步|开始|三二一|预备")),
    ("descend", re.compile(r"下去|下来一点|先下来")),
]


def probe_one(f):
    r = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json",
                        "-show_format", "-show_streams", str(f)],
                       capture_output=True, text=True)
    j = json.loads(r.stdout or "{}")
    v = next((s for s in j.get("streams", [])
              if s.get("codec_type") == "video"), {})
    return {"name": f.name, "size": f.stat().st_size,
            "dur": float(j.get("format", {}).get("duration", 0)),
            "codec": v.get("codec_name"), "w": v.get("width"),
            "h": v.get("height"),
            "audio": any(s.get("codec_type") == "audio"
                         for s in j.get("streams", []))}


def analyze(work, stem, dur):
    d = json.loads((work / ("words_%s.json" % stem)).read_text(encoding="utf-8"))
    words = [w for s in d["segments"] for w in s.get("words", [])]
    runs = []
    for w in words:
        if runs and w["start"] - runs[-1][1] <= 1.2:
            runs[-1][1] = max(runs[-1][1], w["end"])
        else:
            runs.append([w["start"], w["end"]])
    gaps = []
    prev = 0.0
    for s, e in runs:
        if s - prev >= 3.0:
            gaps.append({"from": round(prev, 1), "to": round(s, 1),
                         "dur": round(s - prev, 1)})
        prev = max(prev, e)
    if dur - prev >= 3.0:
        gaps.append({"from": round(prev, 1), "to": round(dur, 1),
                     "dur": round(dur - prev, 1)})
    markers = []
    for s in d["segments"]:
        for kind, rx in MARKERS:
            if rx.search(s["text"]):
                markers.append({"t": round(s["start"], 1), "kind": kind,
                                "text": s["text"][:40]})
                break
    return {"stem": stem, "dur": round(dur, 1),
            "runs": [[round(s, 1), round(e, 1)] for s, e in runs],
            "gaps": gaps, "markers": markers}


def main():
    vid, work = Path(sys.argv[1]), Path(sys.argv[2])
    files = sorted(vid.glob("*.mp4"))
    info = []
    for f in files:
        p = probe_one(f)
        info.append(p)
    (work / "probe.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    for f, p in zip(files, info):
        out = work / ("struct_%s.json" % f.stem)
        if out.exists():
            continue
        r = analyze(work, f.stem, p["dur"])
        out.write_text(json.dumps(r, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        print("%s: %.0fs %d runs %d gaps %d markers" %
              (f.stem, p["dur"], len(r["runs"]), len(r["gaps"]),
               len(r["markers"])))


if __name__ == "__main__":
    main()
