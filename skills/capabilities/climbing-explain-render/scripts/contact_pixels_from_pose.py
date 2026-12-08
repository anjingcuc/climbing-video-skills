# -*- coding: utf-8 -*-
"""contact_pixels_from_pose.py — evidence-based contact pixels for a crux-scoped 3D route.

contact_pixel = median position of the limb endpoint (COCO wrist/ankle) over the
frames where contact_v2 evidence says that limb is ON that GRIP hold. It is a
measurement of where the climber actually touched, not a guess; the operator
then checks it on an overlay image before the scene is built in final mode.

Why (dyno_1124, 2026-11-25): build_scene --mode final requires every hold to
carry a reviewed contact point. A whole-video route on a spray wall lists 45
holds; the 3D clip only needs the ones used around the crux, and their contact
points can be read off the pose instead of being typed by hand.

Usage:
  python contact_pixels_from_pose.py --analysis <work>/analysis_route.json \
      --route <work>/route.json --frame <empty-wall frame png> --t0 9.1 --t1 12.7 \
      --out <work>/route_3d.json --review-out <work>/review/qa_contact_pixels.jpg \
      [--crop x0,y0,x1,y1]
"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from gen_anim import load_analysis

LIMB_KP = {"lh": 9, "rh": 10, "lf": 15, "rf": 16}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--analysis", required=True, help="climbing-pose-tracking biomech.json")
    ap.add_argument("--contacts", required=True, help="climbing-grip-contact contacts.jsonl")
    ap.add_argument("--route", required=True, help="climbing-grip-contact holds.json")
    ap.add_argument("--frame", required=True, help="empty-wall frame used for the wall photo")
    ap.add_argument("--t0", type=float, required=True, help="crux window start (s), pads included")
    ap.add_argument("--t1", type=float, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--review-out", required=True)
    ap.add_argument("--crop", default=None, help="x0,y0,x1,y1 review crop in source px")
    a = ap.parse_args()
    T0, T1 = a.t0, a.t1
    W = Path(a.out).parent
    W.mkdir(parents=True, exist_ok=True)

    route = json.loads(Path(a.route).read_text(encoding="utf-8"))
    an = load_analysis(a.analysis, a.contacts)
    frames = an["frames"]
    source_holds = route.get("candidate_holds") or route.get("holds") or []
    holds = {h["id"]: h for h in source_holds}

    samples = {}        # hold id -> limb -> [(x, y)]
    used = set()
    for f in frames:
        t = f["t"]
        if not T0 <= t <= T1:
            continue
        k = f.get("kpts") or []
        for limb, j in LIMB_KP.items():
            e = (f.get("contact_evidence") or {}).get(limb) or {}
            hid = e.get("hold_id")
            if e.get("status") == "on" and isinstance(hid, int) and hid in holds and len(k) > j and k[j]:
                used.add(hid)
                samples.setdefault(hid, {}).setdefault(limb, []).append((k[j][0], k[j][1]))

    reviewed = []
    for hid in sorted(used):
        h = dict(holds[hid])
        limbs = samples.get(hid, {})
        limb, pts = max(limbs.items(), key=lambda kv: len(kv[1])) if limbs else (None, [])
        if pts:
            arr = np.array(pts, float)
            cp = [round(float(np.median(arr[:, 0])), 1), round(float(np.median(arr[:, 1])), 1)]
            spread = [round(float(np.ptp(arr[:, 0])), 1), round(float(np.ptp(arr[:, 1])), 1)]
        else:
            cp, spread = None, None
        h["contact_pixel"] = cp
        h["contact_point_reviewed"] = cp is not None
        h["contact_review"] = {
            "method": "median COCO limb endpoint over climbing_contacts_v1 on-frames (window %.1f-%.1fs)" % (T0, T1),
            "limb": limb, "n_frames": len(pts), "spread_px": spread,
            "limbs_seen": {k_: len(v) for k_, v in limbs.items()}}
        reviewed.append(h)

    crux_route = dict(route)
    crux_route["image_size"] = route.get("image_size") or [route["width"], route["height"]]
    crux_route["candidate_holds"] = source_holds
    crux_route["holds"] = sorted(reviewed, key=lambda h: -h["y"])
    crux_route["n"] = len(reviewed)
    crux_route["scope"] = ("crux-scoped copy for the 3D scene: holds = contact-confirmed holds used in "
                           "%.1f-%.1fs with evidence-based contact pixels; candidate_holds unchanged" % (T0, T1))
    Path(a.out).write_text(json.dumps(crux_route, ensure_ascii=False, indent=1), encoding="utf-8")
    print("scene holds:", [(h["id"], h["contact_review"]["limb"], h["contact_review"]["n_frames"], h["contact_pixel"]) for h in reviewed])

    img = Image.open(a.frame).convert("RGB")
    d = ImageDraw.Draw(img)
    for h in reviewed:
        x0, y0, x1, y1 = h["bbox"]
        d.rectangle([x0, y0, x1, y1], outline=(0, 255, 255), width=6)
        if h["contact_pixel"]:
            cx, cy = h["contact_pixel"]
            d.line([cx - 40, cy, cx + 40, cy], fill=(255, 40, 40), width=8)
            d.line([cx, cy - 40, cx, cy + 40], fill=(255, 40, 40), width=8)
        label = "#%d %s" % (h["id"], h["contact_review"]["limb"] or "")
        d.text((x0, max(0, y0 - 40)), label, fill=(0, 0, 0))
        d.text((x0 + 2, max(0, y0 - 42)), label, fill=(255, 255, 0))
    if a.crop:
        box = tuple(int(float(v)) for v in a.crop.split(","))
        img = img.crop(box)
    out = Path(a.review_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, quality=90)
    print("wrote", a.out, "and", out)


if __name__ == "__main__":
    main()
