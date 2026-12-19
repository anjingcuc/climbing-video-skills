# -*- coding: utf-8 -*-
"""已对齐抱石标注 → 标注窗口的墙面/HUD 分层 PNG 与叠加图层计划。

用法：python annotate.py <annotations.aligned.json> --holds <holds.json>
       --biomech <biomech.json> --contacts <contacts.jsonl>
       --output <draft/overlay_plan.json> --assets-dir <draft/assets> --tokens <tokens.json> [--font 字库]

只拼装标注规则，不 import 其它技能；入口按技能名调用，不保留副本。
字段与视觉口径见 references/annotation-engine.md；讲解段的逐帧 boulder 渲染见 references/real.md。
"""
import argparse
import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import label_placement as labels

W, H = 1080, 1920
AMBER = CYAN = GREEN = WHITE = MUTED = INK = PANEL = HALO = None
ARROW_W = None
TYPOGRAPHY = {}
LIMBS = ("lh", "rh", "lf", "rf")
LIMB_CN = {"lh": "左手", "rh": "右手", "lf": "左脚", "rf": "右脚"}
PAGE_RE = re.compile(r"(?<![A-Za-z])(?:pp?\.?\s*\d+|第\s*\d+(?:\s*[-–~]\s*\d+)?\s*页|页\s*\d+)", re.I)
_FONTS = {}


class AnnotationError(ValueError):
    """标注与证据不一致，不能出图。"""


def configure_tokens(path):
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if document.get("schema") != "climbing_design_tokens_v1":
        raise AnnotationError("--tokens 必须是 climbing_design_tokens_v1")

    def rgb(name):
        value = document["palette"][name]
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise AnnotationError("tokens 色值必须是 #RRGGBB：%s" % name)
        return tuple(int(value[index:index + 2], 16) for index in (1, 3, 5))

    global AMBER, CYAN, GREEN, WHITE, MUTED, INK, PANEL, HALO, ARROW_W
    AMBER, CYAN, GREEN = rgb("force"), rgb("motion"), rgb("contact_on")
    WHITE, MUTED = rgb("text"), rgb("muted")
    INK, PANEL, HALO = rgb("panel_boulder"), rgb("panel"), rgb("halo")
    TYPOGRAPHY.clear()
    TYPOGRAPHY.update(document["typography"])
    ARROW_W = int(round(float(TYPOGRAPHY["boulder_arrow_line"])))
    _FONTS.clear()


def font(size, bold=True, preferred=None):
    if isinstance(size, str):
        size = int(TYPOGRAPHY[size])
    key = (size, bold, preferred)
    if key in _FONTS:
        return _FONTS[key]
    candidates = []
    if preferred:
        candidates.append(preferred)
    if os.environ.get("CLIMBING_BOLD_FONT"):
        candidates.append(os.environ["CLIMBING_BOLD_FONT"])
    if os.environ.get("WINDIR"):
        candidates.append(str(Path(os.environ["WINDIR"]) / "Fonts" / ("msyhbd.ttc" if bold else "msyh.ttc")))
    for candidate in candidates:
        try:
            result = ImageFont.truetype(candidate, size)
            _FONTS[key] = result
            return result
        except OSError:
            pass
    result = ImageFont.load_default()
    _FONTS[key] = result
    return result


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def validate_doc(doc, schema_name):
    import jsonschema
    schema_path = Path(__file__).resolve().parents[1] / "contracts" / schema_name
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc),
                    key=lambda e: list(e.absolute_path))
    if errors:
        raise AnnotationError("; ".join("%s: %s" % (e.json_path, e.message) for e in errors[:8]))


def frame_at(doc, t):
    frames = doc["frames"]
    index = max(0, min(len(frames) - 1, int(round(t * float(doc["fps"])))))
    return frames[index]


def contact_frames(path):
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    if not rows or rows[0].get("kind") != "meta":
        raise AnnotationError("contacts 首行不是 meta")
    return rows[1:]


def contact_at(frames, t):
    if not frames:
        raise AnnotationError("contacts 没有帧")
    return min(frames, key=lambda f: abs(float(f["t"]) - t))


def scaled_point(point, view):
    scale, ox, oy = view
    return point[0] * scale + ox, point[1] * scale + oy


def scaled_box(box, view):
    a = scaled_point((box[0], box[1]), view)
    b = scaled_point((box[2], box[3]), view)
    return a[0], a[1], b[0], b[1]


