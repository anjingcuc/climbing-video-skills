"""Biomechanics of the main track -> biomech.json.

Pipeline: main-track detections -> gap-limited interpolation -> Savitzky-Golay
smoothing -> joint angles and leg extension -> whole-body CoM (Winter/Dempster)
-> limb support proxy (velocity hysteresis) -> climbing gate -> balance state
machine -> support polygon (convex hull) and barn-door arm -> CoM transfers.

2D image-plane approximation: valid for climbing, where movement is mostly
parallel to the wall plane.

Two things this engine refuses to invent: a frame without a main-track
detection gets no pose (short dropouts are bridged, long ones are not, and
nothing is extrapolated past the first or last detection), and a joint that
was never localised neither supports the body nor weighs in the CoM.
"""
from __future__ import annotations

import argparse
import math
import sys

import numpy as np

import poseio

KP = {name: i for i, name in enumerate(poseio.KEYPOINT_NAMES)}
LIMBS = poseio.LIMBS
LIMB_JOINT = poseio.LIMB_INDEX          # limb code -> keypoint index of its tip

# Winter (2009) Table 4.1, Dempster-based. mass fraction / CM from proximal end
SEGMENTS = {
    "head":   {"m": 0.081,  "f": None},   # placed at ear-mid (fallback: nose, then shoulder-mid)
    "trunk":  {"m": 0.497,  "f": 0.45},   # hip-mid -> shoulder-mid
    "uarm":   {"m": 0.028,  "f": 0.436},  # shoulder -> elbow
    "farm":   {"m": 0.016,  "f": 0.682},  # elbow -> wrist
    "hand":   {"m": 0.006,  "f": 1.0},    # approximated at wrist
    "thigh":  {"m": 0.100,  "f": 0.433},  # hip -> knee
    "shank":  {"m": 0.0465, "f": 0.433},  # knee -> ankle
    "foot":   {"m": 0.0145, "f": 1.0},    # approximated at ankle
}

DEFAULTS = {
    "min_conf": 0.30,            # keypoint confidence floor
    "max_gap_s": 0.5,            # gaps up to this long are bridged; longer ones stay "no pose"
    "smooth_win": 9,             # Savitzky-Golay window (frames)
    "smooth_order": 2,
    "speed_half_window": 5,      # limb speed from displacement over +/- these frames
    # Calibrated on the two fixture clips (references/thresholds.md): a limb resting
    # on a hold still sways at up to ~0.2 torso lengths/s, a moving limb swings at 1+
    "support_on_speed": 0.20,    # limb tip slower than this (torso/s) for on_frames -> supporting
    "support_off_speed": 1.00,   # faster than this for off_frames -> released
    "on_frames": 4,
    "off_frames": 3,
    "climb_hip_rise": 0.6,       # hips at least this many torso lengths above the standing baseline
    "transfer_min_off_s": 0.25,  # a limb off shorter than this is not a transfer
    "transfer_min_disp": 0.20,   # CoM must move this far (torso) across the move
}

STATE_BY_COUNT = {4: "four_point", 3: "three_point", 2: "two_point", 1: "one_point"}


# ---------- cleaning ----------

def _bridge(values, ok, max_gap):
    """Linear interpolation across gaps of at most max_gap frames; longer gaps
    and everything before the first / after the last confident frame stay NaN."""
    if not ok.any():
        return values.copy()
    n = len(values)
    idx = np.arange(n)
    prev = np.maximum.accumulate(np.where(ok, idx, -1))
    nxt = np.minimum.accumulate(np.where(ok, idx, n)[::-1])[::-1]
    out = values.copy()
    gap = ~ok & (prev >= 0) & (nxt < n) & ((nxt - prev) <= max_gap)
    a, b = prev[gap], nxt[gap]
    weight = (idx[gap] - a) / (b - a)
    out[gap] = values[a] + weight * (values[b] - values[a])
    return out


