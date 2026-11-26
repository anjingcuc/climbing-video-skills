# -*- coding: utf-8 -*-
"""build_draft.py — JianYing draft from plan + caps (NO rendering, NO
transcoding: source videos enter by absolute path with in/out points).

Layer order (render_index ascending = bottom to top):
  footage | bar-bg | bar-segs (cum stills, per-route windows, NO overlap)
  | bar-fill (per-segment ScaleX sweep, keyframes injected later)
  | bar-chips | Subtitles (native text track)

Usage: python build_draft.py <project_dir> <work_dir> <draft_name>
Writes <work>/draft-test/ (staging). Install separately with install_draft.py.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, r"C:\Users\anjing\.agents\skills\course-compose\scripts")
from jianying_writer import write_jianying_draft  # noqa: E402

FPS = 30
W, H = 1080, 1920


def f(sec):
    return int(round(sec * FPS))


def load_cues(proj):
    """film-time subtitle cues from subs.vtt (word tags stripped)."""
    text = (proj / "subs.vtt").read_text(encoding="utf-8")
    cues = []
    for m in re.finditer(
            r"(\d+):(\d+):(\d+)\.\d+ --> (\d+):(\d+):(\d+)\.\d+[^\n]*\n([^\n]+)",
            text):
        h1, m1, s1, h2, m2, s2, body = m.groups()
        t0 = int(h1) * 3600 + int(m1) * 60 + int(s1)
        t1 = int(h2) * 3600 + int(m2) * 60 + int(s2)
        clean = re.sub(r"<[^>]+>", "", body).strip()
        if clean:
            cues.append({"t0": t0, "t1": t1, "text": clean})
    return cues


def main():
    proj, work = Path(sys.argv[1]), Path(sys.argv[2])
    name = sys.argv[3] if len(sys.argv) > 3 else "合集草稿"
    plan = json.loads((proj / "data" / "plan.json").read_text(encoding="utf-8"))
    tlm = json.loads((proj / "data" / "timeline.json").read_text(encoding="utf-8"))
    probe = {p["name"]: p for p in json.loads(
        (work / "probe.json").read_text(encoding="utf-8"))}
    total_f = f(plan["total"])

    files, video_tracks = [], []

    def add_file(fid, path, dur_f, w, h, still=False):
        files.append({"id": fid, "path": str(path),
                      "duration_frames": int(dur_f),
                      "video": {"w": w, "h": h, "still": still}})

    # source videos: <project>/assets/*.mp4 sorted -> v01..vNN (the same
    # convention the plan's src ids use); linked by absolute path, never
    # copied or transcoded — the draft cuts them with in/out points.
    assets = sorted((proj / "assets").glob("*.mp4"))
    if not assets:
        raise SystemExit("no sources in %s" % (proj / "assets"))

    def dur_of(pth):
        p = probe.get(pth.name)
        if p:
            return f(p["dur"])
        r = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json",
                            "-show_format", str(pth)],
                           capture_output=True, text=True)
        j = json.loads(r.stdout or "{}")
        return f(float(j.get("format", {}).get("duration", 0)))

    for i, pth in enumerate(assets, 1):
        add_file("v%02d" % i, pth, dur_of(pth), 2160, 3840)

    def add_still(fid, name_):
        add_file(fid, proj / "draft_assets" / name_, total_f, W, H, still=True)

    routes = tlm["routes"]
    for i in range(1, len(routes) + 1):
        add_still("cum%02d" % i, "cum_%02d.png" % i)
        add_still("sfill%02d" % i, "segfill_%02d.png" % i)
        add_still("chip%02d" % i, "chip_%02d.png" % i)
    add_still("barbg", "bar_bg.png")
    add_still("titlecard", "title_card.png")

    def still_clip(fid, t0, t1):
        return {"id": "%s_%d" % (fid, f(t0)), "name": fid, "file_id": fid,
                "start": f(t0), "end": f(t1), "in": 0,
                "out": f(t1) - f(t0), "enabled": True, "volume": 0,
                "transform": {"x": 0.0, "y": 0.0, "scale": 1.0}}

    footage = []
    for s in plan["segments"]:
        footage.append({
            "id": s["id"], "name": s["id"], "file_id": s["src"],
            "start": f(s["at"]), "end": f(s["at"] + s["out"] - s["in"]),
            "in": f(s["in"]), "out": f(s["out"]),
            "enabled": True, "volume": 1,
            "transform": {"x": 0.0, "y": 0.0, "scale": 1.0}})
    footage.insert(2, {                      # title card fills the title slot
        "id": "titlecard", "name": "titlecard", "file_id": "titlecard",
        "start": f(plan["title_at"]), "end": f(plan["content_start"]),
        "in": 0, "out": f(plan["content_start"] - plan["title_at"]),
        "enabled": True, "volume": 0,
        "transform": {"x": 0.0, "y": 0.0, "scale": 1.0}})
    video_tracks.append({"name": "footage", "enabled": True, "clips": footage})
    video_tracks.append({"name": "bar-bg", "enabled": True,
                         "clips": [still_clip("barbg", 0, plan["total"])]})
    cum = []
    for k in range(1, len(routes)):
        end = routes[k + 1]["start"] if k + 1 < len(routes) else plan["total"]
        cum.append(still_clip("cum%02d" % routes[k]["n"],
                              routes[k]["start"], end))
    video_tracks.append({"name": "bar-segs", "enabled": True, "clips": cum})
    fills = [still_clip("sfill%02d" % r["n"], r["start"], r["end"])
             for r in routes]
    video_tracks.append({"name": "bar-fill", "enabled": True, "clips": fills})
    chips = [still_clip("chip%02d" % r["n"], r["start"], r["end"])
             for r in routes]
    video_tracks.append({"name": "bar-chips", "enabled": True, "clips": chips})

    texts = [{"text": c["text"], "start": f(c["t0"]), "end": f(c["t1"]),
              "transform": {"x": 0.0, "y": 345.6}}     # 72% line (y-up px)
             for c in load_cues(proj)]

    timeline = {"fps": FPS, "width": W, "height": H,
                "duration_frames": total_f, "files": files,
                "video": video_tracks, "audio": [], "texts": texts}
    (work / "draft-timeline.json").write_text(
        json.dumps(timeline, ensure_ascii=False, indent=1), encoding="utf-8")
    out = work / "draft-test"
    out.mkdir(parents=True, exist_ok=True)
    write_jianying_draft(timeline, name, out, out)
    print("staging draft: %s (%d footage clips, %d texts)" %
          (out, len(footage), len(texts)))


if __name__ == "__main__":
    main()
