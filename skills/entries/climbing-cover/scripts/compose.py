#!/usr/bin/env python3
"""本地排版：底图 + 封面文字 → 3:4 成图与排版报告（简洁风 simple-v1）。

  python scripts/compose.py --plate <底图> --out <成图.png> --focus <焦点词>
      [--lead <引导语>] [--subtitle <副标题>] [--series <系列名>]
      [--accent <线路色>] [--title-y <0–1>] [--width <像素>] [--font <字体文件>]

为什么本地排：图生图模型对汉字字形遵守得好，对标点遵守得差（问号、感叹号常被画成逗号或斜杠），
所以模型只出不含文字的底图，文字由这里逐字画上去——字形、标点、位置都确定可验。

产物：
  <成图>.png           3:4；输出宽默认 2448（4K 的 3:4），高 = 宽 × 4/3
  <成图>.layout.json   每段文字的角色、原文、字号、颜色与墨迹外接框 bbox=[x0,y0,x1,y1]（含描边）

版式（references/design-system.md 的简洁风）：
  焦点词   画面里唯一超大的字；线路色，白细描边 + 浅色柔和底衬；宽度约占画面 86%（最长 88%），字号上限 30% 画面宽。
           白、灰这类又亮又不饱和的线路色改用深色字，否则在浅色岩壁上看不清。
  引导语   焦点词上方一行，白色、深描边，字号是焦点词的 0.42。
  标题块   引导语 + 焦点词，水平居中；顶部落在 --title-y × 画面高（默认 0.06，画面上方的留白处），
           伸进副标题或系列名时自动上移。
  副标题   底部小字，居中，白字深描边，不加色带。
  系列名   右下角很小的一行，深灰、白细描边。
  安全边距 左右各 5% 画面宽、上下各 3% 画面高；文字连同描边、投影不出界，出界即报错不出图。

字体：--font 指定；不给时依次找系统字体目录里的 Noto Sans SC（可变字体取 Black 字重）、
微软雅黑粗体、黑体，以及 macOS / Linux 上常见的中文字体。任何一段文字里有字体画不出的字
（会被画成方框）都直接报错，不出图。

底图必须是 3:4；不是的话先用 scripts/crop.py 预裁。
退出码：0 成功；2 输入错误（底图读不到或不是 3:4、文字为空或带换行、颜色或参数不对、文字放不下）；
3 排版失败（找不到字体、字体缺字）；4 缺 Pillow。结果以 JSON 写到 stdout。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

LAYOUT = "simple-v1"
RATIO, RATIO_TOLERANCE = 3 / 4, 0.01
DEFAULT_WIDTH, MIN_WIDTH = 2448, 100
SAFE_X, SAFE_Y = 0.05, 0.03           # 安全边距：画面宽、画面高的比例
FOCUS_WIDTH_TARGET, FOCUS_WIDTH_MAX, FOCUS_SIZE_MAX = 0.86, 0.88, 0.30  # 上限 88%：留在 90% 的安全宽度内
LEAD_RATIO, TEXT_WIDTH_MAX = 0.42, 0.90
LEAD_GAP, SUBTITLE_GAP = 0.025, 0.02  # 画面宽的比例
SUBTITLE_SIZE, SERIES_SIZE = 0.052, 0.034
BOTTOM, EDGE = 0.04, 0.06             # 底部文字离底边（画面高）、系列名离右边（画面宽）
TITLE_Y_DEFAULT = 0.06
LIGHT_LUMINANCE, LIGHT_SATURATION, WHITE_LUMINANCE = 0.55, 0.25, 0.85
ROUTE_COLORS = {
    "黄": "FFC61A", "橙": "FF7A1A", "红": "E8332A", "粉": "F26BA8", "紫": "7B4FD6",
    "蓝": "1F6FE0", "绿": "7CE24F", "黑": "111111", "白": "FFFFFF", "灰": "9AA3AB",
}
PAPER, INK, DARK_INK, SERIES_INK = (255, 255, 255), (20, 20, 20), (31, 42, 68), (58, 58, 58)
ROLES = ("lead", "focus", "subtitle", "series")  # 画面阅读顺序
LEAD_STROKE, FOCUS_STROKE, SUBTITLE_STROKE, SERIES_STROKE = 0.010, 0.008, 0.008, 0.004
BACKING_PAD, BACKING_BLUR, BACKING_ALPHA = 0.035, 0.02, 120
SHADOW_ALPHA, SHADOW_BLUR, SHADOW_OFFSET = 170, 0.012, 0.008
MIN_SIZE = 12
EXIT_OK, EXIT_INPUT, EXIT_FAILED, EXIT_DEPENDENCY = 0, 2, 3, 4


class InputError(Exception):
    """底图、文字或参数不对。"""


class LayoutError(Exception):
    """字体找不到，或画不出要画的字。"""


class DependencyError(Exception):
    """缺 Pillow。"""


@dataclass
class Line:
    role: str
    text: str
    size: int
    fill: tuple
    stroke_fill: tuple
    stroke: int
    shadow: bool
    font: object = None
    xy: tuple = (0, 0)
    bbox: list = field(default_factory=list)


def hex6(rgb: tuple) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb)


def parse_rgb(text: str) -> tuple:
    """线路色：色名（黄/红色/#RRGGBB/RRGGBB）。色名表见 references/design-system.md。"""
    name = text.strip()
    if len(name) > 1 and name.endswith("色"):
        name = name[:-1]
    value = ROUTE_COLORS.get(name)
    if value is None:
        value = name.lstrip("#")
        if not re.fullmatch(r"[0-9A-Fa-f]{6}", value):
            raise InputError(f"认不出线路色「{text}」：--accent 用色名（{'/'.join(ROUTE_COLORS)}）或 #RRGGBB")
    return tuple(int(value[index:index + 2], 16) for index in (0, 2, 4))