def clean_keypoints(kpts_list, fps, min_conf=DEFAULTS["min_conf"], max_gap_s=DEFAULTS["max_gap_s"]):
    """(N,17,2) positions of the main track; NaN where there is no pose.

    kpts_list: per frame, 17 x [x, y, conf] or None (no detection). Each joint
    is interpolated only across gaps shorter than max_gap_s and never beyond
    the frames where it was actually localised.
    """
    n = len(kpts_list)
    P = np.full((n, 17, 2), np.nan)
    ok = np.zeros((n, 17), bool)
    for i, kpts in enumerate(kpts_list):
        if not kpts:
            continue
        for j, (x, y, c) in enumerate(kpts):
            if c >= min_conf:
                P[i, j] = (x, y)
                ok[i, j] = True
    max_gap = max(1, int(round(max_gap_s * fps)))
    for j in range(17):
        for d in range(2):
            P[:, j, d] = _bridge(P[:, j, d], ok[:, j], max_gap)
    return P


def smooth(P, win=DEFAULTS["smooth_win"], order=DEFAULTS["smooth_order"]):
    """Savitzky-Golay along time; NaN columns stay NaN instead of being parked at the origin."""
    from scipy.signal import savgol_filter  # deferred: keeps the pure helpers import-light
    S = P.copy()
    n = len(P)
    w = min(win, n if n % 2 == 1 else n - 1)
    for j in range(17):
        for d in range(2):
            col = S[:, j, d]
            bad = np.isnan(col)
            if bad.all() or w < max(3, order + 2):
                continue
            filled = col.copy()
            if bad.any():
                filled[bad] = np.nanmedian(col)
            S[:, j, d] = savgol_filter(filled, w, order)
            S[bad, j, d] = np.nan
    return S


# ---------- angles, scale, extension ----------

def angle_at(a, b, c):
    """Angle ABC in degrees at b, NaN-safe vectorized."""
    v1, v2 = a - b, c - b
    n1 = np.linalg.norm(v1, axis=-1)
    n2 = np.linalg.norm(v2, axis=-1)
    cos = np.sum(v1 * v2, axis=-1) / np.maximum(n1 * n2, 1e-9)
    return np.degrees(np.arccos(np.clip(cos, -1, 1)))


def compute_angles(P):
    """Joint flexion angles in degrees (180 = straight), per side."""
    A = {}
    for side in "lr":
        s, e, w = KP[f"{side}sho"], KP[f"{side}el"], KP[f"{side}wr"]
        h, k, a = KP[f"{side}hip"], KP[f"{side}knee"], KP[f"{side}ank"]
        A[f"{side}el"] = angle_at(P[:, s], P[:, e], P[:, w])     # elbow flexion
        A[f"{side}sho"] = angle_at(P[:, e], P[:, s], P[:, h])    # shoulder
        A[f"{side}hip"] = angle_at(P[:, s], P[:, h], P[:, k])    # hip flexion
        A[f"{side}knee"] = angle_at(P[:, h], P[:, k], P[:, a])   # knee flexion
    return A


def leg_extension(P):
    """Leg extension ratio per side: |hip - ankle| / leg length.

    Leg length is the clip's own 95th percentile of the thigh plus that of the
    shank, i.e. the longest each bone segment appears in the image plane. 1.0
    is a straight leg seen in the plane; smaller is more bent or foreshortened.
    Returns ({side -> (N,)}, {side -> leg length in px}).
    """
    ext, leg_len = {}, {}
    for side in "lr":
        h, k, a = P[:, KP[f"{side}hip"]], P[:, KP[f"{side}knee"]], P[:, KP[f"{side}ank"]]
        thigh = np.linalg.norm(h - k, axis=-1)
        shank = np.linalg.norm(k - a, axis=-1)
        length = _p95(thigh) + _p95(shank)
        leg_len[side] = float(length)
        ext[side] = np.linalg.norm(h - a, axis=-1) / length if np.isfinite(length) and length > 0 \
            else np.full(len(P), np.nan)
    return ext, leg_len


def _p95(values):
    finite = values[np.isfinite(values)]
    return float(np.percentile(finite, 95)) if finite.size else float("nan")


def body_scale(P):
    """Median shoulder-mid to hip-mid distance = 1 body unit (torso)."""
    sho_mid = (P[:, KP["lsho"]] + P[:, KP["rsho"]]) / 2
    hip_mid = (P[:, KP["lhip"]] + P[:, KP["rhip"]]) / 2
    d = np.linalg.norm(sho_mid - hip_mid, axis=-1)
    return float(np.nanmedian(d)) if np.isfinite(d).any() else float("nan"), sho_mid, hip_mid


# ---------- centre of mass ----------

