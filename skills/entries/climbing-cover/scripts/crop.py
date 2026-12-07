#!/usr/bin/env python3
"""取源：把一帧或一张照片预裁成 3:4 源图。

  python scripts/crop.py <帧或照片> --out <源图.png> [--center x,y] [--height <比例或像素>] [--width <像素>]

为什么要预裁：攀岩者在一帧 9:16 里只占几个百分点，整帧喂给图生图会被迫裁切、把人推到画面边缘，
所以源图必须先是 3:4。取帧用能力技能 climbing-media-prep 的 `frames`。

  --center  关注点在输入图里的位置（0–1，默认正中）：裁剪框尽量以它为中心
  --height  裁剪框的高：0–1 按输入图高的比例，大于 1 是像素；不给时取输入图里能放下的最大 3:4 框
  --width   裁剪后缩放到这个宽（等比）；不给就保留裁剪出来的像素

裁剪框永远是 3:4、整数像素、不越出输入图（贴边时夹回画幅）。stdout 是 JSON，其中的 crop
（输入图像素坐标 {x, y, w, h}）原样写进封面清单的 source.crop。

退出码：0 成功；2 输入错误（输入图读不到、参数越界）；4 缺 Pillow。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

EXIT_OK, EXIT_INPUT, EXIT_DEPENDENCY = 0, 2, 4


class InputError(Exception):
    """输入图读不到，或参数越界。"""


def crop_box(source_width: int, source_height: int, center, height) -> tuple:
    """3:4 裁剪框 (x, y, w, h)：框高是 4 的倍数、宽是 3 的倍数，最大不超过输入图能放下的。"""
    largest = min(source_height // 4, source_width // 3)
    if height is None:
        unit = largest
    else:
        pixels = round(height * source_height) if height <= 1 else round(height)
        unit = min(largest, max(1, pixels // 4))
    box_width, box_height = 3 * unit, 4 * unit
    x = min(max(0, round(center[0] * source_width - box_width / 2)), source_width - box_width)
    y = min(max(0, round(center[1] * source_height - box_height / 2)), source_height - box_height)
    return x, y, box_width, box_height


def parse_center(text: str) -> tuple:
    parts = text.split(",")
    if len(parts) != 2:
        raise InputError(f"--center 写成 x,y（各是 0–1 的比例），现在是「{text}」")
    try:
        values = (float(parts[0]), float(parts[1]))
    except ValueError as error:
        raise InputError(f"--center 写成 x,y（各是 0–1 的比例），现在是「{text}」") from error
    if not all(0 <= value <= 1 for value in values):
        raise InputError(f"--center 的两个值都要在 0–1 之间，现在是「{text}」")
    return values


def parse_height(text: str) -> float:
    try:
        value = float(text)
    except ValueError as error:
        raise InputError(f"--height 是输入图高的比例（0–1）或像素（>1），现在是「{text}」") from error
    if value <= 0:
        raise InputError(f"--height 必须大于 0，现在是「{text}」")
    return value


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="把一帧或一张照片预裁成 3:4 源图。")
    parser.add_argument("source", type=Path, help="取帧得到的帧，或用户的照片")
    parser.add_argument("--out", type=Path, required=True, help="源图（3:4）；按后缀决定格式")
    parser.add_argument("--center", default="0.5,0.5", help="关注点在输入图里的位置 x,y（0–1）")
    parser.add_argument("--height", help="裁剪框的高：0–1 按输入图高的比例，>1 是像素")
    parser.add_argument("--width", type=int, help="裁剪后缩放到这个宽（等比）")
    args = parser.parse_args(argv)
    try:
        try:
            from PIL import Image  # noqa: F401
        except ImportError:
            print("crop.py: 需要 Pillow（pip install Pillow）", file=sys.stderr)
            return EXIT_DEPENDENCY
        if args.width is not None and args.width <= 0:
            raise InputError(f"--width 必须大于 0，现在是 {args.width}")
        center = parse_center(args.center)
        height = parse_height(args.height) if args.height is not None else None
        try:
            from PIL import Image, ImageOps

            with Image.open(args.source) as image:
                # 手机照片的方向记在 EXIF 里：先按它转正，裁剪框才是看到的画面
                frame = ImageOps.exif_transpose(image).convert("RGB")
        except OSError as error:
            raise InputError(f"读不到输入图 {args.source}：{error}") from error
        box = crop_box(frame.width, frame.height, center, height)
        result = frame.crop((box[0], box[1], box[0] + box[2], box[1] + box[3]))
        if args.width is not None:
            result = result.resize((args.width, round(args.width * 4 / 3)), Image.Resampling.LANCZOS)
        out = args.out if args.out.suffix else args.out.with_suffix(".png")
        out.parent.mkdir(parents=True, exist_ok=True)
        result.save(out)
    except InputError as error:
        print(f"crop.py: {error}", file=sys.stderr)
        return EXIT_INPUT
    print(json.dumps({
        "file": str(out), "width": result.width, "height": result.height,
        "crop": {"x": box[0], "y": box[1], "w": box[2], "h": box[3]},
        "source_width": frame.width, "source_height": frame.height,
    }, ensure_ascii=False))
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
