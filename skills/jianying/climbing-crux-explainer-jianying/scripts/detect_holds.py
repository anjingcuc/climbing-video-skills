# -*- coding: utf-8 -*-
"""detect_holds.py — precise route-hold detection from the source video.

Deterministic CV pipeline (fixed camera): sample N frames across the crux
window, segment the route colour in HSV, track connected components across
frames (holds are static; the climber occludes some), keep holds seen in
enough frames, map video px -> animation stage px via the pose-keypoint
correspondence (analysis.json vs gen_anim data.js), then CROSS-VALIDATE:
every limb contact point must land on a detected hold (match rate is the
quality gate printed at the end).

Usage:
  python detect_holds.py <video> --window t0 t1 --analysis <analysis.json>
      --datajs <anim/data.js> [--color auto|red|orange|yellow|blue|green|
      purple|#RRGGBB] [--frames 6] [-o holds3d.json]
"""
import argparse
import colorsys
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

HUE_RANGES = {          # opencv-style hue 0-180 windows per route colour
    "red": [(0, 10), (168, 180)],
    "orange": [(6, 22)],
    "yellow": [(20, 38)],
    "green": [(40, 80)],
    "blue": [(85, 130)],
    "purple": [(125, 168)],
}


def extract_frames(video, t0, t1, n, tmp):
    ts = np.linspace(max(0, t0), t1, n)
    out = []
    for k, t in enumerate(ts):
        p = tmp / ("f%02d.png" % k)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "%.3f" % t,
                        "-i", str(video), "-frames:v", "1", str(p)],
                       check=True)
        if p.exists():
            out.append((float(t), np.array(Image.open(p).convert("RGB"))))
    return out


def auto_hue(frames):
    """Dominant saturated hue away from gray — votes over all frames."""
    votes = np.zeros(180)
    for _, arr in frames:
        small = arr[::8, ::8] / 255.0
        r, g, b = small[:, :, 0], small[:, :, 1], small[:, :, 2]
        mx = small.max(axis=2)
        mn = small.min(axis=2)
        sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0)
        m = sat > 0.5
        if not m.any():
            continue
        hbins = (np.clip(small[m], 0, 1) * [[179, 179, 179]])
        # rgb->hue (0-180)
        rr, gg, bb = r[m], g[m], b[m]
        hh = np.zeros_like(rr)
        d = mx[m] - mn[m]
        idx = (mx[m] == rr) & (d > 0)
        hh[idx] = ((gg[idx] - bb[idx]) / d[idx]) % 6 * 30
        idx = (mx[m] == gg) & (d > 0)
        hh[idx] = (2 + (bb[idx] - rr[idx]) / d[idx]) * 30
        idx = (mx[m] == bb) & (d > 0)
        hh[idx] = (4 + (rr[idx] - gg[idx]) / d[idx]) * 30
        for h in np.round(hh).astype(int):
            votes[h] += 1
    h0 = int(votes.argmax())
    for name, rngs in HUE_RANGES.items():
        if any(a <= h0 <= b for a, b in rngs):
            return name
    return "red"


def mask_route(arr, color):
    hsv = np.array(Image.fromarray(arr).convert("HSV"), dtype=int)
    h, s, v = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    m = np.zeros_like(h, bool)
    for a, b in HUE_RANGES[color]:
        m |= (h >= a) & (h <= b)
    return m & (s > 100) & (v > 70)


def components(mask, min_area):
    lab, n = ndimage.label(mask)
    out = []
    for i in range(1, n + 1):
        sz = (lab == i).sum()
        if sz < min_area:
            continue
        ys, xs = np.where(lab == i)
        out.append({"cx": float(xs.mean()), "cy": float(ys.mean()),
                    "w": float(xs.max() - xs.min() + 1),
                    "h": float(ys.max() - ys.min() + 1),
                    "area": int(sz)})
    return out


def track_holds(frames_dets, radius=90, min_seen=3):
    tracks = []
    for dets in frames_dets:
        for d in dets:
            hit = None
            for t in tracks:
                if ((t["cx"] - d["cx"]) ** 2 + (t["cy"] - d["cy"]) ** 2) \
                        ** 0.5 < radius:
                    hit = t
                    break
            if hit:
                hit["obs"].append(d)
            else:
                tracks.append({"obs": [d], "cx": d["cx"], "cy": d["cy"]})
    out = []
    for t in tracks:
        if len(t["obs"]) < min_seen:
            continue
        out.append({
            "cx": float(np.median([o["cx"] for o in t["obs"]])),
            "cy": float(np.median([o["cy"] for o in t["obs"]])),
            "w": float(np.median([o["w"] for o in t["obs"]])),
            "h": float(np.median([o["h"] for o in t["obs"]])),
            "seen": len(t["obs"])})
    out.sort(key=lambda h: -h["cy"])          # bottom-up route order
    return out


