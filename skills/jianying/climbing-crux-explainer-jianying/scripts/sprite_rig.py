# -*- coding: utf-8 -*-
"""sprite_rig.py — cut a joint-marked T-pose sprite (libtv generated) into
bindable body parts + rig metadata for the animation template.

Input contract (see sprite/make_sprite.ps1 prompt): front T-pose figure,
white background, 12 dark-blue joint dots (wrists/elbows/shoulders/hips/
knees/ankles). Single body color — overlapping part crops stay invisible.

Usage:
  python sprite_rig.py <sprite.png> --out <sprite_dir>/rig
Writes rig/parts/*.png + rig/rig.json + rig/debug_rig.png
"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage


def detect_dots(arr):
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    dots = (b > 100) & (b - r > 40) & (b - g > 40) & (r < 120)
    lab, n = ndimage.label(dots)
    cents = []
    for i in range(1, n + 1):
        sz = (lab == i).sum()
        if sz < 30:
            continue
        cy, cx = ndimage.center_of_mass((lab == i) * 1.0)
        cents.append((cx, cy))
    cents.sort(key=lambda p: p[1])
    rows = {}
    for c in cents:
        key = round(c[1] / 60)
        rows.setdefault(key, []).append(c)
    ordered = [sorted(v) for _, v in sorted(rows.items())]
    if len(ordered) == 4:                       # arms / hips / knees / ankles
        arm_row, hip_row, knee_row, ank_row = ordered
    elif len(ordered) == 3:                     # knees+ankles merged columnwise
        arm_row, hip_row, ka = ordered
        knee_row = sorted(ka[:2])
        ank_row = sorted(ka[2:])
    else:
        raise SystemExit("expected 3-4 joint rows, got %d rows from %d dots"
                         % (len(ordered), len(cents)))
    arm_row = sorted(arm_row)
    if len(arm_row) != 6:
        raise SystemExit("arm row must hold 6 dots (wrists/elbows/"
                         "shoulders), got %d" % len(arm_row))
    lw, le, ls, rs, re, rw = arm_row
    hips = sorted(hip_row)
    lh, rh = hips[0], hips[-1]
    ks = sorted(knee_row)
    as_ = sorted(ank_row)
    lk, rk = ks[0], ks[-1]
    la, ra = as_[0], as_[-1]
    J = {"lw": lw, "le": le, "ls": ls, "rs": rs, "re": re, "rw": rw,
         "lh": lh, "rh": rh, "lk": lk, "rk": rk, "la": la, "ra": ra}
    return J


def thickness(mask, x, y):
    """half-thickness of the limb near a point (horizontal run at y)."""
    row = mask[int(y)]
    x0 = int(x)
    if not row[x0]:
        x0 = int(np.argmax(row[max(0, x0 - 80):x0 + 80]) + max(0, x0 - 80))
    l = x0
    while l > 0 and row[l - 1]:
        l -= 1
    r = x0
    while r < len(row) - 1 and row[r + 1]:
        r += 1
    return max((r - l) // 2, 20)


def cut(arr_rgba, x0, y0, x1, y1):
    x0, y0 = max(0, int(x0)), max(0, int(y0))
    x1 = min(arr_rgba.shape[1], int(x1))
    y1 = min(arr_rgba.shape[0], int(y1))
    return arr_rgba[y0:y1, x0:x1].copy()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sprite")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    src = Path(a.sprite)
    out = Path(a.out) if a.out else src.parent / "rig"
    parts_dir = out / "parts"
    parts_dir.mkdir(parents=True, exist_ok=True)

    im = np.array(Image.open(src).convert("RGB")).astype(int)
    # white -> transparent (keep soft edge via distance to threshold)
    lum = im.sum(axis=2)
    alpha = np.clip((735 - lum) / 40, 0, 1)          # 30px-ish soft ramp
    rgba = np.dstack([im.astype(np.uint8),
                      (alpha * 255).astype(np.uint8)])
    mask = alpha > 0.5

    J = detect_dots(im)
    t_arm = max(thickness(mask, *J["le"]), thickness(mask, *J["re"]))
    t_leg = max(thickness(mask, *J["lk"]), thickness(mask, *J["rk"]))
    pad = int(t_arm * 0.9)

    def rect(p0, p1, t, ext0=0, ext1=0):
        return (min(p0[0], p1[0]) - t - ext0, min(p0[1], p1[1]) - t,
                max(p0[0], p1[0]) + t + ext1, max(p0[1], p1[1]) + t)

    parts = {}
    # arms: shoulder->elbow, elbow->wrist(+hand)
    parts["uarm_l"] = (rect(J["ls"], J["le"], pad), J["ls"], J["le"])
    parts["farm_l"] = (rect(J["le"], J["lw"], pad, ext1=int(pad * 1.6)),
                       J["le"], J["lw"])
    parts["uarm_r"] = (rect(J["rs"], J["re"], pad), J["rs"], J["re"])
    parts["farm_r"] = (rect(J["re"], J["rw"], pad, ext1=int(pad * 1.6)),
                       J["re"], J["rw"])
    # legs: hip->knee, knee->ankle(+foot)
    parts["thigh_l"] = (rect(J["lh"], J["lk"], t_leg + pad * 0.4),
                        J["lh"], J["lk"])
    parts["shin_l"] = (rect(J["lk"], J["la"], t_leg + pad * 0.4,
                            ext1=int(pad * 1.2)), J["lk"], J["la"])
    parts["thigh_r"] = (rect(J["rh"], J["rk"], t_leg + pad * 0.4),
                        J["rh"], J["rk"])
    parts["shin_r"] = (rect(J["rk"], J["ra"], t_leg + pad * 0.4,
                            ext1=int(pad * 1.2)), J["rk"], J["ra"])
    # torso: below the horizontal arms, from shoulder line to below hips
    sho_mid = ((J["ls"][0] + J["rs"][0]) / 2, (J["ls"][1] + J["rs"][1]) / 2)
    hip_mid = ((J["lh"][0] + J["rh"][0]) / 2, (J["lh"][1] + J["rh"][1]) / 2)
    y_top = J["ls"][1] - pad * 1.2
    y_bot = J["lh"][1] + int((J["lk"][1] - J["lh"][1]) * 0.45)
    x0 = J["ls"][0] - int(pad * 1.2)
    x1 = J["rs"][0] + int(pad * 1.2)
    parts["torso"] = ((x0, y_top, x1, y_bot), sho_mid, hip_mid)
    # head: above the shoulder line (neck included, anchor at neck bottom)
    y_bot_h = J["ls"][1] + pad * 0.2
    parts["head"] = ((J["ls"][0] - int(pad * 3.2), 0,
                      J["rs"][0] + int(pad * 3.2), y_bot_h),
                     sho_mid, None)

    rig = {}
    dbg = Image.fromarray(rgba)
    d = ImageDraw.Draw(dbg)
    for name, ((x0, y0, x1, y1), anchor, tip) in parts.items():
        crop = cut(rgba, x0, y0, x1, y1)
        Image.fromarray(crop).save(parts_dir / (name + ".png"))
        ax, ay = anchor[0] - x0, anchor[1] - y0
        ln = ((tip[0] - anchor[0]) ** 2 + (tip[1] - anchor[1]) ** 2) ** 0.5 \
            if tip else 0
        rig[name] = {"file": "parts/%s.png" % name,
                     "ax": round(ax, 1), "ay": round(ay, 1),
                     "tx": round(tip[0] - x0, 1) if tip else None,
                     "ty": round(tip[1] - y0, 1) if tip else None,
                     "len": round(ln, 1), "w": crop.shape[1],
                     "h": crop.shape[0]}
        d.rectangle([x0, y0, x1, y1], outline=(255, 0, 0, 255), width=4)
    for k, (x, y) in J.items():
        d.ellipse([x - 12, y - 12, x + 12, y + 12], fill=(0, 200, 0, 255))
    dbg.save(out / "debug_rig.png")
    (out / "rig.json").write_text(json.dumps(
        {"rig": rig, "joints": {k: [round(v[0]), round(v[1])]
                                for k, v in J.items()}},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print("rig: %d parts -> %s (see debug_rig.png)" % (len(rig), out))


if __name__ == "__main__":
    main()
