# -*- coding: utf-8 -*-
"""boulder_style.py — 「抱石箭头标注」叠加层：预计算 + 门禁（gen_explainer.py --style boulder）。

证据先于箭头（climbing-boulder-narration-draft 的原则）：一条发力箭头的起点是口播
说到的那块岩点——肢体当时实际踩/抓的那一块——的轮廓上离终点最近的边缘点，不是骨架
的手腕或脚踝。这里把每一帧的箭头端点、标签位置、技术卡版面、N 点支撑读数全部算好，
写进 data["boulder"]；模板只负责画。任何一条证据不成立都在这里报错并写
boulder_audit.json，不让一条悬在空墙上的箭头进入渲染。

data["boulder"]（坐标一律是画布 px；机位整段锁死，所以源像素→画布是一次平移缩放）
  highlights  每拍要高亮的岩点（beats.<role>.holds: [[id,"target"|"origin"|"support"]]），
              时间 = 该 cue 的 start→end；没写 holds 的拍不画。
  arrows      beats.arrows 的逐帧结果 s[f0..]（[起点, 终点] 或 null=收起）。kind=force 且
              from 是肢体名时起点 = 该肢体在箭头亮起时实际接触岩点的轮廓边缘；to 可以是
              关节名、hold:<id> 或 {"dx","dy"}（画布像素位移向量）。kind=motion 画
              「本句开始→当前」的真实位移，小于阈值自动收起。亮起后 0.5 s 内长到终点。
  labels      箭头的标签（同一条记录）：在该标注时段中点用 label_placement 放一次
              （home）、整段保持；身体移到它下面才沿箭头反向重放（moves）。
  contacts    「N 点支撑」读数：frames 的 contacts 经 0.2 s 中值消抖后的连续段。
  cards       左上技术卡（标题 = beat.label，小字 = beat.sub）的文字与宽度。
  layout      顶部面板的纵向堆叠位置（相对 top_offset）与标签要避让的画布矩形。
"""
import html as _html
import json
import math
import os
import re
from pathlib import Path

import label_placement as _label_placement

HERE = Path(__file__).resolve().parent
_TOKENS = json.loads((HERE.parent / "assets" / "tokens.json").read_text(encoding="utf-8"))
CANVAS_W, CANVAS_H = _TOKENS["layout"]["canvas"]
LIMBS = ("lh", "rh", "lf", "rf")
LIMB_CN = {"lh": "左手", "rh": "右手", "lf": "左脚", "rf": "右脚"}
JOINTS = {"hips": [11, 12], "shoulders": [5, 6], "lh": [9], "rh": [10], "lf": [15], "rf": [16]}
HOLD_ROLES = ("target", "origin", "support")
STABLE_S = 0.10          # a limb counts as on a hold only after this much source time (3 frames)
BRIDGE_S = 0.10          # a contact dropout shorter than this much source time is tracker noise

# 抱石技能的箭头几何：线宽 13、箭头头部 35×20，深色描边打底；arrow_scale 整体放大
ARROW_W, HEAD_LEN, HEAD_HALF = float(_TOKENS["typography"]["boulder_arrow_line"]), 35.0, 20.0
HALO_EXTRA = 12.0        # dark under-stroke is this much wider than the coloured line
TAIL_GAP = 2.0           # arrow tail starts half a line width + this outside the hold outline
GROW_S = 0.5             # the arrow grows from its start to its end within this time
FADE_OUT_S = 0.25
HL_FADE_S = 0.3
LABEL_FADE_IN_S = 0.35
MOTION_MIN_PX = 40.0     # a displacement shorter than one arrow head is not an arrow
FORCE_MIN_PX = 44.0
MEDIAN_S = 0.2           # N-point support read-out: median filter window
MIN_STRETCH_S = 0.3      # ...and a count shown for less than this is folded into its neighbour
LABEL_PX = float(_TOKENS["typography"]["primary"])
RING_ONLY = ("above", "below", "above_right", "above_left", "below_right", "below_left", "right", "left")
FAR_LABEL_PX = 320.0     # a label farther than this from its arrow reads as unconnected (audit warning)

# 顶部面板纵向堆叠：技术卡 → [支撑药丸 | 速度药丸] → 原理条，每个槽位由上一个推出
TOP_PANEL_Y, PANEL_GAP, ROW_H, MARGIN_X = 48, 14, 48, 48
STACK_W = CANVAS_W - 2 * MARGIN_X
CARD_PAD_X, CARD_PAD_Y = 30, 24
CARD_TITLE_PX = _TOKENS["typography"]["boulder_title"]
CARD_TITLE_LH = 84
CARD_SUB_PX, CARD_SUB_LH, CARD_SUB_GAP = _TOKENS["typography"]["secondary"], 32, 8
CARD_BORDER = 2          # .card-in border, both faces of the box model
SPEED_PILL_W = 360
PR_TITLE_PX, PR_TITLE_LH = _TOKENS["typography"]["boulder_principle"], 50
PR_CITE_PX, PR_CITE_LH = _TOKENS["typography"]["secondary"], 34
PR_PAD_Y, PR_PAD_R, PR_ACCENT, PR_PAD_L = 20, 30, 10, 30
PR_BORDER = 2
SUBTITLE_Y = 1640        # native subtitles own the band under the 88 % line

# 原理引用必须带页码：p.123 / pp.12-14 / 第89页 / PDF第89页 都算，只有书名不算
_PAGE_RE = re.compile(r"(?<![A-Za-z])(?:pp?\.?\s*\d+|第\s*\d+(?:\s*[-–~]\s*\d+)?\s*页|页\s*\d+)", re.I)

# Local module only; no legacy script directory.


_FONTS = {}
_BOLD_FONT = Path(os.environ["CLIMBING_BOLD_FONT"]) if os.environ.get("CLIMBING_BOLD_FONT") else None


class GateError(Exception):
    """Broken input that keeps the overlay from being computed at all."""


class _ArrowError(Exception):
    """An arrow whose evidence does not hold: it must not be drawn."""


def label_placement():
    """The copied, local label-placement engine; no cross-skill script import."""
    return _label_placement


def has_page_number(citation):
    text = str(citation or "").strip()
    return text == "通用生物力学" or bool(_PAGE_RE.search(text))


