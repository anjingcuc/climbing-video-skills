# -*- coding: utf-8 -*-
"""Still products of the read-line capability: the route card and the progress badges.

Both read the climbing-grip-contact holds/reveal contracts, the empty-wall frame
holds.json was made from and one climbing-media-prep media description. Both
draw their number badges with ``readline.draw_badge``, the badge of the
read-line video, and clamp badge tops below the reserved band a caller asks
for with ``--reserved-top`` (the collection passes its progress-bar band).
Badges show the reveal's contact order unless ``--numbering`` gives the
climbing-hold-map numbering, whose line numbers they show instead (``--label``
picks which); the reveal ``order`` is recorded either way.

  route-card       one 1080x1920 PNG (grey wall; pixels/bbox in source colour,
                   region/center as fixed outlines only; every event badged) + route_card.json
  progress-badges  one fully transparent 1080x1920 PNG per reveal event holding
                   only that event's badge + progress_badges.json

Validation precedes any output; a rejected command leaves nothing behind.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

import cv2
import numpy as np

import readline


CANVAS = (1080, 1920)  # the collection canvas = the read-line video's --width 1080 on a 9:16 frame
ROUTE_CARD_SCHEMA = "climbing_route_card_v1"
PROGRESS_BADGES_SCHEMA = "climbing_progress_badges_v1"
# No reserved band of its own: this capability has nothing at the top of the canvas, so badges sit
# beside their holds. A caller with its own band (the collection: progress bar + chapter chip, 110 px)
# passes --reserved-top.
DEFAULT_RESERVED_TOP = 0
SETTLED_DT = 1.0  # after the 0.55 s expanding ring: colour + highlight + outline + badge
PNG_OPTIONS = [cv2.IMWRITE_PNG_COMPRESSION, 6]
BADGE_HEIGHT = 22  # readline.draw_badge paints a 34x22 badge
BADGE_WIDTH = 34


def read_png(path):
    """Decode a PNG through its bytes so non-ASCII project paths work on Windows."""
    image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("空墙帧不是可解码的 PNG: %s" % path)
    return image


def encode_png(image):
    ok, encoded = cv2.imencode(".png", image, PNG_OPTIONS)
    if not ok:
        raise RuntimeError("PNG 编码失败")
    return encoded.tobytes()


def image_description(path, data, size):
    return {"path": str(path.resolve()), "sha256": hashlib.sha256(data).hexdigest(),
            "width": int(size[0]), "height": int(size[1])}


def input_description(path):
    path = Path(path)
    return {"path": str(path.resolve()), "sha256": readline.sha256_file(path)}


def size_of(image):
    """(width, height) of a decoded frame."""
    return (int(image.shape[1]), int(image.shape[0]))


def hashed_name(stem, data):
    """File name with the content hash: the draft caches images by path."""
    return "%s_%s.png" % (stem, hashlib.sha256(data).hexdigest()[:8])


def publish(out_dir, images, manifest_name, document):
    """Write every output through a temporary file, manifest last, then swap them in."""
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = (json.dumps(document, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
    staged = []
    try:
        for name, data in list(images) + [(manifest_name, manifest)]:
            temporary = out_dir / (".%s.%s.tmp" % (name, os.getpid()))
            temporary.write_bytes(data)
            staged.append((temporary, out_dir / name))
        for temporary, final in staged:
            os.replace(temporary, final)
    finally:
        for temporary, _ in staged:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass


def load_inputs(args):
    """Gate every input against its contract and against the others before any output.

    Returns (media, hold_map, events, frame BGR, frame bytes, numbering); the
    events are reveal.events, in reveal order, frame bytes are what was decoded
    and numbering is None or what ``load_numbering`` checked.
    """
    for label, path in (("holds", args.holds), ("reveal", args.reveal), ("媒体描述", args.media)):
        if not path.is_file():
            raise ValueError("%s文件不存在: %s" % (label, path))
    if not args.frame.is_file():
        raise ValueError("空墙帧不存在: %s" % args.frame)
    if not 0 <= args.reserved_top <= CANVAS[1] - BADGE_HEIGHT - 4:
        raise ValueError("--reserved-top 必须在 0..%d 之间：序号牌高 %d px，画布底部留 4 px" % (
            CANVAS[1] - BADGE_HEIGHT - 4, BADGE_HEIGHT))
    media = readline.load_json(args.media)
    holds = readline.load_json(args.holds)
    reveal = readline.load_json(args.reveal)
    if reveal.get("schema") == "climbing_reveal_v1":
        raise ValueError("legacy climbing_reveal_v1 只能作为旧证据保留，不能生成新图卡或进度牌；"
                         "请用已复核真实攀爬区间生成 climbing_reveal_v2")
    if reveal.get("schema") != "climbing_reveal_v2":
        raise ValueError("reveal 不是 climbing_reveal_v2")
    readline.validate_contract(media, "climbing-media-prep", "media_description.schema.json", "媒体描述")
    readline.validate_contract(holds, "climbing-grip-contact", "holds.schema.json", "holds")
    readline.validate_contract(reveal, "climbing-grip-contact", "reveal.schema.json", "reveal")
    # The whole media is the window, so the read-line gates apply unchanged:
    # holds/reveal/media share one display size, the reveal set is non-empty,
    # every event sits in it and order runs 1..n by first contact.
    _, hold_map, events = readline.validate_reveal(
        holds, reveal, media, 0.0, float(media["duration"]), CANVAS[0])
    for event in events:
        hold = hold_map[int(event["hold_id"])]
        if event["geometry_type"] != hold["outline_source"]:
            raise ValueError("reveal 事件 hold_id=%s 的 geometry_type 与 holds 不一致" % event["hold_id"])
        for field in ("x", "y", "bbox"):
            if event[field] != hold[field]:
                raise ValueError("reveal 事件 hold_id=%s 的 %s 与 holds 确认几何不一致；"
                                 "不得用腕踝位置替代确认中心" % (event["hold_id"], field))
        if event["geometry_type"] == "center":
            for field in ("center_radius", "center_radius_source"):
                if event[field] != hold[field]:
                    raise ValueError("reveal 事件 hold_id=%s 的 %s 与 holds 不一致" % (event["hold_id"], field))
    if reveal["media"] != media or reveal["identity"]["media_sha256"] != media["sha256"]:
        raise ValueError("reveal 的媒体身份与输入媒体描述不一致：用同一份媒体描述重出 reveal、图卡与进度牌")
    if reveal["identity"]["holds_sha256"] != readline.sha256_file(args.holds):
        raise ValueError("reveal 的 holds_sha256 与当前 holds.json 不一致：旧 reveal 已失效")
    numbering = load_numbering(args, media, events)
    frame = read_png(args.frame)
    frame_size = size_of(frame)
    media_size = (int(media["width"]), int(media["height"]))
    if frame_size != media_size:
        raise ValueError("空墙帧尺寸 %dx%d 与媒体显示尺寸 %dx%d 不一致" % (frame_size + media_size))
    frame_bytes = args.frame.read_bytes()
    frame_sha256 = hashlib.sha256(frame_bytes).hexdigest()
    if frame_sha256 != holds["source"]["image_sha256"]:
        raise ValueError(
            "空墙帧不是 holds.json 的分析帧：sha256 %s… 与 holds.source.image_sha256 %s… 不同"
            "（holds 记录的帧：%s）" % (frame_sha256[:12], str(holds["source"]["image_sha256"])[:12],
                                    holds["source"]["image"]))
    height = int(round(frame_size[1] * CANVAS[0] / frame_size[0]))
    if height % 2:
        height += 1
    if height != CANVAS[1]:
        raise ValueError("空墙帧画幅 %dx%d 按读线宽度 %d 缩放得 %dx%d，不是画布 %dx%d；"
                         "本命令只处理 9:16 竖屏帧"
                         % (frame_size + (CANVAS[0],) + (CANVAS[0], height) + CANVAS))
    return media, hold_map, events, frame, frame_bytes, numbering


def load_numbering(args, media, events):
    """``--numbering``: the climbing-hold-map numbering, gated before any output.

    None without the option. With it the document passes the producer schema,
    its image_size is the media display size and every reveal hold has an
    entry. The result carries the manifest record (path, sha256, label mode)
    and per hold the label its badge shows and its line number.
    """
    if args.numbering is None:
        return None
    if not args.numbering.is_file():
        raise ValueError("沿线编号文件不存在: %s" % args.numbering)
    numbering = readline.load_json(args.numbering)
    readline.validate_contract(numbering, "climbing-hold-map", "numbering.schema.json", "沿线编号")
    size = [int(value) for value in numbering["image_size"]]
    media_size = [int(media["width"]), int(media["height"])]
    if size != media_size:
        raise ValueError("沿线编号 image_size %dx%d 与媒体显示尺寸 %dx%d 不一致"
                         % (tuple(size) + tuple(media_size)))
    label_by_hold = {int(entry["hold_id"]): str(entry["label"]) for entry in numbering["entries"]}
    line_by_hold = {int(entry["hold_id"]): int(entry["line_no"]) for entry in numbering["entries"]}
    missing = sorted({int(event["hold_id"]) for event in events} - set(label_by_hold))
    if missing:
        raise ValueError("沿线编号里没有这些 reveal 岩点: %s" % missing)
    return {"mode": args.label,
            "record": {"path": str(args.numbering.resolve()),
                       "sha256": hashlib.sha256(args.numbering.read_bytes()).hexdigest(),
                       "label": args.label},
            "label_by_hold": label_by_hold, "line_by_hold": line_by_hold}


def badge_label(event, numbering):
    """(label the badge shows, line number or None) for one reveal event.

    With a numbering in line mode it is the hold's line number; otherwise the
    contact order's two digits, which is what the badge shows without a
    numbering and what ``--label contact`` keeps.
    """
    order = int(event["order"])
    if numbering is None or numbering["mode"] == "contact":
        return "%02d" % order, None
    hold_id = int(event["hold_id"])
    return numbering["label_by_hold"][hold_id], numbering["line_by_hold"][hold_id]


def canvas_rows(hold_map, events, frame_size, reserved_top, numbering=None):
    """Per reveal event, in reveal order: its hold asset, badge rect in canvas px
    and the contact dict ``highlight`` reads: ``contact_order`` is the reveal's
    own order, ``label`` is what the badge shows."""
    rows = []
    for event in events:
        asset = readline.hold_asset(hold_map[int(event["hold_id"])], frame_size, CANVAS)
        badge = readline.sequence_label_rect(asset, CANVAS, reserved_top)
        label, line_no = badge_label(event, numbering)
        rows.append({"event": event, "asset": asset, "bbox": list(asset["bbox"]),
                     "badge": list(badge),
                     "contact": {"hold_id": int(event["hold_id"]),
                                  "contact_order": int(event["order"]),
                                  "label": label, "line_no": line_no}})
    return rows


def render_route_card(frame, rows, reserved_top):
    """The settled look of the read-line video's last frame, on the empty wall."""
    source = cv2.resize(frame, CANVAS, interpolation=cv2.INTER_AREA)
    card = readline.grey_base(source, readline.grey_lut())
    for row in sorted(rows, key=lambda row: int(row["event"]["hold_id"])):
        readline.restore_colour(card, source, row["asset"])
    for row in rows:
        readline.highlight(card, source, row["asset"], row["contact"], SETTLED_DT, CANVAS, reserved_top)
    return card


