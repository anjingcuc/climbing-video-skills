"""map (fusion core): GRIP keyframe sessions x camera motion -> fused holds with stable ids.

The second half of the map command lives in hold_dense.py (dense detection
matching, orphans, clusters, triggers, products, CLI). This module only knows
how to read a motion file, get a GRIP session for a keyframe, turn every GRIP
detection into an observation in reference px and fold observations into holds.
"""
from __future__ import annotations

from pathlib import Path

import hold_common as common

FUSE_IOU = 0.5
MATCH_IOU = 0.4
COLOR_TOL_AB = 20.0          # GRIP's own rule for a lasso hold joining a cluster: tol_ab * 1.5
SPLIT_DE = 14.0              # GRIP's clustering tolerance: closer than this is one colour in one frame
MIN_HOLDS = 40
COVERED_FRAC = 0.2           # a person box covering this share of a hold hides it
ORPHAN_SPAN_S = 1.0          # clothing moves within a second; a hold does not
ORPHAN_MIN_COUNT = 3
DEMOTE_VISIBLE = 10          # one observation and never found in this many visible frames: not a hold until reviewed
OBS_RES = 1                  # decimals of contour points in the products
ID_BANDS = 20                # stable ids: this many horizontal bands, top to bottom, left to right inside


def load_motion(path):
    """(meta, frame records) of a motion.jsonl; structural gates only, the schema lives in check."""
    records = common.read_jsonl(path)
    if not records or records[0].get("schema") != common.MOTION_SCHEMA or records[0].get("kind") != "meta":
        raise common.InputError(f"{path} does not start with the meta record of {common.MOTION_SCHEMA}")
    meta, frames = records[0], records[1:]
    if not frames or any(r.get("kind") != "frame" for r in frames):
        raise common.InputError(f"{path} has no frame records")
    ids = [r["i"] for r in frames]
    if ids != sorted(ids) or len(set(ids)) != len(ids):
        raise common.InputError(f"{path}: frame records must be unique and in ascending order")
    if sum(r.get("role") == "reference" for r in frames) != 1:
        raise common.InputError(f"{path} must have exactly one reference frame")
    if meta.get("camera", {}).get("kind") == "moving":
        raise common.MotionError("the camera moved more than a fixed camera may: 跟拍与运镜不在本技能范围")
    return meta, frames


def load_detections(path):
    records = common.read_jsonl(path)
    if not records or records[0].get("schema") != common.DETECTIONS_SCHEMA:
        raise common.InputError(f"{path} does not start with the meta record of {common.DETECTIONS_SCHEMA}")
    return records[0], [r for r in records[1:] if r.get("kind") == "frame" and r.get("ok")]


# ---------------- GRIP sessions ----------------

def grip_session(grip_cli, frame, work_dir, reanalyse=False):
    """(summary, state, session_dir) of the keyframe `frame`: analyse it, or reuse the
    session made from the same bytes so manual `grip edit` changes show up."""
    session = Path(work_dir) / "grip" / f"f{frame['i']:06d}"
    state_path, stamp_path = session / "state.json", session / common.STAMP_NAME
    if not reanalyse and state_path.is_file():
        stamp = common.read_json(stamp_path) if stamp_path.is_file() else {}
        if isinstance(stamp, dict) and stamp.get("image_sha256") == frame["sha256"]:
            state = common.read_json(state_path)
            if (state.get("params") or {}).get("analysis_max_dim") == common.MAX_DIM:
                summary = common.run_grip(grip_cli, ["edit", "--session", str(session)])
                return summary, common.read_json(state_path), session
    common.run_grip(grip_cli, ["analyze", frame["path"], "--session", str(session), "--max-dim", str(common.MAX_DIM)])
    state = common.read_json(state_path)
    common.write_json(stamp_path, {"image": frame["path"], "image_sha256": frame["sha256"], "max_dim": common.MAX_DIM})
    return common.run_grip(grip_cli, ["edit", "--session", str(session)]), state, session


