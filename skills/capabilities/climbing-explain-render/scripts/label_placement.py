#!/usr/bin/env python3
"""Place a HUD label so it does not cover the climber or any hold.

Labels name things the viewer must also see: the move being performed and the
hold it is performed on.  A label parked at a fixed offset from its arrow
regularly lands on a hand, a foot or the very hold the arrow points at.

The caller supplies rectangles for the climber's body (torso and limbs, in
canvas px) and for every hold near the label.  This module tries a ring of
candidate positions around the anchor and returns the first one whose padded
box intersects none of them; if every candidate is blocked it returns the one
with the smallest overlap, so the caller still gets a usable answer.

Coordinates are canvas pixels with y growing downwards, as in the PNG layers.
"""
import math


def _overlap_area(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0.0


def _clamp(box, canvas):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    x0 = max(0.0, min(canvas[0] - w, x0))
    y0 = max(0.0, min(canvas[1] - h, y0))
    return (x0, y0, x0 + w, y0 + h)


# one preference list shared by every caller: the close ring first, then the
# outward probes.  Listed here so a new probe is picked up everywhere.
LABEL_ORDER = ("above", "below", "above_right", "above_left",
               "below_right", "below_left", "right", "left",
               "push_120", "push_240", "push_360", "push_480", "push_620")


def _candidates(anchor, w, h, gap, order):
    """Label boxes (x0, y0, x1, y1) around `anchor`, in preference order.

    The first ring is the usual close slots.  When the anchor itself is inside
    the thing to avoid -- a tension line's midpoint is always on the climber's
    torso -- no close slot can be clear, so each direction is also probed
    further and further out until the label is beside the obstacle rather
    than on it.  A label may be wider than the climber, so the probe goes well
    past one body width.
    """
    ax, ay = anchor
    corners = {
        "above": (ax - w / 2, ay - gap - h),
        "below": (ax - w / 2, ay + gap),
        "right": (ax + gap, ay - h / 2),
        "left": (ax - gap - w, ay - h / 2),
        "above_right": (ax + gap * 0.4, ay - gap - h),
        "above_left": (ax - gap * 0.4 - w, ay - gap - h),
        "below_right": (ax + gap * 0.4, ay + gap),
        "below_left": (ax - gap * 0.4 - w, ay + gap),
    }
    out = [(name, (cx, cy, cx + w, cy + h)) for name, (cx, cy) in
           ((n, corners[n]) for n in order if n in corners)]
    # outward probes, far enough to clear a body the label is wider than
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
    """Return `(centre, box, blocked_area)` for a label anchored at `anchor`.

    `avoid` holds rectangles the label must stay off (climber body parts,
    hold outlines).  `blocked_area` is 0.0 for a clean spot, otherwise the
    smallest overlap that could be achieved -- the caller can treat a
    non-zero value as "this label could not be placed cleanly".
    """
    w, h = size[0], size[1]
    blocked = [tuple(r) for r in avoid if r and r[2] > r[0] and r[3] > r[1]]
    clean, best = [], None
    for _name, box in _candidates(anchor, w, h, gap, order):
        box = _clamp(box, canvas)
        grown = (box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad)
        area = sum(_overlap_area(grown, r) for r in blocked)
        centre = (box[0] + w / 2, box[1] + h / 2)
        if area == 0.0:
            clean.append((centre, box))
        if best is None or area < best[2]:
            best = (centre, box, area)
    if clean:
        # of all the clear slots take the one nearest the anchor: a label pushed
        # far away to stay clear reads as unconnected from what it names
        clean.sort(key=lambda c: math.hypot(c[0][0] - anchor[0], c[0][1] - anchor[1]))
        return clean[0][0], clean[0][1], 0.0
    return best

def body_rectangles(frame, k, joints=True):
    """Axis-aligned rectangles for the climber: torso, limbs and (optionally)
    the head, scaled to canvas px.  Thin limbs are padded so a label cannot
    sit right on top of a forearm.

    Keypoints arrive in source pixels and `k` is source -> canvas; every
    coordinate including the padding goes through it, otherwise the rectangles
    sit in a different frame from the labels they are meant to block.
    """
    kpts = frame.get("kpts") or [None] * 17
    rects = []
    pairs = [(5, 6, 46), (11, 12, 46), (5, 11, 40), (6, 12, 40),
             (5, 7, 26), (7, 9, 26), (6, 8, 26), (8, 10, 26),
             (11, 13, 30), (13, 15, 30), (12, 14, 30), (14, 16, 30)]
    if joints:
        pairs.append((0, 0, 44))
    for a, b, pad in pairs:
        pa, pb = kpts[a], kpts[b]
        if not pa:
            continue
        xs = [pa[0]] + ([pb[0]] if pb else [])
        ys = [pa[1]] + ([pb[1]] if pb else [])
        x0, x1 = min(xs) - pad, max(xs) + pad
        y0, y1 = min(ys) - pad, max(ys) + pad
        rects.append((x0 * k, y0 * k, x1 * k, y1 * k))
    return rects


def hold_rectangles(holds, k, near=None, radius=900.0):
    """Rectangles for holds, optionally only those within `radius` of a point."""
    rects = []
    for hold in holds.values():
        x0, y0, x1, y1 = [v * k for v in hold["bbox"]]
        if near is not None:
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            if math.hypot(cx - near[0], cy - near[1]) > radius:
                continue
        rects.append((x0, y0, x1, y1))
    return rects


# How much of a label may sit over a body part before it counts as covering
# the climber.  The climber shifts a few pixels from frame to frame; treating
# any touch as a collision makes a label leap about once a second, so both the
# builder's re-anchor rule and the layout gate use this same fraction OF THE
# LABEL's area.
COVER_FRACTION = 0.12


class LabelClaims:
    """Where labels already are, so a later one can avoid the earlier ones.

    Labels are placed by different modules (arrow labels, tension labels,
    facing labels, flow labels) that cannot see each other.  Each one registers
    the rectangle it took, per source second; the next one treats every claim
    overlapping its own time window as an obstacle.  Without this, two labels
    placed clear of the climber still landed on top of each other.
    """

    def __init__(self, window=0.12):
        self.window = window       # a claim counts this many seconds either side
        self.claims = []           # (t0, t1, rect, id)

    def add(self, t0, t1, rect, label_id=""):
        if rect:
            self.claims.append((t0, t1, tuple(rect), label_id))

    def obstacles(self, t):
        """Rectangles claimed by labels that are on screen at `t`."""
        return [rect for (t0, t1, rect, _id) in self.claims
                if t0 - self.window <= t <= t1 + self.window]