def holds_in_reserved(rows, reserved_top):
    """Events whose hold box or badge meets the top band [0, reserved_top)."""
    report = []
    for row in rows:
        parts = [name for name, rect in (("bbox", row["bbox"]), ("badge", row["badge"]))
                 if rect[1] < reserved_top]
        if parts:
            report.append({"hold_id": int(row["event"]["hold_id"]),
                           "order": int(row["event"]["order"]), "parts": parts})
    return report


def warn_reserved(manifest, reserved_top):
    if manifest["holds_in_reserved"]:
        print("readline_still: 警告: %d 个岩点落在顶部保留区 %d px 内: %s" % (
            len(manifest["holds_in_reserved"]), reserved_top,
            ", ".join("%d(%s)" % (item["hold_id"], "+".join(item["parts"]))
                      for item in manifest["holds_in_reserved"])), file=sys.stderr)


def route_card(args):
    media, hold_map, events, frame, frame_bytes, numbering = load_inputs(args)
    reserved_top = args.reserved_top
    rows = canvas_rows(hold_map, events, size_of(frame), reserved_top, numbering)
    data = encode_png(render_route_card(frame, rows, reserved_top))
    name = hashed_name("route_card", data)
    manifest = {
        "schema": ROUTE_CARD_SCHEMA,
        "card": image_description(args.out_dir / name, data, CANVAS),
        "source_frame": image_description(args.frame, frame_bytes, size_of(frame)),
        "reveal": input_description(args.reveal),
        "holds": input_description(args.holds),
        "media": media,
        "events": [{"order": int(row["event"]["order"]), "hold_id": int(row["event"]["hold_id"]),
                    "phase_id": row["event"]["phase_id"],
                    "contact_source": row["event"]["contact_source"],
                    "hold_source": row["event"]["hold_source"],
                    "geometry_type": row["event"]["geometry_type"],
                    **({"center": list(row["asset"]["center"]),
                        "center_radius": row["asset"]["center_radius"],
                        "center_radius_source": row["event"]["center_radius_source"]}
                       if row["event"]["geometry_type"] == "center" else {}),
                    "bbox": row["bbox"], "badge": row["badge"],
                    "label": row["contact"]["label"], "line_no": row["contact"]["line_no"]}
                   for row in rows],
        "reserved_top": reserved_top,
        "holds_in_reserved": holds_in_reserved(rows, reserved_top),
        "numbering": numbering["record"] if numbering is not None else None,
    }
    readline.validate_contract(manifest, "climbing-explain-render", "route_card.schema.json", "线路图卡")
    publish(args.out_dir, [(name, data)], "route_card.json", manifest)
    warn_reserved(manifest, reserved_top)
    return manifest