def hold_polygons(state, hold):
    """Outlines of one GRIP hold in full display px of its own frame, largest first."""
    import cv2
    import numpy as np
    x0, y0, x1, y1 = hold["bbox"]
    width, height = x1 - x0, y1 - y0
    flat = hold.get("own_pixels") or []
    aw = int(state["aw"])
    sx, sy = state["fw"] / state["aw"], state["fh"] / state["ah"]
    if width <= 0 or height <= 0 or not len(flat) or hold.get("label"):
        return [], (sx, sy)
    px = np.asarray(flat, dtype=np.int64)
    xs, ys = px % aw - x0, px // aw - y0
    keep = (xs >= 0) & (xs < width) & (ys >= 0) & (ys < height)
    if not keep.any():
        return [], (sx, sy)
    mask = np.zeros((height, width), dtype=np.uint8)
    mask[ys[keep], xs[keep]] = 255
    found, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    polygons = []
    for contour in sorted(found, key=cv2.contourArea, reverse=True):
        if cv2.contourArea(contour) < 0.5:
            continue
        approx = cv2.approxPolyDP(contour, max(0.65, 0.006 * cv2.arcLength(contour, True)), True).reshape(-1, 2)
        if len(approx) < 3:
            continue
        polygons.append([[(float(x) + x0 + 0.5) * sx, (float(y) + y0 + 0.5) * sy] for x, y in approx])
    return polygons, (sx, sy)


def warp_polygons(m, polygons):
    out = []
    for poly in polygons:
        pts = common.apply_m(m, poly)
        out.append([[round(float(x), OBS_RES), round(float(y), OBS_RES)] for x, y in pts])
    return out


def observations_from_session(frame, summary, state, m):
    """Every GRIP hold of one keyframe as an observation in reference px."""
    import numpy as np
    names = {c.get("id"): c for c in summary.get("clusters") or []}
    kinds = [c.get("kind") for c in state.get("clusters") or []]
    excluded = set(state.get("excluded") or summary.get("excluded") or [])
    erased = set(state.get("erased") or [])
    zoom2 = common.m_scale(m) ** 2
    obs = []
    for hold in sorted(state.get("holds") or [], key=lambda h: h.get("id", 0)):
        hid, cid = hold.get("id"), hold.get("cluster")
        if hid in erased or not isinstance(cid, int) or cid < 0:
            continue
        polygons, (sx, sy) = hold_polygons(state, hold)
        warped = warp_polygons(m, polygons)
        fw, fh = float(state["fw"]), float(state["fh"])
        warped = [[[min(fw, max(0.0, x)), min(fh, max(0.0, y))] for x, y in poly] for poly in warped]   # never outside the frame
        cx, cy = hold["centroid"]
        center = common.apply_m(m, [[(cx + 0.5) * sx, (cy + 0.5) * sy]])[0].tolist()
        if warped:
            pts = np.asarray([p for poly in warped for p in poly])
            bbox = [float(pts[:, 0].min()), float(pts[:, 1].min()), float(pts[:, 0].max()), float(pts[:, 1].max())]
        else:
            bbox = common.warp_box(m, [hold["bbox"][0] * sx, hold["bbox"][1] * sy,
                                       hold["bbox"][2] * sx, hold["bbox"][3] * sy])
        info = names.get(cid, {})
        obs.append({
            "frame_i": frame["i"], "frame_t": frame["t"], "grip_id": hid,
            "area": float(hold.get("area", 0)) * sx * sy * zoom2,
            "bbox": bbox, "center": center, "contours": warped,
            "ab": [float(v) for v in hold.get("ab") or [0.0, 0.0]], "hue": float(hold.get("hue", 0.0)),
            "kind": hold.get("kind") or "Colored", "excluded": hid in excluded, "source": "grip",
            "cluster": {"id": cid, "name": str(info.get("name") or f"cluster {cid}"),
                        "kind": (kinds[cid] if cid < len(kinds) and kinds[cid] else None) or "Colored",
                        "rgb": [int(round(float(v))) for v in (info.get("rgb") or [128, 128, 128])],
                        "hue": float(info.get("hue", 0.0)), "ab": [float(v) for v in (info.get("ab") or [0.0, 0.0])]},
        })
    return obs


# ---------------- fusion ----------------