def luminance(rgb: tuple) -> float:
    red, green, blue = (channel / 255 for channel in rgb)
    return 0.299 * red + 0.587 * green + 0.114 * blue


def needs_dark_ink(rgb: tuple) -> bool:
    """又亮又不饱和的线路色（白、灰）：字本身压不住浅色岩壁，改用深色字。"""
    high, low = max(rgb), min(rgb)
    saturation = 0 if high == 0 else (high - low) / high
    light = luminance(rgb)
    return light >= WHITE_LUMINANCE or (light >= LIGHT_LUMINANCE and saturation <= LIGHT_SATURATION)


def font_candidates():
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
    if windir:
        fonts = Path(windir) / "Fonts"
        for name in ("NotoSansSC-VF.ttf", "msyhbd.ttc", "msyh.ttc", "simhei.ttf"):
            yield fonts / name
    for path in (
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Black.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    ):
        yield Path(path)


def missing_glyphs(font_path: Path, text: str) -> list[str]:
    """字体画不出的字：渲染出来是空的，或与 .notdef（缺字符的方框）一模一样。"""
    from PIL import ImageFont

    font = ImageFont.truetype(str(font_path), 64)
    try:
        notdef = bytes(font.getmask("\u0378"))  # 未分配的码位：字体只能拿 .notdef 来画
    except OSError:
        return []
    missing = []
    for char in sorted(set(text)):
        if char.isspace():
            continue
        mask = bytes(font.getmask(char))
        if not mask or (notdef and mask == notdef):
            missing.append(char)
    return missing


def resolve_font(explicit: Path | None, text: str) -> Path:
    from PIL import ImageFont

    if explicit is not None:
        if not explicit.is_file():
            raise LayoutError(f"找不到字体文件 {explicit}")
        missing = missing_glyphs(explicit, text)
        if missing:
            raise LayoutError(f"字体 {explicit.name} 画不出「{''.join(missing)}」（会变成方框）：换一个带中文字形的 --font")
        return explicit
    rejected = []
    for candidate in font_candidates():
        if not candidate.is_file():
            continue
        try:
            missing = missing_glyphs(candidate, text)
        except OSError:
            continue
        if not missing:
            return candidate
        rejected.append(f"{candidate.name} 缺「{''.join(missing)}」")
    detail = "；".join(rejected) if rejected else "系统字体目录里没找到中文字体"
    raise LayoutError(f"找不到能画出全部文字的字体（{detail}）：用 --font 指定一个")


