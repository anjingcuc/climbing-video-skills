# -*- coding: utf-8 -*-
"""Sparse/no-grid engineering-blueprint chapter HUD images (1080×1920 RGBA)."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


W, H = 1080, 1920
BAND_H = 96
PAD = 48
RAIL_Y = 20
RAIL_H = 12
HAIRLINE_Y = BAND_H - 1
NAVY = (7, 22, 43, 184)
HAIRLINE = (125, 174, 207, 100)
UNPLAYED = (155, 184, 207, 142)
PLAYED_CYAN = (64, 198, 224)
CURRENT_TIFFANY = (129, 216, 208)
CURRENT_AMBER = (244, 183, 74)
WHITE = (239, 246, 251, 255)
MUTED_WHITE = (211, 226, 237, 220)


def font(path, size):
    return ImageFont.truetype(str(path), size)


def geometry(chapters):
    """Duration-proportional rail bounds; cumulative arithmetic avoids gaps."""
    if not chapters or any(float(chapter["duration"]) <= 0 for chapter in chapters):
        raise ValueError("章节时长必须为正且至少一章")
    total = sum(float(chapter["duration"]) for chapter in chapters)
    usable = W - 2 * PAD
    result = []
    left = float(PAD)
    elapsed = 0.0
    for chapter in chapters:
        elapsed += float(chapter["duration"])
        right = float(PAD + usable * elapsed / total)
        result.append((left, right))
        left = right
    result[-1] = (result[-1][0], float(W - PAD))
    for chapter, (x0, x1) in zip(chapters, result):
        chapter["x0"], chapter["x1"] = x0, x1
    return result


def canvas():
    return Image.new("RGBA", (W, H), (0, 0, 0, 0))


def rail(draw, chapter, fill=None, outline=None, width=1):
    draw.rounded_rectangle(
        (chapter["x0"], RAIL_Y, chapter["x1"], RAIL_Y + RAIL_H),
        radius=RAIL_H / 2, fill=fill, outline=outline, width=width)


def fit_text(draw, text, text_font, max_width):
    if draw.textlength(text, font=text_font) <= max_width:
        return text
    while text and draw.textlength(text + "…", font=text_font) > max_width:
        text = text[:-1]
    return text + "…" if text else "…"


def render_base(chapters, series, font_path):
    image = canvas()
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, W, BAND_H), fill=NAVY)
    draw.line((0, HAIRLINE_Y, W, HAIRLINE_Y), fill=HAIRLINE, width=1)
    # Exactly two registration crosses; deliberately no dense grid renderer.
    for x in (24, W - 24):
        draw.line((x - 6, RAIL_Y + 4, x + 6, RAIL_Y + 4),
                  fill=CURRENT_TIFFANY + (190,), width=1)
        draw.line((x, RAIL_Y - 2, x, RAIL_Y + 10),
                  fill=CURRENT_TIFFANY + (190,), width=1)
    for chapter in chapters:
        rail(draw, chapter, outline=UNPLAYED)
    if series:
        draw.text((W - PAD, 67), series, font=font(font_path, 22),
                  fill=MUTED_WHITE, anchor="rm")
    return image


def render_cumulative(chapters, current_index):
    image = canvas()
    draw = ImageDraw.Draw(image)
    for chapter in chapters[:current_index]:
        rail(draw, chapter, fill=PLAYED_CYAN + (245,))
    return image


def render_fill(chapter):
    image = canvas()
    draw = ImageDraw.Draw(image)
    rail(draw, chapter, fill=CURRENT_TIFFANY + (255,))
    return image


def render_chip(chapters, current_index, series, font_path):
    image = canvas()
    draw = ImageDraw.Draw(image)
    chapter = chapters[current_index]
    ordinal = "%02d/%02d" % (current_index + 1, len(chapters))
    title = str(chapter.get("title") or chapter["id"])
    short = str(chapter.get("short") or "").strip()
    name = title if not short or short == title else "%s · %s" % (title, short)
    series_width = draw.textlength(series, font=font(font_path, 22)) if series else 0
    label_font = font(font_path, 23)
    label = fit_text(draw, "%s  %s" % (ordinal, name), label_font,
                     max(180, W - 2 * PAD - series_width - 128))
    text_width = draw.textlength(label, font=label_font)
    chip_right = min(W - PAD - series_width - 30, PAD + 48 + text_width + 24)
    draw.rounded_rectangle((PAD, 48, chip_right, 87), radius=19,
                           fill=(7, 22, 43, 148), outline=CURRENT_AMBER + (150,), width=1)
    draw.ellipse((PAD + 14, 63, PAD + 24, 73), fill=CURRENT_AMBER + (255,))
    draw.text((PAD + 36, 67), label, font=label_font, fill=WHITE, anchor="lm")
    return image


def render_images(chapters, series, font_path):
    """Return base/cumulative/fill/chip images aligned to the chapter list."""
    geometry(chapters)
    images = {"base": render_base(chapters, series, font_path), "cum": {}, "fill": {}, "chip": {}}
    for index, chapter in enumerate(chapters):
        chapter_id = chapter["id"]
        if index:
            images["cum"][chapter_id] = render_cumulative(chapters, index)
        images["fill"][chapter_id] = render_fill(chapter)
        images["chip"][chapter_id] = render_chip(chapters, index, series, font_path)
    return images
