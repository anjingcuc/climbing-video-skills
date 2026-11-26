# -*- coding: utf-8 -*-
"""grip_holds.py — route holds via the user's GRIP tool (ChalkGPT YOLO +
colour clustering), mapped into the animation stage frame with contact
cross-validation. Replaces the naive HSV detector (which found the wrong
blobs — user 2026-11-22).

Usage:
  python grip_holds.py <video> --t <frame_sec> --route <red|orange|...>
      --analysis <analysis.json> --datajs <anim/data.js>
      [--grip <climb-cli.exe>] [-o holds3d.json]
"""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np

GRIP_DEFAULT = r"D:\workspace\grip\target\release\climb-cli.exe"
ROUTE_CN = {"red": "红", "orange": "橙", "yellow": "黄", "green": "绿",
            "blue": "蓝", "purple": "紫", "cyan": "青", "magenta": "品红"}
CT = {"lh": 9, "rh": 10, "lf": 15, "rf": 16}


def stage_mapping(analysis, datajs):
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
    A = np.hstack([src, np.ones((len(src), 1))])
    sol, *_ = np.linalg.lstsq(A, dst, rcond=None)
    s = float(np.hypot(sol[0, 0], sol[1, 0]))
    tx, ty = float(sol[2, 0]), float(sol[2, 1])
    resid = float(np.abs(A @ sol - dst).max())
    return s, tx, ty, resid, D


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--t", type=float, required=True,
                    help="frame time where the route is well visible")
    ap.add_argument("--route", required=True)
    ap.add_argument("--analysis", required=True)
    ap.add_argument("--datajs", required=True)
    ap.add_argument("--grip", default=GRIP_DEFAULT)
    ap.add_argument("-o", default="holds3d.json")
    a = ap.parse_args()

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        frame = tmp / "frame.jpg"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "%.3f" % a.t,
                        "-i", str(a.video), "-frames:v", "1", "-q:v", "2",
                        str(frame)], check=True)
        sess = tmp / "session"
        r = subprocess.run([a.grip, "analyze", str(frame),
                            "--session", str(sess)],
                           capture_output=True, text=True, encoding="utf-8")
        if r.returncode != 0:
            raise SystemExit("GRIP analyze failed: %s" % r.stderr[-400:])
        if a.route.isdigit():                # direct GRIP cluster id
            r = subprocess.run([a.grip, "edit", "--session", str(sess),
                                "--select", a.route],
                               capture_output=True, text=True,
                               encoding="utf-8")
        else:
            route = ROUTE_CN.get(a.route, a.route)
            r = subprocess.run([a.grip, "edit", "--session", str(sess),
                                "--select-name", route],
                               capture_output=True, text=True,
                               encoding="utf-8")
        if r.returncode != 0:
            raise SystemExit("GRIP edit failed: %s" % r.stderr[-400:])
        state = json.loads((sess / "state.json").read_text(encoding="utf-8"))

    sel = state.get("selected")
    if sel is None or sel < 0:
        raise SystemExit("route %s not found among clusters" % a.route)
    fw, fh = state["fw"], state["fh"]
    aw, ah = state["aw"], state["ah"]
    sx_fw, sy_fw = fw / aw, fh / ah
    holds_raw = [h for h in state["holds"] if h.get("cluster") == sel]
    print("GRIP: %d holds on route '%s' (cluster %d)"
          % (len(holds_raw), a.route, sel))

    analysis = json.loads(Path(a.analysis).read_text(encoding="utf-8"))
    s, tx, ty, resid, D = stage_mapping(analysis, a.datajs)
    print("stage map: s=%.4f tx=%.0f ty=%.0f resid=%.1fpx"
          % (s, tx, ty, resid))

    holds = []
    for h in holds_raw:
        cx = h["centroid"][0] * sx_fw
        cy = h["centroid"][1] * sy_fw
        x0, y0, x1, y1 = h["bbox"]
        w = (x1 - x0) * sx_fw
        ht = (y1 - y0) * sy_fw
        holds.append({"sx": round(cx * s + tx, 1),
                      "sy": round(cy * s + ty, 1),
                      "r": round(max(w, ht) * s * 0.5, 1),
                      "kind": h.get("kind", "Hold"),
                      "act": []})

    # contact matching (validation + act intervals for the 3D glow)
    hit = tot = 0
    for fi, f in enumerate(D["frames"]):
        for nm, j in CT.items():
            if nm in f["c"] and f["k"][j]:
                px, py = f["k"][j]
                tot += 1
                best, bd = None, 1e18
                for hh in holds:
                    d2 = (hh["sx"] - px) ** 2 + (hh["sy"] - py) ** 2
                    if d2 <= (hh["r"] + 70) ** 2 and d2 < bd:
                        best, bd = hh, d2
                if best:
                    hit += 1
                    iv = best["act"]
                    if iv and iv[-1][1] >= fi - 2:
                        iv[-1][1] = fi
                    else:
                        iv.append([fi, fi])
    rate = hit / max(tot, 1)
    out = {"color": a.route, "source": "GRIP", "n": len(holds),
           "holds": holds, "contact_match_rate": round(rate, 3),
           "n_contacts": tot}
    Path(a.o).write_text(json.dumps(out, ensure_ascii=False, indent=1),
                         encoding="utf-8")
    print("contact->hold match: %d/%d = %.0f%% %s"
          % (hit, tot, rate * 100,
             "OK" if rate >= 0.7 else "(below 70% — check route/frame)"))
    print("wrote", a.o)


if __name__ == "__main__":
    main()
