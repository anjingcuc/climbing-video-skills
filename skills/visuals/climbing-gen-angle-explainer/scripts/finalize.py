# -*- coding: utf-8 -*-
"""finalize.py — gate the rendered explainer and deliver it on the shared contract path.

Checks before anything is copied:
  * every shot fitted and composition-checked (check_shots.json, all pass)
  * render has a video stream AND an audio stream
  * measured duration == meta.duration_s (+-0.2 s)
Then copies the render to anim3d/<crux_id>/final/<crux_id>_gen_angle.mp4 and
narration.json / meta.json next to it — the same layout climbing-video-analysis-
director's plan.json already references for the other two branches.

Usage:
  python finalize.py --anim anim/<id> --out anim3d/<id> [--render <mp4>] [--skip-check]
"""
import argparse
import json
import shutil
import subprocess
from pathlib import Path


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_entries",
                        "stream=codec_type:format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    d = json.loads(r.stdout or "{}")
    return [s.get("codec_type") for s in d.get("streams", [])], float((d.get("format") or {}).get("duration") or 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--anim", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--render", default="")
    ap.add_argument("--skip-check", action="store_true", help="deliver even when check_shots reports a failing shot")
    a = ap.parse_args()
    anim, out = Path(a.anim), Path(a.out)
    meta = json.loads((anim / "meta.json").read_text(encoding="utf-8"))
    problems = []
    render = Path(a.render) if a.render else None
    if render is None:
        cands = sorted((anim / "renders").glob("*.mp4"), key=lambda p: p.stat().st_mtime) if (anim / "renders").is_dir() else []
        if not cands:
            raise SystemExit("no render under %s (run hf_run.py -- render first) or pass --render" % (anim / "renders"))
        render = cands[-1]
    chk_p = anim / "review" / "check_shots.json"
    if not chk_p.is_file():
        problems.append("check_shots.json missing (run check_shots.py)")
    else:
        chk = json.loads(chk_p.read_text(encoding="utf-8"))
        failed = [s["role"] for s in chk["shots"] if not s["pass"]]
        if failed:
            problems.append("composition check failed for: %s" % ", ".join(failed))
    kinds, dur = probe(render)
    if "video" not in kinds:
        problems.append("render has no video stream")
    if "audio" not in kinds:
        problems.append("render has no audio stream")
    if abs(dur - float(meta["duration_s"])) > 0.2:
        problems.append("duration %.2fs != meta %.2fs" % (dur, meta["duration_s"]))
    if problems and not a.skip_check:
        raise SystemExit("NOT DELIVERED:\n  - " + "\n  - ".join(problems))
    final = out / "final"
    final.mkdir(parents=True, exist_ok=True)
    dst = final / ("%s_gen_angle.mp4" % meta["crux_id"])
    shutil.copyfile(render, dst)
    shutil.copyfile(anim / "narration.json", out / "narration.json")
    meta["final"] = {"file": str(dst), "duration_measured_s": round(dur, 3), "streams": kinds,
                     "gate_warnings": problems, "render_source": str(render)}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print("delivered", dst, "%.2fs" % dur, "| warnings:" if problems else "| gates OK", problems or "")


if __name__ == "__main__":
    main()
