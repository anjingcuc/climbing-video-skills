"""Quality gates for the pose-tracking products, behind `run.py check`.

    python scripts/run.py check ledger  pose.jsonl   [--min-detect 0.75 --w W --h H]
    python scripts/run.py check subject subject.json [--min-coverage 0.5]
    python scripts/run.py check biomech biomech.json [--min-pose 0.5 --w W --h H]

Structure is the job of the schemas in contracts/ and of poseio.read_ledger.
These checks own what a schema cannot express - the balance state must follow
from the support count, totals must agree with the frames - and the bars a
clip must clear before other skills may trust a product. For biomech it also
prints the limb-speed table the support thresholds are calibrated on
(references/thresholds.md).

Exit 0 when everything passes; every failure is one FAIL line.
"""
from __future__ import annotations

import argparse
import sys

import poseio

LIMBS = poseio.LIMBS
STATES = poseio.STATES
STATE_BY_COUNT = {4: "four_point", 3: "three_point", 2: "two_point", 1: "one_point"}


def _quantile(sorted_values, q):
    pos = q * (len(sorted_values) - 1)
    low = int(pos)
    high = min(low + 1, len(sorted_values) - 1)
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (pos - low)


# ---------- ledger ----------

def validate_ledger(meta, frames, min_detect=0.75, width=None, height=None):
    """Frames with at least one person, and keypoints that stay inside the frame."""
    if not frames:
        return ["ledger: no frames"]
    errs = []
    seen = 0
    for frame in frames:
        people = frame["people"]
        seen += bool(people)
        if width and height:
            for p in people:
                for x, y, _ in p["kpts"]:
                    if not (-5 <= x <= width + 5 and -5 <= y <= height + 5):
                        errs.append(f"ledger: frame {frame['i']} keypoint ({x}, {y}) outside frame {width}x{height}")
                        break
    rate = seen / len(frames)
    if rate < min_detect:
        errs.append(f"ledger: detection rate {rate:.1%} < {min_detect:.0%}")
    return errs


# ---------- subject ----------

def validate_subject(subject, min_coverage=0.5):
    """One chosen track that is the main one, counts that agree, bounds that make sense."""
    errs = []
    n = subject["n_frames"]
    duration = n / subject["fps"]
    main_id = subject["main_track_id"]
    chosen = [c for c in subject["candidates"] if c["chosen"]]
    if len(chosen) != 1 or chosen[0]["track_id"] != main_id:
        errs.append(f"subject: exactly one candidate must be chosen and it must be main_track_id {main_id}")
    main = [c for c in subject["candidates"] if c["track_id"] == main_id]
    present = subject["frames_present"]
    if not main:
        errs.append(f"subject: main_track_id {main_id} is not among the candidates")
    elif main[0]["frames"] != present:
        errs.append(f"subject: frames_present {present} != {main[0]['frames']} frames of the main track")
    if abs(subject["coverage"] - present / n) > 1e-3:
        errs.append(f"subject: coverage {subject['coverage']} does not match frames_present {present} of {n}")
    if subject["coverage"] < min_coverage:
        errs.append(f"subject: coverage {subject['coverage']:.2f} < {min_coverage}: the climber is absent for most of "
                    "the clip (another track, or the track broke in two)")
    t0, t1 = subject["time_bounds_s"]
    if not (0 <= t0 <= t1 <= duration + 1 / subject["fps"]):
        errs.append(f"subject: time_bounds_s {subject['time_bounds_s']} must be ordered and inside the {duration:.1f}s clip")
    selection = subject["selection"]
    if selection["mode"] == "track_id" and selection["requested_track_id"] != main_id:
        errs.append("subject: selection.requested_track_id differs from main_track_id in track_id mode")
    reviewed = subject["reliable_bounds_s"]
    if reviewed is not None:
        a, b = reviewed
        if not (0 <= a <= b <= duration + 1 / subject["fps"]):
            errs.append(f"subject: reliable_bounds_s {reviewed} must be ordered and inside the {duration:.1f}s clip")
        elif b < t0 or a > t1:
            errs.append(f"subject: reliable_bounds_s {reviewed} do not overlap the main track's presence {subject['time_bounds_s']}")
    return errs


# ---------- biomech ----------

