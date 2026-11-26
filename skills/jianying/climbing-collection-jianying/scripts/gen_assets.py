# -*- coding: utf-8 -*-
"""gen_assets.py — progress-bar + title-card PNGs for the JianYing draft.

All stills are FULL-CANVAS 1080x1920 transparent PNGs so JianYing
contain-fit == exact placement at scale 1 (identity transform).

ALPHA RULE (measured bug): ImageDraw with an RGBA fill REPLACES pixels,
it does not blend. On transparent canvases that is exactly what we want
(the stored alpha IS the translucency). On an OPAQUE background (title
card) an RGBA fill survives convert("RGB") as a SOLID color — always
pre-mix translucent fills over opaque backgrounds (blend() below).

Usage: python gen_assets.py <project_dir>
Writes <project>/draft_assets/: bar_bg / cum_NN / segfill_NN / chip_NN /
title_card.png (title card regenerated only if --title given).
"""
import json
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920
PAD = 48
BAR_Y = 34
BAR_H = 17
CHIP_H = 56
F = "C:/Windows/Fonts/"
FB = "msyhbd.ttc"      # 微软雅黑 Bold
FL = "msyhl.ttc"       # 雅黑 Light


def font(name, size):
    return ImageFont.truetype(F + name, size)


def blend(fg, alpha, bg=(11, 13, 18)):
    return tuple(int(round(c * alpha + b * (1 - alpha)))
                 for c, b in zip(fg, bg))


def hex_rgb(h):
    return tuple(int(h[j:j + 2], 16) for j in (1, 3, 5))


def seg_geometry(tl):
    total = tl["total"] - tl["content_start"]
    xs, x = [], PAD
    for r in tl["routes"]:
        w = (r["end"] - r["start"]) / total * (W - 2 * PAD)
        xs.append((x, x + w - 1.5))
        x += w
    return xs


def rounded(d, box, radius, fill):
    d.rounded_rectangle(box, radius=radius, fill=fill)


def main():
    proj = Path(sys.argv[1])
    out = proj / "draft_assets"
    out.mkdir(exist_ok=True)
    tl = json.loads((proj / "data" / "timeline.json").read_text(encoding="utf-8"))
    routes, geo = tl["routes"], seg_geometry(tl)
    rgb = [hex_rgb(r["hex"]) for r in routes]

    # bar_bg: all segments dimmed (~35%) + series label
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for c, (x0, x1) in zip(rgb, geo):
        rounded(d, (x0, BAR_Y, x1, BAR_Y + BAR_H), BAR_H / 2, c + (92,))
    f = font(FB, 30)
    tw = d.textlength(tl["series"], font=f)
    d.text((W - PAD - tw, BAR_Y + BAR_H + 10), tl["series"], font=f,
           fill=(255, 255, 255, 220))
    im.save(out / "bar_bg.png")

    # cum_NN: segments 1..N-1 opaque (shown during route N's window)
    for i in range(2, len(routes) + 1):
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        for k in range(i - 1):
            rounded(d, (geo[k][0], BAR_Y, geo[k][1], BAR_Y + BAR_H),
                    BAR_H / 2, rgb[k] + (242,))
        im.save(out / ("cum_%02d.png" % i))

    # segfill_NN: ONLY segment N opaque (ScaleX keyframed)
    for i in range(1, len(routes) + 1):
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        rounded(d, (geo[i - 1][0], BAR_Y, geo[i - 1][1], BAR_Y + BAR_H),
                BAR_H / 2, rgb[i - 1] + (242,))
        im.save(out / ("segfill_%02d.png" % i))

    # chip_NN: route capsule (color dot + name + counter)
    f_name, f_cnt = font(FB, 30), font(FL, 24)
    for i, r in enumerate(routes, 1):
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        name = "%s线" % r["color"]
        cnt = "%02d/%d" % (i, len(routes))
        cap_w = (PAD + 14 + d.textlength(name, font=f_name) + 12 +
                 d.textlength(cnt, font=f_cnt) + 26)
        top = BAR_Y + BAR_H + 8
        d.rounded_rectangle((PAD, top, cap_w, top + CHIP_H), CHIP_H / 2,
                            fill=(10, 12, 16, 158),
                            outline=(255, 255, 255, 46), width=2)
        cy = top + CHIP_H / 2
        d.ellipse((PAD + 16, cy - 10, PAD + 36, cy + 10), fill=rgb[i - 1] + (255,))
        d.text((PAD + 48, cy - 15), name, font=f_name, fill=(255, 255, 255, 255))
        wc = d.textlength(cnt, font=f_cnt)
        d.text((cap_w - wc - 24, cy - 12), cnt, font=f_cnt,
               fill=(255, 255, 255, 140))
        im.save(out / ("chip_%02d.png" % i))
    print("assets:", len(list(out.glob("*.png"))), "pngs")


def title_card(out):
    """Opaque card — translucent fills MUST be pre-mixed (see module doc)."""
    im = Image.new("RGBA", (W, H), (11, 13, 18, 255))
    d = ImageDraw.Draw(im)
    for y in range(700):
        a = int(26 * (1 - y / 700))
        d.line([(0, y), (W, y)], fill=(11 + a, 13 + a, 18 + int(a * 1.6), 255))

    def center(y, text, f, fill):
        d.text(((W - d.textlength(text, font=f)) / 2, y), text, font=f, fill=fill)

    f_chip = font(FB, 34)
    t = "MELLOW · 新线"
    tw = d.textlength(t, font=f_chip)
    d.rounded_rectangle(((W - tw) / 2 - 28, 300, (W + tw) / 2 + 28, 372),
                        radius=36, fill=blend((255, 210, 74), 0.10),
                        outline=blend((255, 210, 74), 0.51), width=2)
    d.text(((W - tw) / 2, 312), t, font=f_chip, fill=(255, 210, 74, 255))
    center(430, "新线合集", font(FB, 196), (255, 255, 255, 255))
    center(706, "每条两遍", font(FB, 64), (225, 228, 235, 255))
    center(1392, "第一遍读线 · 第二遍减少多余调整",
           font(FL, 34), (160, 165, 175, 255))
    im.convert("RGB").save(out / "title_card.png")
    print("title card saved")


if __name__ == "__main__":
    main()
    if "--title" in sys.argv:
        title_card(Path(sys.argv[1]) / "draft_assets")
