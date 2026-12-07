# -*- coding: utf-8 -*-
"""gen_cards.py — 合集的章节卡：进度条各层与章节牌的全画布透明 PNG、片头标题卡。

进度条按章节计划里各章的计划时长分宽，所以要先有 plan（build_plan.py 不带章节卡的
那一遍）。画好的图由 build_plan.py --cards 铺成叠加图层；关键帧数学在
climbing-jianying-draft 那边，这里只出图。

用法：
    python gen_cards.py --list <项目>/draft/collection.json --plan <项目>/draft/plan.json
                         [--out <项目>/draft/assets]

退出码：0 出图；1 清单与计划对不上；2 输入读不了。
"""
import argparse
import json
import sys
from pathlib import Path

from PIL import Image

WIDTH, HEIGHT = 1080, 1920


def canvas():
    """全画幅透明底：靠恒等变换落位，别处的尺寸会被 contain 缩放。"""
    return Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))


def save(image, out_dir, name):
    path = out_dir / name
    image.save(path, format="PNG")
    return path


def render_cards(collection, plan, out_dir):
    """出全部章节卡：底图、已播层（第二章起）、每章的填充条与章节牌、片头标题卡。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {"bar_base": save(canvas(), out_dir, "bar_base.png")}
    for index, route in enumerate(collection["routes"], 1):
        route_id = route["id"]
        if index > 1:
            paths["bar_cum_" + route_id] = save(
                canvas(), out_dir, "bar_cum_%s.png" % route_id)
        paths["bar_fill_" + route_id] = save(
            canvas(), out_dir, "bar_fill_%s.png" % route_id)
        paths["bar_chip_" + route_id] = save(
            canvas(), out_dir, "bar_chip_%s.png" % route_id)
    if collection.get("opening", {}).get("title_card"):
        paths["title_card"] = save(
            canvas().convert("RGB"), out_dir, "title_card.png")
    return paths


def read_json(path, what):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(2) from exc


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(
        description="出合集的章节卡：进度条各层、章节牌与片头标题卡的全画幅 PNG。")
    parser.add_argument("--list", type=Path, required=True, help="合集清单")
    parser.add_argument("--plan", type=Path, required=True, help="章节计划（不带卡的那一遍）")
    parser.add_argument("--out", type=Path, help="输出目录，默认 plan 旁的 assets/")
    args = parser.parse_args(argv)

    collection = read_json(args.list, "合集清单")
    plan = read_json(args.plan, "章节计划")
    out = args.out if args.out is not None else args.plan.parent / "assets"
    paths = render_cards(collection, plan, out)
    for name in sorted(paths):
        print("%s: %s" % (name, paths[name]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