def stage_mapping(analysis, datajs):
    """similarity fit: stage = s * src + (tx, ty) from matched keypoints."""
    txt = Path(datajs).read_text(encoding="utf-8")
    D = json.loads(txt.split("window.__ANIM_DATA = ", 1)[1].rsplit(";", 1)[0])
    stage_by_i = {f["i"]: f["k"] for f in D["frames"]}
    src_pts, dst_pts = [], []
    frames = analysis["frames"]
    step = max(1, len(frames) // 60)
    for f in frames[::step]:
        kst = stage_by_i.get(f["i"])
        if not kst or not f.get("kpts"):
            continue
        for js, jd in zip(f["kpts"], kst):
            if js and jd:
                src_pts.append(js[:2])
                dst_pts.append(jd)
    src = np.array(src_pts, float)
    dst = np.array(dst_pts, float)
    s = (np.linalg.norm(dst - dst.mean(0)) /
         max(np.linalg.norm(src - src.mean(0)), 1e-6))
    # refine with least squares on the similarity
    A = np.hstack([src, np.ones((len(src), 1))])
    sol, *_ = np.linalg.lstsq(A, dst, rcond=None)
    s = float(np.hypot(sol[0, 0], sol[1, 0]))
    tx, ty = float(sol[2, 0]), float(sol[2, 1])
    resid = np.abs(A @ sol - dst).max()
    return s, tx, ty, float(resid)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--window", nargs=2, type=float, required=True)
    ap.add_argument("--analysis", required=True)
    ap.add_argument("--datajs", required=True)
    ap.add_argument("--color", default="auto")
    ap.add_argument("--frames", type=int, default=6)
    ap.add_argument("-o", default="holds3d.json")
    a = ap.parse_args()

    analysis = json.loads(Path(a.analysis).read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        frames = extract_frames(a.video, a.window[0], a.window[1],
                                a.frames, tmp)
        color = a.color
        if color == "auto":
            color = auto_hue(frames)
            print("auto colour ->", color)
        frames_dets = []
        H = frames[0][1].shape[0]
        min_area = int((H / 3840) ** 2 * 550)
        for t, arr in frames:
            dets = components(mask_route(arr, color), min_area)
            frames_dets.append(dets)
            print("  t=%.1fs: %d raw holds" % (t, len(dets)))
        holds = track_holds(frames_dets, min_seen=max(2, a.frames // 2))
    print("tracked holds:", len(holds))

    s, tx, ty, resid = stage_mapping(analysis, a.datajs)
    print("stage map: s=%.4f tx=%.0f ty=%.0f (max resid %.1f px)"
          % (s, tx, ty, resid))
    for h in holds:
        h["sx"] = round(h["cx"] * s + tx, 1)
        h["sy"] = round(h["cy"] * s + ty, 1)
        h["r"] = round(max(h["w"], h["h"]) * s * 0.5, 1)
        h.pop("cx"), h.pop("cy"), h.pop("w"), h.pop("h")

    # cross-validate: contact keypoints must land on a detected hold
    txt = Path(a.datajs).read_text(encoding="utf-8")
    D = json.loads(txt.split("window.__ANIM_DATA = ", 1)[1].rsplit(";", 1)[0])
    CT = {"lh": 9, "rh": 10, "lf": 15, "rf": 16}
    hit = tot = 0
    for h in holds:
        h["act"] = []
    for fi, f in enumerate(D["frames"]):
        for nm, j in CT.items():
            if nm in f["c"] and f["k"][j]:
                px, py = f["k"][j]
                tot += 1
                best, bd = None, 1e18
                for h in holds:
                    d2 = (h["sx"] - px) ** 2 + (h["sy"] - py) ** 2
                    if d2 <= (h["r"] + 70) ** 2 and d2 < bd:
                        best, bd = h, d2
                if best:
                    hit += 1
                    iv = best["act"]
                    if iv and iv[-1][1] >= fi - 2:
                        iv[-1][1] = fi
                    else:
                        iv.append([fi, fi])
    rate = hit / max(tot, 1)
    out = {"color": color, "n": len(holds), "holds": holds,
           "contact_match_rate": round(rate, 3), "n_contacts": tot}
    Path(a.o).write_text(json.dumps(out, ensure_ascii=False, indent=1),
                         encoding="utf-8")
    print("contact->hold match: %d/%d = %.0f%% %s"
          % (hit, tot, rate * 100,
             "OK" if rate >= 0.7 else "(below 70% - tune colour/area)"))
    print("wrote", a.o)


if __name__ == "__main__":
    main()
