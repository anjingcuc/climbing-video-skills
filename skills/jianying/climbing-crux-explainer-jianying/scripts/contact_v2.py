# -*- coding: utf-8 -*-
"""contact_v2.py — contact model refinement on top of grip_route (shared engine).

Why (measured on video_20261120_122813, orange 5.10d):
  * grip_route only knows GRIP holds. The mat/floor is not a hold, so a
    climber STANDING on the mat has both feet "off" -> the 0.20 s dyno rule
    fires on two ground-standing windows (19.4-21.9 s, 188.6-191.1 s).
  * Small footholds GRIP misses make a planted foot "off": at 51.5-52.0 s the
    right ankle stayed within 2 px for 0.7 s while the nearest GRIP hold was
    108 px away (> the 52 px enter radius). Position stability is the planted
    signal; instantaneous speed alone is noisy.
  * A foot flying past a hold at 1.1-1.6 torso/s was "on" it for 3 frames.

What it does (deterministic, evidence-preserving; the automatic steps only
REMOVE false "off" and never create one - unknown stays unknown):
  0. track-outlier guard: hip teleport > 1.5 torso, missing hip, or hips in
     the top 8 % of the frame -> all limbs unknown, climbing False
  0b. pass-through cleanup (feet): a GRIP "on" lasting <= 3 frames that is
     still > 1.0 torso/s on every frame, between different holds -> off
  1. GROUND anchors: ankle y >= 0.90*fh  -> status "on", hold_id "ground"
  2. DWELL anchors: an "off" foot (above ground) that stays inside a
     0.06-torso box over every 0.5 s window -> "on", hold_id "inf_<limb>_<i>";
     nearby dwells of one limb merge into one anchor
  3. contacts/n/state recomputed; contact_model string extended
  4. HUMAN REVIEW (--review contact_review.json), applied last so it wins over
     every automatic anchor and is never re-promoted. Automatic geometry cannot
     separate a swing apex hovering under a big hold from a real placement
     (dyno_1124: right ankle 66-97 px under mint hold 20 for 14 frames; and the
     same foot 68-121 px above the mat read as "ground"), so a frame-checked
     operator decision is recorded in the evidence instead of a guessed rule.
     Allowed: on->off, on->unknown, off->unknown, off->on, unknown->on.
     unknown->off is refused: it would fabricate flight evidence for the
     0.20 s dyno gate. Every change needs >= 2 checked frame times and a note.

Usage:
  python contact_v2.py analysis_route.json --fh 3840 --out analysis_route.json \
      --anchors inferred_anchors.json --report contact_v2_report.json \
      [--review contact_review.json]
"""
import argparse
import json
from pathlib import Path

import numpy as np

CT = {"lh": 9, "rh": 10, "lf": 15, "rf": 16}
FEET = {"lf": 15, "rf": 16}
GROUND_FRAC = 0.90        # ankle below 90% of display height = standing on the mat
STATUSES = ("on", "off", "unknown")
REVIEW_ALLOWED = {("on", "off"), ("on", "unknown"), ("off", "unknown"),
                  ("off", "on"), ("unknown", "on")}
DWELL_WIN_S = 0.5         # sliding window length
DWELL_RANGE_TORSO = 0.06  # ~12 px per 0.5 s here; the slowest cut-loose swing
                          # foot measured (52.97-53.57 s) drifted 28 px per axis
PASS_MAX_FRAMES = 3       # <= 3 frames still > 1.0 torso/s = flew past the hold
PASS_SPEED = 1.0
OUTLIER_JUMP_TORSO = 1.5
OUTLIER_TOP_FRAC = 0.08
MERGE_GAP_S, MERGE_DIST_TORSO = 1.0, 0.35


def _speeds(frames, limb):
    return [((f["contact_evidence"].get(limb) or {}).get("speed_torso_s")) for f in frames]


def _hip_mid(f):
    k = f.get("kpts") or [None] * 17
    if k[11] and k[12]:
        return ((k[11][0] + k[12][0]) / 2, (k[11][1] + k[12][1]) / 2)
    return None


def track_outliers(frames, fh, torso):
    """Boolean per frame: tracker failure (hip teleport / missing / top strip)."""
    n = len(frames)
    flags, last_good, lost = [False] * n, None, False
    for i, f in enumerate(frames):
        h = _hip_mid(f)
        bad = h is None or h[1] < OUTLIER_TOP_FRAC * fh or (
            last_good is not None and
            ((h[0] - last_good[0]) ** 2 + (h[1] - last_good[1]) ** 2) ** 0.5 > OUTLIER_JUMP_TORSO * torso)
        if bad:
            flags[i] = True
            lost = True
        elif lost:
            # recovered only when back near the last good hip
            if ((h[0] - last_good[0]) ** 2 + (h[1] - last_good[1]) ** 2) ** 0.5 <= OUTLIER_JUMP_TORSO * torso:
                lost = False
            else:
                flags[i] = True
                continue
        if not flags[i]:
            last_good = h
    return flags


