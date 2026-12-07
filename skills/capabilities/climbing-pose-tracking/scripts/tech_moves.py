"""Rule-based climbing technique detectors on the biomechanics summary (biomech.json).

The detector library and the reason behind every threshold are defined once,
in references/techniques.md; the numbers shared with other skills (dyno gate,
knee angle, leg extension) are in references/thresholds.md. This module is
their executable form.

phases: held postures - side_on / heel_hook / cross_feet / match_hands /
        straight_arm / flagging / drop_knee / lock_off / knee_bar
events: momentary moves - high_step / foot_swap / cross_hands / rock_over /
        dyno / mantle

All thresholds are torso-normalised; image y grows downward. A limb counts as
"on" when biomech.json's support proxy says so, and frames without a pose
never trigger anything.
"""
from __future__ import annotations

import argparse
import sys
import warnings

import numpy as np
from scipy.ndimage import binary_opening, uniform_filter1d

import poseio

LIMBS = poseio.LIMBS
# keypoint indices
SHO, EL, WR, HIP, KNEE, ANK = 5, 7, 9, 11, 13, 15

# dyno gate (references/thresholds.md): both feet off for a brief flight, and a
# fast upward CoM. Longer "flights" are a lower-off or a fall, not a dyno.
DYNO_MIN_AIR_S = 0.25
DYNO_MAX_AIR_S = 2.0
DYNO_MIN_RISE = 1.0          # torso lengths / s


def _stack(frames):
    """Arrays (N, ...) from biomech frames; a missing pose is NaN and never supports."""
    N = len(frames)
    K = np.full((N, 17, 2), np.nan)
    support = {k: np.zeros(N, bool) for k in LIMBS}
    climbing = np.zeros(N, bool)
    com = np.full((N, 2), np.nan)
    angles = {a: np.full(N, np.nan) for a in ("lel", "rel", "lknee", "rknee")}
    for i, f in enumerate(frames):
        if f.get("kpts"):
            for j, p in enumerate(f["kpts"]):
                if p:
                    K[i, j] = p
        for k in support:
            support[k][i] = bool(f["support"].get(k))
        climbing[i] = bool(f["climbing"])
        if f.get("com"):
            com[i] = f["com"]
        for a in angles:
            v = f.get("angles", {}).get(a)
            if v is not None:
                angles[a][i] = v
    return K, support, climbing, com, angles


def _phases(mask, fps, min_s):
    """Deblipped runs of a boolean mask with a minimum duration."""
    if mask.sum() == 0:
        return []
    m = binary_opening(mask, border_value=0)
    runs, i, N = [], 0, len(m)
    while i < N:
        if m[i]:
            j = i
            while j + 1 < N and m[j + 1]:
                j += 1
            if (j - i + 1) / fps >= min_s:
                runs.append((i, j))
            i = j + 1
        else:
            i += 1
    return runs


def _smooth_mask(mask, fps, win_s=0.27):
    w = max(3, int(win_s * fps) | 1)
    return uniform_filter1d(mask.astype(float), w) > 0.6


def _episodes(on, fps, min_off_s=0.25, min_pre=6, min_on=4, max_gap_s=4.0):
    """(break_frame, recontact_frame) per limb support cycle."""
    eps, i, N = [], 0, len(on)
    while i < N:
        if i > 0 and on[i - 1] and not on[i] and on[max(0, i - min_pre):i].sum() >= min_pre * 0.7:
            j, rec = i, None
            while j < min(N, i + int(max_gap_s * fps)):
                if on[j] and on[j:j + min_on].sum() >= min_on - 1:
                    rec = j
                    break
                j += 1
            if rec is not None and (rec - i) / fps >= min_off_s:
                eps.append((i, rec))
            i = (rec or i) + 1
        else:
            i += 1
    return eps


def _hysteresis(enter, exit_):
    """Boolean state machine: latch on `enter`, release on `exit_`."""
    out = np.zeros(len(enter), bool)
    state = False
    for i in range(len(enter)):
        state = (state and not exit_[i]) or bool(enter[i])
        out[i] = state
    return out


def com_rise_speed(com_y, fps, torso):
    """Upward CoM speed in torso lengths / s of a 5-frame moving average.

    NaN wherever fewer than 3 of the 5 frames have a pose, so a main-track
    dropout can never read as a launch.
    """
    y = np.asarray(com_y, dtype=float)
    n = len(y)
    if n < 2:
        return np.full(n, np.nan)
    valid = np.isfinite(y)
    kernel = np.ones(5)
    count = np.convolve(valid.astype(float), kernel, mode="same")
    total = np.convolve(np.where(valid, y, 0.0), kernel, mode="same")
    mean = np.where(count >= 3, total / np.maximum(count, 1), np.nan)
    with np.errstate(invalid="ignore"):
        return -np.gradient(mean) * fps / max(torso, 1e-6)     # image y grows down


