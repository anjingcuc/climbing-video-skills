"""Synthetic bodies, ledger builders and fake tracker results shared by every test.

Runner-free (no pytest import) so both pytest and stdlib unittest can use them.
All keypoints follow the COCO-17 order in poseio.KEYPOINT_NAMES; CANON is in
units of torso length with the origin at the hip midpoint, image y growing down.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import poseio  # noqa: E402

KP_ORDER = poseio.KEYPOINT_NAMES

CANON = {
    "nose": (0.0, -1.25), "leye": (-0.08, -1.32), "reye": (0.08, -1.32),
    "lear": (-0.16, -1.25), "rear": (0.16, -1.25),
    "lsho": (-0.45, -1.0), "rsho": (0.45, -1.0),
    "lel": (-0.60, -0.55), "rel": (0.60, -0.55),
    "lwr": (-0.55, -0.10), "rwr": (0.55, -0.10),
    "lhip": (-0.25, 0.0), "rhip": (0.25, 0.0),
    "lknee": (-0.30, 0.5), "rknee": (0.30, 0.5),
    "lank": (-0.32, 1.0), "rank": (0.32, 1.0),
}

FPS = 30.0
WIDTH, HEIGHT = 1080, 1920


def person(cx, cy, torso=120.0, conf=0.9, dx=0.0):
    """17 keypoints of a standing person centered at hip-mid (cx, cy)."""
    return [[cx + (x + dx) * torso, cy + y * torso, conf] for x, y in (CANON[n] for n in KP_ORDER)]


def person_xy(cx, cy, torso=120.0):
    """(17,2) ndarray variant for the biomechanics functions."""
    return np.array(person(cx, cy, torso))[:, :2]


def rope_like(top=100.0, conf=0.02, x=1300.0):
    """A rope or a light stand the detector calls a person: keypoints strung out
    in a line with no body structure and no confidence."""
    return [[x + (i % 2) * 3.0, top + 20.0 * i, conf] for i in range(17)]


def bbox_of(kpts, pad=10.0):
    """Axis-aligned box around a detection's keypoints."""
    arr = np.asarray(kpts, dtype=float)[:, :2]
    return [round(float(arr[:, 0].min() - pad), 1), round(float(arr[:, 1].min() - pad), 1),
            round(float(arr[:, 0].max() + pad), 1), round(float(arr[:, 1].max() + pad), 1)]


def ledger_meta(n_frames, fps=FPS, width=WIDTH, height=HEIGHT):
    return {"kind": "meta", "schema": poseio.LEDGER_SCHEMA, "video": "clip.mp4", "fps": fps,
            "n_frames": n_frames, "width": width, "height": height, "model": "yolo11x-pose.pt",
            "conf": 0.25, "imgsz": 1280, "tracker": "botsort.yaml", "device": "0",
            "keypoints": list(KP_ORDER)}


def ledger_frames(spec, fps=FPS):
    """Frame records of a ledger.

    spec: per frame, a list of (track_id, kpts) or (track_id, kpts, detection_conf), or None.
    """
    frames = []
    for i, people in enumerate(spec):
        rec = {"kind": "frame", "i": i, "t": round(i / fps, 4), "people": []}
        for item in people or []:
            track_id, kpts = item[0], item[1]
            conf = item[2] if len(item) > 2 else 0.9
            rec["people"].append({"track_id": track_id, "conf": conf,
                                  "bbox": bbox_of(kpts), "kpts": kpts})
        frames.append(rec)
    return frames


def write_ledger(path, spec, fps=FPS, width=WIDTH, height=HEIGHT):
    """Write a ledger with one main-track person (track 1) per frame of `spec` (kpts or None)."""
    frames = ledger_frames([[(1, k)] if k is not None else None for k in spec], fps)
    poseio.write_jsonl(path, [ledger_meta(len(frames), fps, width, height), *frames])
    return path


def subject_doc(main_track_id=1, reliable_bounds_s=None, n_frames=0, fps=FPS):
    """Minimal subject record as biomech reads it."""
    return {"schema": poseio.SUBJECT_SCHEMA, "main_track_id": main_track_id, "fps": fps,
            "n_frames": n_frames, "reliable_bounds_s": reliable_bounds_s}