def compute_com(P):
    """Whole-body CoM as the mass-weighted mean of the segment centres that are
    available in that frame; NaN where the trunk is missing."""
    n = len(P)
    com = np.full((n, 2), np.nan)

    def seg(p_prox, p_dist, f):
        return p_prox + f * (p_dist - p_prox)

    parts = []
    for side in "lr":
        s, e, w = P[:, KP[f"{side}sho"]], P[:, KP[f"{side}el"]], P[:, KP[f"{side}wr"]]
        h, k, a = P[:, KP[f"{side}hip"]], P[:, KP[f"{side}knee"]], P[:, KP[f"{side}ank"]]
        parts += [
            (SEGMENTS["uarm"]["m"], seg(s, e, SEGMENTS["uarm"]["f"])),
            (SEGMENTS["farm"]["m"], seg(e, w, SEGMENTS["farm"]["f"])),
            (SEGMENTS["hand"]["m"], w),
            (SEGMENTS["thigh"]["m"], seg(h, k, SEGMENTS["thigh"]["f"])),
            (SEGMENTS["shank"]["m"], seg(k, a, SEGMENTS["shank"]["f"])),
            (SEGMENTS["foot"]["m"], a),
        ]
    sho_mid = (P[:, KP["lsho"]] + P[:, KP["rsho"]]) / 2
    hip_mid = (P[:, KP["lhip"]] + P[:, KP["rhip"]]) / 2
    parts.append((SEGMENTS["trunk"]["m"], seg(hip_mid, sho_mid, SEGMENTS["trunk"]["f"])))
    ear_mid = (P[:, KP["lear"]] + P[:, KP["rear"]]) / 2
    head = sho_mid.copy()
    nose_ok = np.isfinite(P[:, KP["nose"]]).all(axis=-1)
    head[nose_ok] = P[nose_ok, KP["nose"]]
    ear_ok = np.isfinite(ear_mid).all(axis=-1)
    head[ear_ok] = ear_mid[ear_ok]
    parts.append((SEGMENTS["head"]["m"], head))

    acc = np.zeros((n, 2))
    mass = np.zeros(n)
    for m, pt in parts:
        valid = np.isfinite(pt).all(axis=-1)
        acc[valid] += m * pt[valid]
        mass[valid] += m
    trunk_ok = np.isfinite(hip_mid).all(axis=-1) & np.isfinite(sho_mid).all(axis=-1)
    has = trunk_ok & (mass > 0)
    com[has] = acc[has] / mass[has, None]
    return com


# ---------- support proxy ----------

def detect_support(P, torso, fps, half_window=DEFAULTS["speed_half_window"],
                   on_speed=DEFAULTS["support_on_speed"], off_speed=DEFAULTS["support_off_speed"],
                   on_frames=DEFAULTS["on_frames"], off_frames=DEFAULTS["off_frames"]):
    """Support = limb tip stationary (hysteresis, normalised by torso).

    Speed is estimated from the centered displacement over +/- half_window
    frames so keypoint jitter is averaged out, then median-filtered before the
    hysteresis. A limb tip that is not localised never supports.
    Returns ({limb -> bool (N,)}, {limb -> speed in torso/s (N,)}).
    """
    from scipy.ndimage import median_filter  # deferred: keeps the pure helpers import-light
    n = len(P)
    idx = np.arange(n)
    iu = np.minimum(idx + half_window, n - 1)
    il = np.maximum(idx - half_window, 0)
    dt = (iu - il) / fps
    dt[dt == 0] = 1 / fps
    support, speed = {}, {}
    for limb in LIMBS:
        j = LIMB_JOINT[limb]
        d = np.linalg.norm(P[iu, j] - P[il, j], axis=-1)
        with np.errstate(invalid="ignore"):
            sp = median_filter(d / dt / max(torso, 1e-6), size=5)
        sp[~np.isfinite(P[:, j, 0])] = np.nan      # missing tip: unknown speed, never slow
        on = np.zeros(n, bool)
        cnt_on = cnt_off = 0
        state = False
        for i in range(n):
            s = sp[i] if np.isfinite(sp[i]) else 99.0
            if state:
                cnt_off = cnt_off + 1 if s > off_speed else 0
                if cnt_off >= off_frames:
                    state, cnt_off = False, 0
            else:
                cnt_on = cnt_on + 1 if s < on_speed else 0
                if cnt_on >= on_frames:
                    state, cnt_on = True, 0
            on[i] = state
        support[limb], speed[limb] = on, sp
    return support, speed


