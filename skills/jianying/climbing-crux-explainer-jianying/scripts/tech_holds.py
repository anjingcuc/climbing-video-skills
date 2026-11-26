# -*- coding: utf-8 -*-
"""tech_holds.py — hold-aware technique detectors (GRIP geometry + skeleton).

tech_moves.py (2D pose only) deliberately does not detect side pulls /
gastons / toe hooks ("needs grip orientation") and mislabels planted feet as
flagging/dyno. This layer adds what GRIP hold geometry + skeleton CAN
evidence (measured on video_20261120_122813, orange 5.10d):

  rail_hang (竖点侧向挂, coach: 反提)  PHASE
    hand on a route hold whose bbox is vertically elongated (h/w >= 1.8),
    wrist lateral to the shoulder midline (>= 0.70 torso), arm straight
    (shoulder-elbow-wrist >= 145 deg), sustained >= 1.0 s.
    Measured 115.5-122.0 s: left hand on hold 118 (h/w 2.53), |W-xm| 0.82-0.97
    torso, arm 149-179 deg. Grip orientation (palm up vs in) is NOT claimed.

  barndoor_lean (向左/右倒)             EVENT
    a hand that was in rail_hang releases; within 2.5 s the hip midline
    moves >= 0.35 torso toward the OTHER hand, which stays on its hold.
    Measured: lh releases 118 at 122.4 s, hips +0.50 torso right by 125.0 s
    while rh keeps hold 63.

  leg_hook (勾脚)                       PHASE
    foot on a hold, ankle >= 0.80 torso lateral of the hip midline, knee
    >= 150 deg, ankle not above the hip by more than 0.8 torso, both hands
    on, sustained >= 0.5 s.
    Measured 166.3-168.0 s: right foot on hold 100, 1.0-1.2 torso lateral,
    knee 170-180 deg, both hands on. Toe vs heel is not resolvable in 2D.

Relabels applied to the upstream tech entries (orig name kept in orig_tech):
  * flagging whose "free" foot is on a hold (GRIP or inferred) > 50% of the
    phase -> 重心转移 (it was planted, not flagged).
  * dyno where both hands stay on throughout the feet-off span and the CoM
    travels >= 0.30 torso horizontally -> cut_loose (甩脚摆荡); with no
    both-feet-off frame within +-0.5 s -> 重心转移.

Usage:
  python tech_holds.py analysis_route.json tech_route.json route.json \
      --out tech_route_holds.json --report tech_holds_report.json
Output keeps tech_moves' shape (phases[]/events[]: name,t0,t1,side,conf) and
adds an `evidence` object per entry plus `source: "holds"`.
"""
import argparse
import json
import math
from pathlib import Path

HANDS = {"lh": (9, 7, 5), "rh": (10, 8, 6)}      # wrist, elbow, shoulder
FEET = {"lf": (15, 13, 11), "rf": (16, 14, 12)}   # ankle, knee, hip
OTHER = {"lh": "rh", "rh": "lh", "lf": "rf", "rf": "lf"}

RAIL_ASP, RAIL_LAT, RAIL_ANG, RAIL_MIN_S = 1.8, 0.70, 145.0, 1.0
LEAN_WIN_S, LEAN_DX, LEAN_STAY = 2.5, 0.35, 0.8
HOOK_LAT, HOOK_KNEE, HOOK_BELOW, HOOK_MIN_S = 0.80, 150.0, 0.80, 0.5
SWING_DX, SWING_HANDS_ON = 0.30, 0.9
FLAG_ON_FRAC = 0.5
MERGE_GAP_S = 0.6


