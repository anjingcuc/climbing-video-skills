# -*- coding: utf-8 -*-
"""gen_title_card.py — title card PNG for the plan's title slot (1080x1920,
opaque; semi-transparent colors are PRE-BLENDED solid per pipeline-gotchas:
ImageDraw RGBA fill replaces pixels instead of blending).

Usage:
  python gen_title_card.py <project_dir> --series "mellow 11月" \
      --main "侧身为什么省力" --sub "V2 · 难点拆解 01" \
      [--out draft_assets/title_card.png]

Redraw after edits is safe ONLY with a NEW filename (JianYing caches by
path): pass --out title_card_v2.png etc. and point plan.json at it.
"""
import argparse
from pathlib import Path

W, H = 1080, 1920
BG = (13, 20, 32)
FG = (238, 244, 250)
MUTED = (147, 167, 187)
ACCENT = (255, 180, 84)

FONTS = {
    "bd": r"C:\Windows\Fonts\msyhbd.ttc",
    "rg": r"C:\Windows\Fonts\msyhl.ttc",
}


def blend(fg, a, bg):
    return tuple(int(f * a + b * (1 - a)) for f, b in zip(fg, bg))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--series", required=True)
    ap.add_argument("--main", required=True)
    ap.add_argument("--sub", default="")
    ap.add_argument("--out", default="draft_assets/title_card.png")
    a = ap.parse_args()

    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    f_series = ImageFont.truetype(FONTS["bd"], 44)
    f_main = ImageFont.truetype(FONTS["bd"], 118)
    f_sub = ImageFont.truetype(FONTS["rg"], 40)

    # accent bar + series kicker
    d.rectangle([90, 700, 130, 756], fill=ACCENT)
    d.text((152, 694), a.series, font=f_series, fill=MUTED)

    # Explicit newlines are semantic. Never split a grade token such as 5.10d;
    # shrink each requested line to the safe width instead of fixed-char wrap.
    lines = a.main.splitlines() or [a.main]
    y = 800
    for ln in lines:
        size = 118
        font = f_main
        while size > 72 and d.textlength(ln, font=font) > 920:
            size -= 4
            font = ImageFont.truetype(FONTS["bd"], size)
        d.text((86, y), ln, font=font, fill=FG)
        y += 150

    if a.sub:
        d.text((92, y + 36), a.sub, font=f_sub, fill=blend(MUTED, 0.9, BG))

    out = Path(a.out)
    if not out.is_absolute():
        out = Path(a.project) / out
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(out), "PNG")
    print("wrote %s (%dx%d, lines=%d)" % (out, W, H, len(lines)))


if __name__ == "__main__":
    main()