def climbing_mask(hip_y, torso, rise=DEFAULTS["climb_hip_rise"]):
    """Climbing = hips raised more than `rise` torso lengths above the standing
    baseline, the 90th percentile of hip height over the clip."""
    finite = np.isfinite(hip_y)
    out = np.zeros(len(hip_y), bool)
    if finite.any() and np.isfinite(torso):
        stand_y = np.nanpercentile(hip_y[finite], 90)
        out[finite] = hip_y[finite] < stand_y - rise * torso
    return out


# ---------- geometry ----------

def cross2(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def support_hull(points):
    """Convex hull of the supporting limb tips as [[x, y], ...] (Andrew's
    monotone chain; collinear points drop out, so a degenerate hull is a segment)."""
    pts = sorted((float(p[0]), float(p[1])) for p in points)
    if len(pts) <= 2:
        return [list(p) for p in pts]
    lower = []
    for p in pts:
        while len(lower) >= 2 and cross2(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross2(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return [list(p) for p in lower[:-1] + upper[:-1]]


def dist_point_seg(p, a, b):
    ab = b - a
    L = np.linalg.norm(ab)
    if L < 1e-9:
        return float(np.linalg.norm(p - a))
    t = np.clip((p - a) @ ab / (L * L), 0, 1)
    return float(np.linalg.norm(p - a - t * ab))


def point_in_poly(p, poly):
    """(inside, distance in px to the nearest edge) for a convex polygon in order.
    Works for any vertex orientation; 2 points behave as a segment, never inside."""
    pts = np.asarray(poly, dtype=float)
    if len(pts) < 3:
        if len(pts) == 2:
            return False, dist_point_seg(p, pts[0], pts[1])
        if len(pts) == 1:
            return False, float(np.linalg.norm(p - pts[0]))
        return False, 0.0
    v = pts - p
    turns = v[:, 0] * np.roll(v[:, 1], -1) - v[:, 1] * np.roll(v[:, 0], -1)
    inside = bool((turns >= 0).all() or (turns <= 0).all())
    margin = min(dist_point_seg(p, pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts)))
    return inside, margin


def point_in_tri(p, a, b, c):
    return point_in_poly(p, [a, b, c])


def transfer_kind(state_before, state_after):
    """A transfer that starts and ends in three-point balance is a three-point
    transfer; everything else is a plain weight shift."""
    if state_before == state_after == "three_point":
        return "three_point_transfer"
    return "weight_shift"


# ---------- the summary ----------

def _r(v, digits=1):
    if v is None:
        return None
    return round(float(v), digits) if np.isfinite(v) else None


def _xy(p):
    return None if not np.isfinite(p).all() else [round(float(p[0]), 1), round(float(p[1]), 1)]


def _com_speed(com, fps, torso):
    if len(com) < 2:
        return np.full(len(com), np.nan)
    return np.linalg.norm(np.gradient(com, axis=0) * fps, axis=-1) / max(torso, 1e-6)


def _check_pair(meta, subject):
    if subject.get("n_frames") != meta["n_frames"] or subject.get("fps") != meta["fps"]:
        raise poseio.ProductError(
            "subject.json does not describe this ledger (n_frames or fps differ): run select on it again")
    if not isinstance(subject.get("main_track_id"), int):
        raise poseio.ProductError("subject.json has no integer main_track_id")


def main_kpts(frames, subject):
    """Per-frame keypoints of the main track (17 x [x, y, conf]) or None,
    with the reviewed reliable bounds applied: outside them there is no pose."""
    dets = poseio.main_detections(frames, subject["main_track_id"])
    bounds = subject.get("reliable_bounds_s")
    if bounds:
        dets = [None if (d is not None and not (bounds[0] <= fr["t"] <= bounds[1])) else d
                for d, fr in zip(dets, frames)]
    return [d["kpts"] if d else None for d in dets]


def analyze(ledger_path, subject_path, out_path, on_speed=None, off_speed=None):
    params = dict(DEFAULTS)
    if on_speed is not None:
        params["support_on_speed"] = on_speed
    if off_speed is not None:
        params["support_off_speed"] = off_speed

    meta, frames = poseio.read_ledger(ledger_path)
    subject = poseio.read_json(subject_path)
    _check_pair(meta, subject)
    fps, n = meta["fps"], meta["n_frames"]

    kpts_list = main_kpts(frames, subject)
    P = clean_keypoints(kpts_list, fps, params["min_conf"], params["max_gap_s"])
    S = smooth(P, params["smooth_win"], params["smooth_order"])
    angles = compute_angles(S)
    ext, leg_len = leg_extension(S)
    com = compute_com(S)
    torso, _, hip_mid = body_scale(S)
    usable = np.isfinite(com[:, 0])
    if not usable.any():
        raise poseio.ProductError("the main track has no usable pose inside the reviewed reliable bounds")

    support, speed = detect_support(S, torso, fps, params["speed_half_window"],
                                    params["support_on_speed"], params["support_off_speed"],
                                    params["on_frames"], params["off_frames"])
    climbing = climbing_mask(hip_mid[:, 1], torso, params["climb_hip_rise"])
    com_speed = _com_speed(com, fps, torso)

    out_frames = []
    for i in range(n):
        if not usable[i]:
            out_frames.append({
                "i": i, "t": round(i / fps, 3), "kpts": None, "angles": {},
                "leg_ext": {"l": None, "r": None}, "com": None, "com_speed": None,
                "limbs": {limb: {"xy": None, "speed": None} for limb in LIMBS},
                "support": {limb: False for limb in LIMBS}, "n_support": 0,
                "climbing": False, "state": None, "state_since": None,
                "support_poly": None, "com_in_support": None, "support_margin": None,
                "barn_door": None,
            })
            continue
        sup = {limb: bool(support[limb][i]) for limb in LIMBS}
        count = sum(sup.values())
        state = STATE_BY_COUNT.get(count, "no_support") if climbing[i] else "idle"
        if out_frames and out_frames[-1]["state"] == state:
            since = out_frames[-1]["state_since"]
        else:
            since = round(i / fps, 2)

        tips = {limb: S[i, LIMB_JOINT[limb]] for limb in LIMBS if sup[limb]}
        poly = support_hull(list(tips.values())) if len(tips) >= 2 else []
        inside = margin = barn = None
        if len(poly) >= 3:
            inside, margin = point_in_poly(com[i], poly)
        elif len(poly) == 2:
            inside, margin = False, dist_point_seg(com[i], np.array(poly[0]), np.array(poly[1]))
        if state == "three_point":
            # barn-door: gravity moment about the line joining the two
            # same-type contacts, resisted only by the third limb
            hands = [limb for limb in tips if limb in ("lh", "rh")]
            same = hands if len(hands) == 2 else [limb for limb in tips if limb in ("lf", "rf")]
            a, b = tips[same[0]], tips[same[1]]
            ab = b - a
            barn = abs(ab[0] * (com[i, 1] - a[1]) - ab[1] * (com[i, 0] - a[0])) \
                / max(np.linalg.norm(ab), 1e-9) / torso

        out_frames.append({
            "i": i, "t": round(i / fps, 3),
            "kpts": [_xy(p) for p in S[i]],
            "angles": {name: _r(values[i], 1) for name, values in angles.items() if np.isfinite(values[i])},
            "leg_ext": {side: _r(ext[side][i], 3) for side in "lr"},
            "com": _xy(com[i]),
            "com_speed": _r(com_speed[i], 2),
            "limbs": {limb: {"xy": _xy(S[i, LIMB_JOINT[limb]]), "speed": _r(speed[limb][i], 2)}
                      for limb in LIMBS},
            "support": sup,
            "n_support": count,
            "climbing": bool(climbing[i]),
            "state": state,
            "state_since": since,
            "support_poly": [[round(float(x), 1), round(float(y), 1)] for x, y in poly] if poly else None,
            "com_in_support": inside,
            "support_margin": _r(margin / torso, 3) if margin is not None else None,
            "barn_door": _r(barn, 2),
        })

    events = _transfers(support, usable, climbing, com, out_frames, torso, fps, params)
    states = [f["state"] for f in out_frames]
    barns = [f["barn_door"] for f in out_frames if f["barn_door"] is not None]
    stats = {
        "fps": fps, "n_frames": n,
        "torso_px": _r(torso),
        "leg_len_px": {side: _r(leg_len[side]) for side in "lr"},
        "duration_s": round(n / fps, 2),
        "pose_frames": int(usable.sum()),
        "pose_rate": round(float(usable.mean()), 4),
        "climbing_s": round(float(climbing.sum()) / fps, 2),
        "state_s": {s: round(states.count(s) / fps, 2) for s in poseio.STATES},
        "transfers": len(events),
        "max_barn_door": round(max(barns), 2) if barns else None,
    }
    doc = {
        "schema": poseio.BIOMECH_SCHEMA,
        "source": {"ledger": str(ledger_path), "subject": str(subject_path),
                   "main_track_id": subject["main_track_id"],
                   "reliable_bounds_s": subject.get("reliable_bounds_s")},
        "fps": fps, "n_frames": n,
        "torso_px": _r(torso), "leg_len_px": {side: _r(leg_len[side]) for side in "lr"},
        "params": params,
        "stats": stats,
        "frames": out_frames,
        "events": events,
    }
    poseio.write_json(out_path, doc)
    return doc


def _transfers(support, usable, climbing, com, out_frames, torso, fps, params):
    """CoM transfer events: per-limb break -> recontact episodes whose CoM moved."""
    n = len(com)
    episodes = []
    max_gap = int(4.0 * fps)
    min_off = int(params["transfer_min_off_s"] * fps)
    for limb in LIMBS:
        on = support[limb]
        i = 1
        while i < n:
            broke = (usable[i] and on[i - 1] and not on[i]
                     and on[max(0, i - 8):i].sum() >= 6)
            if not broke:
                i += 1
                continue
            j, recontact = i, None
            while j < min(n, i + max_gap):
                if usable[j] and on[j] and on[j:j + 5].sum() >= 4:
                    recontact = j
                    break
                j += 1
            if recontact is not None and recontact - i >= min_off:
                episodes.append((limb, i, recontact))
            i = (recontact or i) + 1

    # merge time-overlapping episodes of different limbs into one event
    episodes.sort(key=lambda e: e[1])
    merged = []
    for limb, a, b in episodes:
        if merged and a < merged[-1][2]:        # true overlap, not just adjacency
            merged[-1][0].append(limb)
            merged[-1][2] = max(merged[-1][2], b)
        else:
            merged.append([[limb], a, b])

    events = []
    for limbs, a, b in merged:
        if not (climbing[a] or climbing[b]):
            continue                             # limb moves on the ground are not transfers
        i0 = max(0, a - int(0.4 * fps))          # CoM displacement across the whole move cycle:
        i1 = min(n - 1, b + int(0.6 * fps))      # the weight shifts while the limb is off
        c0, c1 = com[i0], com[i1]
        if not (np.isfinite(c0).all() and np.isfinite(c1).all()):
            continue
        dx = (c1[0] - c0[0]) / torso
        dy = (c1[1] - c0[1]) / torso
        if math.hypot(dx, dy) <= params["transfer_min_disp"]:
            continue
        before, after = out_frames[max(0, a - 1)]["state"], out_frames[min(n - 1, b + 2)]["state"]
        events.append({
            "t0": round(a / fps, 2), "t1": round(b / fps, 2), "dur": round((b - a) / fps, 2),
            "moved": sorted(set(limbs)),
            "dx": round(dx, 2), "dy": round(dy, 2), "disp": round(math.hypot(dx, dy), 2),
            "state_before": before, "state_after": after,
            "kind": transfer_kind(before, after),
        })
    return events


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(
        description="Biomechanics summary (biomech.json) of the main track in a pose ledger.")
    ap.add_argument("ledger", help="pose.jsonl")
    ap.add_argument("subject", help="subject.json of the same ledger")
    ap.add_argument("-o", "--out", required=True, help="biomech.json path")
    ap.add_argument("--on-speed", type=float, default=None,
                    help="limb tip speed (torso/s) below which a limb counts as supporting; "
                         "raise it when the climber is small in frame and keypoint noise is high")
    ap.add_argument("--off-speed", type=float, default=None,
                    help="limb tip speed (torso/s) above which a supporting limb is released")
    args = ap.parse_args(argv)
    doc = analyze(args.ledger, args.subject, args.out, args.on_speed, args.off_speed)
    print(f"biomech: {args.out}")
    print(json_dump(doc["stats"]))
    print(f"events={len(doc['events'])}")
    return 0


def json_dump(obj):
    import json
    return json.dumps(obj, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    sys.exit(main())