def detect(frames, fps, torso):
    """{"phases": [...], "events": [...]} on biomech frames; times relative to `frames`."""
    T = max(torso, 1e-6)
    K, on, climbing, com, A = _stack(frames)
    N = len(frames)
    phases, events = [], []

    def side_pt(i, s, j):
        return K[:, i + (0 if s == "l" else 1)]

    # ---- side_on: projected shoulder width collapses --------------------
    proj_sho = np.abs(K[:, SHO, 0] - K[:, SHO + 1, 0]) / T
    ok = climbing & np.isfinite(proj_sho) & (on["lh"] | on["rh"])
    side_mask = _smooth_mask(_hysteresis(ok & (proj_sho < 0.38), proj_sho > 0.48), fps)
    for a, b in _phases(side_mask, fps, 0.8):
        conf = min(1.0, 0.5 + (b - a) / fps / 4)
        phases.append({"name": "side_on", "t0": round(a / fps, 2),
                       "t1": round(b / fps, 2), "side": "", "conf": round(conf, 2)})

    # ---- drop_knee (内扣膝): knee twisted in toward the midline while the
    # foot stays planted outside it (hip rolls perpendicular to the wall) ----
    mid_x = (K[:, HIP, 0] + K[:, HIP + 1, 0]) / 2
    for s in ("l", "r"):
        hip_x = K[:, HIP + (0 if s == "l" else 1), 0]
        knee_x = K[:, KNEE + (0 if s == "l" else 1), 0]
        ank_x = K[:, ANK + (0 if s == "l" else 1), 0]
        d_hip = np.abs(hip_x - mid_x)
        d_knee = np.abs(knee_x - mid_x)
        d_ank = np.abs(ank_x - mid_x)
        kang = A["lknee" if s == "l" else "rknee"]
        with np.errstate(invalid="ignore"):
            twisted = (d_knee + 0.08 * T < np.minimum(d_hip, d_ank)) & np.isfinite(kang) & (kang < 155)
        mask = _smooth_mask(climbing & on["lf" if s == "l" else "rf"] & twisted, fps)
        for a, b in _phases(mask, fps, 0.5):
            phases.append({"name": "drop_knee", "t0": round(a / fps, 2),
                           "t1": round(b / fps, 2), "side": s,
                           "conf": round(min(1.0, 0.55 + (b - a) / fps / 3), 2)})

    # ---- lock_off (锁臂): DEEP lock (elbow < 82 deg) on the supporting arm
    # while the other hand stays off the wall for a real reach. Ordinary
    # one-arm reaching sits around 85-110 deg and must NOT fire this. -------
    for s in ("l", "r"):
        eang = A["lel" if s == "l" else "rel"]
        c_sup = on["lh" if s == "l" else "rh"]
        c_move = on["rh" if s == "l" else "lh"]
        mask = _smooth_mask(climbing & c_sup & ~c_move & np.isfinite(eang) & (eang < 82), fps)
        for a, b in _phases(mask, fps, 0.6):
            phases.append({"name": "lock_off", "t0": round(a / fps, 2),
                           "t1": round(b / fps, 2), "side": s,
                           "conf": round(min(1.0, 0.55 + (b - a) / fps / 2), 2)})

    # ---- knee_bar (膝勾): free ankle hooked AT the opposite knee (same
    # height, very close) - a step-through merely passes the knee vertically
    for s in ("l", "r"):
        ank = K[:, ANK + (0 if s == "l" else 1)]
        oknee = K[:, KNEE + (1 if s == "l" else 0)]
        d = np.linalg.norm(ank - oknee, axis=-1)
        dy = np.abs(ank[:, 1] - oknee[:, 1])
        with np.errstate(invalid="ignore"):
            near = np.isfinite(d) & (d < 0.18 * T) & (dy < 0.15 * T)
        mask = _smooth_mask(climbing & ~on["lf" if s == "l" else "rf"] & near, fps)
        for a, b in _phases(mask, fps, 0.6):
            phases.append({"name": "knee_bar", "t0": round(a / fps, 2),
                           "t1": round(b / fps, 2), "side": s, "conf": 0.6})

    # ---- heel_hook: supporting ankle raised above its own knee with the
    # leg bent (straight-leg raises are high steps, not hooks) -------------
    for s, c_ank, c_knee in (("l", on["lf"], "lknee"), ("r", on["rf"], "rknee")):
        ank_y, knee_y = K[:, ANK + (0 if s == "l" else 1), 1], K[:, KNEE + (0 if s == "l" else 1), 1]
        with np.errstate(invalid="ignore"):
            lift = (knee_y - ank_y) / T            # positive when ankle above knee
            kang = A[c_knee]
            hooked = c_ank & (lift > 0.25) & np.isfinite(kang) & (kang < 175)
        mask = _smooth_mask(climbing & hooked, fps)
        for a, b in _phases(mask, fps, 0.5):
            conf = min(1.0, 0.5 + np.nanmax(lift[a:b + 1]) / 1.5)
            phases.append({"name": "heel_hook", "t0": round(a / fps, 2),
                           "t1": round(b / fps, 2), "side": s, "conf": round(conf, 2)})

    # ---- cross_feet: ankle x-order flips vs the clip median -------------
    dx = K[:, ANK, 0] - K[:, ANK + 1, 0]
    base = np.nanmedian(dx)
    if np.isfinite(base):
        with np.errstate(invalid="ignore"):
            cross_amt = -np.sign(base) * dx         # positive when order is flipped
            # geometric only: during a step-through both feet may be moving, so
            # no support requirement here - the climbing gate does the filtering
            flipped = _hysteresis(climbing & np.isfinite(cross_amt) & (cross_amt > 0.06 * T),
                                   ~(np.isfinite(cross_amt) & (cross_amt > -0.05 * T)))
        mask = _smooth_mask(flipped, fps)
        for a, b in _phases(mask, fps, 0.3):
            phases.append({"name": "cross_feet", "t0": round(a / fps, 2), "t1": round(b / fps, 2),
                           "side": "", "conf": round(min(1.0, 0.4 + np.nanmax(cross_amt[a:b + 1]) / T), 2)})

    # ---- match_hands: both wrists together while both hands support AND a
    # foot is planted (0.28 torso + foot gate: hands passing each other
    # mid-move used to false-positive here) ---------------------------
    with np.errstate(invalid="ignore"):
        wrd = np.linalg.norm(K[:, WR] - K[:, WR + 1], axis=-1) / T
    mask = _smooth_mask(climbing & on["lh"] & on["rh"] & (on["lf"] | on["rf"]) & (wrd < 0.28), fps)
    for a, b in _phases(mask, fps, 0.4):
        phases.append({"name": "match_hands", "t0": round(a / fps, 2), "t1": round(b / fps, 2),
                       "side": "", "conf": round(min(1.0, 0.6 + (b - a) / fps / 3), 2)})

    # ---- straight_arm rest: both elbows locked while hanging ------------
    ok_el = np.isfinite(A["lel"]) & np.isfinite(A["rel"])
    mask = _smooth_mask(climbing & (on["lh"] | on["rh"]) & ok_el & (A["lel"] > 158) & (A["rel"] > 158), fps)
    for a, b in _phases(mask, fps, 1.0):
        phases.append({"name": "straight_arm", "t0": round(a / fps, 2), "t1": round(b / fps, 2),
                       "side": "", "conf": round(min(1.0, 0.5 + (b - a) / fps / 4), 2)})

    # ---- flagging: free foot straight, swung outside the support base,
    # while the OTHER foot carries (planted) -------------------------------
    xs = {"lh": K[:, WR, 0], "rh": K[:, WR + 1, 0], "lf": K[:, ANK, 0], "rf": K[:, ANK + 1, 0]}
    for s, c_key, knee_ang in (("l", "lf", "lknee"), ("r", "rf", "rknee")):
        sup_foot = on["rf" if s == "l" else "lf"]
        free = ~on[c_key]
        sup = [xs[k] for k in ("lh", "rh", "lf", "rf") if k != c_key]
        stacked = np.stack(sup)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)       # frames with no pose are all-NaN
            lo = np.nanmin(stacked, axis=0)
            hi = np.nanmax(stacked, axis=0)
        ax = xs[c_key]
        with np.errstate(invalid="ignore"):
            outside = (ax < lo - 0.5 * T) | (ax > hi + 0.5 * T)
            straight = A[knee_ang] > 150
        mask = _smooth_mask(climbing & free & sup_foot & outside & straight, fps)
        for a, b in _phases(mask, fps, 0.5):
            phases.append({"name": "flagging", "t0": round(a / fps, 2), "t1": round(b / fps, 2),
                           "side": s, "conf": round(min(1.0, 0.5 + (b - a) / fps / 2), 2)})

    # ---- high_step: recontact with the foot above the other knee --------
    def ankle_y(s):
        return K[:, ANK + (0 if s == "l" else 1), 1]

    def knee_y(s):
        return K[:, KNEE + (0 if s == "l" else 1), 1]

    def hip_y(s):
        return K[:, HIP + (0 if s == "l" else 1), 1]

    cooldown = {}
    for s, c_key in (("l", "lf"), ("r", "rf")):
        for brk, rec in _episodes(on[c_key], fps):
            if not climbing[rec]:
                continue
            margin = (knee_y("r" if s == "l" else "l")[rec] - ankle_y(s)[rec]) / T
            above_hip = (hip_y(s)[rec] - ankle_y(s)[rec]) / T
            if margin > 0.12 and above_hip > 0.05 and rec - cooldown.get(s, -999) > 30:
                cooldown[s] = rec
                conf = min(1.0, 0.6 + margin / 1.2)
                events.append({"name": "high_step", "t": round(rec / fps, 2), "side": s,
                               "conf": round(conf, 2)})

    # ---- foot_swap: A leaves, B lands on the same spot soon after -------
    # (A does not come back - a swap, not a step-and-return)
    def break_points(mask, min_pre=6):
        pts = []
        for i in range(1, N):
            if mask[i - 1] and not mask[i] and mask[max(0, i - min_pre):i].sum() >= min_pre * 0.7:
                pts.append(i)
        return pts

    def first_landing(mask, after, min_on=4):
        i = after
        while i < N:
            if mask[i] and mask[i:i + min_on].sum() >= min_on - 1:
                return i
            i += 1
        return None

    for a_key, b_key in (("lf", "rf"), ("rf", "lf")):
        a_idx = ANK + (0 if a_key == "lf" else 1)
        b_idx = ANK + (0 if b_key == "lf" else 1)
        for brk in break_points(on[a_key]):
            p_leave = K[brk - 1, a_idx]
            if not np.isfinite(p_leave).all() or on[b_key][brk - 1]:
                continue                        # B already standing there -> not a swap
            land = first_landing(on[b_key], brk)
            if land is None or land - brk > int(0.9 * fps):
                continue
            p_land = K[land, b_idx]
            if np.isfinite(p_land).all() and np.hypot(*(p_land - p_leave)) < 0.35 * T and climbing[land]:
                events.append({"name": "foot_swap", "t": round(land / fps, 2), "side": "", "conf": 0.85})

    # ---- cross_hands: moving wrist lands across the other wrist ---------
    for s, c_key, o_idx in (("l", "lh", WR + 1), ("r", "rh", WR)):
        m_idx = WR if s == "l" else WR + 1
        base = np.nanmedian(K[:, m_idx, 0] - K[:, o_idx, 0])
        if not np.isfinite(base):
            continue
        for brk, rec in _episodes(on[c_key], fps):
            if not climbing[rec]:
                continue
            crossed = -(np.sign(base)) * (K[rec, m_idx, 0] - K[rec, o_idx, 0]) > 0.1 * T
            if crossed and on[c_key][rec] and (on["lh"][rec] or on["rh"][rec]):
                events.append({"name": "cross_hands", "t": round(rec / fps, 2), "side": s, "conf": 0.8})

    # ---- rock_over: CoM moves over the fresh foothold and rises ---------
    for s, c_key in (("l", "lf"), ("r", "rf")):
        idx = ANK + (0 if s == "l" else 1)
        for brk, rec in _episodes(on[c_key], fps):
            if not climbing[rec] or not np.isfinite(com[rec]).all():
                continue
            ank_x = K[rec, idx, 0]
            for j in range(rec, min(N, rec + int(1.2 * fps))):
                if not (on["lh"][j] or on["rh"][j]):
                    continue
                over = abs(com[j, 0] - ank_x) < 0.3 * T
                rise = (com[rec, 1] - com[j, 1]) / T
                if over and rise >= 0.15:
                    events.append({"name": "rock_over", "t": round(j / fps, 2), "side": s, "conf": 0.8})
                    break

    # ---- dyno (动态跳跃): both feet off for a brief flight while the CoM
    # shoots upward. A swing-through (feet cut, CoM drifting up slowly) is
    # not a dyno: the rise speed is what tells them apart. A "flight" that
    # lasts seconds is a lower-off or a fall. -------------------------------
    feet_off = ~(on["lf"] | on["rf"])
    runs, i = [], 0
    while i < N:
        if feet_off[i] and climbing[i]:
            j = i
            while j + 1 < N and feet_off[j + 1]:
                j += 1
            if DYNO_MIN_AIR_S <= (j - i + 1) / fps <= DYNO_MAX_AIR_S:
                runs.append((i, j))
            i = j + 1
        else:
            i += 1
    rise = com_rise_speed(com[:, 1], fps, T)
    for a, b in runs:
        window = rise[a:b + 1]
        peak = np.nanmax(window) if np.isfinite(window).any() else float("nan")
        if np.isfinite(peak) and peak > DYNO_MIN_RISE:
            events.append({"name": "dyno", "t": round(a / fps, 2), "side": "",
                           "conf": round(min(1.0, 0.5 + peak / 2), 2),
                           "air_s": round((b - a + 1) / fps, 2), "rise": round(float(peak), 2)})

    # ---- mantle (翻上): both hands planted low, elbows extend from bent
    # to straight while the body rises over the shelf ----------------------
    sho_mid_y = (K[:, SHO, 1] + K[:, SHO + 1, 1]) / 2
    with np.errstate(invalid="ignore"):
        hands_low = (K[:, WR, 1] > sho_mid_y + 0.15 * T) & (K[:, WR + 1, 1] > sho_mid_y + 0.15 * T)
    prep = climbing & on["lh"] & on["rh"] & hands_low & ok_el & (A["lel"] < 115) & (A["rel"] < 115)
    for i in np.where(prep)[0][::3]:
        if any(e["name"] == "mantle" and abs(e["t"] * fps - i) < 1.5 * fps for e in events):
            continue
        for j in range(i, min(N, i + int(1.8 * fps))):
            ext = A["lel"][j] > 150 and A["rel"][j] > 150
            if ext and np.isfinite(com[i]).all() and np.isfinite(com[j]).all():
                rise = (com[i, 1] - com[j, 1]) / T
                if rise >= 0.25:
                    events.append({"name": "mantle", "t": round(i / fps, 2), "side": "", "conf": 0.75})
                    break

    phases.sort(key=lambda p: p["t0"])
    events.sort(key=lambda e: e["t"])
    return {"phases": phases, "events": events}


