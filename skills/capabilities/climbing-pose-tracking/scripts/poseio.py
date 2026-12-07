"""Shared readers and writers for the pose-tracking products. Standard library only.

Products and their owners (field-level promises live in ../contracts/):
  pose.jsonl    pose ledger      - meta line + one frame line per video frame
  subject.json  main-track record - which track id is the climber
  biomech.json  biomechanics summary
"""
from __future__ import annotations

import json
from pathlib import Path

LEDGER_SCHEMA = "climbing_pose_ledger_v1"
SUBJECT_SCHEMA = "climbing_subject_v1"
BIOMECH_SCHEMA = "climbing_biomech_v1"
TECHNIQUES_SCHEMA = "climbing_techniques_v1"

# COCO-17 keypoint order every product uses
KEYPOINT_NAMES = [
    "nose", "leye", "reye", "lear", "rear",
    "lsho", "rsho", "lel", "rel", "lwr", "rwr",
    "lhip", "rhip", "lknee", "rknee", "lank", "rank",
]

# limb codes: left hand, right hand, left foot, right foot
LIMBS = ("lh", "rh", "lf", "rf")
# the joint whose position stands for each limb's tip (what support detection watches)
LIMB_JOINT = {"lh": "lwr", "rh": "rwr", "lf": "lank", "rf": "rank"}
LIMB_INDEX = {limb: KEYPOINT_NAMES.index(name) for limb, name in LIMB_JOINT.items()}

# balance states of the state machine, most supports first
STATES = ("four_point", "three_point", "two_point", "one_point", "no_support", "idle")


class ProductError(ValueError):
    """A product file does not honour its contract."""


def read_jsonl(path):
    """Parse a JSON Lines file into a list of records."""
    records = []
    with open(path, "r", encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ProductError(f"{path}:{number}: not JSON ({exc})") from exc
    return records


def write_jsonl(path, records):
    """Write records as JSON Lines with LF endings (also on Windows)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")


def read_ledger(path):
    """(meta, frames) of a pose ledger; raises ProductError on a structural breach.

    Enforces what the schema cannot express across lines: the first line is the
    meta record, every following line is a frame, frame numbers run 0..n_frames-1.
    """
    records = read_jsonl(path)
    if not records:
        raise ProductError(f"{path}: pose ledger is empty")
    meta = records[0]
    if meta.get("kind") != "meta" or meta.get("schema") != LEDGER_SCHEMA:
        raise ProductError(f"{path}: first line must be the meta record of {LEDGER_SCHEMA}")
    frames = records[1:]
    for i, frame in enumerate(frames):
        if frame.get("kind") != "frame":
            raise ProductError(f"{path}: line {i + 2} is not a frame record")
        if frame.get("i") != i:
            raise ProductError(f"{path}: frame numbers are not contiguous at {i} (got {frame.get('i')})")
    if meta.get("n_frames") != len(frames):
        raise ProductError(f"{path}: meta n_frames={meta.get('n_frames')} but {len(frames)} frame lines")
    return meta, frames


def main_detections(frames, track_id):
    """Per-frame detection of one track: the most confident detection carrying
    track_id in that frame, or None where the track is absent. len == len(frames)."""
    out = []
    for frame in frames:
        hits = [p for p in frame["people"] if p.get("track_id") == track_id]
        out.append(max(hits, key=lambda p: p["conf"]) if hits else None)
    return out


def write_json(path, obj, indent=None):
    """Write compact JSON by default; `indent` for the small records a person reads."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if indent:
        text = json.dumps(obj, ensure_ascii=False, indent=indent)
    else:
        text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    path.write_text(text, encoding="utf-8")


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))
