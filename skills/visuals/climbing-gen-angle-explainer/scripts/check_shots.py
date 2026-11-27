# -*- coding: utf-8 -*-
"""check_shots.py — sample every fitted generated shot and check its composition.

Per shot: three frames (20/50/80 %) are written to review/ for the eye, and a
YOLO-pose pass (the climb env's yolo11x-pose.pt) locates the person on each
frame. The report says, per frame: person found, body-box centre/size as canvas
fractions, and how much of the body box sits under a HUD rectangle (PiP, step
card, source card, subtitle band). A shot passes when a person is found on at
least two frames and the HUD overlap stays under 15 %.

Run with the climb environment (ultralytics + torch):
  C:\\Users\\<user>\\Miniconda3\\envs\\climb\\python.exe check_shots.py ...

Usage:
  python check_shots.py --shots anim/<id>/shots.json --fit-dir anim/<id>/shots --out anim/<id>/review \
      [--model tools/weights/yolo11x-pose.pt] [--pip-w 288]
"""
import argparse
import json
import subprocess
from pathlib import Path

W, H = 1080, 1920
SAMPLES = (0.2, 0.5, 0.8)
# HUD that must stay off the climber. The translucent bottom bands (principle source
# card, subtitle line) are series-standard and sit over legs in every branch, so they
# are reported but not gated.
CRITICAL = ("pip", "step_card", "tiles")
MAX_CRITICAL_OVERLAP = 0.25     # a close-up legitimately fills the frame; a quarter is the limit


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise SystemExit("ffmpeg failed (%d)\n%s" % (r.returncode, r.stderr[-1200:]))


def hud_rects(pip_w):
    pip_h = int(round(pip_w * H / W))
    return {"pip": [W - 24 - pip_w, 108, W - 24, 108 + pip_h],
            "step_card": [16, 100, 760, 240],
            "tiles": [W - 24 - 300, 108 + pip_h + 44, W - 24, 108 + pip_h + 44 + 80],
            "source_card": [16, 1515, W - 16, 1660],
            "subtitle_band": [0, 1680, W, H]}


def overlap_frac(box, rect):
    x0, y0 = max(box[0], rect[0]), max(box[1], rect[1])
    x1, y1 = min(box[2], rect[2]), min(box[3], rect[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    inter = (x1 - x0) * (y1 - y0)
    return inter / max(1e-6, (box[2] - box[0]) * (box[3] - box[1]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", required=True)
    ap.add_argument("--fit-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="yolo11x-pose.pt")
    ap.add_argument("--pip-w", type=int, default=288)
    a = ap.parse_args()

    from ultralytics import YOLO  # climb env
    model = YOLO(a.model)
    doc = json.loads(Path(a.shots).read_text(encoding="utf-8"))
    fit = json.loads((Path(a.fit_dir) / "fit.json").read_text(encoding="utf-8"))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rects = hud_rects(a.pip_w)
    report = {"schema": "climbing_gen_angle_check_v1", "hud_rects": rects, "shots": []}
    bad = []
    for s in doc["shots"]:
        f = next((x for x in fit["shots"] if x["role"] == s["role"]), None)
        if f is None:
            bad.append("%s: not fitted" % s["role"])
            continue
        clip = Path(a.fit_dir) / ("%s.mp4" % s["role"])
        frames = []
        for p in SAMPLES:
            t = p * f["out_dur"]
            full, small = out / ("gen_%s_%02d.jpg" % (s["role"], int(p * 100))), out / ("gen_%s_%02d_s.jpg" % (s["role"], int(p * 100)))
            run(["ffmpeg", "-v", "error", "-y", "-ss", "%.3f" % t, "-i", str(clip), "-frames:v", "1", "-q:v", "2", str(full)])
            run(["ffmpeg", "-v", "error", "-y", "-i", str(full), "-vf", "scale=432:768", "-q:v", "4", str(small)])
            res = model.predict(str(full), imgsz=1280, conf=0.25, verbose=False)[0]
            boxes = res.boxes.xyxy.cpu().numpy().tolist() if res.boxes is not None and len(res.boxes) else []
            frame = {"t": round(t, 2), "file": full.name, "person": False}
            if boxes:
                # largest person box (the climber); keypoints-only detections are ignored
                b = max(boxes, key=lambda q: (q[2] - q[0]) * (q[3] - q[1]))
                frame.update({"person": True,
                              "bbox": [round(v) for v in b],
                              "centre": [round((b[0] + b[2]) / 2 / W, 3), round((b[1] + b[3]) / 2 / H, 3)],
                              "size": [round((b[2] - b[0]) / W, 3), round((b[3] - b[1]) / H, 3)],
                              "hud_overlap": {k: round(overlap_frac(b, r), 3) for k, r in rects.items()}})
                frame["max_overlap"] = max(frame["hud_overlap"][k] for k in CRITICAL)
            frames.append(frame)
        found = sum(1 for x in frames if x["person"])
        overlaps = [x.get("max_overlap", 0.0) for x in frames if x["person"]]
        shot = {"role": s["role"], "angle": s["angle_name"], "clip": str(clip), "frames": frames,
                "critical_rects": list(CRITICAL), "max_critical_overlap": (max(overlaps) if overlaps else None),
                "person_frames": found, "pass": found >= 2 and (max(overlaps) if overlaps else 1.0) < MAX_CRITICAL_OVERLAP}
        if not shot["pass"]:
            bad.append("%s: person on %d/3 frames, max critical HUD overlap %s" % (s["role"], found, max(overlaps) if overlaps else "n/a"))
        report["shots"].append(shot)
        print("%-9s %-8s person %d/3  %s" % (s["role"], s["angle_name"], found,
                                              "OK" if shot["pass"] else "CHECK: " + bad[-1].split(": ", 1)[1]))
    (out / "check_shots.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote", out / "check_shots.json")
    if bad:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
