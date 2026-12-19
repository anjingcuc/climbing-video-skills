#!/usr/bin/env python3
"""Build and validate the complete libtv prompt for a simple climbing cover."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

SIMPLE_TERMS = ("360×480", "醒目", "角落", "不遮挡", "简约", "安全绳")


def build_prompt(color: str, focus: str, subtitle: str, lead: str = "", series: str = "") -> str:
    parts = [
        f"设计一个竖屏3:4的小红书攀岩封面。描边突出攀岩者和正在攀爬的{color}线路岩点；保持源图人物动作、表情、岩点位置与大小，人物完整可见，照片不做旧、不去色、不加滤镜。",
        f"主文案“{focus}”必须逐字准确，可按语义自然拆成两行，是整图最大的文字；在360×480缩略图中仍醒目可读。",
        f"主文案颜色跟随{color}线路，配高对比描边；字体清晰，布局可轻微倾斜、错位、灵动俏皮，但不得潦草或牺牲辨识度。",
        "文案可围绕攀岩者组织，但不遮挡头部、手、脚、安全绳和主要岩点；空间冲突时移动文字，保持绳索连续可见。",
        f"线路信息“{subtitle}”逐字准确，放在角落，用足够大的字号和高对比颜色让人一眼看到，同时保持主文案的视觉主导。",
        "整体为简约风格，不加色带、徽章、序号、箭头、贴纸或多余装饰。所有文字使用规范简体中文字形，不增减、改写或漏字。输出3:4封面。",
    ]
    if lead:
        parts.insert(2, f"引导语“{lead}”放在主文案上方，字号明显更小，不争夺视觉焦点。")
    if series:
        parts.insert(-1, f"系列名“{series}”放在边缘干净处，字号小于线路信息。")
    return "".join(parts)


def validate_prompt(manifest: dict) -> list[str]:
    plate = manifest["plate"]
    if plate["origin"] == "photo":
        return []
    violations = []
    for field in ("canvas_url", "prompt"):
        if not plate.get(field):
            violations.append(f"plate.{field}: {plate['origin']}成图必须记录实际画布与完整提示词")
    prompt = plate.get("prompt", "")
    if not prompt:
        return violations
    for label, value in (("主文案", manifest["text"]["focus"]),
                         ("线路颜色", manifest["route"]["color"]),
                         ("线路信息", manifest["text"].get("subtitle", ""))):
        if value and value not in prompt:
            violations.append(f"plate.prompt: 缺少{label}「{value}」")
    if manifest["cover"]["layout"] == "libtv-simple-v1":
        for term in SIMPLE_TERMS:
            if term not in prompt:
                violations.append(f"plate.prompt: 简约风提示词缺少「{term}」")
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--color", required=True)
    parser.add_argument("--focus", required=True)
    parser.add_argument("--subtitle", required=True)
    parser.add_argument("--lead", default="")
    parser.add_argument("--series", default="")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    prompt = build_prompt(args.color, args.focus, args.subtitle, args.lead, args.series)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(prompt + "\n", encoding="utf-8")
    print(json.dumps({"prompt": prompt, "out": str(args.out) if args.out else None}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
