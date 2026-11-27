# -*- coding: utf-8 -*-
"""fit_shots.py — make every generated shot exactly fill its playback window.

The composition plays each shot at 1x, so the fit is done here, deterministically:
  window  = [shot.start, next shot.start)   (last shot: until the timeline end)
  longer than the window  -> trim around the action (centred on 60 % of the clip)
  shorter than the window -> setpts stretch + minterpolate (smooth slow motion)
Output: anim/<id>/shots/<role>.mp4, 1080x1920 @ 30 fps, no audio, frame-exact.

Usage:
  python fit_shots.py --shots anim/<id>/shots.json --gen gen/<id> --out-dir anim/<id>/shots --duration <timeline end>
"""
import argparse
import json
import subprocess
from pathlib import Path

FPS = 30


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise SystemExit("ffmpeg failed (%d)\n%s" % (r.returncode, r.stderr[-1500:]))


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,r_frame_rate:format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    d = json.loads(r.stdout or "{}")
    st = (d.get("streams") or [{}])[0]
    num, _, den = str(st.get("r_frame_rate", "30/1")).partition("/")
    try:
        return float(d["format"]["duration"]), int(st.get("width", 0)), int(st.get("height", 0)), \
            float(num) / float(den or 1)
    except (KeyError, ValueError, ZeroDivisionError):
        raise SystemExit("cannot probe %s" % path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", required=True)
    ap.add_argument("--gen", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--duration", type=float, required=True, help="timeline end (s), = real layer data.dur")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    doc = json.loads(Path(a.shots).read_text(encoding="utf-8"))
    shots = doc["shots"]
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    plan = []
    for i, s in enumerate(shots):
        src = Path(a.gen) / ("%s.mp4" % s["role"])
        if not src.is_file():
            raise SystemExit("missing generated shot: %s (run libtv_gen.py first)" % src)
        win_start = s["start"]
        win_end = shots[i + 1]["start"] if i + 1 < len(shots) else a.duration
        win = win_end - win_start
        dur, w, h, fps = probe(src)
        n_out = int(round(win * FPS))
        dst = out / ("%s.mp4" % s["role"])
        if not dst.exists() or a.force:
            if dur >= win - 1e-3:                 # trim: action centre (60 %) lands on the window's 60 %
                start = min(max(0.0, 0.6 * dur - 0.6 * win), max(0.0, dur - win))
                vf = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=%d" % FPS
                run(["ffmpeg", "-v", "error", "-y", "-ss", "%.3f" % start, "-t", "%.3f" % win, "-i", str(src),
                     "-vf", vf, "-frames:v", str(n_out), "-c:v", "libx264", "-crf", "17", "-preset", "medium",
                     "-pix_fmt", "yuv420p", "-an", str(dst)])
                mode = "trim@%.2fs" % start
            else:                                  # slow motion: stretch to the window, interpolate
                factor = dur / win
                vf = ("scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                      "setpts=%.6f*PTS,minterpolate=fps=%d:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1" % (1 / factor, FPS))
                run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vf", vf, "-frames:v", str(n_out),
                     "-c:v", "libx264", "-crf", "17", "-preset", "medium", "-pix_fmt", "yuv420p", "-an", str(dst)])
                mode = "slow %.2fx" % factor
        d2, w2, h2, _ = probe(dst)
        plan.append({"role": s["role"], "src": str(src), "out": str(dst), "window": [win_start, win_end],
                     "gen_dur": round(dur, 3), "gen_size": [w, h], "out_dur": round(d2, 3), "out_frames": n_out,
                     "out_size": [w2, h2], "mode": mode})
        print("%-9s window %.2fs  gen %.2fs %dx%d  -> %s  %.2fs %d frames" % (s["role"], win, dur, w, h, mode, d2, n_out))
    (out / "fit.json").write_text(json.dumps({"fps": FPS, "shots": plan}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote", out / "fit.json")


if __name__ == "__main__":
    main()