def closest_on_segment(a, b, p):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    if length2 <= 1e-12:
        return a
    u = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2))
    return a[0] + u * dx, a[1] + u * dy


def nearest_outline(hold, target):
    contour = (hold.get("contours") or [[]])[0]
    if len(contour) < 3:
        x0, y0, x1, y1 = hold["bbox"]
        contour = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    candidates = [closest_on_segment(a, b, target)
                  for a, b in zip(contour, contour[1:] + contour[:1])]
    return min(candidates, key=lambda p: (p[0] - target[0]) ** 2 + (p[1] - target[1]) ** 2)


def draw_arrow(draw, p0, p1, color, width=None):
    width = ARROW_W if width is None else width
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    length = math.hypot(dx, dy)
    if length < 1:
        return
    ux, uy = dx / length, dy / length
    neck = (p1[0] - ux * 35, p1[1] - uy * 35)
    draw.line((p0, neck), fill=HALO + (220,), width=width + 12)
    draw.line((p0, neck), fill=color + (255,), width=width)
    px, py = -uy * 20, ux * 20
    draw.polygon([p1, (neck[0] + px, neck[1] + py),
                  (neck[0] - px, neck[1] - py)], fill=color + (255,))


def draw_highlight(draw, spec, book, view):
    for hold_id, role in spec["holds"]:
        hold = book.get(hold_id)
        if hold is None:
            raise AnnotationError("highlight %s 引用了不存在的岩点 %s" % (spec["id"], hold_id))
        color = CYAN if role in ("origin", "support") else AMBER
        contours = hold.get("contours") or []
        if contours and len(contours[0]) >= 3:
            points = [scaled_point(p, view) for p in contours[0]]
            draw.line(points + [points[0]], fill=color + (255,), width=4, joint="curve")
        else:
            draw.rectangle(scaled_box(hold["bbox"], view), outline=color + (255,), width=4)


def draw_prompt(draw, spec, preferred_font):
    title, sub = spec["label"], spec.get("sub", "")
    f_title, f_sub = font("boulder_title", True, preferred_font), font("secondary", False, preferred_font)
    width = min(560, max(360, int(draw.textlength(title, font=f_title) + 76)))
    x0, y0, x1, y1 = W - 48 - width, 48, W - 48, 166
    draw.rounded_rectangle((x0, y0, x1, y1), radius=18, fill=INK + (220,), outline=AMBER + (180,), width=2)
    draw.rectangle((x1 - 10, y0, x1, y1), fill=AMBER + (255,))
    draw.text((x0 + 28, y0 + 45), title, font=f_title, fill=WHITE + (255,), anchor="lm")
    if sub:
        draw.text((x0 + 30, y0 + 91), sub, font=f_sub, fill=MUTED + (255,), anchor="lm")


def wrap_text(draw, text, font_obj, width):
    lines, current = [], ""
    for char in text:
        if current and draw.textlength(current + char, font=font_obj) > width:
            lines.append(current)
            current = char
        else:
            current += char
    if current:
        lines.append(current)
    return lines


def draw_principle(draw, spec, preferred_font):
    citation = spec["citation"].strip()
    if citation != "通用生物力学" and not PAGE_RE.search(citation):
        raise AnnotationError("principle %s 的 citation 没有书页，也不是通用生物力学" % spec["id"])
    f_text, f_cite = font("boulder_principle", True, preferred_font), font("secondary", False, preferred_font)
    lines = wrap_text(draw, spec["text"], f_text, 900)
    height = int(42 + len(lines) * 50 + 34)
    draw.rounded_rectangle((48, 180, W - 48, 180 + height), radius=16,
                           fill=INK + (232,), outline=CYAN + (170,), width=2)
    draw.rectangle((50, 196, 60, 180 + height - 16), fill=CYAN + (255,))
    y = 196
    for line in lines:
        draw.text((88, y), line, font=f_text, fill=WHITE + (255,), anchor="lt")
        y += 50
    draw.text((88, y + 4), citation, font=f_cite, fill=MUTED + (255,), anchor="lt")


def body_point(frame, name):
    if name == "com":
        return tuple(frame["com"]) if frame.get("com") else None
    if name in ("hips", "shoulders"):
        indices = (11, 12) if name == "hips" else (5, 6)
        points = [(frame.get("kpts") or [None] * 17)[i] for i in indices]
        points = [p for p in points if p]
        if points:
            return (sum(p[0] for p in points) / len(points),
                    sum(p[1] for p in points) / len(points))
        return None
    xy = (frame.get("limbs", {}).get(name) or {}).get("xy")
    return tuple(xy) if xy else None