def validate_biomech(doc, min_pose=0.5, width=None, height=None):
    """State follows from support, totals agree with the frames, events are well formed."""
    frames, stats = doc["frames"], doc["stats"]
    if not frames:
        return ["biomech: no frames"]
    errs = []
    fps, n = doc["fps"], doc["n_frames"]
    counts = {state: 0 for state in STATES}
    for i, f in enumerate(frames):
        if f["i"] != i:
            errs.append(f"biomech: frame index gap at {i} (got {f['i']})")
        n_sup = sum(bool(v) for v in f["support"].values())
        if f["n_support"] != n_sup:
            errs.append(f"biomech: frame {i} n_support={f['n_support']} != {n_sup} supporting limbs")
        if f["state"] is not None:
            counts[f["state"]] += 1
        expected = None if f["com"] is None else \
            (STATE_BY_COUNT.get(n_sup, "no_support") if f["climbing"] else "idle")
        if f["state"] != expected:
            errs.append(f"biomech: frame {i} state {f['state']} != expected {expected} "
                        f"(climbing={f['climbing']}, n_support={n_sup})")
        for name, value in f["angles"].items():
            if not 0 <= value <= 180:
                errs.append(f"biomech: frame {i} angle {name}={value} out of [0,180]")
        com = f["com"]
        if com is not None and width and height and not (0 <= com[0] <= width and 0 <= com[1] <= height):
            errs.append(f"biomech: frame {i} com {com} outside frame {width}x{height}")
        if f["support_margin"] is not None and f["support_margin"] < 0:
            errs.append(f"biomech: frame {i} support_margin {f['support_margin']} negative")
        if f["barn_door"] is not None and f["state"] != "three_point":
            errs.append(f"biomech: frame {i} barn_door outside three-point balance")
        if (f["support_poly"] is None) != (com is None or n_sup < 2):
            errs.append(f"biomech: frame {i} support_poly must exist exactly when the CoM and two supports exist")

    pose_rate = stats["pose_rate"]
    if pose_rate < min_pose:
        errs.append(f"biomech: pose rate {pose_rate:.2f} < {min_pose}: the main track has no usable pose for most of the clip")
    # frames without a pose carry no state, so the states cover exactly the frames with a pose
    pose_s = counts_sum = sum(counts.values()) / fps
    total = sum(stats["state_s"].values())
    if abs(total - pose_s) > max(0.5, 0.01 * pose_s):
        errs.append(f"biomech: state_s sum {total:.1f}s != pose time {pose_s:.1f}s "
                    f"({stats['pose_frames']} frames with a pose)")
    for state in STATES:
        if abs(stats["state_s"][state] - counts[state] / fps) > 0.05:
            errs.append(f"biomech: state_s {state}={stats['state_s'][state]}s but {counts[state]} frames are {state}")
    if stats["transfers"] != len(doc["events"]):
        errs.append(f"biomech: stats.transfers {stats['transfers']} != {len(doc['events'])} events")
    for e in doc["events"]:
        if e["t1"] <= e["t0"]:
            errs.append(f"biomech: event t1<=t0: {e}")
        if not e["moved"]:
            errs.append(f"biomech: event has no moved limbs: {e}")
        kind = "three_point_transfer" if e["state_before"] == e["state_after"] == "three_point" else "weight_shift"
        if e["kind"] != kind:
            errs.append(f"biomech: event kind {e['kind']} should be {kind}: {e}")
    return errs


def calibration_hint(doc):
    """INFO lines: limb speed quantiles and support rates while climbing. They are
    the numbers `references/thresholds.md` says to read before touching --on-speed."""
    speeds = {limb: [] for limb in LIMBS}
    support = {limb: [0, 0] for limb in LIMBS}           # [supporting, climbing frames with a pose]
    for f in doc["frames"]:
        if not f["climbing"] or f["com"] is None:
            continue
        for limb in LIMBS:
            support[limb][1] += 1
            support[limb][0] += bool(f["support"][limb])
            speed = f["limbs"][limb]["speed"]
            if speed is not None:
                speeds[limb].append(speed)
    lines = []
    for limb in LIMBS:
        if not speeds[limb]:
            continue
        s = sorted(speeds[limb])
        rate = support[limb][0] / max(1, support[limb][1])
        lines.append(f"INFO {limb}: speed while climbing p25={_quantile(s, 0.25):.3f} "
                     f"p50={_quantile(s, 0.5):.3f} p75={_quantile(s, 0.75):.3f} torso/s; support rate {rate:.2f}")
    lines.append("INFO a limb that is visibly on the wall but stays 'off' has a still-period p25 above "
                 "--on-speed: pass about 1.4x that p25 to biomech (references/thresholds.md)")
    return lines


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="Quality gates for the pose-tracking products.")
    ap.add_argument("kind", choices=["ledger", "subject", "biomech"])
    ap.add_argument("path")
    ap.add_argument("--min-detect", type=float, default=0.75, help="ledger: frames with a person")
    ap.add_argument("--min-coverage", type=float, default=0.5, help="subject: share of frames with the main track")
    ap.add_argument("--min-pose", type=float, default=0.5, help="biomech: share of frames with a usable pose")
    ap.add_argument("--w", type=int, default=None, help="frame width for the in-frame checks (ledger: its own meta)")
    ap.add_argument("--h", type=int, default=None, help="frame height for the in-frame checks")
    args = ap.parse_args(argv)

    if args.kind == "ledger":
        meta, frames = poseio.read_ledger(args.path)
        errs = validate_ledger(meta, frames, args.min_detect, args.w or meta["width"], args.h or meta["height"])
        ok = f"frames={len(frames)} tracks={len({p['track_id'] for f in frames for p in f['people'] if p['track_id'] is not None})}"
    elif args.kind == "subject":
        doc = poseio.read_json(args.path)
        errs = validate_subject(doc, args.min_coverage)
        ok = f"main_track_id={doc['main_track_id']} coverage={doc['coverage']:.2f} time_bounds_s={doc['time_bounds_s']}"
    else:
        doc = poseio.read_json(args.path)
        errs = validate_biomech(doc, args.min_pose, args.w, args.h)
        s = doc["stats"]
        ok = (f"frames={s['n_frames']} pose_rate={s['pose_rate']:.2f} climbing_s={s['climbing_s']} "
              f"transfers={s['transfers']} state_s={s['state_s']}")
    for e in errs:
        print("FAIL:", e)
    if errs:
        return 1
    print(f"{args.kind} OK: {ok}")
    if args.kind == "biomech":
        print("\n".join(calibration_hint(doc)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
