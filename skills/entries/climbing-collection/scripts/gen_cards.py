# -*- coding: utf-8 -*-
"""gen_cards.py — 合集的章节卡：进度条各层与章节牌的全画布透明 PNG、片头标题卡。

进度条按章节计划里各章的计划时长分宽，所以要先有 plan（build_plan.py 不带章节卡的
那一遍）。画好的图由 build_plan.py --cards 铺成叠加图层；关键帧数学在
climbing-jianying-draft 那边，这里只出图。

用法：
    python gen_cards.py --list <项目>/draft/collection.json --plan <项目>/draft/plan.json
                         [--out <项目>/draft/assets] [--font 粗体字库] [--font-light 细体字库]

字体：--font / --font-light 优先，其次环境变量 CLIMBING_CARD_FONT / CLIMBING_CARD_FONT_LIGHT，
都没有时在系统字体目录里找常见的中文黑体。细体找不到就都用粗体。

退出码：0 出图；1 清单与计划对不上；2 输入读不了（清单、计划、字体）。
"""
import argparse
import hashlib
import io
import json
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 1080, 1920
PAD = 48               # 进度条左右各留的空白
BAR_Y, BAR_H = 34, 17  # 进度条在画布顶部：y 34–51
GAP = 1.5              # 相邻两段之间留的缝
DIM, LIT = 92, 242     # 同一段的两种状态：未播（底图）、已播（已播层与填充条）
CHIP_H = 56            # 章节牌的高度，紧贴在进度条下方
TITLE_BG = (11, 13, 18)
TITLE_ACCENT = (255, 210, 74)
# 术语药丸：粗体的术语写在深色半透明、浅色描边的圆角盒子里；两个固定槽位——章节牌（y 59–115）之下靠左，
# 或原生字幕带（y 1640 起）之上靠右。药丸在哪个槽位由 build_plan.py 按躯干位置定，这里只给盒子与出图
PILL_FONT = 34
PILL_PAD_X, PILL_PAD_Y = 22, 12
PILL_TOP = 120
PILL_FILL = (10, 12, 16, 176)
PILL_EDGE = (255, 255, 255, 70)
SUBTITLE_BAND_TOP = 1640    # 原生字幕带的上缘（装配器的字幕线），药丸不进字幕带
PILL_BOTTOM_GAP = 16        # 回退槽位与字幕带的间距
SLOT_TOP_LEFT, SLOT_BOTTOM_RIGHT = "top-left", "bottom-right"

FONT_ENV = "CLIMBING_CARD_FONT"
FONT_LIGHT_ENV = "CLIMBING_CARD_FONT_LIGHT"
BOLD_CANDIDATES = ("msyhbd.ttc", "msyh.ttc", "simhei.ttf", "NotoSansCJK-Bold.ttc",
                   "NotoSansCJK-Regular.ttc", "wqy-microhei.ttc",
                   "DroidSansFallbackFull.ttf", "PingFang.ttc", "Hiragino Sans GB.ttc")
LIGHT_CANDIDATES = ("msyhl.ttc",) + BOLD_CANDIDATES


class InputError(Exception):
    """输入读不了：清单、计划、字体。"""


class Mismatch(Exception):
    """清单与计划对不上：plan 不是这份清单出的（分宽靠 plan 的章节）。"""


def font_dirs():
    """系统字体目录：Windows 取 %WINDIR%\\Fonts，其余是各发行版与 macOS 的常见位置。"""
    folders = []
    for variable in ("WINDIR", "SystemRoot"):
        if os.environ.get(variable):
            folders.append(Path(os.environ[variable]) / "Fonts")
            break
    folders.append(Path("C:/Windows/Fonts"))
    folders.extend(Path(folder) for folder in (
        "/usr/share/fonts", "/usr/share/fonts/opentype/noto",
        "/usr/share/fonts/truetype/wqy", "/usr/share/fonts/truetype/droid",
        "/System/Library/Fonts", "/Library/Fonts"))
    return folders