def arrow_geometry(spec, book, biomech, view, mid):
    if spec.get("motion"):
        start = body_point(frame_at(biomech, spec["t0"]), spec["motion"])
        current = body_point(frame_at(biomech, mid), spec["motion"])
        if not (start and current):
            return None
        p0, p1 = scaled_point(start, view), scaled_point(current, view)
        if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) < 40:
            return None
        return p0, p1
    force = spec.get("force")
    if force:
        origin = book.get(force["from_hold"])
        if origin is None:
            raise AnnotationError("arrow %s 的起点岩点 %s 不存在" % (spec["id"], force["from_hold"]))
        if "to_hold" in force:
            target_hold = book.get(force["to_hold"])
            if target_hold is None:
                raise AnnotationError("arrow %s 的目标岩点 %s 不存在" % (spec["id"], force["to_hold"]))
            target_source = (target_hold["x"], target_hold["y"])
            p0 = scaled_point(nearest_outline(origin, target_source), view)
            p1 = scaled_point(target_source, view)
        elif "horizontal_to" in force:
            target_hold = book.get(force["horizontal_to"])
            if target_hold is None:
                raise AnnotationError("arrow %s 的横向目标岩点不存在" % spec["id"])
            centre = scaled_point((origin["x"], origin["y"]), view)
            target = scaled_point((target_hold["x"], target_hold["y"]), view)
            p0 = scaled_point(nearest_outline(origin, (target_hold["x"], origin["y"])), view)
            p1 = target[0] - math.copysign(40, target[0] - centre[0]), centre[1]
        else:
            vector = force.get("vector", [120, 0])
            target_source = (origin["x"] + vector[0] / view[0], origin["y"] + vector[1] / view[0])
            p0 = scaled_point(nearest_outline(origin, target_source), view)
            p1 = p0[0] + vector[0], p0[1] + vector[1]
        return p0, p1
    return None


