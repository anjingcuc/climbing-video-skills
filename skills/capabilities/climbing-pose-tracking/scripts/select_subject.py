"""Choose the climber among the tracks of a pose ledger -> main-track record (subject.json).

Automatic rule (how it was calibrated is in references/techniques.md):

  track confidence = sum over a track's detections of
                     (person-box confidence x mean keypoint confidence)
                     / number of frames in the clip

Ropes and light stands get a person box but no body, so their keypoint
confidence stays near zero and they never win. The track with the highest
track confidence is the climber. Tracks within NEAR_TIE of it count as alike
(typically the climber and a spotter on the mat) and the one that is higher on
the screen in the top quarter of its frames wins. `--track-id` overrides.
"""
from __future__ import annotations

import argparse
import sys

import poseio

NEAR_TIE = 0.85          # alike = within 15% of the best track confidence
HIP_MIN_CONF = 0.3       # both hips at or above this -> usable hip midpoint


def hip_mid(kpts):
    """Hip midpoint of one detection's (17,3) keypoints, or None when a hip is unreliable."""
    left, right = kpts[11], kpts[12]
    if left[2] > HIP_MIN_CONF and right[2] > HIP_MIN_CONF:
        return ((left[0] + right[0]) / 2, (left[1] + right[1]) / 2)
    return None


def _percentile(sorted_values, q):
    """Linear-interpolated q-quantile of an already sorted list."""
    if not sorted_values:
        return float("nan")
    pos = q * (len(sorted_values) - 1)
    low = int(pos)
    high = min(low + 1, len(sorted_values) - 1)
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (pos - low)


def track_stats(frames, width, height):
    """Evidence per labelled track: {track_id -> stats}. Untracked detections are skipped."""
    acc = {}
    frame_area = float(width) * float(height)
    n_frames = max(1, len(frames))
    for frame in frames:
        for p in frame["people"]:
            tid = p["track_id"]
            if tid is None:
                continue
            s = acc.get(tid)
            if s is None:
                s = acc[tid] = {"frames": 0, "conf": 0.0, "kconf": 0.0, "area": 0.0,
                                "usable": 0, "weight": 0.0, "cys": [],
                                "first_t": frame["t"], "last_t": frame["t"]}
            x0, y0, x1, y1 = p["bbox"]
            kpts = p["kpts"]
            kconf = sum(k[2] for k in kpts) / len(kpts)
            s["frames"] += 1
            s["conf"] += p["conf"]
            s["kconf"] += kconf
            s["area"] += max(0.0, x1 - x0) * max(0.0, y1 - y0) / frame_area
            s["usable"] += hip_mid(kpts) is not None
            s["weight"] += p["conf"] * kconf
            s["cys"].append((y0 + y1) / 2.0 / height)
            s["last_t"] = frame["t"]

    stats = {}
    for tid, s in acc.items():
        count = s["frames"]
        s["cys"].sort()
        stats[tid] = {
            "track_id": tid,
            "frames": count,
            "coverage": round(count / n_frames, 4),
            "mean_conf": round(s["conf"] / count, 4),
            "mean_kpt_conf": round(s["kconf"] / count, 4),
            "usable_rate": round(s["usable"] / count, 4),
            "mean_area_frac": round(s["area"] / count, 6),
            "cy_p25": round(_percentile(s["cys"], 0.25), 4),
            "track_conf": round(s["weight"] / n_frames, 6),
            "first_t": s["first_t"],
            "last_t": s["last_t"],
        }
    return stats


def _rank(stats):
    return sorted(stats.values(), key=lambda s: (-s["track_conf"], -s["frames"], s["track_id"]))