def badge_overlay(row):
    """A fully transparent canvas holding only this event's badge where the card has it.

    draw_badge changes nothing outside its rect, so the badge is pasted from a
    rect-sized tile with full alpha; everything else stays at zero. The badge
    shows the same label as the card's.
    """
    x0, y0, x1, y1 = row["badge"]
    tile = np.zeros((y1 - y0 + 1, x1 - x0 + 1, 3), dtype=np.uint8)
    readline.draw_badge(tile, (0, 0, BADGE_WIDTH, BADGE_HEIGHT), row["contact"]["label"])
    overlay = np.zeros((CANVAS[1], CANVAS[0], 4), dtype=np.uint8)
    overlay[y0:y1 + 1, x0:x1 + 1, :3] = tile
    overlay[y0:y1 + 1, x0:x1 + 1, 3] = 255
    return overlay


def progress_badges(args):
    """One transparent badge per reveal event; window i = [t_i, t_{i+1}), the last to the end."""
    media, hold_map, events, frame, frame_bytes, numbering = load_inputs(args)
    reserved_top = args.reserved_top
    rows = canvas_rows(hold_map, events, size_of(frame), reserved_top, numbering)
    duration = float(media["duration"])
    images, entries = [], []
    for index, row in enumerate(rows):
        start = float(row["event"]["t"])
        end = float(rows[index + 1]["event"]["t"]) if index + 1 < len(rows) else duration
        data = encode_png(badge_overlay(row))
        name = hashed_name("badge_%02d" % int(row["event"]["order"]), data)
        images.append((name, data))
        entries.append({
            "order": int(row["event"]["order"]), "hold_id": int(row["event"]["hold_id"]),
            "phase_id": row["event"]["phase_id"],
            "contact_source": row["event"]["contact_source"],
            "hold_source": row["event"]["hold_source"],
            "geometry_type": row["event"]["geometry_type"],
            **({"center": list(row["asset"]["center"]),
                "center_radius": row["asset"]["center_radius"],
                "center_radius_source": row["event"]["center_radius_source"]}
               if row["event"]["geometry_type"] == "center" else {}),
            "t": start, "t_end": float(row["event"]["t_end"]),
            "window": [start, end], "badge": row["badge"],
            "label": row["contact"]["label"], "line_no": row["contact"]["line_no"],
            "image": image_description(args.out_dir / name, data, CANVAS),
        })
    manifest = {
        "schema": PROGRESS_BADGES_SCHEMA,
        "source_frame": image_description(args.frame, frame_bytes, size_of(frame)),
        "reveal": input_description(args.reveal),
        "holds": input_description(args.holds),
        "media": media, "reserved_top": reserved_top, "events": entries,
        "numbering": numbering["record"] if numbering is not None else None,
    }
    readline.validate_contract(manifest, "climbing-explain-render", "progress_badges.schema.json",
                               "接触进度牌图层集")
    publish(args.out_dir, images, "progress_badges.json", manifest)
    return manifest


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--holds", required=True, type=Path, help="climbing_holds_v1")
    shared.add_argument("--reveal", required=True, type=Path, help="climbing_reveal_v2")
    shared.add_argument("--frame", required=True, type=Path,
                        help="holds.json 的空墙帧 PNG（media-prep frames 不带 --max-side）")
    shared.add_argument("--media", required=True, type=Path, help="climbing-media-prep 六字段媒体描述")
    shared.add_argument("--out-dir", required=True, type=Path, help="PNG 与清单写到这里（项目目录内）")
    shared.add_argument("--reserved-top", type=int, default=DEFAULT_RESERVED_TOP,
                        help="画布顶部保留区高度（像素；默认 %(default)s，不留：牌贴着岩点放。"
                             "合集传 110 给进度条与章节牌带）")
    shared.add_argument("--numbering", type=Path,
                        help="climbing-hold-map 的 numbering.json（沿线编号，可选）：给了就按它的 label"
                             "（线路号）画牌，图卡与进度牌写同一个 label；不给按 reveal 的 order 画两位数")
    shared.add_argument("--label", choices=("line", "contact"), default="line",
                        help="给了 --numbering 时牌上写什么：line=沿线编号的线路号（默认）；"
                             "contact=接触顺序两位数，与不给 --numbering 时相同。"
                             "不给 --numbering 时本参数没有作用")
    commands.add_parser("route-card", parents=[shared],
                        help="线路图卡：1080×1920 PNG + route_card.json").set_defaults(handler=route_card)
    commands.add_parser("progress-badges", parents=[shared],
                        help="接触进度牌图层集：每个 reveal 事件一张透明 PNG + progress_badges.json"
                        ).set_defaults(handler=progress_badges)
    return parser


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        manifest = args.handler(args)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, cv2.error,
            json.JSONDecodeError) as exc:
        parser.exit(2, "readline_still: error: %s\n" % exc)
    print(json.dumps(manifest, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
