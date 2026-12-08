# -*- coding: utf-8 -*-
"""抱石标签几何：避开人物、所说明岩点与同屏标签。坐标为画布像素。"""
import math

LABEL_ORDER = ("above", "below", "above_right", "above_left",
               "below_right", "below_left", "right", "left",
               "push_120", "push_240", "push_360", "push_480", "push_620")
COVER_FRACTION = 0.12


def overlap_area(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0.0


def _clamp(box, canvas):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    x0 = max(0.0, min(canvas[0] - w, x0))
    y0 = max(0.0, min(canvas[1] - h, y0))
    return x0, y0, x0 + w, y0 + h


def _candidates(anchor, w, h, gap, order):
    ax, ay = anchor
    corners = {
        "above": (ax - w / 2, ay - gap - h), "below": (ax - w / 2, ay + gap),
        "right": (ax + gap, ay - h / 2), "left": (ax - gap - w, ay - h / 2),
        "above_right": (ax + gap * .4, ay - gap - h),
        "above_left": (ax - gap * .4 - w, ay - gap - h),
        "below_right": (ax + gap * .4, ay + gap),
        "below_left": (ax - gap * .4 - w, ay + gap),
    }
    out = [(name, (x, y, x + w, y + h)) for name, (x, y) in
           ((n, corners[n]) for n in order if n in corners)]
    reach = max(620.0, w + 320.0)
    for step in (120.0, 240.0, 360.0, 480.0, reach):
        name = "push_%d" % int(step)
        if name not in order:
            continue
        for dx, dy in ((step, 0), (-step, 0), (0, -step), (0, step)):
            out.append((name, (ax + dx - w / 2, ay + dy - h / 2,
                               ax + dx + w / 2, ay + dy + h / 2)))
    return out


def place_label(anchor, size, avoid=(), canvas=(1080, 1920), gap=18.0,
                pad=8.0, order=LABEL_ORDER):
    w, h = size
    blocked = [tuple(r) for r in avoid if r and r[2] > r[0] and r[3] > r[1]]
    clean, best = [], None
    for _name, box in _candidates(anchor, w, h, gap, order):
        box = _clamp(box, canvas)
        grown = box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad
        area = sum(overlap_area(grown, r) for r in blocked)
        centre = box[0] + w / 2, box[1] + h / 2
        if area == 0.0:
            clean.append((centre, box))
        if best is None or area < best[2]:
            best = centre, box, area
    if clean:
        clean.sort(key=lambda c: math.hypot(c[0][0] - anchor[0], c[0][1] - anchor[1]))
        return clean[0][0], clean[0][1], 0.0
    return best


def body_rectangles(frame, scale):
    """由 biomech 的 17 关节生成画布矩形；缺失关节不参与。"""
    kpts = frame.get("kpts") or [None] * 17
    rects = []
    pairs = [(5, 6, 46), (11, 12, 46), (5, 11, 40), (6, 12, 40),
             (5, 7, 26), (7, 9, 26), (6, 8, 26), (8, 10, 26),
             (11, 13, 30), (13, 15, 30), (12, 14, 30), (14, 16, 30), (0, 0, 44)]
    for a, b, pad in pairs:
        pa, pb = kpts[a], kpts[b]
        if not pa:
            continue
        xs = [pa[0]] + ([pb[0]] if pb else [])
        ys = [pa[1]] + ([pb[1]] if pb else [])
        rects.append(((min(xs) - pad) * scale, (min(ys) - pad) * scale,
                      (max(xs) + pad) * scale, (max(ys) + pad) * scale))
    return rects