def font_file(flag, explicit, env_name, candidates):
    """字体文件：显式参数 → 环境变量 → 系统字体目录里的候选；都没有返回 None。"""
    if explicit is not None:
        path = Path(explicit)
        if not path.is_file():
            raise InputError("%s 指的字体文件不存在：%s" % (flag, path))
        return path
    value = os.environ.get(env_name, "").strip()
    if value:
        path = Path(value)
        if not path.is_file():
            raise InputError("环境变量 %s 指的字体文件不存在：%s" % (env_name, value))
        return path
    for folder in font_dirs():
        for name in candidates:
            if (folder / name).is_file():
                return folder / name
    return None


def resolve_fonts(bold=None, light=None):
    """(粗体字体文件, 细体字体文件)；一个中文字体都找不到时抛 InputError。"""
    bold = font_file("--font", bold, FONT_ENV, BOLD_CANDIDATES)
    if bold is None:
        raise InputError("找不到中文字体：用 --font 指到一个中文字体文件（.ttf / .ttc），"
                         "或设环境变量 %s" % FONT_ENV)
    return bold, (font_file("--font-light", light, FONT_LIGHT_ENV, LIGHT_CANDIDATES)
                  or bold)


class Fonts:
    """出图用的两套字：粗体与细体。"""

    def __init__(self, bold, light):
        self.bold, self.light = bold, light

    def __call__(self, size, light=False):
        return ImageFont.truetype(str(self.light if light else self.bold), size)


def canvas():
    """全画幅透明底：靠恒等变换落位，别处的尺寸会被 contain 缩放。"""
    return Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))


def save(image, out_dir, stem):
    """写成 PNG，文件名带内容哈希的前 8 位；返回图片描述（path、sha256、width、height）。

    带哈希是因为剪映按路径缓存素材：内容变了的卡换了文件名，新草稿才不会显示旧图；
    旧版的卡不删，早先装出去的草稿还引用着它。
    """
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    data = buffer.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    path = out_dir / ("%s_%s.png" % (stem, digest[:8]))
    path.write_bytes(data)
    return {"path": str(path), "sha256": digest,
            "width": image.width, "height": image.height}


def planned_seconds(plan):
    """各章的计划时长（秒）：章内每段的「出点或源尾 − 入点」÷ 倍速之和。"""
    source_of = {source["id"]: source for source in plan["sources"]}
    segment_of = {segment["id"]: segment for segment in plan["segments"]}
    seconds = {}
    for chapter in plan["chapters"]:
        total = 0.0
        for segment_id in chapter["segment_ids"]:
            segment = segment_of[segment_id]
            end = (segment["out"] if segment["out"] is not None
                   else source_of[segment["src"]]["media"]["duration"])
            total += (end - segment["in"]) / segment.get("speed", 1.0)
        seconds[chapter["id"]] = total
    return seconds


def bar_geometry(seconds):
    """各段在画布上的 (左缘, 右缘)：左右留 PAD，按计划时长等比分宽，段间留 GAP。"""
    total = sum(seconds)
    x = PAD
    boxes = []
    for share in seconds:
        width = share / total * (WIDTH - 2 * PAD)
        boxes.append((round(x), round(x + width - GAP)))
        x += width
    return boxes


def hex_rgb(color):
    return tuple(int(color[index:index + 2], 16) for index in (1, 3, 5))


def pill(draw, box, rgb, alpha):
    draw.rounded_rectangle((box[0], BAR_Y, box[1], BAR_Y + BAR_H),
                           radius=BAR_H / 2, fill=rgb + (alpha,))


def draw_bar(image, boxes, colours, alpha):
    draw = ImageDraw.Draw(image)
    for box, rgb in zip(boxes, colours):
        pill(draw, box, rgb, alpha)
    return draw


def bar_base(boxes, colours, series, fonts):
    """底图：各段都是未播的暗色，下方靠右写系列名。"""
    image = canvas()
    draw = draw_bar(image, boxes, colours, DIM)
    if series:
        font = fonts(30)
        draw.text((WIDTH - PAD - draw.textlength(series, font=font), BAR_Y + BAR_H + 10),
                  series, font=font, fill=(255, 255, 255, 220))
    return image