def load_font(font_path: Path, size: int, weight: str):
    from PIL import ImageFont

    font = ImageFont.truetype(str(font_path), size)
    try:
        names = {name.decode("ascii", "replace") if isinstance(name, bytes) else name for name in font.get_variation_names()}
    except OSError:         # 不是可变字体：只有一档字重
        return font
    for name in (weight, "Bold", "Regular"):
        if name in names:
            font.set_variation_by_name(name)
            break
    return font


def safe_bounds(width: int, height: int) -> tuple:
    return SAFE_X * width - 1, SAFE_Y * height - 1, (1 - SAFE_X) * width + 1, (1 - SAFE_Y) * height + 1


def compose(plate: Path, out: Path, texts: dict, accent, title_y: float, width: int, font: Path | None):
    """在底图上排版并写出成图；返回 (各段文字, 实际使用的字体文件)。"""
    from PIL import Image, ImageDraw, ImageFilter

    height = round(width * 4 / 3)
    try:
        base = Image.open(plate).convert("RGB")
    except OSError as error:
        raise InputError(f"读不到底图 {plate}：{error}") from error
    if abs(base.width / base.height - RATIO) > RATIO_TOLERANCE:
        raise InputError(f"底图是 {base.width}×{base.height}，不是 3:4：先用 scripts/crop.py 预裁成 3:4 再排版")
    if base.size != (width, height):
        base = base.resize((width, height), Image.Resampling.LANCZOS)
    base = base.convert("RGBA")
    draw = ImageDraw.Draw(base)

    everything = "".join(texts.values())
    font_path = resolve_font(font, everything)

    def stroke(ratio: float) -> int:
        return max(1, round(ratio * width))

    def fitted(target: float, max_width: float, text: str, weight: str, sw: int):
        """从 target 起试字号，宽了就按比例缩，直到墨迹宽度不超过 max_width。"""
        size = max(MIN_SIZE, round(target))
        while True:
            font = load_font(font_path, size, weight)
            x0, _, x1, _ = draw.textbbox((0, 0), text, font=font, stroke_width=sw)
            ink_width = x1 - x0
            if ink_width <= max_width or size <= MIN_SIZE:
                return font, size, ink_width
            size = max(MIN_SIZE, min(size - 1, int(size * max_width / ink_width)))

    def place(line: Line, center_x=None, right=None, top=None, bottom=None) -> None:
        x0, y0, x1, y1 = draw.textbbox((0, 0), line.text, font=line.font, stroke_width=line.stroke)
        if center_x is not None:
            x = round(center_x - (x0 + x1) / 2)
        else:
            x = round(right - x1)
        y = round(top - y0) if top is not None else round(bottom - y1)
        line.xy = (x, y)
        line.bbox = list(draw.textbbox((x, y), line.text, font=line.font, stroke_width=line.stroke))

    lines: list[Line] = []
    focus_rgb = DARK_INK if accent is not None and needs_dark_ink(accent) else accent
    lead_stroke, focus_stroke, subtitle_stroke, series_stroke = (stroke(ratio) for ratio in (LEAD_STROKE, FOCUS_STROKE, SUBTITLE_STROKE, SERIES_STROKE))

    # 焦点词：先按字号上限量一次，不够 86% 画面宽就放大，超出上限宽度再缩
    target = FOCUS_SIZE_MAX * width
    font = load_font(font_path, max(MIN_SIZE, round(target)), "Black")
    x0, _, x1, _ = draw.textbbox((0, 0), texts["focus"], font=font, stroke_width=focus_stroke)
    if x1 - x0 < FOCUS_WIDTH_TARGET * width and x1 > x0:
        target = min(target, target * FOCUS_WIDTH_TARGET * width / (x1 - x0))
    font, focus_size, _ = fitted(target, FOCUS_WIDTH_MAX * width, texts["focus"], "Black", focus_stroke)
    lines.append(Line("focus", texts["focus"], focus_size, focus_rgb or PAPER, INK if accent is None else PAPER, focus_stroke, True, font))

    if "lead" in texts:
        font, size, _ = fitted(LEAD_RATIO * focus_size, TEXT_WIDTH_MAX * width, texts["lead"], "Black", lead_stroke)
        lines.append(Line("lead", texts["lead"], size, PAPER, INK, lead_stroke, True, font))

    if "subtitle" in texts:
        font, size, _ = fitted(SUBTITLE_SIZE * width, TEXT_WIDTH_MAX * width, texts["subtitle"], "Bold", subtitle_stroke)
        lines.append(Line("subtitle", texts["subtitle"], size, PAPER, INK, subtitle_stroke, True, font))

    if "series" in texts:
        font, size, _ = fitted(SERIES_SIZE * width, TEXT_WIDTH_MAX * width, texts["series"], "Bold", series_stroke)
        lines.append(Line("series", texts["series"], size, SERIES_INK, PAPER, series_stroke, False, font))

    by_role = {line.role: line for line in lines}
    # 底部：先放系列名（右下角），副标题落在它上方
    floor = (1 - BOTTOM) * height
    if "series" in by_role:
        place(by_role["series"], right=(1 - EDGE) * width, bottom=floor)
        floor = min(floor, by_role["series"].bbox[1] - SUBTITLE_GAP * width)
    if "subtitle" in by_role:
        place(by_role["subtitle"], center_x=width / 2, bottom=floor)
        floor = min(floor, by_role["subtitle"].bbox[1] - SUBTITLE_GAP * width)
    # 标题块：引导语在上、焦点词在下；伸进底部文字就上移
    lead = by_role.get("lead")
    focus = by_role["focus"]
    lead_height = 0
    if lead is not None:
        lead_height = (draw.textbbox((0, 0), lead.text, font=lead.font, stroke_width=lead.stroke)[3]
                       - draw.textbbox((0, 0), lead.text, font=lead.font, stroke_width=lead.stroke)[1]) + LEAD_GAP * width
    focus_height = draw.textbbox((0, 0), focus.text, font=focus.font, stroke_width=focus.stroke)[3] - draw.textbbox((0, 0), focus.text, font=focus.font, stroke_width=focus.stroke)[1]
    top = min(title_y * height, floor - LEAD_GAP * width - lead_height - focus_height)
    top = max(top, SAFE_Y * height)
    if lead is not None:
        place(lead, center_x=width / 2, top=top)
        top = lead.bbox[3] + LEAD_GAP * width
    place(focus, center_x=width / 2, top=top)

    left, upper, right, lower = safe_bounds(width, height)
    stray = [line.role for line in lines if line.bbox[0] < left or line.bbox[1] < upper or line.bbox[2] > right or line.bbox[3] > lower]
    if stray:
        raise InputError(f"文字放不进安全边距（{'、'.join(stray)}）：缩短文案，或用 --title-y 挪到留白处")

    if accent is not None:
        x0, y0, x1, y1 = focus.bbox
        pad = BACKING_PAD * width
        backing = Image.new("RGBA", base.size, (0, 0, 0, 0))
        ImageDraw.Draw(backing).rounded_rectangle(
            [x0 - pad, y0 - pad * 0.6, x1 + pad, y1 + pad * 0.6], radius=pad * 0.5, fill=PAPER + (BACKING_ALPHA,))
        base.alpha_composite(backing.filter(ImageFilter.GaussianBlur(BACKING_BLUR * width)))
    shadow = Image.new("RGBA", base.size, (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    for line in lines:
        if line.shadow:
            shadow_draw.text(line.xy, line.text, font=line.font, fill=(0, 0, 0, SHADOW_ALPHA), stroke_width=line.stroke, stroke_fill=(0, 0, 0, SHADOW_ALPHA))
    base.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(SHADOW_BLUR * width)), dest=(0, round(SHADOW_OFFSET * width)))
    for line in lines:
        ImageDraw.Draw(base).text(line.xy, line.text, font=line.font, fill=line.fill, stroke_width=line.stroke, stroke_fill=line.stroke_fill)

    out.parent.mkdir(parents=True, exist_ok=True)
    base.convert("RGB").save(out)
    return lines, font_path


