"""Shared vocabulary and I/O for the hold-map products.

Products and their owners (field-level promises live in ../contracts/):
  motion.jsonl            motion         - camera motion of the clip (consumed by grip-contact)
  detections.jsonl        detections     - fast detector boxes over many frames
  hold_map.json           hold_map       - the fused wall map (audit trail)
  holds.json              holds          - climbing-grip-contact's contract, the kept subset
  numbering.json          numbering      - line numbers and contact order of one route
  review_task.json        review_task    - the machine half of a review packet
  review_decision.json    review_decision - what a vision agent or a person decided

Exit codes shared by every command behind run.py:
  0 ok · 1 a product fails its gate · 2 input error (arguments, files, sizes) · 3 tool failure (GRIP, GPU)
Standard library only at import time; numpy / OpenCV are imported where used.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

MOTION_SCHEMA = "climbing_camera_motion_v1"
DETECTIONS_SCHEMA = "climbing_hold_detections_v1"
HOLD_MAP_SCHEMA = "climbing_hold_map_v1"
HOLDS_SCHEMA = "climbing_holds_v1"          # climbing-grip-contact's contract, produced here too
NUMBERING_SCHEMA = "climbing_hold_numbering_v1"
REVIEW_TASK_SCHEMA = "climbing_review_task_v1"
REVIEW_DECISION_SCHEMA = "climbing_hold_review_v1"
REVEAL_SCHEMA = "climbing_reveal_v1"        # climbing-grip-contact's product this skill reads
LIMBS = ("lh", "rh", "lf", "rf")
HANDS = ("lh", "rh")

CONTRACTS = Path(__file__).resolve().parent.parent / "contracts"
ENV_GRIP_CLI = "CLIMBING_GRIP_CLI"
MAX_DIM = 3200                               # GRIP analysis long edge, as the whole suite agrees
MIN_AREA_RASTER_PX2 = 80.0                   # smallest detection that may be a hold, on GRIP's raster
STAMP_NAME = "climbing-hold-map.source.json"


class InputError(ValueError):
    """Arguments or input files are unusable (exit 2)."""


class ToolError(RuntimeError):
    """An external tool failed (exit 3)."""


class MotionError(InputError):
    """The camera moved more than a fixed camera may (exit 2)."""


def read_json(path):
    path = Path(path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise InputError(f"cannot read {path}: {exc.strerror or exc}") from exc
    except json.JSONDecodeError as exc:
        raise InputError(f"{path}: not JSON ({exc})") from exc


def write_json(path, obj, indent=None):
    """UTF-8, LF, unescaped non-ASCII; compact unless `indent` is given."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, indent=indent) if indent else \
        json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    path.write_text(text, encoding="utf-8", newline="\n")


def read_jsonl(path):
    records = []
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for number, line in enumerate(handle, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise InputError(f"{path}:{number}: not JSON ({exc})") from exc
    except OSError as exc:
        raise InputError(f"cannot read {path}: {exc.strerror or exc}") from exc
    return records


def write_jsonl(path, records):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")


def sha256_file(path, chunk=1 << 20):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()


def load_schema(filename):
    return read_json(CONTRACTS / filename)


def schema_errors(schema, instance):
    """Messages for every way `instance` violates `schema`; empty when it conforms."""
    try:
        import jsonschema
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise ToolError("schema validation needs the jsonschema package in this Python") from exc
    return [f"{'/'.join(str(p) for p in error.absolute_path) or '<root>'}: {error.message}"
            for error in jsonschema.Draft202012Validator(schema).iter_errors(instance)]


def hex_color(rgb):
    if not isinstance(rgb, (list, tuple)) or len(rgb) != 3:
        return None
    try:
        return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(float(v))))) for v in rgb)
    except (TypeError, ValueError):
        return None


def resolve_grip_cli(flag):
    grip = (flag or "").strip() or os.environ.get(ENV_GRIP_CLI, "").strip()
    if not grip:
        raise InputError(f"no GRIP engine: pass --grip-cli <climb-cli> or set {ENV_GRIP_CLI}")
    return grip