def bar_chip(index, count, label, rgb, fonts):
    """章节牌：线路颜色的圆点 + 短标 + 序号，紧贴在进度条下方左侧。"""
    image = canvas()
    draw = ImageDraw.Draw(image)
    name_font, count_font = fonts(30), fonts(24, light=True)
    counter = "%02d/%d" % (index, count)
    # 胶囊宽度跟着文字走：自左边缘起依次是 48 px 留白（圆点在其中）、短标、12 px 空档、序号、24 px 留白
    width = (PAD + 48 + draw.textlength(label, font=name_font) + 12
             + draw.textlength(counter, font=count_font) + 24)
    top = BAR_Y + BAR_H + 8
    draw.rounded_rectangle((PAD, top, width, top + CHIP_H), radius=CHIP_H / 2,
                           fill=(10, 12, 16, 158), outline=(255, 255, 255, 46), width=2)
    middle = top + CHIP_H / 2
    draw.ellipse((PAD + 16, middle - 10, PAD + 36, middle + 10), fill=rgb + (255,))
    draw.text((PAD + 48, middle - 15), label, font=name_font, fill=(255, 255, 255, 255))
    draw.text((width - draw.textlength(counter, font=count_font) - 24, middle - 12),
              counter, font=count_font, fill=(255, 255, 255, 140))
    return image


def pill_size(term, fonts):
    """药丸盒子的大小 (宽, 高)：字宽加左右各 PILL_PAD_X，字高加上下各 PILL_PAD_Y。"""
    left, top, right, bottom = fonts(PILL_FONT).getbbox(term)
    return (right - left) + 2 * PILL_PAD_X, (bottom - top) + 2 * PILL_PAD_Y


def pill_slots(term, fonts):
    """同一枚药丸在两个槽位里的盒子 (x0, y0, x1, y1)（画布像素）：{槽位名: 盒子}。
    top-left 在章节牌之下、左缘与进度条对齐；bottom-right 在字幕带之上、右缘与进度条对齐。"""
    width, height = pill_size(term, fonts)
    bottom = SUBTITLE_BAND_TOP - PILL_BOTTOM_GAP
    return {SLOT_TOP_LEFT: (PAD, PILL_TOP, PAD + width, PILL_TOP + height),
            SLOT_BOTTOM_RIGHT: (WIDTH - PAD - width, bottom - height, WIDTH - PAD, bottom)}


def term_pill(term, box, fonts):
    """一枚术语药丸：全画布透明底上，深色半透明的圆角盒子加浅色描边，里面是粗体的术语。
    透明底上直接存想要的不透明度（ImageDraw 的 RGBA 填充是替换像素）。"""
    image = canvas()
    draw = ImageDraw.Draw(image)
    x0, y0, x1, y1 = box
    draw.rounded_rectangle((x0, y0, x1, y1), radius=(y1 - y0) / 2,
                           fill=PILL_FILL, outline=PILL_EDGE, width=2)
    font = fonts(PILL_FONT)
    left, top, right, bottom = font.getbbox(term)
    draw.text((x0 + PILL_PAD_X - left, y0 + PILL_PAD_Y - top), term, font=font, fill=(255, 255, 255, 255))
    return image


def title_card(card, series, fonts):
    """片头标题卡：不透明。ImageDraw 的 RGBA 填充是替换像素不是混合，
    所以半透明的底与描边一律先与底色预混合成实色。"""
    image = Image.new("RGBA", (WIDTH, HEIGHT), TITLE_BG + (255,))
    draw = ImageDraw.Draw(image)
    for y in range(700):
        lift = int(26 * (1 - y / 700))
        draw.line([(0, y), (WIDTH, y)],
                  fill=(TITLE_BG[0] + lift, TITLE_BG[1] + lift,
                        TITLE_BG[2] + int(lift * 1.6), 255))

    def blend(fg, alpha):
        return tuple(int(round(c * alpha + b * (1 - alpha)))
                     for c, b in zip(fg, TITLE_BG)) + (255,)

    def centre(y, text, font, fill):
        draw.text(((WIDTH - draw.textlength(text, font=font)) / 2, y),
                  text, font=font, fill=fill)

    tag = card.get("tag", series)
    if tag:
        font = fonts(34)
        span = draw.textlength(tag, font=font)
        draw.rounded_rectangle(((WIDTH - span) / 2 - 28, 300, (WIDTH + span) / 2 + 28, 372),
                               radius=36, fill=blend(TITLE_ACCENT, 0.10),
                               outline=blend(TITLE_ACCENT, 0.51), width=2)
        draw.text(((WIDTH - span) / 2, 312), tag, font=font, fill=TITLE_ACCENT + (255,))
    centre(430, card["heading"], fonts(196), (255, 255, 255, 255))
    if card.get("sub"):
        centre(706, card["sub"], fonts(64), (225, 228, 235, 255))
    if card.get("footnote"):
        centre(1392, card["footnote"], fonts(34, light=True), (160, 165, 175, 255))
    return image.convert("RGB")