def dwell_runs(points, status, above_ground, fps, torso, win_s=DWELL_WIN_S,
               rng=DWELL_RANGE_TORSO):
    """Index runs where an 'off' foot is provably stationary (sliding window)."""
    n = len(points)
    w = max(2, int(round(win_s * fps)))
    stable = np.zeros(n, bool)
    xy = np.array([p if p else (np.nan, np.nan) for p in points], float)
    for i in range(n - w + 1):
        if not all(status[i:i + w]) or not all(above_ground[i:i + w]):
            continue
        seg = xy[i:i + w]
        if np.isnan(seg).any():
            continue
        if np.nanmax(seg[:, 0]) - np.nanmin(seg[:, 0]) <= rng * torso and \
                np.nanmax(seg[:, 1]) - np.nanmin(seg[:, 1]) <= rng * torso:
            stable[i:i + w] = True
    runs, cur = [], []
    for i in range(n):
        if stable[i]:
            cur.append(i)
        elif cur:
            runs.append((cur[0], cur[-1]))
            cur = []
    if cur:
        runs.append((cur[0], cur[-1]))
    return runs


def both_feet_off(frame):
    ev = frame.get("contact_evidence") or {}
    return all((ev.get(k) or {}).get("status") == "off" for k in FEET)


def apply_review(frames, review):
    """Apply frame-checked human contact decisions; return the audit trail.

    Each entry: {limb, t0, t1, status, [hold_id], [to_hold_id], frames_checked,
    note}. `hold_id` restricts the change to frames whose current hold_id is
    that hold (int, "ground" or an "inf_..." anchor). `to_hold_id` is required
    when the reviewed status is "on".
    """
    changes = []
    for item in review or []:
        try:
            limb = item["limb"]
            t0, t1, status = float(item["t0"]), float(item["t1"]), item["status"]
        except (KeyError, TypeError, ValueError) as exc:
            raise SystemExit("contact review entry malformed: %r (%s)" % (item, exc))
        if limb not in CT or status not in STATUSES or not t0 < t1:
            raise SystemExit("contact review needs limb in %s, status in %s and t0 < t1: %r"
                             % (sorted(CT), STATUSES, item))
        checked = item.get("frames_checked") or []
        if len(checked) < 2 or not str(item.get("note") or "").strip():
            raise SystemExit("contact review %s %s-%s needs >=2 frames_checked and a note"
                             % (limb, t0, t1))
        if status == "on" and item.get("to_hold_id") is None:
            raise SystemExit("contact review to 'on' needs to_hold_id: %r" % item)
        only_hold = item.get("hold_id")
        touched = 0
        for f in frames:
            if not t0 <= f["t"] <= t1:
                continue
            e = dict(f["contact_evidence"].get(limb) or {})
            if only_hold is not None and e.get("hold_id") != only_hold:
                continue
            prev = e.get("status")
            if prev == status:
                continue
            if (prev, status) not in REVIEW_ALLOWED:
                raise SystemExit("contact review may not turn %s into %s for %s %s-%s "
                                 "(unknown->off would fabricate flight evidence)"
                                 % (prev, status, limb, t0, t1))
            e.update(status=status,
                     hold_id=item["to_hold_id"] if status == "on" else None,
                     reason="reviewed",
                     reviewed={"from": prev, "frames_checked": checked, "note": item["note"]})
            e.pop("inferred", None)
            f["contact_evidence"][limb] = e
            touched += 1
        changes.append({"limb": limb, "t0": t0, "t1": t1, "status": status,
                        "hold_id": only_hold, "to_hold_id": item.get("to_hold_id"),
                        "frames_changed": touched, "frames_checked": checked,
                        "note": item["note"]})
    return changes