def angle(p, q, s):
    if not (p and q and s):
        return None
    v1 = (p[0] - q[0], p[1] - q[1])
    v2 = (s[0] - q[0], s[1] - q[1])
    c = (v1[0] * v2[0] + v1[1] * v2[1]) / (math.hypot(*v1) * math.hypot(*v2) + 1e-9)
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def median(v):
    v = sorted(x for x in v if x is not None)
    return v[len(v) // 2] if v else None


def runs(flags, min_frames):
    out, start = [], None
    for i, f in enumerate(list(flags) + [False]):
        if f and start is None:
            start = i
        elif not f and start is not None:
            if i - start >= min_frames:
                out.append((start, i - 1))
            start = None
    return out


def frames_win(frames, t0, t1):
    return [f for f in frames if t0 <= f["t"] <= t1]


def detect(an, tech, route):
    """Pure detection + relabelling. Returns (tech dict, report dict)."""
    holds = {h["id"]: h for h in route.get("candidate_holds", []) + route.get("holds", [])}
    F, fps, n = an["frames"], an["stats"]["fps"], len(an["frames"])
    torso = an["stats"]["torso_px"]

    def kp(f, j):
        k = f.get("kpts") or []
        return tuple(k[j][:2]) if len(k) > j and k[j] else None

    def st(f, limb):
        return (f.get("contact_evidence") or {}).get(limb, {}).get("status")

    def hid(f, limb):
        return (f.get("contact_evidence") or {}).get(limb, {}).get("hold_id")

    def aspect(h):
        if not isinstance(h, int) or h not in holds:
            return None
        b = holds[h]["bbox"]
        return (b[3] - b[1]) / max(1e-6, b[2] - b[0])

    added, report = {"phases": [], "events": []}, {"relabels": []}

    # ---- rail_hang + per-hand hang flags (input to barndoor_lean) ----
    hang = {h: [False] * n for h in HANDS}
    for hand, (w, e, s) in HANDS.items():
        flags = []
        for f in F:
            W, E, S = kp(f, w), kp(f, e), kp(f, s)
            sh = [kp(f, 5), kp(f, 6)]
            xm = (sh[0][0] + sh[1][0]) / 2 if all(sh) else None
            A = aspect(hid(f, hand))
            ok = bool(W and E and S and xm is not None and st(f, hand) == "on" and A is not None and A >= RAIL_ASP)
            flags.append(bool(ok and abs(W[0] - xm) / torso >= RAIL_LAT and angle(S, E, W) >= RAIL_ANG))
        hang[hand] = flags
        seg_pts = [f for f, fl in zip(F, flags) if fl]
        for i0, i1 in runs(flags, int(RAIL_MIN_S * fps)):
            seg = F[i0:i1 + 1]
            ids = [hid(f, hand) for f in seg if isinstance(hid(f, hand), int)]
            lat = [abs(kp(f, w)[0] - (kp(f, 5)[0] + kp(f, 6)[0]) / 2) / torso
                   for f in seg if kp(f, w) and kp(f, 5) and kp(f, 6)]
            added["phases"].append({
                "name": "rail_hang", "t0": round(seg[0]["t"], 2), "t1": round(seg[-1]["t"], 2),
                "side": "左手" if hand == "lh" else "右手", "conf": 1.0, "source": "holds",
                "evidence": {"hold_ids": sorted(set(ids)),
                             "hold_aspect": round(median([aspect(h) for h in ids]) or 0, 2),
                             "wrist_lateral_torso": round(median(lat) or 0, 2),
                             "arm_angle_med": round(median([angle(kp(f, s), kp(f, e), kp(f, w)) for f in seg]) or 0, 1),
                             "note": "grip orientation (反提/侧拉) not resolvable in 2D; coach term 反提"}})
        del seg_pts

    # ---- barndoor_lean ----
    def hip(f):
        p = [kp(f, 11), kp(f, 12)]
        return (p[0][0] + p[1][0]) / 2 if all(p) else None

    for hand in HANDS:
        oth, flags = OTHER[hand], hang[hand]
        for i in range(1, n):
            if not (flags[i - 1] and st(F[i - 1], hand) == "on" and st(F[i], hand) != "on"):
                continue
            if i >= 2 and st(F[i - 2], hand) != "on" and not flags[i - 2]:
                continue  # already released before: keep only the first frame
            h0 = hip(F[i - 1])
            win = frames_win(F, F[i]["t"], F[i]["t"] + LEAN_WIN_S)
            if h0 is None or len(win) < 10:
                continue
            ow, hw = kp(F[i - 1], HANDS[oth][0]), kp(F[i - 1], HANDS[hand][0])
            side_sign = 1.0 if (ow or (0, 0))[0] > (hw or (0, 0))[0] else -1.0
            hips = [hip(f) for f in win if hip(f) is not None]
            dx = max(((x - h0) * side_sign for x in hips), default=0.0) * side_sign / torso
            stay = sum(1 for f in win if st(f, oth) == "on") / len(win)
            if dx >= LEAN_DX and stay >= LEAN_STAY:
                oth_ids = [hid(f, oth) for f in win]
                added["events"].append({
                    "name": "barndoor_lean", "t": round(F[i]["t"], 2),
                    "side": "右" if side_sign > 0 else "左", "conf": 1.0, "source": "holds",
                    "evidence": {"released": hand, "released_hold": hid(F[i - 1], hand),
                                 "other_hand": oth,
                                 "other_hold_ids": sorted(set(x for x in oth_ids if isinstance(x, int))),
                                 "other_hand_stay": round(stay, 2),
                                 "hip_shift_torso": round(dx, 2), "window_s": LEAN_WIN_S}})

    # ---- leg_hook ----
    for foot, (ank, kn, hp) in FEET.items():
        flags = []
        for f in F:
            A, K, Hp = kp(f, ank), kp(f, kn), kp(f, hp)
            hips = [kp(f, 11), kp(f, 12)]
            if not (A and K and Hp and all(hips)) or st(f, foot) != "on":
                flags.append(False)
                continue
            hm = (hips[0][0] + hips[1][0]) / 2
            ka = angle(Hp, K, A) or 0
            flags.append(abs(A[0] - hm) / torso >= HOOK_LAT and ka >= HOOK_KNEE
                         and (A[1] - Hp[1]) / torso <= HOOK_BELOW
                         and st(f, "lh") == "on" and st(f, "rh") == "on")
        for i0, i1 in runs(flags, int(HOOK_MIN_S * fps)):
            seg = F[i0:i1 + 1]
            ids = sorted(set(hid(f, foot) for f in seg if isinstance(hid(f, foot), int)))
            added["phases"].append({
                "name": "leg_hook", "t0": round(seg[0]["t"], 2), "t1": round(seg[-1]["t"], 2),
                "side": "左脚" if foot == "lf" else "右脚", "conf": 1.0, "source": "holds",
                "evidence": {"hold_ids": ids,
                             "lateral_torso_med": round(median(
                                 [abs(kp(f, ank)[0] - (kp(f, 11)[0] + kp(f, 12)[0]) / 2) / torso for f in seg
                                  if kp(f, ank) and kp(f, 11) and kp(f, 12)]) or 0, 2),
                             "knee_angle_med": round(median([angle(kp(f, hp), kp(f, kn), kp(f, ank)) for f in seg]) or 0, 1),
                             "note": "toe vs heel not resolvable in 2D; coach term 勾脚"}})

    def merge_phases(ps):
        out = []
        for p in sorted(ps, key=lambda z: z["t0"]):
            for m in out:
                if m["name"] == p["name"] and m["side"] == p["side"] and p["t0"] - m["t1"] <= MERGE_GAP_S:
                    m["t1"] = p["t1"]
                    for k in ("hold_ids", "other_hold_ids"):
                        if k in m["evidence"]:
                            m["evidence"][k] = sorted(set(m["evidence"][k]) | set(p["evidence"].get(k, [])))
                    m["evidence"]["merged_runs"] = m["evidence"].get("merged_runs", 1) + 1
                    break
            else:
                out.append(dict(p, evidence=dict(p["evidence"])))
        return out
    added["phases"] = merge_phases(added["phases"])

    # ---- relabel upstream entries ----
    def both_off(f):
        return st(f, "lf") == "off" and st(f, "rf") == "off"

    phases, events = [], []
    for p in tech.get("phases", []):
        p = dict(p)
        if p["name"] == "flagging":
            win = frames_win(F, p["t0"], p["t1"])
            foot = "rf" if "右" in str(p.get("side", "")) else "lf"
            on = sum(1 for f in win if st(f, foot) == "on")
            if win and on / len(win) > FLAG_ON_FRAC:
                p["orig_tech"] = p["name"]
                p["name"] = "重心转移"
                p["relabel"] = "flagged foot %s planted on %s %.0f%% of phase" % (
                    foot, sorted(set(str(hid(f, foot)) for f in win if st(f, foot) == "on"))[:3],
                    100 * on / len(win))
                report["relabels"].append({"t0": p["t0"], "from": "flagging", "to": "重心转移", "why": p["relabel"]})
        phases.append(p)
    for e in tech.get("events", []):
        e = dict(e)
        if e["name"] == "dyno":
            i = min(range(n), key=lambda k: abs(F[k]["t"] - e["t"]))
            near = [k for k in range(max(0, i - int(0.5 * fps)), min(n, i + int(0.5 * fps) + 1)) if both_off(F[k])]
            if not near:
                e.update(orig_tech="dyno", name="重心转移",
                         relabel="no frame with both feet explicitly off within +-0.5s")
                report["relabels"].append({"t": e["t"], "from": "dyno", "to": "重心转移", "why": e["relabel"]})
                events.append(e)
                continue
            i = min(near, key=lambda k: abs(k - i))
            lo = hi = i
            while lo > 0 and both_off(F[lo - 1]):
                lo -= 1
            while hi < n - 1 and both_off(F[hi + 1]):
                hi += 1
            span = F[lo:hi + 1]
            hands_on = sum(1 for f in span if st(f, "lh") == "on" and st(f, "rh") == "on") / max(1, len(span))
            coms = [f["com"] for f in span if f.get("com")]
            dx = (max(c[0] for c in coms) - min(c[0] for c in coms)) / torso if coms else 0
            if hands_on >= SWING_HANDS_ON and dx >= SWING_DX:
                e.update(orig_tech="dyno", name="cut_loose",
                         relabel="both hands stayed on %.0f%% of feet-off span, CoM travelled %.2f torso sideways"
                         % (100 * hands_on, dx))
                report["relabels"].append({"t": e["t"], "from": "dyno", "to": "cut_loose", "why": e["relabel"]})
        events.append(e)

    out = {"phases": phases + added["phases"], "events": events + added["events"],
           "source": "tech_moves + tech_holds (GRIP geometry + skeleton)"}
    return out, report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("analysis")
    ap.add_argument("tech")
    ap.add_argument("route")
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", default=None)
    a = ap.parse_args()
    an = json.loads(Path(a.analysis).read_text(encoding="utf-8"))
    tech = json.loads(Path(a.tech).read_text(encoding="utf-8"))
    route = json.loads(Path(a.route).read_text(encoding="utf-8"))
    out, report = detect(an, tech, route)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.report:
        Path(a.report).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    for p in out["phases"]:
        if p.get("source") == "holds":
            print("  +phase %-10s %6.1f-%6.1fs %-4s %s" % (p["name"], p["t0"], p["t1"], p["side"],
                                                          json.dumps(p["evidence"], ensure_ascii=False)))
    for e in out["events"]:
        if e.get("source") == "holds":
            print("  +event %-10s %6.1fs     %-2s %s" % (e["name"], e["t"], e["side"],
                                                         json.dumps(e["evidence"], ensure_ascii=False)))
    for r in report["relabels"]:
        print("  relabel %s -> %s @ %.1f  %s" % (r["from"], r["to"], r.get("t", r.get("t0")), r["why"]))
    print("wrote %s: %d phases, %d events" % (a.out, len(out["phases"]), len(out["events"])))


if __name__ == "__main__":
    main()