def run_grip(grip_cli, args):
    """Run climb-cli with `args` and return its parsed stdout JSON (exit 3 on failure)."""
    try:
        proc = subprocess.run([grip_cli, *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ToolError(f"cannot run GRIP {grip_cli!r}: {exc}") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip()[-400:] or (proc.stdout or "").strip()[-400:]
        raise ToolError(f"GRIP {args[0]} exited {proc.returncode}: {tail}")
    try:
        return json.loads(proc.stdout)
    except ValueError as exc:
        raise ToolError(f"GRIP {args[0]} printed no JSON ({exc})") from exc


# ---------------- geometry (numpy) ----------------

def iou(a, b):
    """IoU of two boxes [x0, y0, x1, y1]."""
    ix0, iy0, ix1, iy1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
    if inter <= 0:
        return 0.0
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def box_area(box):
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def overlap_over(box, other):
    """Share of `box` covered by `other`."""
    area = box_area(box)
    if area <= 0:
        return 0.0
    ix0, iy0 = max(box[0], other[0]), max(box[1], other[1])
    ix1, iy1 = min(box[2], other[2]), min(box[3], other[3])
    return max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0) / area


def box_diag(box):
    return ((box[2] - box[0]) ** 2 + (box[3] - box[1]) ** 2) ** 0.5


def box_center(box):
    return ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)


def holds_projection(source, width, height, clusters, kept):
    """The climbing_holds_v1 projection shared by map build and review apply."""
    return {
        "schema": HOLDS_SCHEMA, "source": source,
        "width": int(width), "height": int(height), "n_holds": len(kept),
        "clusters": [{k: c[k] for k in ("id", "name", "kind", "rgb", "color_hex", "n_holds", "area_frac")}
                     for c in clusters if c["n_holds"] > 0],
        "holds": [{k: h[k] for k in ("id", "cluster", "kind", "x", "y", "bbox", "area", "usable",
                                      "color_hex", "contours", "outline_source")} for h in kept],
    }


def apply_m(m, points):
    """m = [[a, b, tx], [c, d, ty]] applied to an array of (x, y): numpy (n, 2) float."""
    import numpy as np
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 2)
    x = m[0][0] * pts[:, 0] + m[0][1] * pts[:, 1] + m[0][2]
    y = m[1][0] * pts[:, 0] + m[1][1] * pts[:, 1] + m[1][2]
    return np.stack([x, y], axis=1)


def invert_m(m):
    """Inverse of a 2x3 affine as a 2x3 list."""
    a, b, tx, c, d, ty = m[0][0], m[0][1], m[0][2], m[1][0], m[1][1], m[1][2]
    det = a * d - b * c
    if abs(det) < 1e-9:
        raise InputError(f"degenerate transform {m}")
    ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
    return [[ia, ib, -(ia * tx + ib * ty)], [ic, id_, -(ic * tx + id_ * ty)]]


def warp_box(m, box):
    """Axis-aligned box of the four warped corners."""
    pts = apply_m(m, [[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]])
    return [float(pts[:, 0].min()), float(pts[:, 1].min()), float(pts[:, 0].max()), float(pts[:, 1].max())]


def identity_m():
    return [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]


def m_scale(m):
    return abs(m[0][0] * m[1][1] - m[0][1] * m[1][0]) ** 0.5


def corners(width, height):
    return [[0.0, 0.0], [width, 0.0], [width, height], [0.0, height]]


def shift_px(m, width, height):
    """Median displacement of the four frame corners under m."""
    import numpy as np
    pts = apply_m(m, corners(width, height))
    ref = np.asarray(corners(width, height), dtype=np.float64)
    return float(np.median(np.linalg.norm(pts - ref, axis=1)))


def interpolate_m(records, i):
    """Transform at ledger frame `i`: linear blend of the nearest ok records on each side.
    `records` are motion frame records sorted by i; None when none is ok."""
    ok = [r for r in records if r.get("ok") and r.get("M")]
    if not ok:
        return None
    prev = next((r for r in reversed(ok) if r["i"] <= i), None)
    nxt = next((r for r in ok if r["i"] >= i), None)
    if prev is None:
        return [list(row) for row in nxt["M"]]
    if nxt is None or nxt["i"] == prev["i"]:
        return [list(row) for row in prev["M"]]
    w = (i - prev["i"]) / float(nxt["i"] - prev["i"])
    return [[prev["M"][r][k] * (1 - w) + nxt["M"][r][k] * w for k in range(3)] for r in range(2)]


def parse_ids(text):
    try:
        return sorted({int(part) for part in str(text).split(",") if part.strip()})
    except ValueError:
        raise InputError(f"ids like 2 or 2,7 expected, got {text!r}") from None


def now_iso():
    from datetime import datetime
    return datetime.now().astimezone().isoformat(timespec="seconds")
