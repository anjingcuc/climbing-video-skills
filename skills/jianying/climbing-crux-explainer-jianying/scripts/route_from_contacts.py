# -*- coding: utf-8 -*-
"""route_from_contacts.py — derive the climbed ROUTE from contact events,
then complete it with GRIP-detected holds along the contact corridor.

Why: GRIP colour clustering can misgroup dark purple holds (2026-11-22
124138: purple route landed in the desaturated cluster; colour-selected
clusters scored 0% contact match while the climber visibly used purple
holds). Contact keypoints are ON the route by definition, so they anchor
it; GRIP supplies the remaining geometry along the path.

Usage:
  python route_from_contacts.py --analysis <analysis.json>
      --datajs <anim/data.js> [--grip-session <state.json>] [--t 52.5]
      --color purple [-o holds3d.json]
"""
import argparse
import json
from pathlib import Path

import numpy as np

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
    return s, float(sol[2, 0]), float(sol[2, 1]), D


def contact_anchors(analysis, s, tx, ty, merge_r=150,
                    window=None):
    """One anchor per continuous contact episode (video px -> stage px).
    window=(i0, i1) restricts to frame indices — the per-crux variant:
    keep ONLY the holds this move actually uses (user 2026-11-22)."""
    anchors = []
    cur = {}
    for f in analysis["frames"]:
        if window and not (window[0] <= f["i"] <= window[1]):
            continue
        for nm, j in CT.items():
            on = bool((f.get("contacts") or {}).get(nm))
            k = f["kpts"][j] if f.get("kpts") else None
            if on and k:
                if nm in cur:
                    cur[nm]["n"] += 1
                    cur[nm]["x"] += k[0]
                    cur[nm]["y"] += k[1]
                else:
                    cur[nm] = {"n": 1, "x": k[0], "y": k[1], "i0": f["i"]}
            elif nm in cur:
                c = cur.pop(nm)
                if c["n"] >= 5:
                    anchors.append({
                        "sx": round(c["x"] / c["n"] * s + tx, 1),
                        "sy": round(c["y"] / c["n"] * s + ty, 1),
                        "limb": nm, "fi": c["i0"]})
    for nm, c in cur.items():                    # tail episodes
        if c["n"] >= 5:
            anchors.append({"sx": round(c["x"] / c["n"] * s + tx, 1),
                            "sy": round(c["y"] / c["n"] * s + ty, 1),
                            "limb": nm, "fi": c["i0"]})
    # merge anchors from different limbs on the same hold
    merged = []
    for a in sorted(anchors, key=lambda x: x["fi"]):
        hit = next((m for m in merged
                    if (m["sx"] - a["sx"]) ** 2 + (m["sy"] - a["sy"]) ** 2
                    < merge_r ** 2), None)
        if hit:
            hit["limbs"].append(a["limb"])
        else:
            merged.append({**a, "limbs": [a["limb"]], "act": []})
    return merged


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--analysis", required=True)
    ap.add_argument("--datajs", required=True)
    ap.add_argument("--grip-session", default=None)
    ap.add_argument("--t", type=float, default=None,
                    help="frame time for GRIP state scale reference")
    ap.add_argument("--color", default="purple")
    ap.add_argument("--corridor", type=float, default=170,
                    help="stage px around contact path to accept GRIP holds")
    ap.add_argument("--window", nargs=2, type=int, default=None,
                    help="frame index range: per-crux holds only")
    ap.add_argument("--no-corridor", action="store_true",
                    help="contact anchors only, no GRIP completion")
    ap.add_argument("-o", default="holds3d.json")
    a = ap.parse_args()

    analysis = json.loads(Path(a.analysis).read_text(encoding="utf-8"))
    s, tx, ty, D = stage_mapping(analysis, a.datajs)
    anchors = contact_anchors(analysis, s, tx, ty,
                              window=a.window)
    print("contact anchors: %d" % len(anchors))

    holds = []
    for an in anchors:
        holds.append({"sx": an["sx"], "sy": an["sy"], "r": 34.0,
                      "kind": "Contact", "act": [], "limbs": an["limbs"],
                      "fi": an["fi"]})

    if a.grip_session and not a.no_corridor:
        st = json.loads(Path(a.grip_session).read_text(encoding="utf-8"))
        fw, fh, aw, ah = st["fw"], st["fh"], st["aw"], st["ah"]
        kx, ky = (fw / aw) * s, (fh / ah) * s
        added = 0
        for h in st["holds"]:
            gx = h["centroid"][0] * (fw / aw) * s + tx
            gy = h["centroid"][1] * (fh / ah) * s + ty
            near = any((an["sx"] - gx) ** 2 + (an["sy"] - gy) ** 2
                       < a.corridor ** 2 for an in anchors)
            dup = any((hh["sx"] - gx) ** 2 + (hh["sy"] - gy) ** 2 < 90 ** 2
                      for hh in holds)
            if near and not dup:
                x0, y0, x1, y1 = h["bbox"]
                r = max(x1 - x0, y1 - y0) * kx * 0.5 / s * s
                holds.append({"sx": round(gx, 1), "sy": round(gy, 1),
                              "r": round(max(x1 - x0, y1 - y0) * kx * 0.5, 1),
                              "kind": h.get("kind", "Hold"), "act": []})
                added += 1
        print("GRIP corridor holds added:", added)

    # act intervals per hold from data.js contacts (stage coords)
    CTl = {"lh": 9, "rh": 10, "lf": 15, "rf": 16}
    for fi, f in enumerate(D["frames"]):
        for nm, j in CTl.items():
            if nm in f["c"] and f["k"][j]:
                px, py = f["k"][j]
                best, bd = None, 1e18
                for hh in holds:
                    d2 = (hh["sx"] - px) ** 2 + (hh["sy"] - py) ** 2
                    if d2 < bd:
                        best, bd = hh, d2
                if best and bd <= (best["r"] + 80) ** 2:
                    iv = best["act"]
                    if iv and iv[-1][1] >= fi - 2:
                        iv[-1][1] = fi
                    else:
                        iv.append([fi, fi])

    tot = sum(1 for f in D["frames"] for nm in CTl
              if nm in f["c"] and f["k"][CTl[nm]])
    hit = sum(len(h["act"]) for h in holds)
    out = {"color": a.color, "source": "contacts+GRIP-corridor",
           "n": len(holds), "holds": holds}
    Path(a.o).write_text(json.dumps(out, ensure_ascii=False, indent=1),
                         encoding="utf-8")
    print("route holds: %d (contact-anchored), wrote %s"
          % (len(holds), a.o))


if __name__ == "__main__":
    main()