def choose_main_track(stats):
    """(track_id, rule) for the automatic choice."""
    if not stats:
        raise poseio.ProductError("pose ledger has no labelled track: nothing to select")
    ranked = _rank(stats)
    best = ranked[0]
    alike = [s for s in ranked if s["track_conf"] >= NEAR_TIE * best["track_conf"]]
    if len(alike) == 1:
        return best["track_id"], "highest track confidence (box confidence x pose confidence, averaged over the clip)"
    top = min(alike, key=lambda s: (s["cy_p25"], -s["frames"], s["track_id"]))
    return top["track_id"], "tracks alike in confidence (within 15%): the one higher on screen wins"


def build_subject(meta, frames, ledger, track_id, mode, rule, requested=None, reliable_bounds=None):
    """The main-track record: what was chosen, on what evidence, and how much of the clip it covers."""
    n_frames = meta["n_frames"]
    present = [frame for frame, det in zip(frames, poseio.main_detections(frames, track_id)) if det]
    if not present:
        raise poseio.ProductError(f"track {track_id} has no detection in this ledger")
    candidates = _rank(track_stats(frames, meta["width"], meta["height"]))
    for candidate in candidates:
        candidate["chosen"] = candidate["track_id"] == track_id
    return {
        "schema": poseio.SUBJECT_SCHEMA,
        "ledger": ledger,
        "video": meta["video"],
        "fps": meta["fps"],
        "n_frames": n_frames,
        "width": meta["width"],
        "height": meta["height"],
        "main_track_id": track_id,
        "selection": {"mode": mode, "rule": rule, "requested_track_id": requested},
        "frames_present": len(present),
        "coverage": round(len(present) / n_frames, 4),
        "time_bounds_s": [present[0]["t"], present[-1]["t"]],
        "reliable_bounds_s": reliable_bounds,
        "candidates": candidates,
    }


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(
        description="Choose the climber's track in a pose ledger and write the main-track record (subject.json).")
    ap.add_argument("ledger", help="pose.jsonl")
    ap.add_argument("-o", "--out", required=True, help="subject.json path")
    ap.add_argument("--track-id", type=int, default=None,
                    help="use this track as the climber instead of the automatic rule")
    ap.add_argument("--t0", type=float, default=None,
                    help="reviewed start (s) of reliable main-track pose; before it the pose is ignored")
    ap.add_argument("--t1", type=float, default=None, help="reviewed end (s) of reliable main-track pose")
    args = ap.parse_args(argv)

    meta, frames = poseio.read_ledger(args.ledger)
    stats = track_stats(frames, meta["width"], meta["height"])
    if args.track_id is None:
        track_id, rule = choose_main_track(stats)
        mode, requested = "auto", None
    else:
        track_id, rule = args.track_id, "track id given on the command line"
        mode, requested = "track_id", args.track_id
    reliable = None
    if args.t0 is not None or args.t1 is not None:
        reliable = [args.t0, args.t1]
    subject = build_subject(meta, frames, args.ledger, track_id, mode, rule, requested, reliable)
    if reliable is not None:
        span = subject["time_bounds_s"]
        subject["reliable_bounds_s"] = [reliable[0] if reliable[0] is not None else span[0],
                                         reliable[1] if reliable[1] is not None else span[1]]
    poseio.write_json(args.out, subject, indent=1)
    print(f"subject: {args.out}")
    print(f"main_track_id={track_id} mode={mode} present={subject['frames_present']}/{subject['n_frames']} "
          f"({100 * subject['coverage']:.1f}%) time_bounds_s={subject['time_bounds_s']} "
          f"reliable_bounds_s={subject['reliable_bounds_s']}")
    print(f"rule: {rule}")
    for c in subject["candidates"][:5]:
        print(f"  track {c['track_id']:>4} {'*' if c['chosen'] else ' '} frames={c['frames']:>5} "
              f"conf={c['mean_conf']:.2f} kpt_conf={c['mean_kpt_conf']:.2f} "
              f"track_conf={c['track_conf']:.3f} higher_at={c['cy_p25']:.2f}")
    if mode == "auto" and subject["coverage"] < 0.5:
        print("WARNING: the main track covers less than half of the clip; check the candidates "
              "and pass --track-id if the climber is another track", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