def detect_document(doc, source, from_t=0.0):
    """Techniques of one biomech.json; `from_t` restricts detection to the part
    of the clip from that time on, with times kept on the clip's own timeline."""
    fps, torso = doc["fps"], doc["torso_px"]
    lo = int(round(from_t * fps))
    if lo >= len(doc["frames"]):
        raise poseio.ProductError(f"--from-t {from_t} is beyond the end of the clip")
    if not np.isfinite(torso) or torso <= 0:
        raise poseio.ProductError("biomech.json has no usable torso length: nothing to detect on")
    out = detect(doc["frames"][lo:], fps, torso)
    for p in out["phases"]:
        p["t0"], p["t1"] = round(p["t0"] + from_t, 2), round(p["t1"] + from_t, 2)
    for e in out["events"]:
        e["t"] = round(e["t"] + from_t, 2)
    return {
        "schema": poseio.TECHNIQUES_SCHEMA,
        "source": {"biomech": source, "main_track_id": doc["source"]["main_track_id"]},
        "fps": fps, "torso_px": torso, "from_t": from_t,
        "phases": out["phases"], "events": out["events"],
    }


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(
        description="Technique phases and events (techniques.json) from a biomechanics summary.")
    ap.add_argument("src", help="biomech.json")
    ap.add_argument("-o", "--out", required=True, help="techniques.json path")
    ap.add_argument("--from-t", type=float, default=0.0,
                    help="detect only from this time on (e.g. where the demo section starts)")
    args = ap.parse_args(argv)
    doc = detect_document(poseio.read_json(args.src), args.src, args.from_t)
    poseio.write_json(args.out, doc, indent=1)
    print(f"techniques: {args.out}")
    print(f"phases={len(doc['phases'])} events={len(doc['events'])} (from t={args.from_t}s)")
    for p in doc["phases"]:
        print(f"  phase {p['name']:<12} {p['t0']:6.2f}-{p['t1']:6.2f}s side={p['side'] or '-'} conf={p['conf']}")
    for e in doc["events"]:
        extra = f" air_s={e['air_s']} rise={e['rise']}" if e["name"] == "dyno" else ""
        print(f"  event {e['name']:<12} t={e['t']:6.2f}s side={e['side'] or '-'}{extra}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