def same_hold(a, b, fuse_iou=FUSE_IOU):
    """Two boxes in reference px are one hold: enough overlap, or centres closer than
    0.6 of the smaller diagonal with sizes within a factor of two."""
    if common.iou(a, b) >= fuse_iou:
        return True
    ca, cb = common.box_center(a), common.box_center(b)
    dist = ((ca[0] - cb[0]) ** 2 + ((ca[1] - cb[1]) ** 2)) ** 0.5
    if dist > 0.6 * min(common.box_diag(a), common.box_diag(b)):
        return False
    aa, ab = common.box_area(a), common.box_area(b)
    if aa <= 0 or ab <= 0:
        return False
    ratio = max(aa, ab) / min(aa, ab)
    return 0.5 <= ratio <= 2.0


def new_fused(obs):
    return {"observations": [obs], "prior": [], "bbox": list(obs["bbox"]), "center": list(obs["center"]),
            "area": obs["area"], "contours": [list(p) for p in obs["contours"]],
            "ab_samples": [obs["ab"]], "kinds": [obs["kind"]], "cluster_override": None,
            "state": "kept", "history": [], "seen": 0, "visible": 0}


def contained(inner, outer):
    """Share of the inner box's area that lies inside the outer box."""
    area = common.box_area(inner)
    if area <= 0:
        return 0.0
    ix0, iy0 = max(inner[0], outer[0]), max(inner[1], outer[1])
    ix1, iy1 = min(inner[2], outer[2]), min(inner[3], outer[3])
    return max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0) / area


def same_colour(a, b, tol=COLOR_TOL_AB):
    """Two observations of one colour: same class, and for coloured holds close in Lab chroma."""
    if a["kind"] != b["kind"]:
        return False
    return a["kind"] != "Colored" or ((a["ab"][0] - b["ab"][0]) ** 2 + (a["ab"][1] - b["ab"][1]) ** 2) ** 0.5 <= tol


def sub_blob(obs, fused):
    """The fused hold this observation is a sub-blob or a fuller mask of: same colour and
    one box lies 80% inside the other. GRIP cuts a volume into different pieces on different
    frames; they are one hold for every downstream purpose."""
    for f in fused:
        if f["state"] == "erased" or not same_colour(f["observations"][0], obs):
            continue
        if contained(obs["bbox"], f["bbox"]) >= 0.8 or contained(f["bbox"], obs["bbox"]) >= 0.8:
            return f
    return None


def absorb(fused, obs):
    """Fold one more observation into a fused hold; the largest observation gives the mask."""
    fused["observations"].append(obs)
    fused["ab_samples"].append(obs["ab"])
    fused["kinds"].append(obs["kind"])
    if obs["area"] > fused["area"]:
        fused.update({"bbox": list(obs["bbox"]), "center": list(obs["center"]), "area": obs["area"],
                      "contours": [list(p) for p in obs["contours"]]})


def fuse_observations(observations):
    """Fold observations (reference frame first, then cleaner frames first) into fused holds."""
    fused = []
    for obs in observations:
        hit = next((f for f in fused if same_hold(f["bbox"], obs["bbox"])), None) or sub_blob(obs, fused)
        if hit is None:
            fused.append(new_fused(obs))
        else:
            absorb(hit, obs)
    return fused


def assign_ids(fused, existing, width, height):
    """Stable ids: an existing map keeps its ids, states and history (matched by box);
    new holds are numbered top-to-bottom in bands, left to right inside a band, after the maximum."""
    used = set()
    for f in fused:
        hit = next((e for e in existing if e["id"] not in used and common.iou(e["bbox"], f["bbox"]) >= 0.5), None)
        if hit is None:
            continue
        used.add(hit["id"])
        f["id"], f["state"], f["history"] = hit["id"], hit["state"], list(hit.get("history") or [])
        f["cluster_override"] = hit.get("cluster_override")
        f["prior"] = [dict(o) for o in hit.get("observations") or []]
    next_id = max([e["id"] for e in existing] + [-1]) + 1
    fresh = [f for f in fused if "id" not in f]
    fresh.sort(key=lambda f: (int(f["center"][1] / max(1, height) * ID_BANDS), f["center"][0]))
    for f in fresh:
        f["id"] = next_id
        next_id += 1
    return sorted(fused, key=lambda f: f["id"])


def median_ab(f):
    ab = f["ab_samples"]
    return [round(sorted(v[i] for v in ab)[len(ab) // 2], 2) for i in range(2)]


def majority_kind(f):
    counts = {}
    for k in f["kinds"]:
        counts[k] = counts.get(k, 0) + 1
    return max(counts.items(), key=lambda kv: (kv[1], kv[0]))[0]