def render_cards(collection, plan, out_dir, fonts):
    """出全部章节卡：底图、已播层（第二章起）、每章的填充条与章节牌、片头标题卡。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    routes = collection["routes"]
    seconds = planned_seconds(plan)
    missing = [route["id"] for route in routes if route["id"] not in seconds]
    if missing:
        raise Mismatch("清单与计划对不上：routes 里的 %s 不是 plan 里的章——plan 不是这份"
                       "清单出的，先重跑 build_plan.py" % "、".join(missing))
    boxes = bar_geometry([seconds[route["id"]] for route in routes])
    colours = [hex_rgb(route["color"]) for route in routes]
    series = collection.get("series", "")

    cards = {"bar_base": save(bar_base(boxes, colours, series, fonts),
                              out_dir, "bar_base")}
    for index, (route, box, rgb) in enumerate(zip(routes, boxes, colours)):
        route_id = route["id"]
        if index:
            played = canvas()
            draw_bar(played, boxes[:index], colours[:index], LIT)
            cards["bar_cum_" + route_id] = save(
                played, out_dir, "bar_cum_%s" % route_id)
        fill = canvas()
        draw_bar(fill, [box], [rgb], LIT)
        cards["bar_fill_" + route_id] = save(
            fill, out_dir, "bar_fill_%s" % route_id)
        label = route.get("short", route["title"])
        cards["bar_chip_" + route_id] = save(
            bar_chip(index + 1, len(routes), label, rgb, fonts),
            out_dir, "bar_chip_%s" % route_id)
    card = collection.get("opening", {}).get("title_card")
    if card:
        cards["title_card"] = save(title_card(card, series, fonts),
                                   out_dir, "title_card")
    # lefts：每章填充条的左缘（画布像素），进度条关键帧以它为锚
    return {"cards": cards,
            "lefts": {route["id"]: box[0] for route, box in zip(routes, boxes)}}


def read_json(path, what):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InputError("%s读不了：%s（%s）" % (what, path, exc))


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(
        description="出合集的章节卡：进度条各层、章节牌与片头标题卡的全画布 PNG。")
    parser.add_argument("--list", type=Path, required=True, help="合集清单")
    parser.add_argument("--plan", type=Path, required=True, help="章节计划（不带卡的那一遍）")
    parser.add_argument("--out", type=Path, help="输出目录，默认 plan 旁的 assets/")
    parser.add_argument("--font", type=Path, help="粗体字体文件；回退环境变量 " + FONT_ENV)
    parser.add_argument("--font-light", type=Path,
                        help="细体字体文件；回退环境变量 " + FONT_LIGHT_ENV + "，再没有就用粗体")
    args = parser.parse_args(argv)

    try:
        collection = read_json(args.list, "合集清单")
        plan = read_json(args.plan, "章节计划")
        fonts = Fonts(*resolve_fonts(args.font, args.font_light))
    except InputError as exc:
        print(exc)
        return 2
    out = args.out if args.out is not None else args.plan.parent / "assets"
    try:
        cards = render_cards(collection, plan, out, fonts)["cards"]
    except Mismatch as exc:
        print(exc)
        return 1
    for name in sorted(cards):
        print("%s: %s" % (name, cards[name]["path"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