def report(lines: list[Line], font: Path, accent, title_y: float, width: int, height: int, out: Path) -> Path:
    """排版报告：各段文字按画面阅读顺序（引导语 → 焦点词 → 副标题 → 系列名）。"""
    runs = [
        {"role": line.role, "text": line.text, "size": line.size, "fill": hex6(line.fill), "stroke": hex6(line.stroke_fill),
         "bbox": [int(value) for value in line.bbox]}
        for line in sorted(lines, key=lambda line: ROLES.index(line.role))
    ]
    path = out.with_suffix(".layout.json")
    path.write_text(
        json.dumps(
            {
                "layout": LAYOUT,
                "canvas": {"width": width, "height": height},
                "font": str(font),
                "accent": hex6(accent) if accent is not None else None,
                "title_y": title_y,
                "runs": runs,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return path


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="本地排版：底图 + 封面文字 → 3:4 成图与排版报告。")
    root.add_argument("--plate", type=Path, required=True, help="不含文字的底图（3:4）")
    root.add_argument("--out", type=Path, required=True, help="成图 PNG；排版报告写在同名 .layout.json")
    root.add_argument("--focus", required=True, help="焦点词：唯一超大的那行字（关键技术动作）")
    root.add_argument("--lead", help="引导语：焦点词上方一行")
    root.add_argument("--subtitle", help="副标题：底部小字")
    root.add_argument("--series", help="系列名：右下角很小的一行")
    root.add_argument("--accent", help="线路色：色名或 #RRGGBB；不给则焦点词用白字深描边")
    root.add_argument("--title-y", type=float, default=TITLE_Y_DEFAULT, help="标题块顶部的位置，画面高的比例（0–1）")
    root.add_argument("--width", type=int, default=DEFAULT_WIDTH, help=f"输出宽（像素）；默认 {DEFAULT_WIDTH}")
    root.add_argument("--font", type=Path, help="字体文件；不给时自动找系统中文字体")
    return root


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = parser().parse_args(argv)
    try:
        try:
            from PIL import Image  # noqa: F401
        except ImportError as error:
            raise DependencyError("排版需要 Pillow（pip install Pillow）") from error
        texts = {}
        for role in ("lead", "focus", "subtitle", "series"):
            value = getattr(args, role)
            if value is None:
                continue
            if not value.strip():
                raise InputError(f"--{role} 不能是空白")
            if "\n" in value or "\r" in value:
                raise InputError(f"--{role} 只能是一行（版式里每段文字各占一行）：{value!r}")
            texts[role] = value
        if not MIN_WIDTH <= args.width <= 16384:
            raise InputError(f"--width 要在 {MIN_WIDTH}–16384 之间，现在是 {args.width}")
        if not 0 <= args.title_y <= 1:
            raise InputError(f"--title-y 是画面高的比例，要在 0–1 之间，现在是 {args.title_y}")
        accent = parse_rgb(args.accent) if args.accent is not None else None
        out = args.out if args.out.suffix.lower() == ".png" else args.out.with_suffix(".png")
        lines, font_path = compose(args.plate, out, texts, accent, args.title_y, args.width, args.font)
        height = round(args.width * 4 / 3)
        layout_report = report(lines, font_path, accent, args.title_y, args.width, height, out)
    except InputError as error:
        print(f"compose.py: {error}", file=sys.stderr)
        return EXIT_INPUT
    except LayoutError as error:
        print(f"compose.py: {error}", file=sys.stderr)
        return EXIT_FAILED
    except DependencyError as error:
        print(f"compose.py: {error}", file=sys.stderr)
        return EXIT_DEPENDENCY
    height = round(args.width * 4 / 3)
    print(json.dumps({"ok": True, "cover": {"file": str(out), "width": args.width, "height": height},
                      "layout": LAYOUT, "report": str(layout_report)}, ensure_ascii=False))
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
