# -*- coding: utf-8 -*-
"""sprite_rig2.py — two-view (front + back) rigged sprite with joint discs.

v2 contract (user 2026-11-22): 3D-shaded figure, front/back limb colors
differ (orientation reads on crosses), feet show toe vs heel, joint discs
cover the seams that cracked in v1. Both views are T-pose with 12 dark-blue
joint dots on pure white (see sprite2/make_sprite2.ps1).

Usage:
  python sprite_rig2.py <front.png> <back.png> --out <dir>/rig
Writes rig/parts/*.png (front), parts_b/*.png (back), discs/*.png and
rig.json (parts/parts_b/discs + joints; data URLs are added by gen_anim).
"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

BONES = {
    "uarm_l": ("ls", "le"), "farm_l": ("le", "lw"),
    "uarm_r": ("rs", "re"), "farm_r": ("re", "rw"),
    "thigh_l": ("lh", "lk"), "shin_l": ("lk", "la"),
    "thigh_r": ("rh", "rk"), "shin_r": ("rk", "ra"),
}
DISC_JOINTS = ["ls", "rs", "lh", "rh", "le", "re", "lk", "rk"]


def to_rgba(path):
    im = np.array(Image.open(path).convert("RGB")).astype(int)
    lum = im.sum(axis=2)
    alpha = np.clip((735 - lum) / 40, 0, 1)
    rgba = np.dstack([im.astype(np.uint8),
                      (alpha * 255).astype(np.uint8)])
    return rgba, alpha > 0.5


def detect_dots(arr, strict=True):
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    dots = (b > 110) & (b - r > 60) & (b - g > 60) & (r < 110)
    if strict and dots.sum() < 2000:
        # loosen if the markers are subtle
        dots = (b - r > 40) & (b - g > 40) & (r < 150) & (b > 90)
    lab, n = ndimage.label(dots)
    cents = []
    for i in range(1, n + 1):
        sz = (lab == i).sum()
        if sz < 30:
            continue
        cy, cx = ndimage.center_of_mass((lab == i) * 1.0)
        cents.append((cx, cy))
    cents.sort(key=lambda p: p[1])
    # gap-based row clustering (robust to y-drift within the arm row)
    rows = []
    cur = []
    for c in cents:
        if cur and c[1] - cur[-1][1] > 130:
            rows.append(cur)
            cur = []
        cur.append(c)
    if cur:
        rows.append(cur)
    ordered = [sorted(v) for v in rows]
    if len(ordered) == 4:
        arm_row, hip_row, knee_row, ank_row = ordered
    elif len(ordered) == 3:
        arm_row, hip_row, ka = ordered
        knee_row, ank_row = sorted(ka[:2]), sorted(ka[2:])
    elif len(ordered) == 5:
        # knees/ankles merged pairwise + a stray: pick widest rows
        ordered = sorted(ordered, key=len, reverse=True)
        arm_row, hip_row, knee_row, ank_row, _ = ordered
    else:
        raise SystemExit("joint rows: got %d from %d dots (front/back T-pose "
                         "must give 3-5 rows)" % (len(ordered), len(cents)))
    arm_row = sorted(arm_row)
    if len(arm_row) != 6:
        raise SystemExit("arm row needs 6 dots, got %d" % len(arm_row))
    lw, le, ls, rs, re, rw = arm_row
    lh, rh = sorted(hip_row)[0], sorted(hip_row)[-1]
    lk, rk = sorted(knee_row)[0], sorted(knee_row)[-1]
    la, ra = sorted(ank_row)[0], sorted(ank_row)[-1]
    return {"lw": lw, "le": le, "ls": ls, "rs": rs, "re": re, "rw": rw,
            "lh": lh, "rh": rh, "lk": lk, "rk": rk, "la": la, "ra": ra}


def thickness(mask, x, y, vertical=False):
    """Limb half-thickness: scan ACROSS the limb — vertical scan (column)
    for horizontal limbs like T-pose arms, horizontal scan (row) for legs."""
    if vertical:
        col = mask[:, int(x)]
        y0 = int(y)
        if not col[y0]:
            seg = col[max(0, y0 - 80):y0 + 80]
            if seg.any():
                y0 = int(np.argmax(seg) + max(0, y0 - 80))
        a = y0
        while a > 0 and col[a - 1]:
            a -= 1
        b = y0
        while b < len(col) - 1 and col[b + 1]:
            b += 1
        return max((b - a) // 2, 20)
    row = mask[int(y)]
    x0 = int(x)
    if not row[x0]:
        seg = row[max(0, x0 - 80):x0 + 80]
        if seg.any():
            x0 = int(np.argmax(seg) + max(0, x0 - 80))
    l = x0
    while l > 0 and row[l - 1]:
        l -= 1
    r = x0
    while r < len(row) - 1 and row[r + 1]:
        r += 1
    return max((r - l) // 2, 20)


def cut_part(rgba, a, b, t, ext=0):
    x0 = min(a[0], b[0]) - t
    y0 = min(a[1], b[1]) - t
    x1 = max(a[0], b[0]) + t + ext
    y1 = max(a[1], b[1]) + t
    x0, y0 = max(0, int(x0)), max(0, int(y0))
    x1 = min(rgba.shape[1], int(x1))
    y1 = min(rgba.shape[0], int(y1))
    crop = rgba[y0:y1, x0:x1].copy()
    return crop, x0, y0


def rig_view(rgba, mask, J, pad):
    sho_mid = ((J["ls"][0] + J["rs"][0]) / 2, (J["ls"][1] + J["rs"][1]) / 2)
    hip_mid = ((J["lh"][0] + J["rh"][0]) / 2, (J["lh"][1] + J["rh"][1]) / 2)
    parts = {}
    for name, (ja, jb) in BONES.items():
        t = pad * 1.55                       # generous joint overlap
        ext = int(t * 1.6) if name.startswith("farm") else 0
        if name.startswith("shin"):
            ext = int(t * 1.2)               # foot beyond ankle
        crop, x0, y0 = cut_part(rgba, J[ja], J[jb], t, ext)
        parts[name] = {
            "ax": round(J[ja][0] - x0, 1), "ay": round(J[ja][1] - y0, 1),
            "tx": round(J[jb][0] - x0, 1), "ty": round(J[jb][1] - y0, 1),
            "len": round(((J[jb][0] - J[ja][0]) ** 2 +
                          (J[jb][1] - J[ja][1]) ** 2) ** 0.5, 1),
            "w": crop.shape[1], "h": crop.shape[0]}
        parts[name]["_crop"] = crop
    # torso: shoulder cap included (arms drawn on top hide the overlap)
    y_top = J["ls"][1] - pad * 1.6
    y_bot = J["lh"][1] + int((J["lk"][1] - J["lh"][1]) * 0.5)
    x0 = max(0, int(J["ls"][0] - pad * 1.3))
    x1 = min(rgba.shape[1], int(J["rs"][0] + pad * 1.3))
    crop = rgba[int(y_top):int(y_bot), x0:x1].copy()
    parts["torso"] = {"ax": round(sho_mid[0] - x0, 1),
                      "ay": round(sho_mid[1] - y_top, 1),
                      "tx": round(hip_mid[0] - x0, 1),
                      "ty": round(hip_mid[1] - y_top, 1),
                      "len": round(((hip_mid[0] - sho_mid[0]) ** 2 +
                                    (hip_mid[1] - sho_mid[1]) ** 2) ** .5, 1),
                      "w": crop.shape[1], "h": crop.shape[0], "_crop": crop}
    y_bot_h = J["ls"][1] + pad * 0.3
    x0h = max(0, int(J["ls"][0] - pad * 3.2))
    x1h = min(rgba.shape[1], int(J["rs"][0] + pad * 3.2))
    crop = rgba[0:int(y_bot_h), x0h:x1h].copy()
    parts["head"] = {"ax": round(sho_mid[0] - x0h, 1),
                     "ay": round(sho_mid[1] - 0, 1),
                     "tx": None, "ty": None, "len": 0,
                     "w": crop.shape[1], "h": crop.shape[0], "_crop": crop}
    return parts


def cut_discs(rgba, J, r):
    discs = {}
    for j in DISC_JOINTS:
        x, y = J[j]
        x0, y0 = max(0, int(x - r)), max(0, int(y - r))
        x1 = min(rgba.shape[1], int(x + r))
        y1 = min(rgba.shape[0], int(y + r))
        crop = rgba[y0:y1, x0:x1].copy()
        # mask to a circle (alpha *= circle falloff)
        yy, xx = np.mgrid[y0:y1, x0:x1]
        d = np.sqrt((xx - x) ** 2 + (yy - y) ** 2)
        circ = np.clip((r - d) / max(r * 0.25, 1), 0, 1)
        crop[:, :, 3] = (crop[:, :, 3] / 255.0 * circ * 255).astype(np.uint8)
        discs[j] = {"r": round(r, 1), "cx": round(x - x0, 1),
                    "cy": round(y - y0, 1),
                    "w": crop.shape[1], "h": crop.shape[0],
                    "_crop": crop}
    return discs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("front")
    ap.add_argument("back")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    out = Path(a.out) if a.out else Path(a.front).parent / "rig"
    for sub in ("parts", "parts_b", "discs", "discs_b"):
        (out / sub).mkdir(parents=True, exist_ok=True)

    rgba_f, mask_f = to_rgba(a.front)
    rgba_b, _ = to_rgba(a.back)
    Jf, Jb = detect_dots(np.array(Image.open(a.front).convert("RGB"))), \
        detect_dots(np.array(Image.open(a.back).convert("RGB")))
    pad = int(max(thickness(mask_f, *Jf["le"], vertical=True),
                  thickness(mask_f, *Jf["lk"])) * 0.9)
    pf = rig_view(rgba_f, mask_f, Jf, pad)
    pb = rig_view(rgba_b, _, Jb, pad)
    r_disc = max(pad * 1.15, 34)
    df = cut_discs(rgba_f, Jf, r_disc)
    db = cut_discs(rgba_b, Jb, r_disc)

    def dump(parts, folder):
        for name, p in parts.items():
            crop = p.pop("_crop")
            if crop.size == 0:
                print("WARN empty crop:", folder, name)
                continue
            Image.fromarray(crop).save(out / folder / (name + ".png"))
    dump(pf, "parts")
    dump(pb, "parts_b")
    for j, d in df.items():
        Image.fromarray(d.pop("_crop")).save(out / "discs" / (j + ".png"))
    for j, d in db.items():
        Image.fromarray(d.pop("_crop")).save(out / "discs_b" / (j + ".png"))

    meta = {"joints": {k: [round(v[0]), round(v[1])] for k, v in Jf.items()},
            "joints_b": {k: [round(v[0]), round(v[1])] for k, v in Jb.items()},
            "disc_r": r_disc,
            "parts": {k: {x: y for x, y in v.items()} for k, v in pf.items()},
            "parts_b": {k: {x: y for x, y in v.items()} for k, v in pb.items()},
            "discs": {k: {"cx": v["cx"], "cy": v["cy"], "r": v["r"],
                          "w": v["w"], "h": v["h"]} for k, v in df.items()}}
    (out / "rig.json").write_text(json.dumps(meta, ensure_ascii=False,
                                             indent=1), encoding="utf-8")
    dbg = Image.fromarray(rgba_f)
    d = ImageDraw.Draw(dbg)
    for k, p in list(pf.items()) + list(pb.items()):
        pass
    for j in DISC_JOINTS:
        x, y = Jf[j]
        d.ellipse([x - 10, y - 10, x + 10, y + 10], fill=(0, 220, 0))
    dbg.save(out / "debug_rig.png")
    print("rig v2: %d parts x2 views, %d discs -> %s" %
          (len(pf), len(df), out))


if __name__ == "__main__":
    main()
