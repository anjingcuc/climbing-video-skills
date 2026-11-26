# -*- coding: utf-8 -*-
"""refine_tech.py — deterministic geometry re-judgement for crux candidates.

tech_moves.py detectors are 2D-geometry heuristics and mislabel in known
ways (observed 2026-11-22: 高脚 landed as 侧身, 换脚 landed as dyno).
This layer recomputes the DISCRIMINATIVE features straight from analysis
keypoints and relabels; every decision carries its numbers as evidence
(rules + thresholds in references/TECH-REFINE.md).

Usage:
  python refine_tech.py <analysis.json> <crux_candidates.json> [-o refined.json]

Output: candidates with corrected `tech` plus `refine` evidence; untouched
when the features back the original label.
"""
import argparse
import json
from pathlib import Path

SHO, EL, WR, HIP, KNEE, ANK = 5, 7, 9, 11, 13, 15
CONTACT_KP = {"lh": 9, "rh": 10, "lf": 15, "rf": 16}


def frames_win(frames, t0, t1, fps):
    return [f for f in frames
            if t0 - 0.5 / fps <= f["i"] / fps <= t1 + 0.5 / fps]


def median(vals):
    vs = sorted(v for v in vals if v is not None)
    return vs[len(vs) // 2] if vs else None


def proj_series(win, torso):
    out = []
    for f in win:
        k = f["kpts"] or []
        if len(k) > SHO + 1 and k[SHO] and k[SHO + 1]:
            out.append(abs(k[SHO][0] - k[SHO + 1][0]) / torso)
    return out


def both_feet_off_evidence(win):
    """Positive flight evidence only: both feet explicitly OFF on valid frames.

    `contacts=False` from the velocity detector also covers missed/occluded
    footholds, so it cannot prove a dyno. grip_route.py adds per-foot
    on/off/unknown evidence; unknown frames are reported, never counted as air.
    """
    off = unknown = evidenced = 0
    for f in win:
        ev = f.get("contact_evidence") or {}
        if "lf" not in ev or "rf" not in ev:
            continue
        evidenced += 1
        states = [ev[k].get("status") for k in ("lf", "rf")]
        if states == ["off", "off"]:
            off += 1
        elif "unknown" in states:
            unknown += 1
    return {"both_feet_off_s": None, "both_off_frames": off,
            "unknown_foot_frames": unknown, "evidenced_frames": evidenced}


def contact_state(f, limb):
    """Tri-state contact; legacy False is UNKNOWN, never an off transition."""
    ev = (f.get("contact_evidence") or {}).get(limb) or {}
    if ev.get("status") in ("on", "off", "unknown"):
        return ev["status"]
    return "on" if (f.get("contacts") or {}).get(limb) else "unknown"


def high_step_landing(win, torso):
    """Explicit off→on re-contact above opposite knee and own hip."""
    best = None
    for a, b in zip(win, win[1:]):
        k_b = b["kpts"] or []
        if len(k_b) <= ANK:
            continue
        for limb, ankle in (("lf", 15), ("rf", 16)):
            if contact_state(a, limb) != "off" or \
                    contact_state(b, limb) != "on" or not k_b[ankle]:
                continue
            opp_knee = k_b[KNEE + 1] if limb == "lf" else k_b[KNEE]
            own_hip = k_b[HIP] if limb == "lf" else k_b[HIP + 1]
            if opp_knee and own_hip and \
                    k_b[ankle][1] < opp_knee[1] - 0.12 * torso and \
                    k_b[ankle][1] < own_hip[1]:
                d = (opp_knee[1] - k_b[ankle][1]) / torso
                if best is None or d > best[0]:
                    best = (d, b["i"])
    return best


def foot_swap_pattern(win, torso, fps):
    """A explicitly on→off, then B lands near A's former hold within 0.9s.

    Both directions are checked. Unknown breaks the evidence chain; it is not
    treated as a foot leaving. Comparison is A's leave point vs B's landing.
    """
    for a_key, b_key, a_idx, b_idx in (("lf", "rf", 15, 16),
                                       ("rf", "lf", 16, 15)):
        for i in range(1, len(win)):
            prev, cur = win[i - 1], win[i]
            if contact_state(prev, a_key) != "on" or \
                    contact_state(cur, a_key) != "off":
                continue
            k_prev = prev["kpts"] or []
            if len(k_prev) <= ANK or not k_prev[a_idx]:
                continue
            for nxt in win[i:i + max(1, int(0.9 * fps)) + 1]:
                if contact_state(nxt, b_key) == "unknown":
                    break
                if contact_state(nxt, b_key) != "on":
                    continue
                k_next = nxt["kpts"] or []
                if len(k_next) <= ANK or not k_next[b_idx]:
                    break
                d = ((k_prev[a_idx][0] - k_next[b_idx][0]) ** 2 +
                     (k_prev[a_idx][1] - k_next[b_idx][1]) ** 2) ** 0.5
                if d < 0.35 * torso:
                    return True
                break
    return False


def refine(analysis, cand):
    frames, stats = analysis["frames"], analysis["stats"]
    fps, torso = stats["fps"], max(stats["torso_px"], 1e-6)
    out = []
    for c in cand:
        win = frames_win(frames, c["t0"], c["t1"], fps)
        proj = median(proj_series(win, torso))
        flight = both_feet_off_evidence(win)
        both_off_s = flight["both_off_frames"] / fps
        flight["both_feet_off_s"] = round(both_off_s, 2)
        flight["dyno_evidence_sufficient"] = bool(
            flight["evidenced_frames"] and both_off_s >= 0.20)
        hs = high_step_landing(win, torso)
        swap = foot_swap_pattern(win, torso, fps)
        ev = {"proj_shoulder_med": round(proj, 3) if proj else None,
              **flight,
              "high_step_landing": bool(hs),
              "foot_swap_pattern": bool(swap)}
        tech = c["tech"]
        # side_on needs the shoulder projection to actually collapse
        if tech == "side_on" and proj is not None and proj >= 0.48:
            tech = "high_step" if hs else "重心转移"
            ev["relabel"] = "proj %.2f never collapsed (>=0.48)" % proj
        # dyno needs POSITIVE air-time evidence; missed foot contacts are unknown
        elif tech == "dyno":
            if not flight["dyno_evidence_sufficient"]:
                tech = "foot_swap" if swap else "重心转移"
                ev["relabel"] = ("insufficient positive flight evidence "
                                 "(off %.2fs, unknown %d frames)" %
                                 (both_off_s, flight["unknown_foot_frames"]))
        c2 = dict(c)
        c2["tech"] = tech
        c2["refine"] = ev
        if tech != c["tech"]:
            c2["orig_tech"] = c["tech"]
        out.append(c2)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("analysis")
    ap.add_argument("candidates")
    ap.add_argument("-o", default=None)
    a = ap.parse_args()
    analysis = json.loads(Path(a.analysis).read_text(encoding="utf-8"))
    cand = json.loads(Path(a.candidates).read_text(encoding="utf-8"))
    out = refine(analysis, cand)
    dst = Path(a.o) if a.o else Path(a.candidates)
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    for c in out:
        mark = "-> %s" % c["tech"] if c.get("orig_tech") else "ok"
        print("  %-10s %6.1fs %s  %s" % (c["tech"], c["t0"], mark,
                                          json.dumps(c["refine"],
                                                     ensure_ascii=False)))
    print("wrote %s" % dst)


if __name__ == "__main__":
    main()