# ----------------------------------------------------------------------------- geometry
def _overlap(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0.0


def _closest_on_segment(a, b, p):
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    l2 = dx * dx + dy * dy
    if l2 <= 1e-12:
        return (ax, ay)
    u = ((p[0] - ax) * dx + (p[1] - ay) * dy) / l2
    u = 0.0 if u < 0.0 else (1.0 if u > 1.0 else u)
    return (ax + u * dx, ay + u * dy)


def nearest_on_outline(outline, p):
    """The point ON the hold's outline (edges included, not only vertices) nearest to p."""
    best_d, best_q = None, None
    n = len(outline)
    for i in range(n):
        q = _closest_on_segment(outline[i], outline[(i + 1) % n], p)
        d = (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2
        if best_d is None or d < best_d:
            best_d, best_q = d, q
    return best_q


def distance_to_outline(outline, p):
    q = nearest_on_outline(outline, p)
    return math.hypot(q[0] - p[0], q[1] - p[1])


def _dist_to_segment(a, b, p):
    q = _closest_on_segment(a, b, p)
    return math.hypot(q[0] - p[0], q[1] - p[1])


def rect_outline(b):
    return [(b[0], b[1]), (b[2], b[1]), (b[2], b[3]), (b[0], b[3])]


def outline_rect(outline):
    xs = [p[0] for p in outline]
    ys = [p[1] for p in outline]
    return [min(xs), min(ys), max(xs), max(ys)]


def convex_hull(points):
    """Andrew's monotone chain; points are (x, y)."""
    pts = sorted(set((float(x), float(y)) for x, y in points))
    if len(pts) <= 2:
        return pts

    def half(seq):
        out = []
        for p in seq:
            while len(out) >= 2 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1]) -
                                     (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out

    lower, upper = half(pts), half(list(reversed(pts)))
    return lower[:-1] + upper[:-1]


def simplify(outline, tol):
    """Closed-polygon Douglas-Peucker so a long GRIP contour stays small in data.js."""
    if len(outline) <= 8 or tol <= 0:
        return list(outline)

    def rdp(pts):
        if len(pts) < 3:
            return pts
        a, b = pts[0], pts[-1]
        dx, dy = b[0] - a[0], b[1] - a[1]
        l2 = dx * dx + dy * dy
        best, bi = 0.0, 0
        for i in range(1, len(pts) - 1):
            if l2 <= 1e-12:
                d = math.hypot(pts[i][0] - a[0], pts[i][1] - a[1])
            else:
                d = abs(dy * pts[i][0] - dx * pts[i][1] + b[0] * a[1] - b[1] * a[0]) / math.sqrt(l2)
            if d > best:
                best, bi = d, i
        if best > tol:
            return rdp(pts[:bi + 1])[:-1] + rdp(pts[bi:])
        return [a, b]

    # split the ring at its leftmost and rightmost points so both halves are open chains
    i0 = min(range(len(outline)), key=lambda i: outline[i][0])
    i1 = max(range(len(outline)), key=lambda i: outline[i][0])
    lo, hi = min(i0, i1), max(i0, i1)
    return rdp(outline[lo:hi + 1])[:-1] + rdp(outline[hi:] + outline[:lo + 1])[:-1]


def outline_from_pixels(pixels, aw, scale):
    """Outline of a GRIP hold from its own_pixels (index = y * aw + x, analysis px).

    OpenCV's external contour when available (it is what produced route.json), else
    the convex hull of the pixel centres. Coordinates come back in source px.
    """
    sx, sy = scale
    pts = [((p % aw) + 0.5, (p // aw) + 0.5) for p in pixels]
    try:
        import cv2  # optional: the pose env ships it with ultralytics
        import numpy as np
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        x0, y0 = int(min(xs)) - 1, int(min(ys)) - 1
        mask = np.zeros((int(max(ys)) - y0 + 2, int(max(xs)) - x0 + 2), dtype=np.uint8)
        for x, y in pts:
            mask[int(y) - y0, int(x) - x0] = 1
        contours = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
        if contours:
            c = max(contours, key=cv2.contourArea).reshape(-1, 2)
            return [((float(x) + x0) * sx, (float(y) + y0) * sy) for x, y in c]
    except Exception:  # noqa: BLE001 - cv2 missing or a hold too small to contour: hull below
        pass
    return [(x * sx, y * sy) for x, y in convex_hull(pts)]


class View:
    """Source px -> canvas px for the one locked-off camera."""

    def __init__(self, payload, canvas, anchor):
        cams = {tuple(round(float(v), 3) for v in (f.get("cam") or ())) for f in payload if f.get("cam")}
        if len(cams) != 1:
            raise GateError("boulder 风格需要单一 locked-off 机位（frames[].cam 有 %d 种）" % max(1, len(cams)))
        self.cx, self.cy, self.wh = cams.pop()
        self.w, self.h = int(canvas[0]), int(canvas[1])
        self.k = self.h / self.wh
        self.ax, self.ay = self.w * anchor[0], self.h * anchor[1]

    def pt(self, p):
        return (self.ax + (p[0] - self.cx) * self.k, self.ay + (p[1] - self.cy) * self.k)

    def rect(self, b):
        return [self.ax + (b[0] - self.cx) * self.k, self.ay + (b[1] - self.cy) * self.k,
                self.ax + (b[2] - self.cx) * self.k, self.ay + (b[3] - self.cy) * self.k]

    def film(self, crop):
        """Where the re-timed footage sits on the canvas: the same numbers the old #cam
        transform produced with translate(AX - cx*k, AY - cy*k) scale(k)."""
        return [self.ax + (crop[0] - self.cx) * self.k, self.ay + (crop[1] - self.cy) * self.k,
                (crop[2] - crop[0]) * self.k, (crop[3] - crop[1]) * self.k]


class HoldBook:
    """Outlines (canvas px) of every hold the overlay may name.

    route.json carries the route's own holds with reviewed contours; feet often stand
    on holds of another colour that only the GRIP session knows (--holds-extra), and
    contact-v2 can put a foot on an inferred anchor (a circle in inferred_anchors.json).
    """

    def __init__(self, holds, extra, anchors, view):
        self.view = view
        if isinstance(holds, dict):
            self.holds = dict(holds)
        else:
            self.holds = {h["id"]: h for h in (holds or [])}
        self.extra = dict(extra or {})
        self.anchors = {z["id"]: z for z in (anchors or [])}
        self._cache = {}

    def known(self, hid):
        return hid in self.holds or hid in self.extra or hid in self.anchors

    def _outline_src(self, hid):
        if hid in self.holds:
            h = self.holds[hid]
            c = h.get("contour")
            if c and len(c) >= 3:
                return [(p[0], p[1]) for p in c]
            return rect_outline(h["bbox"]) if h.get("bbox") else None
        if hid in self.extra:
            e = self.extra[hid]
            if not e.get("contour") and e.get("_pixels"):
                e["contour"] = outline_from_pixels(e["_pixels"], e["_aw"], e["_scale"])
            c = e.get("contour")
            if c and len(c) >= 3:
                return [(p[0], p[1]) for p in c]
            return rect_outline(e["bbox"]) if e.get("bbox") else None
        if hid in self.anchors:
            z = self.anchors[hid]
            r = float(z["r"])
            return [(z["x"] + r * math.cos(2 * math.pi * i / 16),
                     z["y"] + r * math.sin(2 * math.pi * i / 16)) for i in range(16)]
        return None

    def outline(self, hid, tol=1.0):
        """Canvas-px outline polygon, or None when the hold has no geometry."""
        if hid not in self._cache:
            src = self._outline_src(hid)
            out = None
            if src:
                out = [(round(x, 1), round(y, 1)) for x, y in simplify([self.view.pt(p) for p in src], tol)]
            self._cache[hid] = out
        return self._cache[hid]

    def rect(self, hid):
        o = self.outline(hid)
        return outline_rect(o) if o else None

    def center(self, hid):
        if hid in self.anchors:
            return self.view.pt((self.anchors[hid]["x"], self.anchors[hid]["y"]))
        h = self.holds.get(hid) or self.extra.get(hid) or {}
        if h.get("x") is not None and h.get("y") is not None:
            return self.view.pt((h["x"], h["y"]))
        r = self.rect(hid)
        return ((r[0] + r[2]) / 2, (r[1] + r[3]) / 2) if r else None

    def source(self, hid):
        return "inferred_anchor" if hid in self.anchors else ("route.json" if hid in self.holds else "holds_extra")


def load_extra_holds(path, image_size):
    """Holds that route.json does not carry, converted to source px.

    Accepts the GRIP session state.json (holds with own_pixels + bbox in analysis px,
    plus aw/ah), a `{"holds": [...]}` document or a plain list of route-style holds.
    """
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    items = doc if isinstance(doc, list) else (doc.get("holds") or doc.get("candidate_holds") or [])
    if isinstance(items, dict):
        items = [dict(v, id=k) if isinstance(v, dict) else {"id": k} for k, v in items.items()]
    aw, ah = (doc.get("aw"), doc.get("ah")) if isinstance(doc, dict) else (None, None)
    W, H = image_size
    scale = (W / aw, H / ah) if (aw and ah and (aw != W or ah != H)) else (1.0, 1.0)
    out = {}
    for h in items:
        hid = h.get("id")
        if hid is None:
            continue
        e = {"id": hid}
        norm = h.get("bbox_norm")
        if norm:
            e["bbox"] = [norm[0] * W, norm[1] * H, norm[2] * W, norm[3] * H]
        elif h.get("bbox") is not None:
            e["bbox"] = [h["bbox"][0] * scale[0], h["bbox"][1] * scale[1],
                         h["bbox"][2] * scale[0], h["bbox"][3] * scale[1]]
        if h.get("x") is not None and h.get("y") is not None:
            e["x"], e["y"] = h["x"] * scale[0], h["y"] * scale[1]
        if h.get("contour"):
            e["contour"] = [(p[0] * scale[0], p[1] * scale[1]) for p in h["contour"]]
        elif h.get("own_pixels"):
            e["_pixels"], e["_aw"], e["_scale"] = h["own_pixels"], aw, scale
        if e.get("bbox") or e.get("contour"):
            out[hid] = e
    return out


# ----------------------------------------------------------------------------- text metrics
def text_width(text, px):
    """Advance width of `text` in the bold face the template uses (Microsoft YaHei Bold).

    Measured with the real font file so the box Python reserves is the box the
    browser draws; without the file a CJK glyph counts as one em and Latin as 0.6 em.
    """
    key = int(round(px))
    if key not in _FONTS:
        font = False
        if _BOLD_FONT is not None and _BOLD_FONT.is_file():
            try:
                from PIL import ImageFont
                font = ImageFont.truetype(str(_BOLD_FONT), key)
            except Exception:  # noqa: BLE001 - fall back to the estimate below
                font = False
        _FONTS[key] = font
    font = _FONTS[key]
    if font:
        return float(font.getlength(text)) * px / key
    return sum(px if ord(ch) > 0x2E7F else 0.6 * px for ch in text) * 1.04


_BREAK_AFTER = "，。；、）】》！？：,;:!?)]}"


def wrap_plain(text, px, max_w):
    """Greedy wrap for short hand-written lines: break after a punctuation mark
    when one falls near the limit ("…2023，" / "PDF第89页…"), else per character."""
    text = str(text)
    lines, cur, cut = [], "", 0
    for i, ch in enumerate(text):
        if cur and text_width(cur + ch, px) > max_w:
            at = cut if cut > len(cur) * 0.6 else len(cur)     # keep "PDF第89页" together
            lines.append(cur[:at])
            cur = cur[at:] + ch
            cut = 0
        else:
            cur += ch
        if ch in _BREAK_AFTER:
            cut = len(cur)
    if cur:
        lines.append(cur)
    return lines


def label_size(text, font_px):
    w = int(math.ceil(text_width(text, font_px) + 34.0 * font_px / LABEL_PX + 0.5))
    return w, int(round(1.8 * font_px))


# ----------------------------------------------------------------------------- timing helpers
def first_frame(t0, fps):
    """First output frame whose time is >= t0."""
    return max(0, int(math.ceil(t0 * fps - 1e-6)))


def last_frame(t1, fps):
    """Last output frame whose time is < t1."""
    return int(math.ceil(t1 * fps - 1e-6)) - 1


def contact_run(frames_src, fps, src_t, limb):
    """(status, hold_id, run_seconds) of `limb` at source time src_t.

    run_seconds is how long the limb has been in exactly this state up to this
    frame: a one-frame brush past a hold is not standing on it.
    """
    n = len(frames_src)
    si = min(max(0, int(round(src_t * fps))), n - 1)

    def state(i):
        return (frames_src[i].get("contact_evidence") or {}).get(limb) or {}

    ev = state(si)
    status, hid = ev.get("status"), ev.get("hold_id")
    j = si
    while j > 0:
        prev = state(j - 1)
        if prev.get("status") != status or prev.get("hold_id") != hid:
            break
        j -= 1
    return status, hid, (si - j) / fps


def bridge(flags, times, max_s=BRIDGE_S):
    """Fill gaps in `flags` shorter than max_s of SOURCE time: a dropout of one or
    two tracker frames is not a release (slow motion stretches it over many output
    frames, so the gap is measured in the footage's own time)."""
    out = list(flags)
    n, i = len(out), 0
    while i < n:
        if out[i]:
            i += 1
            continue
        j = i
        while j < n and not out[j]:
            j += 1
        if 0 < i and j < n and times[j] - times[i - 1] <= max_s + 1e-9:
            for k in range(i, j):
                out[k] = True
        i = j
    return out


def support_runs(payload, fps, median_s=MEDIAN_S, min_stretch_s=MIN_STRETCH_S):
    """「N 点支撑」: limbs with status on per output frame, median-filtered over
    median_s so the read-out does not flicker with the tracker; a stretch shorter
    than min_stretch_s is under the read-out's own reaction time and is folded
    into a neighbour (the boulder draft's contact pill uses the same two rules)."""
    n = [sum(1 for l in LIMBS if ((p.get("c") or {}).get(l) or {}).get("s") == "on") for p in payload]
    if not n:
        return []
    r = max(1, int(round(median_s * fps)))
    smooth = []
    for i in range(len(n)):
        win = sorted(n[max(0, i - r):i + r + 1])
        smooth.append(win[len(win) // 2])
    for i in range(1, len(smooth) - 1):          # a single-sample step between two equal values
        if smooth[i - 1] == smooth[i + 1] != smooth[i]:
            smooth[i] = smooth[i - 1]
    # [start, end, n] stretches; fold the short ones into whichever neighbour agrees
    st, start = [], 0
    for i in range(1, len(smooth) + 1):
        if i == len(smooth) or smooth[i] != smooth[start]:
            st.append([start, i, smooth[start]])
            start = i
    min_frames = int(round(min_stretch_s * fps))
    while len(st) > 1:
        k = next((i for i, s in enumerate(st) if s[1] - s[0] < min_frames), None)
        if k is None:
            break
        s = st[k]
        if k > 0 and st[k - 1][2] == s[2]:
            st[k - 1][1] = s[1]
            st.pop(k)
        elif k + 1 < len(st) and st[k + 1][2] == s[2]:
            st[k + 1][0] = s[0]
            st.pop(k)
        elif k > 0:
            st[k - 1][1] = s[1]
            st.pop(k)
        else:
            st[1][0] = s[0]
            st.pop(0)
    merged = []                                   # a folded stretch can leave two equal neighbours
    for s in st:
        if merged and merged[-1][2] == s[2]:
            merged[-1][1] = s[1]
        else:
            merged.append(list(s))
    return [{"t0": round(a / fps, 3), "t1": round(b / fps, 3), "n": v} for a, b, v in merged]


def label_at(a, fi):
    """Where the label of arrow `a` sits at output frame fi: its home, or the
    re-placed position recorded for that frame (moves = [[fi0, fi1, x, y], ...])."""
    for r in a.get("moves") or ():
        if r[0] <= fi <= r[1]:
            return [r[2], r[3]]
    return a["home"]


def _compress(moves):
    out = []
    for fi, x, y in moves:
        if out and out[-1][1] == fi - 1 and out[-1][2] == x and out[-1][3] == y:
            out[-1][1] = fi
        else:
            out.append([fi, fi, x, y])
    return out


def _hold_id(text):
    text = str(text).strip()
    return int(text) if text.isdigit() else text


# ----------------------------------------------------------------------------- builder
class Builder:
    def __init__(self, payload, cues, beats, book, principle, view, arrow_scale, hud_top,
                 fps, frames_src, src_fps, speed_pill=True, reveal_hold_ids=None, reveal_error=None,
                 cam_dx=None):
        self.payload, self.cues, self.beats = payload, cues, beats or {}
        self.book, self.principle, self.view = book, principle, view
        self.fps, self.frames_src, self.src_fps = fps, frames_src, src_fps or fps
        self.speed_pill = bool(speed_pill)
        self.reveal_hold_ids = reveal_hold_ids
        self.reveal_error = reveal_error
        self.cam_dx = list(cam_dx) if cam_dx is not None else None
        self.lp = label_placement()
        self.errors, self.warnings = [], []
        self.n = len(payload)
        self.as_ = max(1.0, min(2.2, float(arrow_scale or 1.0)))   # same clamp as the old template
        self.hud_top = max(0, int(hud_top or 0))
        self.by_role = {}
        for c in cues:
            self.by_role.setdefault(c["role"], c)
        self._kpts = {}

    def dx_at(self, fi):
        if self.cam_dx and 0 <= fi < len(self.cam_dx):
            return float(self.cam_dx[fi])
        return 0.0

    def err(self, msg):
        self.errors.append(msg)

    # -- per-frame pose in canvas px -------------------------------------------
    def kpts(self, fi):
        ck = self._kpts.get(fi)
        if ck is None:
            k = self.payload[fi].get("k") or []
            ck = [None] * 17
            for j, p in enumerate(k[:17]):
                ck[j] = [round(v, 1) for v in self.view.pt(p)] if p else None
            self._kpts[fi] = ck
        return ck

    def joint(self, fi, name):
        js = JOINTS.get(name)
        if not js:
            return None
        pts = [p for p in (self.kpts(fi)[j] for j in js) if p]
        if not pts:
            return None
        return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))

    def body_rects(self, fi):
        # keypoints are in world canvas px; shift by horizontal tracking pan dx_at(fi)
        # into actual viewport screen px so HUD/labels avoid where the climber really is
        rects = self.lp.body_rectangles({"kpts": self.kpts(fi)}, 1.0, joints=False)
        dx = self.dx_at(fi)
        if dx:
            return [(r[0] + dx, r[1], r[2] + dx, r[3]) for r in rects]
        return rects

    # -- top panel stack -------------------------------------------------------
    def layout(self):
        cards = []
        for c in self.cues:
            b = self.beats.get("beats", {}).get(c["role"]) or {}
            title = str(b.get("label") or "").strip() or str(c.get("text") or "").strip()
            sub = str(b.get("sub") or "").strip()
            cap_w = 360 if c["role"] == "zoom" else STACK_W
            inner = cap_w - 2 * CARD_PAD_X
            t_lines = wrap_plain(title, CARD_TITLE_PX, inner)
            s_lines = wrap_plain(sub, CARD_SUB_PX, inner) if sub else []
            w = int(math.ceil(max([text_width(x, CARD_TITLE_PX) for x in t_lines] +
                                  [text_width(x, CARD_SUB_PX) for x in s_lines] + [0]) +
                              2 * CARD_PAD_X + 10))
            cards.append({"role": c["role"], "t0": c["start"], "t1": c["end"], "title": t_lines,
                          "sub": s_lines, "w": max(200, min(cap_w, w)), "label": title})
        n_sub = max([len(card["sub"]) for card in cards] + [0])
        # one height for every card of the clip: the pills under it must not jump between cues
        card_h = 2 * CARD_PAD_Y + 2 * CARD_BORDER + CARD_TITLE_LH * max([len(card["title"]) for card in cards] + [1]) + \
            (CARD_SUB_GAP + CARD_SUB_LH * n_sub if n_sub else 0)
        row_y = TOP_PANEL_Y + card_h + PANEL_GAP
        lay = {"card_y": TOP_PANEL_Y, "card_h": card_h, "card_w": max([card["w"] for card in cards] + [0]),
               "row_y": row_y, "row_h": ROW_H, "margin_x": MARGIN_X, "speed_pill_w": SPEED_PILL_W}
        pr = None
        if self.principle:
            cite = str(self.principle.get("citation") or "").strip()
            short = str(self.principle.get("short") or self.principle.get("principle_short") or "").strip()
            if not (cite and has_page_number(cite)):
                self.err("principle 的 citation 必须带书源页码（形如 p.123 或 第89页），现在是 %r" % cite)
            cite_display = cite if "核心原理" in cite else ("核心原理 · " + cite)
            t0 = next((c["start"] for c in self.cues if c["role"] == "principle"), None)
            if t0 is None:
                self.err("boulder 风格的口播需要有 principle 这一句（原理条从这句起出现）")
                t0 = self.cues[-1]["end"] if self.cues else 0.0
            # Expand body rects slightly for head (+90px above shoulders) & shoes (+90px below ankles)
            pr_body = []
            f_pr = max(0, min(self.n - 1, int(round(t0 * self.fps))))
            for fi in range(f_pr, self.n, max(1, self.fps // 5)):
                for r in self.body_rects(fi):
                    pr_body.append((r[0] - 18, r[1] - 90, r[2] + 18, r[3] + 90))

            def make_pr_layout(max_w):
                inner_w = max(240, max_w - PR_PAD_L - PR_ACCENT - PR_PAD_R - 4)
                tl = wrap_plain(short, PR_TITLE_PX, inner_w)
                cl = wrap_plain(cite_display, PR_CITE_PX, inner_w)
                bw = int(math.ceil(max([text_width(x, PR_TITLE_PX) for x in tl] +
                                       [text_width(x, PR_CITE_PX) for x in cl] + [0]) +
                                   PR_PAD_L + PR_ACCENT + PR_PAD_R + 14))
                bw = max(320, min(max_w, bw))
                bh = 2 * PR_PAD_Y + 2 * PR_BORDER + PR_TITLE_LH * len(tl) + PR_CITE_LH * len(cl)
                return tl, cl, bw, bh

            t_lines, c_lines, w_pr, h = make_pr_layout(STACK_W)
            default_x = (CANVAS_W - w_pr) // 2
            default_y = row_y + ROW_H + PANEL_GAP
            pr_x, pr_y = default_x, default_y
            if pr_body:
                def pr_overlap(cx0, cy0, bw, bh):
                    box = (cx0, self.hud_top + cy0, cx0 + bw, self.hud_top + cy0 + bh)
                    return sum(_overlap(box, r) for r in pr_body)
                if pr_overlap(default_x, default_y, w_pr, h) > 0.0:
                    candidates = []
                    for cap_w in (STACK_W, 500):
                        tl, cl, bw, bh = make_pr_layout(cap_w)
                        bot_y = max(default_y, SUBTITLE_Y - bh - 20 - self.hud_top)
                        for cx0, cy0 in (
                            ((CANVAS_W - bw) // 2, default_y),
                            (MARGIN_X, default_y),
                            (CANVAS_W - MARGIN_X - bw, default_y),
                            ((CANVAS_W - bw) // 2, bot_y),
                            (MARGIN_X, bot_y),
                            (CANVAS_W - MARGIN_X - bw, bot_y),
                        ):
                            candidates.append((pr_overlap(cx0, cy0, bw, bh), len(tl), cx0, cy0, bw, bh, tl, cl))
                    best = min(candidates, key=lambda item: (item[0], item[1]))
                    _, _, pr_x, pr_y, w_pr, h, t_lines, c_lines = best
            pr = {"short": short, "citation": cite, "t": t_lines, "c": c_lines,
                  "x": pr_x, "y": pr_y, "w": w_pr, "h": h, "t0": t0}
            lay.update({"principle_y": pr["y"], "principle_h": h})
            top_bottom = self.hud_top + (pr["y"] + h + 12 if pr["y"] == default_y else row_y + ROW_H + 12)
        else:
            self.err("boulder 风格需要 --principle（principle_short + 带页码的 citation）")
            top_bottom = self.hud_top + row_y + ROW_H + 12
        lay["principle"] = pr
        # canvas px: the whole top stack labels must stay off (chapter band included via
        # top_offset) and the band the native subtitles own
        reserved = [[0, 0, CANVAS_W, top_bottom], [0, SUBTITLE_Y, CANVAS_W, CANVAS_H]]
        if pr and pr["y"] != row_y + ROW_H + PANEL_GAP:
            reserved.append([pr["x"] - 8, self.hud_top + pr["y"] - 8,
                             pr["x"] + pr["w"] + 8, self.hud_top + pr["y"] + pr["h"] + 8])
        lay["reserved"] = reserved
        return lay, cards

    # -- highlights ------------------------------------------------------------
    def highlights(self):
        out = []
        for c in self.cues:
            spec = (self.beats.get("beats", {}).get(c["role"]) or {}).get("holds")
            if spec is None:
                continue
            items = []
            for ent in spec:
                hid = ent[0]
                role = ent[1] if len(ent) > 1 else "target"
                where = "beats.%s.holds" % c["role"]
                if role not in HOLD_ROLES:
                    self.err("%s：岩点角色 %r 只能是 target / origin / support" % (where, role))
                    continue
                outline = self.book.outline(hid) if self.book.known(hid) else None
                if not outline:
                    self.err("%s：岩点 %s 没有轮廓（route.json 里没有；用 --holds-extra 提供 GRIP 会话的 "
                             "state.json）" % (where, hid))
                    continue
                r = outline_rect(outline)
                items.append({"id": hid, "role": role,
                              "pts": [[int(round(x)), int(round(y))] for x, y in outline],
                              # a volume or rail is outlined only; a small hold is also tinted
                              "solid": (r[2] - r[0]) * (r[3] - r[1]) < 60000})
            if items:
                out.append({"beat": c["role"], "t0": c["start"], "t1": c["end"], "holds": items})
        return out

    # -- arrows ----------------------------------------------------------------
    def parse_arrow(self, spec, idx):
        where = "arrows[%d]" % idx
        kind = spec.get("kind") or ("motion" if spec.get("motion") else "force")
        beat = spec.get("beat")
        cue = self.by_role.get(beat)
        a = {"id": idx, "beat": beat, "kind": kind, "label": str(spec.get("label") or "").strip()}
        if cue is None:
            self.err("%s：beat %r 没有对应的口播 cue" % (where, beat))
            return None
        if kind == "torque":
            self.err("%s：boulder 风格不画 torque（不从 2D 证据虚构力矩）；发力写 force，位移写 motion" % where)
            return None
        if kind not in ("force", "motion"):
            self.err("%s：kind 只能是 force / motion" % where)
            return None
        if spec.get("not_before") and (kind != "force" or spec.get("from") not in LIMBS):
            self.err("%s：not_before 只用于 from 是肢体的 force 箭头（让箭头等肢体踩上岩点再亮）" % where)
            return None
        if kind == "motion":
            if spec.get("motion") not in JOINTS:
                self.err("%s：motion 箭头要写 motion（hips / shoulders / lh / rh / lf / rf）" % where)
                return None
            if spec.get("to") is not None or spec.get("from") is not None:
                self.err("%s：motion 箭头画的是「本句开始→当前」，不写 from/to；发力另写一条 force" % where)
                return None
            a["motion"] = spec["motion"]
            return a
        frm = spec.get("from")
        if frm in LIMBS:
            a["from_limb"] = frm
        elif isinstance(frm, str) and frm.startswith("hold:"):
            a["from_hold"] = _hold_id(frm[5:])
        else:
            self.err("%s：boulder 风格的 force 箭头 from 必须是肢体名（lh/rh/lf/rf，证据先于箭头）或 "
                     "hold:<id>，现在是 %r" % (where, frm))
            return None
        if spec.get("motion"):
            self.err("%s：同一条箭头不能既写 from 又写 motion；发力与位移拆成两条" % where)
            return None
        to = spec.get("to")
        if isinstance(to, str) and to in JOINTS:
            a["to_joint"] = to
        elif isinstance(to, str) and to.startswith("hold:"):
            a["to_hold"] = _hold_id(to[5:])
        elif isinstance(to, dict) and to.get("dx") is not None and to.get("dy") is not None:
            a["to_vec"] = [float(to["dx"]), float(to["dy"])]
        else:
            self.err("%s：force 箭头缺少可解析的 to（关节名 / hold:<id> / {dx,dy}），现在是 %r" % (where, to))
            return None
        nb = spec.get("not_before")
        if nb:
            if not (isinstance(nb, dict) and nb.get("limb") == a["from_limb"]):
                self.err("%s：not_before 要写成 {\"limb\": \"%s\"}（limb 就是 from 的肢体），可选 \"hold\": 岩点 id"
                         % (where, a["from_limb"]))
                return None
            a["not_before"] = {"limb": nb["limb"], "hold": nb.get("hold")}
        return a

    def arrows(self):
        out = []
        for idx, spec in enumerate(self.beats.get("arrows") or []):
            a = self.parse_arrow(spec, idx)
            if a is None:
                continue
            try:
                self._samples(a)
            except _ArrowError as exc:        # evidence gate: this arrow must not be drawn
                self.err("arrows[%d]（beat %s，「%s」）：%s" % (idx, a["beat"], a["label"] or "-", exc))
                continue
            out.append(a)
        return out

    def _tail_gap(self):
        return ARROW_W * self.as_ / 2.0 + TAIL_GAP

    def _samples(self, a):
        """Per-output-frame endpoints of one arrow (canvas px), or _ArrowError."""
        cue = self.by_role[a["beat"]]
        f0, f1 = first_frame(cue["start"], self.fps), last_frame(cue["end"], self.fps)
        if f1 < f0 or f0 >= self.n:
            raise _ArrowError("cue 时间内没有输出帧")
        f1 = min(f1, self.n - 1)
        n = f1 - f0 + 1
        samples, anchor = [None] * n, [None] * n   # anchor: 25 % along the arrow, for re-placing its label
        gap = self._tail_gap()
        if a["kind"] == "motion":
            p_start = self.joint(f0, a["motion"])
            if p_start is None:
                raise _ArrowError("本句第一帧没有 %s 的关键点" % a["motion"])
            for i in range(n):
                p1 = self.joint(f0 + i, a["motion"])
                if not p1 or math.hypot(p1[0] - p_start[0], p1[1] - p_start[1]) < MOTION_MIN_PX:
                    continue                          # too small to be an arrow: stays collapsed
                samples[i] = [p_start, p1]
                anchor[i] = (p_start[0] + 0.25 * (p1[0] - p_start[0]),
                             p_start[1] + 0.25 * (p1[1] - p_start[1]))
            a.update({"light_f": f0, "hold": None, "_outline": None})
        else:
            on = [True] * n
            if "from_hold" in a:
                hid, f_light, limb = a["from_hold"], f0, None
            else:
                limb = a["from_limb"]
                f_light = self._light_frame(a, limb, f0, f1)
                hid = (self.payload[f_light]["c"].get(limb) or {}).get("h")
                if self.reveal_hold_ids is not None and hid not in self.reveal_hold_ids:
                    self.reveal_error(a["id"], hid)
                if not self.book.known(hid):
                    raise _ArrowError("%.2fs（原片 %.2fs）%s 在 %r 上，没有可画的岩点轮廓" % (
                        f_light / self.fps, self.payload[f_light]["t"], LIMB_CN[limb], hid))
                # the arrow stays up only while the limb is really still on that hold
                on = bridge([((self.payload[f0 + i]["c"].get(limb) or {}).get("s") == "on" and
                              (self.payload[f0 + i]["c"].get(limb) or {}).get("h") == hid) for i in range(n)],
                            [self.payload[f0 + i]["t"] for i in range(n)])
            outline = self.book.outline(hid)
            if not outline:
                raise _ArrowError("岩点 %s 没有轮廓" % (hid,))
            for i in range(n):
                fi = f0 + i
                if fi < f_light or not on[i]:
                    continue
                if "to_vec" in a:
                    base = self.book.center(hid)
                    if not base:
                        continue
                    v = a["to_vec"]
                    edge = nearest_on_outline(outline, (base[0] + v[0], base[1] + v[1]))
                    vn = math.hypot(v[0], v[1])
                    u = (v[0] / vn, v[1] / vn)
                    p0 = (edge[0] + u[0] * gap, edge[1] + u[1] * gap)
                    p1 = (p0[0] + v[0], p0[1] + v[1])
                elif "to_hold" in a:
                    other = self.book.outline(a["to_hold"])
                    c0, c1 = self.book.center(hid), self.book.center(a["to_hold"])
                    if not (other and c0 and c1):
                        continue
                    e1 = nearest_on_outline(other, c0)     # edge-to-edge: neither hold is covered
                    e0 = nearest_on_outline(outline, e1)
                    d = math.hypot(e1[0] - e0[0], e1[1] - e0[1]) or 1.0
                    u = ((e1[0] - e0[0]) / d, (e1[1] - e0[1]) / d)
                    p0 = (e0[0] + u[0] * gap, e0[1] + u[1] * gap)
                    p1 = (e1[0] - u[0] * gap, e1[1] - u[1] * gap)
                else:
                    p1 = self.joint(fi, a["to_joint"])
                    if not p1:
                        continue
                    edge = nearest_on_outline(outline, p1)  # the edge point nearest the arrow's end
                    d = math.hypot(p1[0] - edge[0], p1[1] - edge[1]) or 1.0
                    u = ((p1[0] - edge[0]) / d, (p1[1] - edge[1]) / d)
                    p0 = (edge[0] + u[0] * gap, edge[1] + u[1] * gap)
                if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) < FORCE_MIN_PX:
                    continue
                samples[i] = [p0, p1]
                anchor[i] = (p0[0] + 0.25 * (p1[0] - p0[0]), p0[1] + 0.25 * (p1[1] - p0[1]))
            a.update({"light_f": f_light, "hold": hid, "_outline": outline})
            if limb:
                a["contact_s"] = round(contact_run(self.frames_src, self.src_fps,
                                                   self.payload[f_light]["t"], limb)[2], 3)
        vis = [i for i, s in enumerate(samples) if s]
        if not vis:
            self.warnings.append("arrows[%d]（beat %s，「%s」）整句没有可画的帧%s" % (
                a["id"], a["beat"], a["label"] or "-",
                "：位移小于阈值 %.0f px，自动收起" % MOTION_MIN_PX if a["kind"] == "motion" else ""))
        a.update({"t0": cue["start"], "t1": cue["end"], "f0": f0, "light": round(a["light_f"] / self.fps, 3),
                  "s": [[[int(round(v)) for v in p] for p in s] if s else None for s in samples],
                  "collapsed": n - len(vis)})
        if vis:
            a["vis"] = [f0 + vis[0], f0 + vis[-1]]
        a["_anchor"] = anchor
        return a

    def _light_frame(self, a, limb, f0, f1):
        """When the arrow may light up: the cue start, or -- not_before -- the first
        frame at which the limb has been stably on a hold for STABLE_S."""
        f_light = f0
        if a.get("not_before"):
            want = a["not_before"].get("hold")
            for fi in range(f0, f1 + 1):
                status, hid, run = contact_run(self.frames_src, self.src_fps, self.payload[fi]["t"], limb)
                if status == "on" and run >= STABLE_S - 1e-9 and (want is None or hid == want):
                    f_light = fi
                    break
            else:
                raise _ArrowError("not_before：本句内 %s 始终没有稳定接触%s（≥%.2f s）" % (
                    LIMB_CN[limb], "岩点 %s" % want if want is not None else "岩点", STABLE_S))
        status, hid, run = contact_run(self.frames_src, self.src_fps, self.payload[f_light]["t"], limb)
        if status != "on" or run < STABLE_S - 1e-9:
            if status == "on":
                state = "在岩点 %s 上仅 %.2f s，需 ≥%.2f s" % (hid, run, STABLE_S)
            else:
                state = "状态 %s，已离开岩点 %.2f s" % (status, run)
            raise _ArrowError(
                "箭头在 %.2fs 亮起时（原片 %.2fs）%s 还没有稳定接触岩点（%s）；"
                "把箭头挪到接触建立之后，或加 not_before 让它等肢体踩上" % (
                    f_light / self.fps, self.payload[f_light]["t"], LIMB_CN[limb], state))
        return f_light

    # -- labels ----------------------------------------------------------------
    def own_holds(self, a, fi=None):
        """Rectangles (viewport canvas px) of the holds this arrow is about."""
        dx = self.dx_at(fi) if fi is not None else 0.0
        own = []
        for hid in (a.get("hold"), a.get("to_hold")):
            r = self.book.rect(hid) if hid is not None else None
            if r:
                own.append([r[0] - 6 + dx, r[1] - 6, r[2] + 6 + dx, r[3] + 6])
        return own

    @staticmethod
    def box(a, c):
        return (c[0] - a["label_w"] / 2.0, c[1] - a["label_h"] / 2.0,
                c[0] + a["label_w"] / 2.0, c[1] + a["label_h"] / 2.0)

    def _place(self, anchors, size, avoid):
        """label_placement's full search (ring, then outward probes) from several
        anchors in turn: the first clean slot, else the smallest overlap found."""
        best = None
        for anc in anchors:
            centre, box, blocked = self.lp.place_label(
                anc, size, avoid, canvas=(CANVAS_W, CANVAS_H), gap=22.0, order=self.lp.LABEL_ORDER)
            if blocked <= 0.0:
                return centre, box, 0.0
            if best is None or blocked < best[2]:
                best = (centre, box, blocked)
        return best

    def _scan(self, size, avoid, seg):
        """The clear box nearest the arrow, or None. label_placement only probes a
        ring and four axis pushes around one anchor, so a free wall area beside them
        is missed; this scans the canvas on a coarse grid plus the obstacle edges (a
        slot only just wider than the label). Same test as label_placement: the
        padded box may not touch any avoid rectangle."""
        w, h = size
        pad = 8.0
        rects = [r for r in avoid if r and r[2] > r[0] and r[3] > r[1]]
        if not rects:
            return None
        xs = set(range(int(w / 2 + pad), int(CANVAS_W - w / 2 - pad) + 1, max(20, w // 4)))
        ys = set(range(int(h / 2 + pad), int(CANVAS_H - h / 2 - pad) + 1, max(16, h // 2)))
        for r in rects:
            for x in (r[0] - pad - w / 2, r[2] + pad + w / 2):
                if w / 2 + pad <= x <= CANVAS_W - w / 2 - pad:
                    xs.add(int(x))
            for y in (r[1] - pad - h / 2, r[3] + pad + h / 2):
                if h / 2 + pad <= y <= CANVAS_H - h / 2 - pad:
                    ys.add(int(y))
        best = None
        for cy in ys:
            by0, by1 = cy - h / 2 - pad, cy + h / 2 + pad
            for cx in xs:
                box = (cx - w / 2 - pad, by0, cx + w / 2 + pad, by1)
                if any(_overlap(box, r) > 0.0 for r in rects):
                    continue
                d = _dist_to_segment(seg[0], seg[1], (cx, cy))
                if best is None or d < best[0]:
                    best = (d, (float(cx), float(cy)))
        return None if best is None else best[1]

    def _home(self, a, p0, p1, avoid):
        """Where a label lives for its whole life: the clear slot nearest its own
        arrow (label_placement probes the ring around several points along it),
        else label_placement's full search and a canvas scan from the arrow.
        Returns (centre, distance from the arrow)."""
        size = (a["label_w"], a["label_h"])
        best = None
        for frac in (0.5, 0.35, 0.65, 0.2, 0.8):
            anc = (p0[0] + (p1[0] - p0[0]) * frac, p0[1] + (p1[1] - p0[1]) * frac)
            centre, _box, blocked = self.lp.place_label(
                anc, size, avoid, canvas=(CANVAS_W, CANVAS_H), gap=22.0, order=RING_ONLY)
            if blocked <= 0.0:
                d = _dist_to_segment(p0, p1, centre)
                if best is None or d < best[0]:
                    best = (d, centre)
        if best:
            return best[1], best[0]
        pts = [(p0[0] + (p1[0] - p0[0]) * f, p0[1] + (p1[1] - p0[1]) * f) for f in (0.5, 0.25, 0.75)]
        centre, _box, blocked = self._place(pts, size, avoid)
        dist = _dist_to_segment(p0, p1, centre)
        hit = self._scan(size, avoid, (p0, p1))           # nearer clean wall than any probed slot?
        if hit:
            d = _dist_to_segment(p0, p1, hit)
            if blocked > 0.0 or d < dist:
                centre, dist = hit, d
        return centre, dist

    def why_blocked(self, box, body, own, reserved, others, a, body_scale=1.0):
        """Why a label cannot sit in `box` at this frame; None when it can."""
        limit = self.lp.COVER_FRACTION * a["label_w"] * a["label_h"] * body_scale
        if any(_overlap(box, r) > limit for r in body):
            return "body"
        if any(_overlap(box, r) > 1.0 for r in own):
            return "hold"
        if any(_overlap(box, r) > 1.0 for r in reserved):
            return "panel"
        if any(_overlap(box, r) > 1.0 for r in others):
            return "label"
        if box[0] < 0 or box[1] < 0 or box[2] > CANVAS_W or box[3] > CANVAS_H:
            return "canvas"
        return None

    def labels(self, arrows, lay):
        """Place every arrow label: once at the middle of its own life, kept there;
        re-placed along the arrow (towards its tail) only while the body is under it."""
        reserved = lay["reserved"]
        labels = [a for a in arrows if a["label"] and a.get("vis")]
        claims = self.lp.LabelClaims(window=0.0)
        font_px = LABEL_PX * min(self.as_, 1.25)        # the old template's 30 px arrow label
        for a in labels:
            a["fs"] = round(font_px, 1)
            a["label_w"], a["label_h"] = label_size(a["label"], font_px)
            a["_own"] = self.own_holds(a)
        # homes in start order, so a later label steps around the earlier ones
        for a in sorted(labels, key=lambda x: (x["vis"][0], x["id"])):
            va, vb = a["vis"]
            mid = (va + vb) // 2
            # the frame nearest the middle of the visible span on which the arrow is drawn
            mid_f = next(i for i in list(range(mid, vb + 1)) + list(range(mid - 1, va - 1, -1))
                         if a["_anchor"][i - a["f0"]])
            dx = self.dx_at(mid_f)
            raw_p0, raw_p1 = a["s"][mid_f - a["f0"]]
            p0, p1 = (raw_p0[0] + dx, raw_p0[1]), (raw_p1[0] + dx, raw_p1[1])
            avoid = self.body_rects(mid_f) + self.own_holds(a, mid_f) + reserved + claims.obstacles(mid_f / self.fps)
            centre, a["_far"] = self._home(a, p0, p1, avoid)
            a["home"] = [int(round(centre[0])), int(round(centre[1]))]
            claims.add(a["t0"], a["t1"], self.box(a, a["home"]), "ar%d" % a["id"])
        # frame by frame: home unless something is under it, else the last clear spot,
        # else re-place along the arrow
        cur = [None] * len(labels)
        moves = [[] for _ in labels]
        for fi in range(self.n):
            live = [i for i, a in enumerate(labels) if a["vis"][0] <= fi <= a["vis"][1]]
            if not live:
                cur = [None] * len(labels)
                continue
            body = self.body_rects(fi)
            dx = self.dx_at(fi)
            for i in live:
                a = labels[i]
                own = self.own_holds(a, fi)
                others = [self.box(labels[j], cur[j]) for j in range(len(labels))
                          if j != i and cur[j] is not None]
                away = cur[i] is not None and cur[i] != a["home"]
                # hysteresis: a displaced label only returns home when home is clearly clear
                if self.why_blocked(self.box(a, a["home"]), body, own, reserved, others, a,
                                    0.5 if away else 1.0) is None:
                    pos = a["home"]
                elif away and self.why_blocked(self.box(a, cur[i]), body, own, reserved, others, a) is None:
                    pos = cur[i]
                else:
                    # back along the arrow, towards its tail, so it never jumps to a far corner
                    i0 = fi - a["f0"]
                    raw_anc = a["_anchor"][i0]
                    anc = (raw_anc[0] + dx, raw_anc[1]) if raw_anc else a["home"]
                    s = a["s"][i0]
                    s_scr = ((s[0][0] + dx, s[0][1]), (s[1][0] + dx, s[1][1])) if s else None
                    pts = [anc] + ([((s_scr[0][0] + s_scr[1][0]) / 2, (s_scr[0][1] + s_scr[1][1]) / 2)] if s_scr else [])
                    centre, _box, blocked = self._place(
                        pts, (a["label_w"], a["label_h"]), body + own + reserved + others)
                    if blocked > 0.0 and s_scr:               # every probed slot is taken: scan for free wall
                        hit = self._scan((a["label_w"], a["label_h"]), body + own + reserved + others, s_scr)
                        if hit:
                            centre = hit
                    pos = [int(round(centre[0])), int(round(centre[1]))]
                cur[i] = pos
                if pos != a["home"]:
                    moves[i].append([fi, pos[0], pos[1]])
        for a, mv in zip(labels, moves):
            a["moves"] = _compress(mv)
        return arrows                                  # every arrow; only the labelled ones carry home/moves

    # -- gate ------------------------------------------------------------------
    def audit(self, arrows, lay):
        """Re-check what will be emitted, from the data alone (not from the builder's
        own bookkeeping): contact at light-up, arrow tails on hold edges, labels."""
        errors, report, seen = [], [], set()
        reserved = lay["reserved"]
        labels = [a for a in arrows if a["label"] and a.get("vis")]
        stat = {a["id"]: {"max_cover": 0.0, "cover_t": None} for a in labels}
        for a in arrows:
            row = {"id": a["id"], "beat": a["beat"], "kind": a["kind"], "label": a["label"],
                   "light": a["light"], "light_src": round(self.payload[a["light_f"]]["t"], 3),
                   "frames": sum(1 for s in a["s"] if s), "collapsed": a["collapsed"]}
            if a["kind"] == "force":
                row["hold"], row["hold_from"] = a["hold"], self.book.source(a["hold"])
                row["tail_gap"] = round(self._tail_gap(), 1)
                if "from_limb" in a:
                    row["limb"] = a["from_limb"]
                    status, hid, run = contact_run(self.frames_src, self.src_fps,
                                                   self.payload[a["light_f"]]["t"], a["from_limb"])
                    row["contact_s"] = round(run, 3)
                    if status != "on" or run < STABLE_S - 1e-9:
                        errors.append("arrows[%d]（beat %s）亮起时 %s 未稳定接触岩点（%s，%.2f s）" % (
                            a["id"], a["beat"], LIMB_CN[a["from_limb"]], status, run))
                    elif hid != a["hold"]:
                        errors.append("arrows[%d]（beat %s）锚定的岩点 %s 与亮起时 %s 实际接触的 %s 不一致" % (
                            a["id"], a["beat"], a["hold"], LIMB_CN[a["from_limb"]], hid))
                # the outline is read back from the hold book, not from the builder's own cache
                outline = self.book.outline(a["hold"])
                worst = max((abs(distance_to_outline(outline, s[0]) - self._tail_gap())
                             for s in a["s"] if s), default=0.0)
                row["edge_dev_px"] = round(worst, 2)
                if worst > 2.5:
                    errors.append("arrows[%d]（beat %s）起点不在岩点 %s 的轮廓上（最大偏离 %.1f px）" % (
                        a["id"], a["beat"], a["hold"], worst))
            if a["label"] and "home" in a:            # a label whose arrow never showed has no box
                row["label_box"] = [a["label_w"], a["label_h"]]
                row["label_home"] = a["home"]
            report.append(row)
        by_id = {row["id"]: row for row in report}
        # labels: every frame they are on screen
        for fi in range(self.n):
            live = [a for a in labels if a["vis"][0] <= fi <= a["vis"][1]]
            if not live:
                continue
            body = self.body_rects(fi)
            boxes = {a["id"]: self.box(a, label_at(a, fi)) for a in live}
            for a in live:
                box = boxes[a["id"]]
                cover = max((_overlap(box, r) for r in body), default=0.0) / (a["label_w"] * a["label_h"])
                if cover > stat[a["id"]]["max_cover"]:
                    stat[a["id"]] = {"max_cover": cover, "cover_t": round(fi / self.fps, 2)}
                others = [boxes[b["id"]] for b in live if b["id"] != a["id"]]
                why = self.why_blocked(box, body, self.own_holds(a, fi), reserved, others, a)
                if why and (a["id"], why) not in seen:      # one report per label and rule
                    seen.add((a["id"], why))
                    errors.append("arrows[%d] 标签「%s」在 %.2fs 压到了%s" % (
                        a["id"], a["label"], fi / self.fps,
                        {"body": "攀爬者（超过标签面积的 %.0f%%）" % (self.lp.COVER_FRACTION * 100),
                         "hold": "它说明的岩点", "panel": "顶部面板或字幕带",
                         "label": "同一时刻的另一个标签", "canvas": "画布之外"}[why]))
        for a in labels:
            by_id[a["id"]].update({"label_max_body_cover": round(stat[a["id"]]["max_cover"], 3),
                                   "label_cover_t": stat[a["id"]]["cover_t"],
                                   "label_moved_frames": sum(r[1] - r[0] + 1 for r in a["moves"]),
                                   "label_dist_px": round(a.get("_far", 0.0))})
            if a.get("_far", 0.0) > FAR_LABEL_PX:      # readable, but it will not read as this arrow's label
                self.warnings.append("arrows[%d] 标签「%s」离箭头 %.0f px：箭头四周都被攀爬者占着，标签只能放到干净的墙面；"
                                     "句子很短的位移可以不写 label" % (a["id"], a["label"], a["_far"]))
        for a in arrows:
            shown = sum(1 for s in a["s"] if s)
            if a["kind"] == "motion" and 0 < shown < 15:
                self.warnings.append("arrows[%d]（beat %s，「%s」）位移只在 %d 帧里超过阈值 %.0f px，箭头一闪而过；"
                                     "这一句改用 force 箭头或不写 motion" % (
                                         a["id"], a["beat"], a["label"] or "-", shown, MOTION_MIN_PX))
        return errors, report


# ----------------------------------------------------------------------------- HTML
def overlay_svg(B):
    """Static SVG for highlights, arrows and labels; draw() only moves and fades them."""
    hl, ar, lb = [], [], []
    for i, h in enumerate(B["highlights"]):
        parts = []
        for k, item in enumerate(h["holds"]):
            pts = " ".join("%d,%d" % (p[0], p[1]) for p in item["pts"])
            parts.append('<polygon class="hl-under" points="%s"/>' % pts)
            parts.append('<polygon id="hl%d-%d" class="hl-line %s%s" points="%s"/>' % (
                i, k, item["role"], "" if item["solid"] else " void", pts))
        hl.append('<g id="hl%d" class="hl" opacity="0">%s</g>' % (i, "".join(parts)))
    for a in B["arrows"]:
        i, kind = a["id"], a["kind"]
        ar.append('<g id="ar%d" class="ar" opacity="0"><line id="ar%d-hs" class="halo-shaft"/>'
                  '<polygon id="ar%d-hh" class="halo-head"/><line id="ar%d-s" class="shaft %s"/>'
                  '<polygon id="ar%d-h" class="head %s"/></g>' % (i, i, i, i, kind, i, kind))
        if a["label"] and "home" in a:
            hw, hh = a["label_w"] / 2.0, a["label_h"] / 2.0
            lb.append('<g id="lb%d" class="lb" opacity="0" transform="translate(%d,%d)">' % (
                i, a["home"][0], a["home"][1]))
            lb.append('<rect class="lb-bg" x="%.1f" y="%.1f" width="%d" height="%d" rx="10"/>' % (
                -hw, -hh, a["label_w"], a["label_h"]))
            lb.append('<rect class="lb-line %s" x="%.1f" y="%.1f" width="%d" height="%d" rx="10"/>' % (
                kind, -hw, -hh, a["label_w"], a["label_h"]))
            lb.append('<text class="lb-t %s" font-size="%s">%s</text></g>' % (
                kind, a["fs"], _html.escape(a["label"])))
    return "".join(hl), "".join(ar), "".join(lb)


def card_html(cards):
    clips, tweens = [], []
    for i, card in enumerate(cards):
        cs, ce = card["t0"], card["t1"]
        body = "".join('<div class="card-t">%s</div>' % _html.escape(x) for x in card["title"]) + \
            "".join('<div class="card-s">%s</div>' % _html.escape(x) for x in card["sub"])
        clips.append('<div id="card%d" class="clip card" data-start="%.2f" data-duration="%.2f" '
                     'data-track-index="%d" style="width:%dpx"><div id="cardin%d" class="card-in" '
                     'style="opacity:0">%s</div></div>' % (
                         i, max(0.0, cs - 0.15), (ce - cs) + 0.60, 4 + i, card["w"], i, body))
        next_start = cards[i + 1]["t0"] if i + 1 < len(cards) else None
        exit_at = ce + 0.1 if next_start is None else min(ce + 0.1, next_start - 0.35)
        tweens.append('tl.fromTo("#cardin%d", {opacity:0, y:14}, {opacity:1, y:0, duration:0.35, '
                      'ease:"power3.out"}, %.2f);' % (i, max(0.0, cs - 0.1)))
        tweens.append('tl.to("#cardin%d", {opacity:0, y:-8, duration:0.15, ease:"power2.in"}, %.2f);'
                      % (i, exit_at))
        tweens.append('tl.set("#cardin%d", {opacity:0}, %.2f);' % (i, exit_at + 0.16))
    return "\n        ".join(clips), "\n      ".join(tweens)


def principle_html(pr):
    if not pr:
        return "", ""
    body = "".join('<div class="pr-t">%s</div>' % _html.escape(x) for x in pr["t"]) + \
        "".join('<div class="pr-c">%s</div>' % _html.escape(x) for x in pr["c"])
    clip = ('<div id="principle" class="principle" style="left:%dpx;top:%dpx;width:%dpx">'
            '<div id="principle-in" class="principle-in" style="opacity:0">%s</div></div>'
            % (pr["x"], pr["y"], pr["w"], body))
    tween = ('tl.fromTo("#principle-in", {opacity:0, y:16}, {opacity:1, y:0, duration:0.5}, %.2f);'
             % (pr["t0"] + 0.05))
    return clip, tween


def render_html(template, B, dur, adur, hud_top):
    """Fill explainer_boulder_template.html from the precomputed overlay."""
    hl, ar, lb = overlay_svg(B)
    clips, tweens = card_html(B["cards"])
    pr_clip, pr_tween = principle_html(B["principle"])
    fx, fy, fw, fh = B["film"]
    lay = B["layout"]
    rep = {
        "{{DUR}}": "%.3f" % dur, "{{ADUR}}": "%.3f" % float(adur),
        "{{FX}}": "%.2f" % fx, "{{FY}}": "%.2f" % fy, "{{FW}}": "%.2f" % fw, "{{FH}}": "%.2f" % fh,
        "{{HL}}": hl, "{{ARROWS}}": ar, "{{LABELS}}": lb,
        "{{CARDS}}": clips, "{{CARD_TWEENS}}": tweens,
        "{{PRINCIPLE}}": pr_clip, "{{PRINCIPLE_TWEEN}}": pr_tween,
        "{{CARD_H}}": str(lay["card_h"]), "{{CARD_Y}}": str(lay["card_y"]),
        "{{ROW_Y}}": str(lay["row_y"]), "{{MARGIN_X}}": str(MARGIN_X),
        "{{HUD_TOP}}": str(int(hud_top or 0)),
        "{{BOULDER_ARROW_LINE}}": str(B["arrow_w"]),
        "{{BOULDER_HALO_LINE}}": str(B["halo_w"]),
    }
    for k, v in rep.items():
        template = template.replace(k, v)
    return template


# ----------------------------------------------------------------------------- entry
def build(payload, cues, beats, holds, extra_holds, anchors, principle, crop, canvas, anchor,
          arrow_scale, hud_top, fps, frames_src, src_fps=None, speed_pill=True,
          reveal_hold_ids=None, reveal_error=None, cam_dx=None):
    """-> (data["boulder"], audit). The audit lists every broken gate; the caller
    writes it to boulder_audit.json and exits non-zero when errors is not empty."""
    try:
        view = View(payload, canvas, anchor)
    except GateError as exc:
        return None, _failed_audit(exc, hud_top)
    b = Builder(payload, cues, beats, HoldBook(holds, extra_holds, anchors, view), principle, view,
                arrow_scale, hud_top, fps, frames_src, src_fps, speed_pill,
                reveal_hold_ids, reveal_error, cam_dx=cam_dx)
    lay, cards = b.layout()
    highlights = b.highlights()
    arrows = b.labels(b.arrows(), lay)
    gate, report = b.audit(arrows, lay)
    errors = b.errors + gate
    audit = {"ok": not errors, "style": "boulder", "hud_top": b.hud_top, "errors": errors,
             "warnings": list(b.warnings), "arrows": report, "highlights": len(highlights),
             "contacts": support_runs(payload, fps), "principle": lay["principle"],
             "layout": {k: v for k, v in lay.items() if k != "principle"},
             "note": ("force 箭头起点 = 肢体亮起时实际接触岩点的轮廓边缘；标签避开攀爬者（≤%.0f%% 面积）、"
                      "它说明的岩点、顶部面板/字幕带与同一时刻的其它标签" % (b.lp.COVER_FRACTION * 100))}
    if errors:
        return None, audit
    B = {"v": 1, "style": "boulder", "canvas": [CANVAS_W, CANVAS_H],
         # where the re-timed footage sits on the canvas (base coords; cam_dx pans it when tracking)
         "film": [round(v, 2) for v in view.film(crop)],
         "cam_dx": list(b.cam_dx) if b.cam_dx is not None else None,
         "grow_s": GROW_S, "fade_out_s": FADE_OUT_S, "hl_fade_s": HL_FADE_S,
         "label_fade_in_s": LABEL_FADE_IN_S,
         # 抱石技能的箭头几何，arrow_scale 整体放大
         "arrow_w": round(ARROW_W * b.as_, 1), "halo_w": round(ARROW_W * b.as_ + HALO_EXTRA, 1),
         "head_len": round(HEAD_LEN * b.as_, 1), "head_half": round(HEAD_HALF * b.as_, 1),
         "highlights": highlights,
         "arrows": [{k: v for k, v in a.items() if not k.startswith("_")} for a in arrows],
         "contacts": audit["contacts"], "cards": cards, "layout": audit["layout"],
         "principle": lay["principle"], "speed_pill": b.speed_pill}
    return B, audit


def _failed_audit(exc, hud_top):
    return {"ok": False, "style": "boulder", "hud_top": int(max(0, hud_top or 0)),
            "errors": [str(exc)], "warnings": [], "arrows": [], "highlights": 0,
            "contacts": [], "principle": None, "layout": None}