def write_subject(path, main_track_id=1, reliable_bounds_s=None, n_frames=0, fps=FPS):
    poseio.write_json(path, subject_doc(main_track_id, reliable_bounds_s, n_frames, fps))
    return path


class _Tensor:
    def __init__(self, arr):
        self._arr = np.asarray(arr)

    def cpu(self):
        return self

    def numpy(self):
        return self._arr

    def int(self):
        return _Tensor(self._arr.astype(int))


class _Boxes:
    def __init__(self, ids, xyxy, confs):
        self.id = None if ids is None else _Tensor(ids)
        self.xyxy = _Tensor(xyxy)
        self.conf = _Tensor(confs)

    def __len__(self):
        return len(self.xyxy.numpy())


def fake_result(track_ids, kpts_list, confs=None):
    """Duck-typed ultralytics result: boxes (id / xyxy / conf) + keypoints.data.

    track_ids=None models a frame the tracker did not label; an empty kpts_list
    models a frame with no person detection.
    """
    n = len(kpts_list)
    if n == 0:
        return SimpleNamespace(boxes=None, keypoints=None)
    boxes = _Boxes(track_ids, [bbox_of(k) for k in kpts_list],
                   confs if confs is not None else [0.9] * n)
    return SimpleNamespace(boxes=boxes, keypoints=SimpleNamespace(data=_Tensor(np.array(kpts_list, dtype=float))))


W_MID, STAND_Y, WALL_Y, TORSO = 540, 1500, 800, 120.0


def synth_spec():
    """150 frames: stand on the mat (30f) -> on the wall, base pose A (30f) ->
    torso shifts while the right hand reaches a new hold, left wrist and both
    ankles stay fixed (16f) -> pose B static (74f)."""
    pose_a = person(W_MID, WALL_Y, TORSO)
    spec = []
    for i in range(150):
        if i < 30:
            spec.append(person(W_MID, STAND_Y, TORSO))
        elif i < 60:
            spec.append(person(W_MID, WALL_Y, TORSO))
        elif i < 76:
            u = (i - 60) / 15.0
            k = person(W_MID + 50 * u, WALL_Y - 20 * u, TORSO)
            k[10][0] += 200 * u          # right wrist travels to the next hold
            k[10][1] -= 60 * u
            k[9] = list(pose_a[9])       # left wrist stays on its hold
            k[15] = list(pose_a[15])     # feet stay planted
            k[16] = list(pose_a[16])
            spec.append(k)
        else:
            k = person(W_MID + 50, WALL_Y - 20, TORSO)
            k[10][0] += 200
            k[10][1] -= 60
            k[9] = list(pose_a[9])
            k[15] = list(pose_a[15])
            k[16] = list(pose_a[16])
            spec.append(k)
    return spec


BASE = (540, 800)


def biomech_frames(n, base=BASE, support=("lh", "rh", "lf", "rf"), climbing=True, edits=None):
    """biomech.json-style frames; edits: {frame_idx: {joint_name: (x, y)}}."""
    frames = []
    for i in range(n):
        k = person(base[0], base[1], TORSO)
        for j, name in enumerate(KP_ORDER):
            if edits and i in edits and name in edits[i]:
                k[j][0], k[j][1] = edits[i][name]
        sup = {c: (c in support) for c in poseio.LIMBS}
        frames.append({
            "i": i, "t": i / FPS, "kpts": [p[:2] for p in k],
            "angles": {"lel": 90.0, "rel": 90.0, "lknee": 170.0, "rknee": 170.0},
            "support": sup, "n_support": sum(sup.values()), "state": "three_point",
            "climbing": climbing, "com": [base[0], base[1]],
        })
    return frames


def flight_frames(rise_per_frame, n=60):
    """Both feet off for 0.6 s with the right hand released and the CoM rising."""
    frames = biomech_frames(n)
    for i in range(15, 33):
        frames[i]["support"] = {"lh": True, "rh": False, "lf": False, "rf": False}
        frames[i]["n_support"] = 1
    for i in range(15, 34):
        frames[i]["com"] = [540.0, 800.0 - rise_per_frame * (i - 14)]
    return frames


def biomech_doc(frames, fps=FPS, torso=TORSO):
    """The minimal biomech.json the technique detectors read."""
    return {"schema": poseio.BIOMECH_SCHEMA, "source": {"main_track_id": 1},
            "fps": fps, "torso_px": torso, "frames": frames}