def refine(src, fh, review=None):
    """Return (derived analysis, report). `src` is a grip_route analysis dict.

    `review` is the parsed contact_review.json list (see apply_review).
    """
    analysis = json.loads(json.dumps(src))
    frames = analysis["frames"]
    fps, torso = analysis["stats"]["fps"], max(analysis["stats"]["torso_px"], 1e-6)
    gy = GROUND_FRAC * fh
    before = sum(1 for f in frames if both_feet_off(f))

    # 0) tracker failures are not climbing
    outlier = track_outliers(frames, fh, torso)
    outlier_spans, start = [], None
    for i, flag in enumerate(outlier + [False]):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            outlier_spans.append([round(frames[start]["t"], 2), round(frames[i - 1]["t"], 2)])
            start = None
    for i, f in enumerate(frames):
        if not outlier[i]:
            continue
        for limb in CT:
            f["contact_evidence"][limb] = {"status": "unknown", "hold_id": None,
                                           "reason": "track_outlier"}
        f["climbing"] = False
        f["track_outlier"] = True

    # 0b) feet flying past a hold
    removed = []
    speeds = {limb: _speeds(frames, limb) for limb in FEET}
    for limb in FEET:
        i = 0
        while i < len(frames):
            e = frames[i]["contact_evidence"].get(limb) or {}
            if e.get("status") != "on" or not isinstance(e.get("hold_id"), int) or e.get("inferred"):
                i += 1
                continue
            j = i
            while j + 1 < len(frames):
                e2 = frames[j + 1]["contact_evidence"].get(limb) or {}
                if e2.get("status") == "on" and e2.get("hold_id") == e["hold_id"]:
                    j += 1
                else:
                    break
            n_on = j - i + 1
            spd = [s for s in speeds[limb][i:j + 1] if s is not None]
            if n_on <= PASS_MAX_FRAMES and spd and min(spd) > PASS_SPEED:
                before_id = (frames[i - 1]["contact_evidence"].get(limb) or {}).get("hold_id") if i > 0 else None
                after_id = (frames[j + 1]["contact_evidence"].get(limb) or {}).get("hold_id") if j + 1 < len(frames) else None
                if e["hold_id"] not in (before_id, after_id):
                    for k in range(i, j + 1):
                        frames[k]["contact_evidence"][limb] = dict(
                            frames[k]["contact_evidence"][limb], status="off", hold_id=None,
                            reason="pass_through")
                    removed.append({"limb": limb, "t": frames[i]["t"], "hold_id": e["hold_id"],
                                    "n_frames": n_on, "speed": round(min(spd), 2)})
            i = j + 1

    anchors, ground_frames, dwell_frames = [], {k: 0 for k in FEET}, {k: 0 for k in FEET}
    for limb, j in FEET.items():
        kpts = [(f.get("kpts") or [None] * 17)[j] for f in frames]
        pts = [tuple(p[:2]) if p else None for p in kpts]
        evs = [f["contact_evidence"].get(limb) or {} for f in frames]
        above = []
        for i, f in enumerate(frames):
            p, e = pts[i], evs[i]
            is_ground = bool(p) and p[1] >= gy and e.get("status") != "unknown"
            above.append(bool(p) and p[1] < gy)
            if is_ground and e.get("status") != "on":
                f["contact_evidence"][limb] = dict(e, status="on", hold_id="ground", nearest_hold_id=None,
                                                   on_route=False, reason="ground", inferred="ground")
                ground_frames[limb] += 1
        off = [(f["contact_evidence"].get(limb) or {}).get("status") == "off" for f in frames]
        for i0, i1 in dwell_runs(pts, off, above, fps, torso):
            seg = np.array([pts[i] for i in range(i0, i1 + 1)], float)
            med = np.median(seg, axis=0)
            anchors.append({
                "id": "inf_%s_%d" % (limb, frames[i0]["i"]), "limb": limb, "kind": "inferred_foot",
                "t0": round(frames[i0]["t"], 2), "t1": round(frames[i1]["t"], 2),
                "x": round(float(med[0]), 1), "y": round(float(med[1]), 1), "r": round(0.12 * torso, 1),
                "bbox": [round(float(med[0] - 0.12 * torso), 1), round(float(med[1] - 0.12 * torso), 1),
                         round(float(med[0] + 0.12 * torso), 1), round(float(med[1] + 0.12 * torso), 1)],
                "n_frames": i1 - i0 + 1,
                "excursion_px": [round(float(np.ptp(seg[:, 0])), 1), round(float(np.ptp(seg[:, 1])), 1)],
                "nearest_grip_hold": evs[i0].get("nearest_hold_id"), "edge_d": evs[i0].get("edge_d")})
            for i in range(i0, i1 + 1):
                frames[i]["contact_evidence"][limb] = dict(evs[i], status="on", hold_id=anchors[-1]["id"],
                                                           on_route=False, reason="dwell", inferred="dwell")
                dwell_frames[limb] += 1
    merged = []
    for an in sorted(anchors, key=lambda z: z["t0"]):
        for m in merged:
            if m["limb"] == an["limb"] and an["t0"] - m["t1"] <= MERGE_GAP_S and \
                    abs(m["x"] - an["x"]) <= MERGE_DIST_TORSO * torso and abs(m["y"] - an["y"]) <= MERGE_DIST_TORSO * torso:
                m["t1"] = max(m["t1"], an["t1"])
                m["n_frames"] += an["n_frames"]
                m["sub_runs"] = m.get("sub_runs", 1) + 1
                m["excursion_px"] = [max(m["excursion_px"][0], an["excursion_px"][0]),
                                     max(m["excursion_px"][1], an["excursion_px"][1])]
                # the merged frames referenced the absorbed anchor id
                for f in frames:
                    e = f["contact_evidence"].get(m["limb"]) or {}
                    if e.get("hold_id") == an["id"]:
                        f["contact_evidence"][m["limb"]] = dict(e, hold_id=m["id"])
                break
        else:
            merged.append(dict(an))

    # 3) documented human review wins over every automatic anchor above and is
    #    never re-promoted; each change stays visible in the evidence
    review_changes = apply_review(frames, review)
    for f in frames:
        ev = f["contact_evidence"]
        cons = {k: bool(ev.get(k, {}).get("status") == "on") for k in CT}
        f["contacts"] = cons
        f["n"] = sum(cons.values())
        if not f.get("climbing"):
            f["state"] = "idle"
        else:
            f["state"] = "%dpt" % min(f["n"], 4) if f["n"] else "1pt"
    after = sum(1 for f in frames if both_feet_off(f))
    on_frames = sum(e.get("status") == "on" for f in frames for e in f["contact_evidence"].values())
    unknown = sum(e.get("status") == "unknown" for f in frames for e in f["contact_evidence"].values())
    old_on = sum(bool((f.get("contacts_velocity") or {}).get(k)) for f in frames for k in CT)
    recovered = int(sum(bool(f["contacts"][k]) and not bool((f.get("contacts_velocity") or {}).get(k))
                        for f in frames for k in CT))
    analysis["meta"] = dict(analysis.get("meta") or {})
    analysis["meta"]["contact_model"] = str(analysis["meta"].get("contact_model", "grip_route")) + \
        " + contact_v2(ground+dwell%s)" % ("+review" if review_changes else "")
    analysis["meta"]["inferred_anchors"] = merged
    report = {"ground_y": gy, "torso_px": torso, "ground_frames": ground_frames,
              "review_applied": review_changes,
              "review_created_both_feet_off_frames": sum(
                  1 for f in frames if both_feet_off(f) and any(
                      (f["contact_evidence"].get(k) or {}).get("reason") == "reviewed" for k in FEET)),
              "dwell_frames": dwell_frames, "inferred_anchors": merged,
              "pass_through_removed": removed, "track_outlier_frames": outlier_spans,
              "both_feet_off_frames_before": before, "both_feet_off_frames_after": after,
              "contact_summary": {"on_frames": on_frames, "unknown_frames": unknown,
                                  "velocity_on_frames": old_on, "recovered_on_frames": recovered}}
    return analysis, report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("analysis")
    ap.add_argument("--pose", default=None, help="kept for call-site parity; unused")
    ap.add_argument("--fh", type=float, required=True, help="display height px")
    ap.add_argument("--out", required=True)
    ap.add_argument("--anchors", default=None)
    ap.add_argument("--report", default=None)
    ap.add_argument("--review", default=None,
                    help="contact_review.json: frame-checked human contact decisions")
    a = ap.parse_args()
    src = json.loads(Path(a.analysis).read_text(encoding="utf-8"))
    review = json.loads(Path(a.review).read_text(encoding="utf-8")) if a.review else None
    if review is not None and not isinstance(review, list):
        raise SystemExit("contact review must be a JSON array of entries")
    out, report = refine(src, a.fh, review)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if a.anchors:
        Path(a.anchors).write_text(json.dumps(report["inferred_anchors"], ensure_ascii=False, indent=1), encoding="utf-8")
    if a.report:
        Path(a.report).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("contact_v2: ground frames lf=%d rf=%d | dwell frames lf=%d rf=%d | anchors=%d"
          % (report["ground_frames"]["lf"], report["ground_frames"]["rf"],
             report["dwell_frames"]["lf"], report["dwell_frames"]["rf"], len(report["inferred_anchors"])))
    print("both feet off (film): %d -> %d frames" % (report["both_feet_off_frames_before"],
                                                      report["both_feet_off_frames_after"]))
    for item in report["review_applied"]:
        print("  review %-3s %6.2f-%6.2f -> %-7s frames=%d checked=%s"
              % (item["limb"], item["t0"], item["t1"], item["status"],
                 item["frames_changed"], item["frames_checked"]))
    for an in report["inferred_anchors"]:
        print("  %-14s %6.2f-%6.2f n=%3d pos=(%4.0f,%4.0f) excursion=%s nearest=%s d=%s"
              % (an["id"], an["t0"], an["t1"], an["n_frames"], an["x"], an["y"],
                 an["excursion_px"], an["nearest_grip_hold"], an["edge_d"]))
    print("wrote", a.out)


if __name__ == "__main__":
    main()
