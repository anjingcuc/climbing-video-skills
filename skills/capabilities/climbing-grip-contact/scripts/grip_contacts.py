"""contacts: holds + biomechanics -> contacts.jsonl (per-limb contact tri-state per frame).

Behind `run.py contacts`:

    python scripts/run.py contacts holds.json biomech.json -o contacts.jsonl --ledger pose.jsonl [--labels labels.json] [--audit audit.json]
    python scripts/run.py contacts … --motion motion.jsonl     # climbing-hold-map's camera motion

The tip of each limb (frames[].limbs of climbing-pose-tracking's biomech.json:
wrist for a hand, ankle for a foot) is measured against the usable holds of
holds.json, frame by frame. The tri-state, the only definition of it:

  on       grip         the tip is within the limb's enter radius of a hold's box
                        and not moving too fast (or latched stationary: support);
                        a latched tip reaches up to enter_still - a hand hanging
                        from a hold has its palm on it, its wrist below the box
  bridge     a short off gap explicitly filled between two contacts on one hold;
                        retained for legacy but not direct reveal v2 evidence
  ground       a foot below every usable hold, or off every hold while the
                        pose skill does not count the climber as climbing
          dwell        a foot parked off every hold for a while (inferred foothold)
  off      away         a localised tip out of reach of every usable hold
          pass_through  over a hold but too fast to be planted; a sweep of at
                        most PASS_FRAMES frames
  unknown  no_pose / keypoint / no_holds / contour_gap / ambiguous_motion
                      nothing automatic can be said. Raw low-confidence or missing
                      tips are keypoint; unknown is never bridged or reviewed off.
  human_label          explicit frame x limb x hold truth is the only unknown override.

The automatic steps that follow only ever remove a false off (bridging a short
gap, the mat, an inferred foothold) or remove a brief false on (a sweep); none
of them creates an off from an unknown.

With --motion the tip is first moved onto the holds frame - the reference frame
of climbing-hold-map's climbing_camera_motion_v1 - with the 2x3 transform of its
frame (motion_shift), so a nudged tripod does not read as a hand leaving the
hold. The temporal steps see reference-frame positions too. Without --motion
nothing changes.
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import sys
from pathlib import Path

import grip_common as common

LIMBS = common.LIMBS
FEET = ("lf", "rf")
ENTER_HAND, ENTER_FOOT = 0.18, 0.27    # torso lengths from a hold's box
ENTER_STILL = 0.30                     # a latched tip's reach: a hanging hand's wrist
MAX_ON_SPEED = 1.8                     # torso lengths / s
PASS_SPEED, PASS_FRAMES = 1.0, 3       # a foot's touch <= 3 frames, faster than 1.0 on every frame
BRIDGE_FRAMES = 2                      # off frames between two contacts on one hold
# The mat is not at a fixed share of the frame: a foot is on the ground when it
# is below every usable hold, or when the pose skill says the climber is not
# climbing (on the mat before and after the climb).
DWELL_WINDOW_S, DWELL_RANGE = 0.5, 0.06
DWELL_RADIUS = 0.12                    # drawn radius of an inferred foothold, torso lengths
MERGE_GAP_S, MERGE_DIST = 1.0, 0.35    # dwells of one foot this close in time and place share an anchor

UNKNOWN = "unknown"
MOTION_SCHEMA = "climbing_camera_motion_v1"   # climbing-hold-map's product, read by --motion
MOTION_CAMERAS = ("static", "micro_shift", "moving")


def unknown(reason):
    return {"status": UNKNOWN, "reason": reason, "hold_id": None, "nearest_hold_id": None, "edge_d": None}


def is_grip(evidence):
    return evidence["status"] == "on" and evidence["reason"] in ("grip", "bridge")


def nearest_hold(xy, usable):
    """(hold id, distance to its box) of the usable hold closest to xy, or (None, None)."""
    best, best_d = None, None
    for hid, bbox in usable:
        d = common.edge_distance(xy[0], xy[1], bbox)
        if best is None or d < best_d:
            best, best_d = hid, d
    return best, best_d


def classify(limb, xy, speed, support, near_id, distance, enter, on_ground, torso):
    """The tri-state of one localised tip in one frame."""
    near = near_id is not None and distance <= enter[limb]
    # a latched-stationary tip reaches further: a hand hanging from a hold has its
    # palm on it and its wrist 0.2-0.28 torso lengths below the box (calibrated on
    # the boulder fixture: locked hands sit at 0.00 or 0.20-0.28 torso)
    latched = near_id is not None and support and distance <= ENTER_STILL * torso
    slow = (speed is not None and speed <= MAX_ON_SPEED) or support
    nearest = (near_id, round(distance, 1)) if near_id is not None else (None, None)
    if (near and slow) or latched:
        return {"status": "on", "reason": "grip", "hold_id": near_id,
                "nearest_hold_id": near_id, "edge_d": round(distance, 1)}
    if on_ground:
        return {"status": "on", "reason": "ground", "hold_id": "ground",
                "nearest_hold_id": nearest[0], "edge_d": nearest[1]}
    if near_id is None:                                   # nothing to measure against
        return unknown("no_holds")
    return {"status": "off", "reason": "pass_through" if near else "away",
            "hold_id": None, "nearest_hold_id": near_id, "edge_d": round(distance, 1)}


def contour_distance(xy, contours):
    """Signed pixel distance to the nearest outline; positive means inside a component."""
    import cv2
    import numpy as np
    return max(float(cv2.pointPolygonTest(np.asarray(contour, dtype=np.float32),
                                         (float(xy[0]), float(xy[1])), True)) for contour in contours)


def measure(src_frames, usable, enter, floor_y, torso, raw_visible=None, outlines=None, motion_frames=None):
    """Frame-by-frame measurement before any temporal step. With motion_frames
    every tip is moved onto the reference frame before it is measured."""
    n = len(src_frames)
    evidence, pos, speed, pose, climbing, times = [], {c: [None] * n for c in LIMBS}, {c: [None] * n for c in LIMBS}, [], [], []
    targets = {c: [None] * n for c in LIMBS}
    for i, src in enumerate(src_frames):
        has_pose = src.get("state") is not None
        pose.append(has_pose)
        climbing.append(bool(src.get("climbing")) and has_pose)
        times.append(src["t"])
        row = {}
        for limb in LIMBS:
            if not has_pose:
                row[limb] = unknown("no_pose")
                continue
            tip = (src.get("limbs") or {}).get(limb) or {}
            xy = tip.get("xy")
            if xy is None:
                row[limb] = unknown("keypoint")
                continue
            if motion_frames is not None:
                M = motion_shift(motion_frames, i)
                if M is not None:
                    xy = to_reference(M, xy)
            near_id, distance = nearest_hold(xy, usable)
            targets[limb][i] = near_id
            if raw_visible is not None and not raw_visible[limb][i]:
                row[limb] = unknown("keypoint")
                continue
            pos[limb][i], speed[limb][i] = xy, tip.get("speed")
            support = bool((src.get("support") or {}).get(limb))
            on_ground = limb in FEET and (not climbing[i] or (near_id is not None and xy[1] >= floor_y))
            row[limb] = classify(limb, xy, speed[limb][i], support, near_id, distance, enter, on_ground, torso)
            contours = (outlines or {}).get(near_id)
            if contours and is_grip(row[limb]):
                tolerance = enter[limb] if distance <= enter[limb] else ENTER_STILL * torso
                reliable_support = support and src.get("state") != "no_support"
                raw_high = raw_visible is not None and raw_visible[limb][i]
                if contour_distance(xy, contours) < -tolerance and not (raw_high and reliable_support):
                    row[limb] = unknown("contour_gap")
        evidence.append(row)
    return evidence, pos, speed, pose, climbing, times, targets


def bridge(evidence, pos, usable, max_gap=BRIDGE_FRAMES):
    """Off frames sandwiched between two contacts on the same hold, at most
    max_gap of them, become contacts on that hold. Unknown frames are left alone."""
    n = len(evidence)
    for limb in LIMBS:
        last = None
        for i in range(n):
            e = evidence[i][limb]
            if e["status"] != "on":
                continue
            if last is not None and i - last - 1 <= max_gap and is_grip(e) and is_grip(evidence[last][limb]) \
                    and e["hold_id"] == evidence[last][limb]["hold_id"]:
                for m in range(last + 1, i):
                    if evidence[m][limb]["status"] == "off":
                        near_id, distance = nearest_hold(pos[limb][m], usable)
                        evidence[m][limb] = {"status": "on", "reason": "bridge", "hold_id": e["hold_id"],
                                             "nearest_hold_id": near_id, "edge_d": round(distance, 1)}
            last = i


def remove_pass_throughs(evidence, speed, src_frames=None, review_unsupported=True):
    """Review a brief contact without touching the arrival/departure hold.

    The established foot sweep rule remains for supported balance states. A
    globally unsupported, visible short run extends that review to every limb.
    """
    n = len(evidence)
    for limb in LIMBS:
        i = 0
        while i < n:
            e = evidence[i][limb]
            if not is_grip(e):
                i += 1
                continue
            hid, j = e["hold_id"], i
            while j + 1 < n and is_grip(evidence[j + 1][limb]) and evidence[j + 1][limb]["hold_id"] == hid:
                j += 1
            speeds = [speed[limb][k] for k in range(i, j + 1)]
            unsupported = review_unsupported and src_frames is not None and all(src_frames[k].get("state") == "no_support"
                                                                                for k in range(i, j + 1))
            short = j - i + 1 <= PASS_FRAMES
            before = evidence[i - 1][limb]["hold_id"] if i > 0 else None
            after = evidence[j + 1][limb]["hold_id"] if j + 1 < n else None
            protected = hid in (before, after)
            fast = [s is not None and s > PASS_SPEED for s in speeds]
            if short and not protected and (unsupported or limb in FEET) and all(fast):
                for k in range(i, j + 1):
                    evidence[k][limb].update(status="off", reason="pass_through", hold_id=None)
            elif short and not protected and unsupported and any(fast):
                for k in range(i, j + 1):
                    evidence[k][limb] = unknown("ambiguous_motion")
            i = j + 1


def parked_runs(off, pos, window, reach):
    """Frame index runs in which an off foot stays within `reach` per axis over
    every window of `window` frames. A foot on the mat is already ground, so
    every off foot left is on the wall."""
    n = len(off)
    stable = [False] * n
    for i in range(n - window + 1):
        seg = range(i, i + window)
        if not all(off[k] and pos[k] is not None for k in seg):
            continue
        xs, ys = [pos[k][0] for k in seg], [pos[k][1] for k in seg]
        if max(xs) - min(xs) <= reach and max(ys) - min(ys) <= reach:
            for k in seg:
                stable[k] = True
    runs, start = [], None
    for k in range(n + 1):
        if k < n and stable[k]:
            if start is None:
                start = k
        elif start is not None:
            runs.append((start, k - 1))
            start = None
    return runs


def infer_footholds(evidence, pos, times, fps, torso):
    """Off feet parked off every hold while climbing become contacts on inferred footholds.
    Returns the anchors (without the private run extents)."""
    n = len(evidence)
    window = max(2, int(round(DWELL_WINDOW_S * fps)))
    reach = DWELL_RANGE * torso
    raw = []
    for limb in FEET:
        off = [evidence[k][limb]["status"] == "off" for k in range(n)]
        for i0, i1 in parked_runs(off, pos[limb], window, reach):
            xs = sorted(pos[limb][k][0] for k in range(i0, i1 + 1))
            ys = sorted(pos[limb][k][1] for k in range(i0, i1 + 1))
            x = (xs[(len(xs) - 1) // 2] + xs[len(xs) // 2]) / 2
            y = (ys[(len(ys) - 1) // 2] + ys[len(ys) // 2]) / 2
            r = DWELL_RADIUS * torso
            raw.append({"id": "inf_%s_%d" % (limb, i0), "limb": limb, "t0": times[i0], "t1": times[i1],
                        "x": round(x, 1), "y": round(y, 1), "r": round(r, 1),
                        "bbox": [round(x - r, 1), round(y - r, 1), round(x + r, 1), round(y + r, 1)],
                        "n_frames": i1 - i0 + 1, "_run": (i0, i1)})
    merged, alias = [], {}
    for anchor in raw:                                   # already by limb then time
        for kept in merged:
            if kept["limb"] == anchor["limb"] and anchor["t0"] - kept["t1"] <= MERGE_GAP_S \
                    and abs(kept["x"] - anchor["x"]) <= MERGE_DIST * torso \
                    and abs(kept["y"] - anchor["y"]) <= MERGE_DIST * torso:
                kept["t1"] = max(kept["t1"], anchor["t1"])
                kept["n_frames"] += anchor["n_frames"]
                alias[anchor["id"]] = kept["id"]
                break
        else:
            merged.append(anchor)
    for anchor in raw:
        i0, i1 = anchor["_run"]
        for k in range(i0, i1 + 1):
            evidence[k][anchor["limb"]].update(status="on", reason="dwell", hold_id=alias.get(anchor["id"], anchor["id"]))
    for anchor in merged:
        anchor.pop("_run")
    return merged


def load_labels(path, n_frames, hold_ids):
    """Validate and expand inclusive human-label spans into frame triples."""
    doc = common.read_json(path)
    errors = common.schema_errors(common.load_schema("labels.schema.json"), doc)
    if errors:
        raise common.InputError(f"{path}: invalid labels ({'; '.join(errors[:3])})")
    expanded, seen = [], set()
    for label in doc["labels"]:
        end = label.get("frame_end", label["frame"])
        if end < label["frame"] or end >= n_frames:
            raise common.InputError(f"{path}: label span {label['frame']}..{end} is outside 0..{n_frames - 1}")
        if label["hold_id"] not in hold_ids:
            raise common.InputError(f"{path}: hold {label['hold_id']} is not listed by holds.json")
        for i in range(label["frame"], end + 1):
            key = (i, label["limb"], label["hold_id"])
            if key in seen:
                raise common.InputError(f"{path}: duplicate label for frame {i}, {label['limb']}, hold {label['hold_id']}")
            seen.add(key)
            expanded.append((i, label["limb"], label["hold_id"], label["status"]))
    return expanded


def apply_labels(evidence, labels, targets):
    """Apply target-specific human truth without cancelling a contact on another hold."""
    for i, limb, hid, status in labels:
        current = evidence[i][limb]
        if status == "on":
            edge = current["edge_d"] if current.get("nearest_hold_id") == hid else None
            evidence[i][limb] = {"status": "on", "reason": "human_label", "hold_id": hid,
                                 "nearest_hold_id": hid, "edge_d": edge}
            continue
        if status == "unknown":
            if current["status"] == "on" and current["hold_id"] != hid:
                continue
            if current["status"] == "on" or current.get("nearest_hold_id") == hid or targets[limb][i] == hid:
                evidence[i][limb] = unknown("human_label")
            continue
        if current["status"] == "on" and current["hold_id"] != hid:
            continue
        if current["status"] == "on" or current.get("nearest_hold_id") == hid or targets[limb][i] == hid:
            same_on = current["status"] == "on" and current["hold_id"] == hid
            evidence[i][limb] = {"status": "off", "reason": "human_label", "hold_id": None,
                                 "nearest_hold_id": current["nearest_hold_id"] if same_on else None,
                                 "edge_d": current["edge_d"] if same_on else None}


def compute(holds_doc, biomech_doc, enter_hand=ENTER_HAND, enter_foot=ENTER_FOOT, raw_visible=None, min_conf=0.30,
            human_labels=None, use_contours=True, review_unsupported=True, motion_frames=None):
    """(meta record, frame records) of the contact product for one clip."""
    width, height = int(holds_doc["width"]), int(holds_doc["height"])
    usable = [(h["id"], h["bbox"]) for h in holds_doc["holds"] if h.get("usable")]
    outlines = {h["id"]: h["contours"] for h in holds_doc["holds"]
                if use_contours and h.get("usable") and h.get("outline_source") == "pixels" and h.get("contours")}
    fps, torso = float(biomech_doc["fps"]), float(biomech_doc["torso_px"])
    src_frames = biomech_doc["frames"]
    if not src_frames:
        raise common.InputError("the biomechanics summary has no frames")
    if biomech_doc.get("n_frames") != len(src_frames):
        raise common.InputError(f"biomech n_frames {biomech_doc.get('n_frames')} != {len(src_frames)} frames")
    floor_y = max((bbox[3] for _, bbox in usable), default=0)   # the lowest a hold reaches: the mat starts there
    enter = {"lh": enter_hand * torso, "rh": enter_hand * torso, "lf": enter_foot * torso, "rf": enter_foot * torso}
    evidence, pos, speed, pose, climbing, times, targets = measure(src_frames, usable, enter, floor_y, torso, raw_visible,
                                                                  outlines, motion_frames)
    bridge(evidence, pos, usable)
    remove_pass_throughs(evidence, speed, src_frames, review_unsupported)
    anchors = infer_footholds(evidence, pos, times, fps, torso)
    apply_labels(evidence, human_labels or [], targets)

    stats = {"pose_frames": sum(pose), "ground_frames": {c: 0 for c in FEET}, "dwell_frames": {c: 0 for c in FEET},
             "limbs": {c: {"on": 0, "off": 0, UNKNOWN: 0} for c in LIMBS}}
    frames = []
    for i, row in enumerate(evidence):
        for limb, e in row.items():
            stats["limbs"][limb][e["status"]] += 1
            if e["reason"] == "ground":
                stats["ground_frames"][limb] += 1
            elif e["reason"] == "dwell":
                stats["dwell_frames"][limb] += 1
        frames.append({"kind": "frame", "i": i, "t": times[i], "pose": pose[i], "climbing": climbing[i], **row})
    params = {"enter_hand": enter_hand, "enter_foot": enter_foot, "enter_still": ENTER_STILL, "max_on_speed": MAX_ON_SPEED,
              "min_conf": min_conf, "pass_speed": PASS_SPEED, "pass_frames": PASS_FRAMES, "bridge_frames": BRIDGE_FRAMES,
              "dwell_window_s": DWELL_WINDOW_S, "dwell_range": DWELL_RANGE}
    meta = {"kind": "meta", "schema": common.CONTACTS_SCHEMA, "source": None,
            "width": width, "height": height, "fps": fps, "n_frames": len(frames), "torso_px": torso,
            "params": params, "anchors": anchors, "stats": stats}
    return meta, frames


def check_ledger(ledger, width, height, fps, n_frames):
    """The pose ledger must be the same picture as the holds frame."""
    try:
        with open(ledger, "r", encoding="utf-8") as handle:
            meta = json.loads(handle.readline())
    except OSError as exc:
        raise common.InputError(f"cannot read {ledger}: {exc.strerror or exc}") from exc
    except ValueError as exc:
        raise common.InputError(f"{ledger}: first line is not JSON ({exc})") from exc
    if (meta.get("width"), meta.get("height")) != (width, height):
        raise common.InputError(f"the pose ledger is {meta.get('width')}x{meta.get('height')} but the holds frame is "
                                f"{width}x{height}: the pose and the GRIP frame are not the same picture")
    if meta.get("fps") != fps:
        raise common.InputError(f"the pose ledger runs at {meta.get('fps')} fps, the summary at {fps}")
    if meta.get("n_frames") != n_frames:
        raise common.InputError(f"the pose ledger has {meta.get('n_frames')} frames, the summary {n_frames}")


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def is_matrix(M):
    """A 2x3 array of finite numbers: [[a, b, tx], [c, d, ty]]."""
    return (isinstance(M, list) and len(M) == 2
            and all(isinstance(row, list) and len(row) == 3 and all(_number(v) for v in row) for row in M))


def load_motion(path, width, height):
    """climbing-hold-map's camera motion reduced to what contact measurement
    needs: (meta record, [(frame index, 2x3 transform)] of the sampled frames
    with a usable transform, ascending). Checked structurally here, the way
    check_ledger reads the pose ledger; the schema belongs to the sibling skill."""
    records = common.read_jsonl(path)
    if not records:
        raise common.InputError(f"{path}: the motion file is empty")
    meta = records[0]
    if not isinstance(meta, dict) or meta.get("schema") != MOTION_SCHEMA:
        raise common.InputError(f"{path} is not a {MOTION_SCHEMA} product")
    if meta.get("kind") != "meta":
        raise common.InputError(f"{path}: the first record must be the meta record, not kind {meta.get('kind')!r}")
    if (meta.get("width"), meta.get("height")) != (width, height):
        raise common.InputError(f"the camera motion is {meta.get('width')}x{meta.get('height')} but the holds frame is "
                                f"{width}x{height}: the motion and the GRIP frame are not the same picture")
    n_frames = meta.get("n_frames")
    if not isinstance(n_frames, int) or isinstance(n_frames, bool) or n_frames < 1:
        raise common.InputError(f"{path}: meta n_frames must be a positive integer, got {n_frames!r}")
    camera = meta.get("camera")
    if (not isinstance(camera, dict) or camera.get("kind") not in MOTION_CAMERAS
            or not _number(camera.get("max_shift_px")) or camera["max_shift_px"] < 0):
        raise common.InputError(f"{path}: meta camera must name its kind (one of {', '.join(MOTION_CAMERAS)}) "
                                "and max_shift_px")
    frames, seen = [], None
    for number, record in enumerate(records[1:], 2):
        if not isinstance(record, dict) or record.get("kind") != "frame":
            kind = record.get("kind") if isinstance(record, dict) else type(record).__name__
            raise common.InputError(f"{path}: line {number} is not a frame record (kind {kind!r})")
        i = record.get("i")
        if not isinstance(i, int) or isinstance(i, bool):
            raise common.InputError(f"{path}: line {number}: frame index {i!r} is not an integer")
        if not 0 <= i < n_frames:
            raise common.InputError(f"{path}: line {number}: frame {i} is outside 0..{n_frames - 1}")
        if seen is not None and i <= seen:
            raise common.InputError(f"{path}: frame records must ascend by i, frame {i} follows {seen}")
        seen = i
        ok = record.get("ok")
        if not isinstance(ok, bool):
            raise common.InputError(f"{path}: line {number}: frame {i} has ok {ok!r}, not a boolean")
        if not ok:
            continue                                   # no transform: the neighbours are interpolated across it
        if not is_matrix(record.get("M")):
            raise common.InputError(f"{path}: line {number}: frame {i} is ok but M is not a 2x3 matrix of numbers")
        frames.append((i, [[float(v) for v in row] for row in record["M"]]))
    if not frames:
        raise common.InputError(f"{path}: no sampled frame carries a usable transform (every record is ok=false)")
    return meta, frames


def motion_shift(motion_frames, i):
    """The 2x3 transform of ledger frame i onto the reference frame: that of the
    sampled frame with the same index, else a linear blend of the matrix
    elements of the nearest usable sampled frames on either side; beyond them
    the first or the last one. None when there is no usable transform at all."""
    if not motion_frames:
        return None
    position = bisect.bisect_left(motion_frames, (i,))        # (i,) sorts right before (i, M)
    if position < len(motion_frames) and motion_frames[position][0] == i:
        return [row[:] for row in motion_frames[position][1]]
    if position == 0:
        return [row[:] for row in motion_frames[0][1]]
    if position == len(motion_frames):
        return [row[:] for row in motion_frames[-1][1]]
    (i0, m0), (i1, m1) = motion_frames[position - 1], motion_frames[position]
    w = (i - i0) / (i1 - i0)
    return [[a + (b - a) * w for a, b in zip(r0, r1)] for r0, r1 in zip(m0, m1)]


def to_reference(M, xy):
    """A tip of one frame moved onto the reference frame: x' = a*x + b*y + tx, y' = c*x + d*y + ty."""
    (a, b, tx), (c, d, ty) = M
    return [a * xy[0] + b * xy[1] + tx, c * xy[0] + d * xy[1] + ty]


def raw_visibility(ledger, main_track_id, min_conf):
    """Frame-aligned raw visibility; missing frames/main-track tips stay invisible."""
    records = common.read_jsonl(ledger)
    if not records:
        raise common.InputError(f"{ledger}: the ledger is empty")
    meta = records[0]
    names = meta.get("keypoints") or []
    try:
        n_frames = int(meta["n_frames"])
        indices = {limb: names.index(name) for limb, name in
                   (("lh", "lwr"), ("rh", "rwr"), ("lf", "lank"), ("rf", "rank"))}
    except (KeyError, TypeError, ValueError) as exc:
        raise common.InputError(f"{ledger}: the ledger does not name every wrist/ankle and frame count") from exc
    visible = {limb: [False] * n_frames for limb in LIMBS}
    seen = set()
    for frame in records[1:]:
        i = frame.get("i")
        if not isinstance(i, int) or not 0 <= i < n_frames or i in seen:
            raise common.InputError(f"{ledger}: invalid or duplicate frame index {i!r}")
        seen.add(i)
        person = next((p for p in frame.get("people") or [] if p.get("track_id") == main_track_id), None)
        for limb, index in indices.items():
            try:
                visible[limb][i] = person["kpts"][index][2] >= min_conf
            except (TypeError, IndexError, KeyError):
                visible[limb][i] = False
    return visible


def audit_counts(baseline, result):
    """Compact transition counts against the in-memory old bbox baseline."""
    total = len(result) * len(LIMBS)
    on_to_unknown = on_to_off = baseline_on = retained_on = unknown = 0
    for base_frame, result_frame in zip(baseline, result):
        for limb in LIMBS:
            base, current = base_frame[limb], result_frame[limb]
            unknown += current["status"] == UNKNOWN
            if base["status"] == "on":
                baseline_on += 1
                on_to_unknown += current["status"] == UNKNOWN
                on_to_off += current["status"] == "off"
                retained_on += current["status"] == "on" and current["hold_id"] == base["hold_id"]
    return {"on_to_unknown": on_to_unknown, "on_to_off": on_to_off, "unknown": unknown,
            "unknown_ratio": round(unknown / total, 4) if total else 0.0,
            "baseline_on": baseline_on, "retained_on": retained_on}


def run(holds_path, biomech_path, out, ledger=None, enter_hand=ENTER_HAND, enter_foot=ENTER_FOOT, labels=None,
        audit=None, motion=None):
    """Read the inputs, write contacts.jsonl, return (meta, frames)."""
    holds_doc, biomech_doc = common.read_json(holds_path), common.read_json(biomech_path)
    if holds_doc.get("schema") != common.HOLDS_SCHEMA:
        raise common.InputError(f"{holds_path} is not a {common.HOLDS_SCHEMA} product")
    if biomech_doc.get("schema") != common.BIOMECH_SCHEMA:
        raise common.InputError(f"{biomech_path} is not a {common.BIOMECH_SCHEMA} product")
    if enter_hand <= 0 or enter_foot <= 0:
        raise common.InputError("enter radii must be positive")
    if not ledger:
        raise common.InputError("contacts requires --ledger with the raw main-track wrist/ankle confidence")
    min_conf = float((biomech_doc.get("params") or {}).get("min_conf", 0.30))
    if not 0 <= min_conf <= 1:
        raise common.InputError("biomech params.min_conf must be between 0 and 1")
    check_ledger(ledger, int(holds_doc["width"]), int(holds_doc["height"]),
                 float(biomech_doc["fps"]), biomech_doc["n_frames"])
    visible = raw_visibility(ledger, (biomech_doc.get("source") or {}).get("main_track_id"), min_conf)
    human_labels = load_labels(labels, biomech_doc["n_frames"], {h["id"] for h in holds_doc["holds"]}) if labels else []
    motion_meta = motion_frames = None
    if motion:
        motion_meta, motion_frames = load_motion(motion, int(holds_doc["width"]), int(holds_doc["height"]))
        if motion_meta.get("n_frames") != biomech_doc["n_frames"]:
            print(f"warning: the camera motion covers {motion_meta['n_frames']} frames, the pose ledger "
                  f"{biomech_doc['n_frames']}: both must come from the same video for the transforms to line up",
                  file=sys.stderr)
    audit_doc = None
    if audit:
        meta, automatic_frames = compute(holds_doc, biomech_doc, enter_hand, enter_foot, visible, min_conf, [],
                                         motion_frames=motion_frames)
        if human_labels:
            meta, frames = compute(holds_doc, biomech_doc, enter_hand, enter_foot, visible, min_conf, human_labels,
                                   motion_frames=motion_frames)
        else:
            frames = automatic_frames
        _, baseline_frames = compute(holds_doc, biomech_doc, enter_hand, enter_foot, None, min_conf, [],
                                     use_contours=False, review_unsupported=False, motion_frames=motion_frames)
        audit_doc = {"baseline": "bbox_rules", "automatic": audit_counts(baseline_frames, automatic_frames),
                     "human_label_assisted": audit_counts(baseline_frames, frames)}
    else:
        meta, frames = compute(holds_doc, biomech_doc, enter_hand, enter_foot, visible, min_conf, human_labels,
                               motion_frames=motion_frames)
    meta["source"] = {"holds": str(holds_path), "biomech": str(biomech_path),
                      "ledger": str(ledger) if ledger else None}
    if labels:
        meta["source"]["labels"] = str(labels)
    if motion:
        meta["source"]["motion"] = str(motion)
        meta["params"]["motion"] = {"camera": motion_meta["camera"]["kind"],
                                    "max_shift_px": motion_meta["camera"]["max_shift_px"],
                                    "n_frames": len(motion_frames)}
    common.write_jsonl(out, [meta, *frames])
    if audit_doc is not None:
        common.write_json(audit, audit_doc)
    return meta, frames


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(
        prog="run.py contacts",
        description="岩点 + 生物力学摘要 -> contacts.jsonl：每只手脚每帧的接触三态（未知 ≠ 离开）。")
    parser.add_argument("holds", help="holds.json（本技能的岩点清单）")
    parser.add_argument("biomech", help="biomech.json（climbing-pose-tracking 的生物力学摘要）")
    parser.add_argument("-o", "--out", required=True, help="contacts.jsonl 的路径")
    parser.add_argument("--ledger", default=None,
                        help="pose.jsonl：生产必填；读取主 track 原始腕/踝 conf 并核对画面、帧率")
    parser.add_argument("--labels", default=None, help="可选 climbing_contact_labels_v1 人工真值 JSON")
    parser.add_argument("--audit", default=None, help="可选紧凑 audit.json：自动/人工辅助分别相对 bbox 基线的转换统计")
    parser.add_argument("--motion", default=None,
                        help="可选 climbing-hold-map 的 motion.jsonl（climbing_camera_motion_v1）：机位有微动时先把每帧末端"
                             "归到岩点帧再判接触；不给则行为不变")
    parser.add_argument("--enter-hand", type=float, default=ENTER_HAND, help=f"手腕离岩点框多少身位内算接触（默认 {ENTER_HAND}）")
    parser.add_argument("--enter-foot", type=float, default=ENTER_FOOT, help=f"脚踝离岩点框多少身位内算接触（默认 {ENTER_FOOT}）")
    args = parser.parse_args(argv)
    try:
        meta, _ = run(args.holds, args.biomech, args.out, args.ledger, args.enter_hand, args.enter_foot,
                      args.labels, args.audit, args.motion)
    except common.InputError as exc:
        print(f"run.py contacts: {exc}", file=sys.stderr)
        return 2
    except (KeyError, TypeError, ValueError) as exc:
        print(f"run.py contacts: malformed input ({exc!r})", file=sys.stderr)
        return 2
    limbs = meta["stats"]["limbs"]
    motion_note = ""
    if "motion" in meta["params"]:
        moved = meta["params"]["motion"]
        motion_note = ("; camera %s (%.1f px) compensated on %d sampled frames"
                       % (moved["camera"], moved["max_shift_px"], moved["n_frames"]))
    print("contacts: %d frames, %d with pose; " % (meta["n_frames"], meta["stats"]["pose_frames"])
          + "; ".join("%s on/off/unknown %d/%d/%d" % (c, limbs[c]["on"], limbs[c]["off"], limbs[c]["unknown"]) for c in LIMBS)
          + "; %d inferred footholds" % len(meta["anchors"]) + motion_note + " -> %s" % args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