def draw_arrow_label(image, draw, spec, p0, p1, book, biomech, view, mid, preferred_font, color=None):
    if not spec.get("label"):
        return
    f = font("primary", True, preferred_font)
    width = draw.textlength(spec["label"], font=f) + 34
    size = width, 54
    anchor = (p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2
    avoid = labels.body_rectangles(frame_at(biomech, mid), view[0])
    for key in ("from_hold", "to_hold", "horizontal_to"):
        hold = book.get((spec.get("force") or {}).get(key))
        if hold:
            avoid.append(scaled_box(hold["bbox"], view))
    centre, _box, blocked = labels.place_label(anchor, size, avoid, canvas=(W, H), gap=22)
    if blocked > 1.0:
        raise AnnotationError("arrow %s 的标签无法避开人物与所说明岩点" % spec["id"])
    color = color or (CYAN if spec.get("motion") else AMBER)
    draw.text(centre, spec["label"], font=f, fill=color + (255,), anchor="mm",
              stroke_width=5, stroke_fill=PANEL + (235,))


def opposing_feet(spec, contacts):
    inside = [f for f in contacts if spec["t0"] <= float(f["t"]) <= spec["t1"]]
    if not inside:
        return []
    threshold = max(1, len(inside) // 3)
    return [foot for foot in ("lf", "rf")
            if sum((f.get(foot) or {}).get("status") == "on" for f in inside) >= threshold]


def clear_side_facing(p0, p1, obstacles):
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    length = math.hypot(dx, dy)

    def occlusion(q0, q1):
        hits = 0
        for index in range(25):
            ratio = index / 24
            x = q0[0] + (q1[0] - q0[0]) * ratio
            y = q0[1] + (q1[1] - q0[1]) * ratio
            if any(rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]
                   for rect in obstacles):
                hits += 1
        return hits / 25

    if length < 8:
        return (p0, p1) if occlusion(p0, p1) == 0 else None
    nx, ny = -dy / length, dx / length
    if occlusion(p0, p1) == 0:
        return p0, p1
    for shift in (24, -24, 44, -44, 62, -62, 82, -82):
        q0 = p0[0] + nx * shift, p0[1] + ny * shift
        q1 = p1[0] + nx * shift, p1[1] + ny * shift
        if not all(20 <= point[0] <= W - 20 and 20 <= point[1] <= H - 40
                   for point in (q0, q1)):
            continue
        if occlusion(q0, q1) == 0:
            return q0, q1
    return None


def render_facing(image, draw, label_image, label_draw, spec, book, biomech, contacts, view, mid, preferred_font):
    hold = book.get(spec["hold"])
    if hold is None:
        raise AnnotationError("facing %s 的岩点 %s 不存在" % (spec["id"], spec["hold"]))
    if any(field not in spec for field in ("angle", "mode", "limb", "evidence_frame")):
        return None
    evidence = next((row for row in contacts if row.get("i") == spec["evidence_frame"]), None)
    if evidence is None:
        return None
    proved = evidence.get(spec["limb"]) or {}
    if proved.get("status") != "on" or proved.get("hold_id") != spec["hold"]:
        return None
    frame = contact_at(contacts, mid)
    declared = spec["limb"]
    history = [row for row in contacts
               if mid - 0.1 - 1e-9 <= float(row["t"]) <= mid + 1e-9]
    stable = (len(history) >= 2
              and float(history[-1]["t"]) - float(history[0]["t"]) >= 0.09
              and all((row.get(declared) or {}).get("status") == "on"
                      and (row.get(declared) or {}).get("hold_id") == spec["hold"]
                      for row in history))
    if not stable:
        return None
    hand = declared
    mode = spec["mode"]
    color = AMBER if mode == "push" else CYAN
    label = spec.get("label", "")
    if LIMB_CN[hand] not in label:
        label = (label + " · " if label else "") + LIMB_CN[hand]
    pose = frame_at(biomech, mid)
    radians = math.radians(spec["angle"])
    unit = math.cos(radians), math.sin(radians)
    length = float(spec.get("length", 170))
    target_source = (hold["x"] + unit[0] * length / view[0],
                     hold["y"] + unit[1] * length / view[0])
    p0 = scaled_point(nearest_outline(hold, target_source), view)
    endpoints = []
    if mode == "opposed":
        feet = spec.get("against") or opposing_feet(spec, contacts)
        if isinstance(feet, str):
            feet = [feet]
        if not feet:
            raise AnnotationError("facing %s 是对抗箭头，但没有接触中的对抗脚" % spec["id"])
        for foot in feet:
            if (frame.get(foot) or {}).get("status") != "on" and foot not in opposing_feet(spec, contacts):
                raise AnnotationError("facing %s 的对抗脚 %s 没有接触证据" % (spec["id"], foot))
            point = body_point(pose, foot)
            if point:
                endpoints.append((foot, scaled_point(point, view)))
        if not endpoints:
            raise AnnotationError("facing %s 的对抗脚没有姿态位置" % spec["id"])
        obstacles = labels.body_rectangles(pose, view[0])
        shifted_endpoints = []
        for foot, endpoint in endpoints:
            shifted = clear_side_facing(p0, endpoint, obstacles)
            if shifted is None:
                return None
            shifted_endpoints.append((foot, *shifted))
        for _foot, q0, q1 in shifted_endpoints:
            draw_arrow(draw, q0, q1, color)
            draw_arrow(draw, q1, q0, color)
        names = [LIMB_CN[f] for f, _p in endpoints]
        label = "%s ↔ %s" % (LIMB_CN[hand], "双脚" if len(names) == 2 else " / ".join(names))
        _foot, p0, p1 = shifted_endpoints[0]
    else:
        p1 = p0[0] + unit[0] * length, p0[1] + unit[1] * length
        shifted = clear_side_facing(p0, p1, labels.body_rectangles(pose, view[0]))
        if shifted is None:
            return None
        p0, p1 = shifted
        draw_arrow(draw, p0, p1, color)
    label_spec = dict(spec, label=label, force={"from_hold": spec["hold"]})
    draw_arrow_label(label_image, label_draw, label_spec, p0, p1, book, biomech, view, mid, preferred_font, color)
    return {"id": spec["_uid"], "kind": "facing", "p0": [round(v, 3) for v in p0],
            "p1": [round(v, 3) for v in p1], "from_hold": spec["hold"], "label": label,
            "angle": spec["angle"], "mode": mode, "limb": hand,
            "evidence_frame": spec["evidence_frame"]}


def render_tension(image, draw, label_image, label_draw, spec, biomech, contacts, view, mid, preferred_font):
    frame = contact_at(contacts, mid)
    if any((frame.get(limb) or {}).get("status") != "on" for limb in spec["limbs"]):
        return None
    pose = frame_at(biomech, mid)
    points = [body_point(pose, limb) for limb in spec["limbs"]]
    if not all(points):
        return None
    p0, p1 = [scaled_point(p, view) for p in points]
    distance = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    if distance < 1:
        return None
    color = AMBER
    draw.line((p0, p1), fill=HALO + (220,), width=17)
    steps = max(1, int(distance / 24))
    for i in range(steps):
        a = i / steps
        b = min(1.0, a + .58 / steps)
        draw.line(((p0[0] + (p1[0] - p0[0]) * a, p0[1] + (p1[1] - p0[1]) * a),
                   (p0[0] + (p1[0] - p0[0]) * b, p0[1] + (p1[1] - p0[1]) * b)),
                  fill=color + (255,), width=8)
    for point in (p0, p1):
        draw.ellipse((point[0] - 13, point[1] - 13, point[0] + 13, point[1] + 13),
                     fill=color + (255,), outline=HALO + (230,), width=3)
    if spec.get("label"):
        draw_arrow_label(label_image, label_draw, spec, p0, p1, {}, biomech, view, mid, preferred_font, color)
    record = {"id": spec["_uid"], "kind": "tension",
              "p0": [round(v, 3) for v in p0], "p1": [round(v, 3) for v in p1]}
    if spec.get("label"):
        record["label"] = spec["label"]
    return record


def collect(notes):
    flow = notes.get("flow") or {}
    groups = [("prompts", notes.get("prompts", [])),
              ("highlights", notes.get("highlights", [])),
              ("arrows", notes.get("arrows", [])),
              ("facing", flow.get("facing", [])), ("tension", flow.get("tension", [])),
              ("flow", flow.get("flow", [])), ("contact", flow.get("contact", [])),
              ("principle", flow.get("principle", []))]
    result, used = [], set()
    for kind, specs in groups:
        for index, spec in enumerate(specs):
            if "t0" not in spec or "t1" not in spec or spec["t1"] <= spec["t0"]:
                raise AnnotationError("%s[%d] 缺少已解析的 t0/t1；先跑 align_narration.py" % (kind, index))
            item = dict(spec)
            item["_kind"] = kind
            uid = spec.get("id") or "%s_%d" % (kind, index)
            if uid in used:
                uid = "%s:%s" % (kind, uid)
            if uid in used:
                raise AnnotationError("标注 id 重复且无法区分：%s" % uid)
            used.add(uid)
            item["_uid"] = uid
            result.append(item)
    return result


def draw_support(draw, frame, preferred_font):
    on = [limb for limb in LIMBS if (frame.get(limb) or {}).get("status") == "on"]
    count = len(on)
    x0, y0, x1, y1 = 48, 48, 452, 166
    draw.rounded_rectangle((x0, y0, x1, y1), radius=16, fill=INK + (220,),
                           outline=GREEN + (180,), width=2)
    draw.text((x0 + 22, y0 + 39), "%d 点支撑" % count,
              font=font("primary", True, preferred_font), fill=WHITE + (255,), anchor="lm")
    draw.text((x0 + 22, y0 + 82), "接触 / 离开 / 未知",
              font=font("secondary", False, preferred_font), fill=MUTED + (255,), anchor="lm")
    for i, limb in enumerate(LIMBS):
        cx, cy = x0 + 260 + (i % 2) * 74, y0 + 34 + (i // 2) * 54
        status = (frame.get(limb) or {}).get("status")
        color = GREEN if status == "on" else AMBER if status == "off" else MUTED
        draw.ellipse((cx - 10, cy - 10, cx + 10, cy + 10), outline=color + (255,), width=3)
        if status == "on":
            draw.ellipse((cx - 7, cy - 7, cx + 7, cy + 7), fill=color + (255,))
        draw.text((cx + 18, cy), LIMB_CN[limb], font=font("secondary", False, preferred_font),
                  fill=color + (255,), anchor="lm")
    return count


def draw_flow(draw, spec, biomech, view, mid):
    points = []
    for frame in biomech["frames"]:
        if spec["t0"] <= float(frame["t"]) <= mid and frame.get("com"):
            points.append(scaled_point(frame["com"], view))
    if len(points) < 2:
        raise AnnotationError("flow %s 在窗口里没有重心轨迹" % spec["id"])
    total = max(1, len(points) - 1)
    for i, (p0, p1) in enumerate(zip(points, points[1:])):
        width = max(3, int(round(4 + 5 * (i / total))))
        draw.line((p0, p1), fill=HALO + (170,), width=width + 3)
        draw.line((p0, p1), fill=CYAN + (230,), width=width)
    tail = points[0]
    for candidate in reversed(points[:-1]):
        if math.hypot(points[-1][0] - candidate[0], points[-1][1] - candidate[1]) >= 16:
            tail = candidate
            break
    draw_arrow(draw, tail, points[-1], CYAN, width=6)


def draw_legend(draw, active, preferred_font):
    kinds = ["band"]
    if any(s["_kind"] == "facing" for s in active):
        kinds.append("grip")
    if any(s["_kind"] == "tension" for s in active):
        kinds.append("tension")
    principles = [s for s in active if s["_kind"] == "principle"]
    y0 = 180
    if principles:
        f_text = font("boulder_principle", True, preferred_font)
        y0 = max(180 + int(42 + len(wrap_text(draw, s["text"], f_text, 900)) * 50 + 34) + 14
                 for s in principles)
    width, height = 510, 20 + 44 * len(kinds)
    x0 = W - 48 - width
    draw.rounded_rectangle((x0, y0, W - 48, y0 + height), radius=14,
                           fill=INK + (222,), outline=CYAN + (120,), width=1)
    names = {"band": "力量流动 · 重心轨迹", "grip": "抓握方向 · 哪只手",
             "tension": "张力 · 手脚对抗"}
    for row, kind in enumerate(kinds):
        y = y0 + 32 + row * 44
        color = CYAN if kind != "tension" else AMBER
        draw.line((x0 + 20, y, x0 + 64, y), fill=color + (255,), width=6)
        draw.text((x0 + 82, y), names[kind], font=font("secondary", True, preferred_font),
                  fill=WHITE + (255,), anchor="lm")


def render_window(notes, active, mid, book, biomech, contacts, view, preferred_font, hud_offset_y=0):
    image = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    hud_image = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    hud_draw = ImageDraw.Draw(hud_image)
    arrows, extra = [], {}
    for spec in active:
        kind = spec["_kind"]
        if kind == "highlights":
            draw_highlight(draw, spec, book, view)
        elif kind == "arrows":
            geometry = arrow_geometry(spec, book, biomech, view, mid)
            if geometry:
                p0, p1 = geometry
                draw_arrow(draw, p0, p1, CYAN if spec.get("motion") else AMBER)
                draw_arrow_label(hud_image, hud_draw, spec, p0, p1, book, biomech, view, mid, preferred_font)
                record = {"id": spec["_uid"], "kind": "motion" if spec.get("motion") else "force",
                          "p0": [round(v, 3) for v in p0], "p1": [round(v, 3) for v in p1]}
                if spec.get("force"):
                    for source, target in (("from_hold", "from_hold"), ("to_hold", "to_hold")):
                        if source in spec["force"]:
                            record[target] = spec["force"][source]
                arrows.append(record)
        elif kind == "prompts":
            draw_prompt(hud_draw, spec, preferred_font)
        elif kind == "principle":
            draw_principle(hud_draw, spec, preferred_font)
        elif kind == "facing":
            record = render_facing(image, draw, hud_image, hud_draw, spec, book, biomech, contacts,
                                   view, mid, preferred_font)
            if record:
                arrows.append(record)
        elif kind == "tension":
            record = render_tension(image, draw, hud_image, hud_draw, spec, biomech, contacts, view, mid, preferred_font)
            if record:
                arrows.append(record)
        elif kind == "contact":
            extra["support_points"] = draw_support(hud_draw, contact_at(contacts, mid), preferred_font)
        elif kind == "flow":
            draw_flow(draw, spec, biomech, view, mid)
    if any(s["_kind"] == "flow" for s in active):
        draw_legend(hud_draw, active, preferred_font)
        extra["legend"] = True
    if hud_offset_y:
        shifted = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        shifted.alpha_composite(hud_image, (0, int(hud_offset_y)))
        hud_image = shifted
    legacy_image = Image.alpha_composite(image, hud_image)
    return image, hud_image, legacy_image, arrows, extra


def annotate(notes, holds_doc, biomech, contacts, assets_dir, preferred_font=None, hud_offset_y=0):
    book = {h["id"]: h for h in holds_doc["holds"]}
    scale = min(W / holds_doc["width"], H / holds_doc["height"])
    view = scale, (W - holds_doc["width"] * scale) / 2, (H - holds_doc["height"] * scale) / 2
    specs = collect(notes)
    boundaries = {float(t) for spec in specs for t in (spec["t0"], spec["t1"])}
    for spec in specs:
        if spec["_kind"] in ("facing", "tension", "contact"):
            # chapter_plan_v1 的时间线段至少 12 帧（30 fps 下 0.4 s）。
            # 只保留离本窗口终点也至少 0.4 s 的采样边界，末段不会缩成一两帧。
            tick = float(spec["t0"]) + 0.4
            while float(spec["t1"]) - tick >= 0.4 - 1e-9:
                boundaries.add(round(tick, 3))
                tick += 0.4
    boundaries = sorted(boundaries)
    clips, warnings = [], []
    assets_dir.mkdir(parents=True, exist_ok=True)
    for index, (t0, t1) in enumerate(zip(boundaries, boundaries[1:])):
        mid = (t0 + t1) / 2
        active = [s for s in specs if s["t0"] <= mid < s["t1"]]
        if not active:
            continue
        wall_image, hud_image, image, arrows, extra = render_window(
            notes, active, mid, book, biomech, contacts, view, preferred_font, hud_offset_y)
        if image.getbbox() is None:
            continue
        stem = "boulder_%03d" % len(clips)
        path = assets_dir / (stem + ".png")
        wall_path = assets_dir / (stem + ".wall.png")
        hud_path = assets_dir / (stem + ".hud.png")
        image.save(path)
        wall_image.save(wall_path)
        hud_image.save(hud_path)

        def descriptor(image_path):
            return {"path": str(image_path.resolve()), "sha256": sha256(image_path),
                    "width": W, "height": H}

        clip = {"id": stem, "src": notes["src"],
                "t0": round(t0, 3), "t1": round(t1, 3),
                "image": descriptor(path),
                "wall_image": descriptor(wall_path),
                "hud_image": descriptor(hud_path),
                "annotation_ids": [s["_uid"] for s in active], "arrows": arrows}
        clip.update(extra)
        clips.append(clip)
    drawn = {(a["kind"], a["id"]) for clip in clips for a in clip["arrows"]}
    for spec in specs:
        if spec["_kind"] == "tension" and ("tension", spec["_uid"]) not in drawn:
            raise AnnotationError("tension %s 的两端没有同时接触，不能画张力线" % spec["_uid"])
        if spec["_kind"] == "facing" and ("facing", spec["_uid"]) not in drawn:
            warnings.append("facing %s 缺少人工开口证据、稳定手部接触或零遮挡净空候选，已收起" % spec["_uid"])
    return {"schema": "climbing_boulder_overlay_plan_v1", "route_id": notes["route_id"],
            "src": notes["src"], "clips": clips, "warnings": warnings}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("annotations")
    parser.add_argument("--holds", required=True)
    parser.add_argument("--biomech", required=True)
    parser.add_argument("--contacts", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--assets-dir", required=True)
    parser.add_argument("--tokens", required=True, help="climbing_design_tokens_v1，本技能默认 assets/tokens.json")
    parser.add_argument("--font", default=None)
    parser.add_argument("--hud-offset-y", type=int, default=0,
                        help="技术卡、接触药丸、原理条与图例的整体纵向偏移像素；岩点与箭头不动")
    args = parser.parse_args(argv)
    try:
        configure_tokens(args.tokens)
        notes = json.loads(Path(args.annotations).read_text(encoding="utf-8"))
        holds = json.loads(Path(args.holds).read_text(encoding="utf-8"))
        biomech = json.loads(Path(args.biomech).read_text(encoding="utf-8"))
        contacts = contact_frames(args.contacts)
        validate_doc(notes, "annotations.schema.json")
        plan = annotate(notes, holds, biomech, contacts, Path(args.assets_dir), args.font, args.hud_offset_y)
        validate_doc(plan, "overlay_plan.schema.json")
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print("annotate.py: %s" % exc, file=sys.stderr)
        return 2
    print("overlay clips=%d -> %s" % (len(plan["clips"]), args.output))
    return 0


if __name__ == "__main__":
    sys.exit(main())
