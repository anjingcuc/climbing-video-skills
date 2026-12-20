"""map (dense half): dense detections, orphans, colour clusters, triggers, products and the CLI.

Behind `run.py map`:

    python scripts/run.py map --motion <项目>/work/hold-map/motion.jsonl --work-dir <项目>/work/hold-map \
        --out-holds <项目>/holds/holds.json --out-map <项目>/holds/hold_map.json \
        [--detections detections.jsonl] [--grip-cli <climb-cli>] [--reanalyse] [--rebuild] [--mask-right 0.08]

GRIP analyses every keyframe (masks and colours are its; ~10 s a frame). Each
GRIP detection is warped onto the reference frame with the camera motion and
fused with the detections it overlaps; a hold gets one stable id, the mask of
its largest observation and the median colour of its observations. Dense boxes
are warped the same way and only counted: how often a hold was visible, how
often the detector found it, and which boxes nothing explains (orphans). An
orphan GRIP can cut out on a frame where it is unoccluded becomes a hold; the
rest, and everything else that still looks wrong, is listed as triggers for a
review. holds.json is the kept subset in climbing-grip-contact's own contract,
so contacts, reveal and the renderers consume the map unchanged.
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import hold_common as common
import hold_map as core

LOW_CONSISTENCY = 0.1          # seen in under this share of the visible frames, with 2+ observations
LOW_CONSISTENCY_CAP = 30
ANCHORS = [(26.0, "红", "red"), (58.0, "橙", "orange"), (82.0, "黄", "yellow"), (150.0, "绿", "green"),
           (200.0, "青", "cyan"), (280.0, "蓝", "blue"), (315.0, "紫", "purple"), (355.0, "品红", "pink")]


def iou_matrix(boxes_a, boxes_b):
    import numpy as np
    a = np.asarray(boxes_a, dtype=np.float64).reshape(-1, 4)
    b = np.asarray(boxes_b, dtype=np.float64).reshape(-1, 4)
    ix0 = np.maximum(a[:, None, 0], b[None, :, 0])
    iy0 = np.maximum(a[:, None, 1], b[None, :, 1])
    ix1 = np.minimum(a[:, None, 2], b[None, :, 2])
    iy1 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(ix1 - ix0, 0, None) * np.clip(iy1 - iy0, 0, None)
    area_a = np.clip(a[:, 2] - a[:, 0], 0, None) * np.clip(a[:, 3] - a[:, 1], 0, None)
    area_b = np.clip(b[:, 2] - b[:, 0], 0, None) * np.clip(b[:, 3] - b[:, 1], 0, None)
    union = area_a[:, None] + area_b[None, :] - inter
    return np.where(union > 0, inter / np.maximum(union, 1e-9), 0.0)


def covered_fraction(hold_box, person_boxes):
    """Largest share of the hold box covered by one person box."""
    area = common.box_area(hold_box)
    if area <= 0 or not person_boxes:
        return 0.0
    best = 0.0
    for p in person_boxes:
        ix0, iy0 = max(hold_box[0], p[0]), max(hold_box[1], p[1])
        ix1, iy1 = min(hold_box[2], p[2]), min(hold_box[3], p[3])
        best = max(best, max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0) / area)
    return best


def match_dense(fused, motion_frames, detections, width, height, match_iou=core.MATCH_IOU):
    """Count `seen` and `visible` per fused hold; return the unmatched reference boxes
    as [x0, y0, x1, y1, t] and the number of dense frames that took part."""
    by_i = {r["i"]: r for r in motion_frames if r.get("ok") and r.get("M")}
    boxes_by_i = {d["i"]: d for d in detections}
    unmatched, n_frames = [], 0
    for i in sorted(boxes_by_i):
        frame = by_i.get(i)
        if frame is None:
            continue
        m, t = frame["M"], frame["t"]
        n_frames += 1
        record = boxes_by_i[i]
        people = [b[:4] for b in (record.get("person_boxes") or frame.get("person_boxes") or [])]
        inv = common.invert_m(m)
        for f in fused:
            if f["state"] == "erased":
                continue
            local = common.warp_box(inv, f["bbox"])
            if local[2] < 0 or local[3] < 0 or local[0] > width or local[1] > height:
                continue
            if covered_fraction(local, people) < core.COVERED_FRAC:
                f["visible"] += 1
        raw = [b[:4] for b in record.get("boxes") or []]
        if not raw:
            continue
        warped = [common.warp_box(m, b) for b in raw]
        if not fused:
            unmatched.extend(w + [t] for w in warped)
            continue
        matrix = iou_matrix(warped, [f["bbox"] for f in fused])
        best = matrix.argmax(axis=1)
        for r, c in enumerate(best):
            if matrix[r, c] >= match_iou:
                fused[c]["seen"] += 1
            else:
                unmatched.append(warped[r] + [t])
    return unmatched, n_frames


def cluster_boxes(rows, eps, min_count):
    """Greedy clusters of [x0, y0, x1, y1, t] rows whose running centre is within eps.
    A cluster counts when it has min_count members spanning ORPHAN_SPAN_S in time
    (clothing moves within a second, a hold does not)."""
    order = sorted(range(len(rows)), key=lambda k: (common.box_center(rows[k][:4])[0], common.box_center(rows[k][:4])[1]))
    groups = []
    for k in order:
        c = common.box_center(rows[k][:4])
        for g in groups:
            cc = common.box_center(g["running"])
            if ((c[0] - cc[0]) ** 2 + (c[1] - cc[1]) ** 2) ** 0.5 <= eps:
                g["members"].append(rows[k])
                n = len(g["members"])
                g["running"] = [sum(b[j] for b in g["members"]) / n for j in range(4)]
                break
        else:
            groups.append({"running": list(rows[k][:4]), "members": [rows[k]]})
    kept = []
    for g in groups:
        times = sorted(b[4] for b in g["members"])
        if len(g["members"]) < min_count or times[-1] - times[0] < core.ORPHAN_SPAN_S:
            continue
        n = len(g["members"])
        kept.append({"box": [round(sorted(b[j] for b in g["members"])[n // 2], 1) for j in range(4)],
                     "n": n, "first_t": round(times[0], 4), "last_t": round(times[-1], 4)})
    return kept


def unoccluded_frame(orphan_box, keyframes, width, height):
    """The first keyframe (reference first) on which the orphan lies unoccluded inside the frame."""
    for frame in keyframes:
        local = common.warp_box(common.invert_m(frame["M"]), orphan_box)
        if local[0] < 0 or local[1] < 0 or local[2] > width or local[3] > height:
            continue
        if covered_fraction(local, [b[:4] for b in frame.get("person_boxes") or []]) < core.COVERED_FRAC:
            return frame, local
    return None, None


def overlap_over(box, other):
    """Share of `box` covered by `other`."""
    area = common.box_area(box)
    if area <= 0:
        return 0.0
    ix0, iy0 = max(box[0], other[0]), max(box[1], other[1])
    ix1, iy1 = min(box[2], other[2]), min(box[3], other[3])
    return max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0) / area


def sample_colour(image, box):
    """(kind, ab, hue, rgb, name) of a box on the reference frame: the median Lab of its inner 60%,
    classified the way GRIP names holds (coloured by chroma angle, else black / gray / white by lightness)."""
    import cv2
    import numpy as np
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    h, w = max(1, y1 - y0), max(1, x1 - x0)
    crop = image[max(0, y0 + int(0.2 * h)):max(1, y1 - int(0.2 * h)), max(0, x0 + int(0.2 * w)):max(1, x1 - int(0.2 * w))]
    if crop.size == 0:
        crop = image[max(0, y0):max(1, y1), max(0, x0):max(1, x1)]
    flat = crop.reshape(-1, 3)
    lab = cv2.cvtColor(crop.astype(np.uint8), cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float64)
    hsv = cv2.cvtColor(crop.astype(np.uint8), cv2.COLOR_BGR2HSV).reshape(-1, 3).astype(np.float64)
    lightness, a, b = float(np.median(lab[:, 0])) * 100 / 255, float(np.median(lab[:, 1])) - 128, float(np.median(lab[:, 2])) - 128
    sat, val = float(np.median(hsv[:, 1])) / 255, float(np.median(hsv[:, 2])) / 255
    rgb = [int(round(float(v))) for v in np.median(flat, axis=0)[::-1]]
    if sat >= 0.22 and val >= 0.10 and math.hypot(a, b) >= 8:
        hue = math.degrees(math.atan2(b, a)) % 360.0
        zh, en = min(ANCHORS, key=lambda t: min(abs(hue - t[0]), 360 - abs(hue - t[0])))[1:]
        return "Colored", [round(a, 2), round(b, 2)], round(hue, 1), rgb, f"{zh} {en}"
    kind = "Black" if lightness < 25 else ("White" if lightness > 75 else "Gray")
    return kind, [0.0, 0.0], -1.0, rgb, {"Black": "黑 black", "White": "白 white", "Gray": "灰 gray"}[kind]


def dense_observation(frame, box, colour, n):
    """A hold whose geometry is a detector box: no mask, the colour read off the reference frame."""
    kind, ab, hue, rgb, name = colour
    return {"frame_i": frame["i"], "frame_t": frame["t"], "grip_id": None, "area": common.box_area(box),
            "bbox": [float(v) for v in box], "center": list(common.box_center(box)), "contours": [],
            "ab": ab, "hue": hue, "kind": kind, "excluded": False, "source": "dense", "n": n,
            "cluster": {"id": -1, "name": name, "kind": kind, "rgb": rgb, "hue": hue, "ab": ab}}


# ---------------- colour clusters ----------------

def nearest_cluster(clusters, info, tol):
    """Index of the cluster closest in Lab chroma (same class for black, gray, white), or None."""
    kind, ab = info["kind"], info["ab"]
    best, best_d = None, None
    for ci, c in enumerate(clusters):
        if c["kind"] != kind:
            continue
        if kind != "Colored":
            return ci
        d = ((c["ab"][0] - ab[0]) ** 2 + (c["ab"][1] - ab[1]) ** 2) ** 0.5
        if best is None or d < best_d:
            best, best_d = ci, d
    return best if best is not None and best_d <= tol else None


def base_clusters(reference_summary, reference_state):
    """The reference frame's GRIP clusters, in its ids, as the base of the map's clusters."""
    kinds = [c.get("kind") or "Colored" for c in reference_state.get("clusters") or []]
    base = []
    for c in sorted(reference_summary.get("clusters") or [], key=lambda c: c.get("id", 0)):
        rgb = [int(round(float(v))) for v in (c.get("rgb") or [128, 128, 128])]
        base.append({"id": int(c["id"]), "name": str(c.get("name") or f"cluster {c['id']}"),
                     "kind": kinds[c["id"]] if c["id"] < len(kinds) else "Colored", "rgb": rgb,
                     "hue": float(c.get("hue", 0.0)), "ab": [float(v) for v in (c.get("ab") or [0.0, 0.0])],
                     "n_holds": 0, "area_frac": 0.0, "merged_from": [], "color_hex": common.hex_color(rgb) or "#000000"})
    return base


def build_clusters(fused, clusters, reference_i):
    """Give every kept or removed hold its cluster: the reference observation's cluster,
    else the nearest cluster (within tol) of its first observation, else a new cluster."""
    for f in fused:
        f["cluster"] = None
        if f["state"] == "erased":
            continue
        if f["cluster_override"] is not None and any(c["id"] == f["cluster_override"] for c in clusters):
            f["cluster"] = f["cluster_override"]
            continue
        obs = sorted(f["observations"], key=lambda o: (0 if o["frame_i"] == reference_i else 1, o["frame_i"]))
        if not obs:
            continue
        first = obs[0]["cluster"]
        ci = nearest_cluster(clusters, first, core.COLOR_TOL_AB)
        if ci is None:
            clusters.append({"id": max([c["id"] for c in clusters] + [-1]) + 1, "name": first["name"], "kind": first["kind"],
                             "rgb": first["rgb"], "hue": first["hue"], "ab": first["ab"], "n_holds": 0, "area_frac": 0.0,
                             "merged_from": [], "color_hex": common.hex_color(first["rgb"]) or "#000000"})
            ci = len(clusters) - 1
        f["cluster"] = clusters[ci]["id"]
    clusters.sort(key=lambda c: c["id"])
    return clusters


def fill_cluster_counts(clusters, fused):
    kept = [f for f in fused if f["state"] == "kept" and f["cluster"] is not None]
    total = sum(f["area"] for f in kept) or 1.0
    for c in clusters:
        members = [f for f in kept if f["cluster"] == c["id"]]
        c["n_holds"] = len(members)
        c["area_frac"] = round(100.0 * sum(f["area"] for f in members) / total, 1)
        c["color_hex"] = common.hex_color(c["rgb"]) or "#000000"


# ---------------- triggers ----------------

def coverage_grid(fused, width, height, cols=6, rows=10):
    cells = [[0] * cols for _ in range(rows)]
    for f in fused:
        if f["state"] != "kept" or f["area"] < 0:
            continue
        c = min(cols - 1, int(f["center"][0] / width * cols))
        r = min(rows - 1, int(f["center"][1] / height * rows))
        cells[r][c] += 1
    gaps = []
    for r in range(rows):
        for c in range(cols):
            if cells[r][c]:
                continue
            neighbours = [(rr, cc) for rr, cc in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)) if 0 <= rr < rows and 0 <= cc < cols]
            if sum(1 for rr, cc in neighbours if cells[rr][cc] >= 3) >= 2:
                gaps.append([c, r])
    density = round(sum(sum(row) for row in cells) / (width * height / 1e6), 2)
    return {"grid": [cols, rows], "cells": cells, "gaps": gaps, "density": density}


def trigger(kind, detail, hold_ids=None, cluster_ids=None, cells=None):
    return {"kind": kind, "detail": detail, "hold_ids": hold_ids or [], "cluster_ids": cluster_ids or [], "cells": cells or []}


def find_triggers(fused, clusters, coverage, orphans, has_dense, min_holds=core.MIN_HOLDS):
    triggers = []
    usable = [f for f in fused if f["state"] == "kept" and f["usable"]]
    if len(usable) < min_holds:
        triggers.append(trigger("low_density", f"only {len(usable)} usable holds on the wall"))
    if coverage["gaps"]:
        triggers.append(trigger("coverage_gap", f"{len(coverage['gaps'])} empty wall cells among dense ones (col, row)", cells=coverage["gaps"]))
    colored = [c for c in clusters if c["kind"] in ("Colored", "White", "Gray") and c["n_holds"]]
    for a in range(len(colored)):
        for b in range(a + 1, len(colored)):
            ca, cb = colored[a], colored[b]
            if {ca["kind"], cb["kind"]} == {"White", "Gray"}:   # white holds in shadow read as gray
                triggers.append(trigger("cluster_split_suspect",
                                        f"'{ca['name']}' ({ca['n_holds']}) and '{cb['name']}' ({cb['n_holds']}) may be one white colour split by shadow",
                                        cluster_ids=sorted([ca["id"], cb["id"]])))
                continue
            if ca["kind"] != "Colored" or cb["kind"] != "Colored":
                continue
            de = ((ca["ab"][0] - cb["ab"][0]) ** 2 + (ca["ab"][1] - cb["ab"][1]) ** 2) ** 0.5
            words = set(ca["name"].replace("①", "").replace("②", "").replace("③", "").split()) & set(cb["name"].split())
            if de < core.SPLIT_DE or (words and abs(ca["hue"] - cb["hue"]) < 15.0):
                triggers.append(trigger("cluster_split_suspect",
                                        f"'{ca['name']}' ({ca['n_holds']}) and '{cb['name']}' ({cb['n_holds']}) may be one colour split by lighting: dE_ab {de:.1f}",
                                        cluster_ids=sorted([ca["id"], cb["id"]])))
    once = [f["id"] for f in fused if f["state"] == "kept" and len(f["observations"]) == 1 and (not has_dense or f["seen"] <= 1)]
    if once:
        triggers.append(trigger("seen_once", f"{len(once)} holds were cut out on a single frame and rarely detected elsewhere", hold_ids=sorted(once)))
    inconsistent = [f["id"] for f in fused if f["state"] == "kept" and has_dense and f["visible"] >= 15
                    and f["seen"] / f["visible"] < LOW_CONSISTENCY and len(f["observations"]) >= 2]
    if inconsistent:
        shown = sorted(inconsistent)[:LOW_CONSISTENCY_CAP]
        more = "" if len(shown) == len(inconsistent) else f" (first {len(shown)} listed)"
        triggers.append(trigger("low_consistency", f"{len(inconsistent)} holds the fast detector finds in under {int(LOW_CONSISTENCY * 100)}% of the frames where they are visible{more}", hold_ids=shown))
    unresolved = [o for o in orphans if not o["resolved"]]
    if unresolved:
        triggers.append(trigger("orphan_unresolved", f"{len(unresolved)} repeatedly detected boxes are covered on the reference frame, so neither GRIP nor the colour sampler could look at them"))
    dense = sorted(f["id"] for f in fused if f["state"] == "kept" and any(o["source"] == "dense" for o in f["observations"]))
    if dense:
        triggers.append(trigger("dense_hold", f"{len(dense)} holds have the detector's box for geometry because GRIP cut no mask (gray holds on a gray wall, fragments): confirm they are holds", hold_ids=dense))
    return triggers


# ---------------- products ----------------

def observation_rows(f):
    """Observations of a hold in the product's compact form, this run's first."""
    seen, rows = set(), []
    for o in f["observations"] + list(f.get("prior") or []):
        grip_id = o.get("grip_id")
        key = (int(o["frame_i"]), -1 if grip_id is None else int(grip_id))
        if key in seen:
            continue
        seen.add(key)
        rows.append({"frame_i": int(o["frame_i"]), "grip_id": None if grip_id is None else int(grip_id),
                     "area": round(float(o["area"]), 1), "source": o["source"]})
    rows.sort(key=lambda r: (r["frame_i"], -1 if r["grip_id"] is None else r["grip_id"]))
    return rows


def hold_record(f, min_area, frame_t):
    contours = f["contours"]
    rows = observation_rows(f)
    times = [frame_t[r["frame_i"]] for r in rows if r["frame_i"] in frame_t]
    return {
        "id": f["id"], "state": f["state"], "cluster": None if f["state"] == "erased" else f["cluster"],
        "kind": core.majority_kind(f), "x": round(f["center"][0], 2), "y": round(f["center"][1], 2),
        "bbox": [round(v, 1) for v in f["bbox"]], "area": round(f["area"], 1), "usable": f["area"] >= min_area,
        "color_hex": f["color_hex"], "ab": core.median_ab(f), "contours": contours,
        "outline_source": "pixels" if contours else "bbox",
        "observations": rows, "seen": f["seen"], "visible": f["visible"],
        "first_seen_t": round(min(times), 4) if times else 0.0, "last_seen_t": round(max(times), 4) if times else 0.0,
        "history": f["history"],
    }


def build(motion_path, work_dir, out_holds, out_map, detections_path=None, grip_cli=None, reanalyse=False,
          rebuild=False, min_area=None, mask=None, pose_ledger=None):
    """Fuse everything and write both products; return (map document, holds document)."""
    import numpy as np
    meta, motion_frames = core.load_motion(motion_path)
    width, height = int(meta["width"]), int(meta["height"])
    work_dir, out_map = Path(work_dir), Path(out_map)
    existing = None if rebuild or not out_map.is_file() else common.read_json(out_map)
    if existing is not None and existing.get("schema") != common.HOLD_MAP_SCHEMA:
        raise common.InputError(f"{out_map} is not a {common.HOLD_MAP_SCHEMA} product")
    if existing is not None and (existing.get("width"), existing.get("height")) != (width, height):
        raise common.InputError(f"{out_map} was built on a {existing.get('width')}x{existing.get('height')} frame; use --rebuild")
    mask, frame_t = dict(mask or {}), {r["i"]: r["t"] for r in motion_frames}
    grip_cli = common.resolve_grip_cli(grip_cli)

    keyframes = [r for r in motion_frames if r["role"] in ("reference", "keyframe")]
    reference = next(r for r in motion_frames if r["role"] == "reference")
    detections = []
    if detections_path:
        detection_meta, detections = core.load_detections(detections_path)
        if (int(detection_meta["width"]), int(detection_meta["height"])) != (width, height):
            raise common.InputError("the detections were made on a different display size than the motion file")
    has_dense = bool(detections)

    def excluded(x, y):
        return (x < width * mask.get("left", 0.0) or x > width * (1 - mask.get("right", 0.0))
                or y < height * mask.get("top", 0.0) or y > height * (1 - mask.get("bottom", 0.0)))

    sessions, observations = {}, []
    order = [reference] + sorted((r for r in keyframes if r["role"] != "reference"),
                                 key=lambda r: (sum(common.box_area(b[:4]) for b in r.get("person_boxes") or []), r["i"]))
    for frame in order:
        summary, state, session = core.grip_session(grip_cli, frame, work_dir, reanalyse)
        sessions[frame["i"]] = [summary, state, session]
        observations.extend(o for o in core.observations_from_session(frame, summary, state, frame["M"])
                            if not excluded(o["center"][0], o["center"][1]))
    reference_summary, reference_state, _ = sessions[reference["i"]]
    if min_area is None:
        min_area = common.MIN_AREA_RASTER_PX2 * reference_state["fw"] / reference_state["aw"] * reference_state["fh"] / reference_state["ah"]

    existing_holds = [dict(h, cluster_override=h.get("cluster")) for h in (existing or {}).get("holds") or []]
    fused = core.assign_ids(core.fuse_observations(observations), existing_holds, width, height)
    for f in fused:
        if any(o["excluded"] for o in f["observations"]):
            f["state"] = "removed"
    by_id = {f["id"]: f for f in fused}
    orphans, min_count = [], core.ORPHAN_MIN_COUNT
    if has_dense:
        unmatched, n_dense = match_dense(fused, motion_frames, detections, width, height)
        diag = sorted(common.box_diag(f["bbox"]) for f in fused if f["state"] == "kept") or [40.0]
        eps = max(20.0, 0.5 * diag[len(diag) // 2])
        min_count = max(core.ORPHAN_MIN_COUNT, int(np.ceil(0.1 * n_dense)))
        for cl in cluster_boxes(unmatched, eps, min_count):
            cx, cy = common.box_center(cl["box"])
            if not excluded(cx, cy):
                orphans.append({"bbox": cl["box"], "n": cl["n"], "first_t": cl["first_t"], "last_t": cl["last_t"],
                                "resolved": False, "hold_id": None})
        for orphan in sorted(orphans, key=lambda o: -o["n"]):
            frame, local = unoccluded_frame(orphan["bbox"], order, width, height)
            if frame is None:
                continue
            summary, state, session = sessions[frame["i"]]
            before = {h["id"] for h in state.get("holds") or []}
            w, h, pad = local[2] - local[0], local[3] - local[1], 0.1
            spec = ",".join("%.4f" % v for v in (max(0.0, (local[0] - pad * w) / width), max(0.0, (local[1] - pad * h) / height),
                                                min(1.0, (local[2] + pad * w) / width), min(1.0, (local[3] + pad * h) / height)))
            common.run_grip(grip_cli, ["edit", "--session", str(session), "--add", spec])
            state = common.read_json(session / "state.json")
            summary = common.run_grip(grip_cli, ["edit", "--session", str(session)])
            sessions[frame["i"]] = [summary, state, session]
            fresh = [dict(o, source="grip_add") for o in core.observations_from_session(frame, summary, state, frame["M"])
                     if o["grip_id"] not in before and not excluded(o["center"][0], o["center"][1])]
            if fresh:
                added = core.fuse_observations(fresh)
                resolved_id = None
                for f in added:
                    hit = next((g for g in fused if g["state"] != "erased" and core.same_hold(g["bbox"], f["bbox"])), None)
                    if hit is not None:
                        core.absorb(hit, f["observations"][0])
                        hid = hit["id"]
                    else:
                        f["id"] = hid = (max(by_id) + 1) if by_id else 0
                        fused.append(f)
                        by_id[f["id"]] = f
                    resolved_id = hid if resolved_id is None else resolved_id
                orphan["resolved"], orphan["hold_id"] = True, resolved_id
    if has_dense:
        # GRIP cut no mask for the rest: the detector's box is the hold's geometry and its colour
        # is read off the reference frame; a fragment GRIP cut of the same hold is promoted.
        import cv2
        ref_img = cv2.imread(reference["path"])
        for orphan in (o for o in orphans if not o["resolved"]):
            frame, _ = unoccluded_frame(orphan["bbox"], [reference], width, height)
            if frame is None or ref_img is None:
                continue
            obs = dense_observation(reference, orphan["bbox"], sample_colour(ref_img, orphan["bbox"]), orphan["n"])
            # the existing hold this box belongs to: the fusion rule, or one box lying 80% inside
            # the other (the detector's box is looser than GRIP's mask, or a fragment of it)
            hit = next((f for f in fused if f["state"] != "erased" and (
                core.same_hold(f["bbox"], orphan["bbox"])
                or (core.contained(f["bbox"], orphan["bbox"]) >= 0.8 and common.box_area(orphan["bbox"]) <= 4 * f["area"])
                or core.contained(orphan["bbox"], f["bbox"]) >= 0.8)), None)
            weaker = hit is not None and (
                hit["state"] == "removed" or (len(hit["observations"]) == 1 and hit["seen"] == 0)
                or (core.contained(hit["bbox"], orphan["bbox"]) >= 0.8 and common.box_area(orphan["bbox"]) >= 1.5 * hit["area"]
                    and hit["visible"] and hit["seen"] / hit["visible"] < 0.5))
            if hit is not None and not weaker:
                orphan["resolved"], orphan["hold_id"] = True, hit["id"]   # the same hold: nothing to add
                continue
            if hit is not None:
                frag = hit
                frag["prior"] = list(frag.get("prior") or []) + list(frag["observations"])
                frag.update({"observations": [obs], "ab_samples": [obs["ab"]], "kinds": [obs["kind"]], "bbox": list(obs["bbox"]),
                             "center": list(obs["center"]), "area": obs["area"], "contours": [], "state": "kept",
                             "cluster_override": None, "seen": 0, "visible": frag["visible"]})
                frag["history"].append({"action": "restore", "by": "pipeline", "review_id": None, "at": common.now_iso(),
                                        "detail": "promoted to the detector's box (seen %d times): GRIP cut only a fragment" % orphan["n"]})
                hid = frag["id"]
            else:
                new = core.new_fused(obs)
                new["id"] = hid = (max(by_id) + 1) if by_id else 0
                fused.append(new)
                by_id[hid] = new
            orphan["resolved"], orphan["hold_id"] = True, hid
    for f in fused:  # one GRIP observation and never found while visible: not a hold until reviewed
        if f["state"] == "kept" and len(f["observations"]) == 1 and has_dense and f["visible"] >= core.DEMOTE_VISIBLE \
                and f["seen"] == 0 and f["observations"][0]["source"] != "dense":
            f["state"] = "removed"
            f["history"].append({"action": "remove", "by": "pipeline", "review_id": None, "at": common.now_iso(),
                                 "detail": "seen on one keyframe only, never by the detector in %d visible frames" % f["visible"]})
        elif f["state"] == "kept" and f["observations"] and f["observations"][0]["source"] == "dense":
            f["seen"] = max(f["seen"], f["observations"][0]["n"])   # the detector saw it by construction
    fused.sort(key=lambda f: f["id"])
    clusters = build_clusters(fused, existing["clusters"] if existing else base_clusters(reference_summary, reference_state), reference["i"])
    fill_cluster_counts(clusters, fused)
    hex_by_cluster = {c["id"]: c["color_hex"] for c in clusters}
    for f in fused:
        f["color_hex"] = None if f["state"] == "erased" else hex_by_cluster.get(f["cluster"])
        f["usable"] = f["area"] >= min_area
    coverage = coverage_grid(fused, width, height)
    triggers = find_triggers(fused, clusters, coverage, orphans, has_dense)
    history = list((existing or {}).get("history") or [])
    if not existing:
        history.append({"action": "build", "by": "pipeline", "review_id": None, "at": common.now_iso(),
                        "detail": "%d GRIP keyframes, %d dense frames, %d holds" % (len(keyframes), len(detections), len(fused))})
    frame_rows = []
    for frame in motion_frames:
        session = sessions.get(frame["i"])
        frame_rows.append({"i": frame["i"], "t": frame["t"], "path": frame["path"], "sha256": frame["sha256"],
                           "role": frame["role"], "grip_session": str(session[2]) if session else None,
                           "n_holds": len(session[1].get("holds") or []) if session else None,
                           "person_area_frac": round(sum(common.box_area(b[:4]) for b in frame.get("person_boxes") or []) / (width * height), 4)})
    hold_rows = [hold_record(f, min_area, frame_t) for f in fused]
    map_doc = {
        "schema": common.HOLD_MAP_SCHEMA,
        "source": {"video": meta["video"], "video_sha256": meta["video_sha256"], "fps": meta["fps"], "n_frames": meta["n_frames"],
                   "reference": meta["reference"], "motion": str(Path(motion_path).resolve()),
                   "detections": str(Path(detections_path).resolve()) if detections_path else None,
                   "pose_ledger": str(Path(pose_ledger).resolve()) if pose_ledger else None, "work_dir": str(work_dir.resolve())},
        "width": width, "height": height, "camera": meta["camera"], "frames": frame_rows,
        "clusters": clusters, "holds": hold_rows, "orphans": orphans, "coverage": coverage, "triggers": triggers,
        "params": {"max_dim": common.MAX_DIM, "min_area": round(float(min_area), 3), "fuse_iou": core.FUSE_IOU,
                   "match_iou": core.MATCH_IOU, "color_tol_ab": core.COLOR_TOL_AB, "split_de": core.SPLIT_DE,
                   "min_orphan_frames": min_count, "min_holds": core.MIN_HOLDS},
        "history": history,
    }
    kept = [h for h in hold_rows if h["state"] == "kept"]
    selected = reference_state.get("selected")
    holds_doc = {
        "schema": common.HOLDS_SCHEMA,
        "source": {"image": reference["path"], "image_sha256": reference["sha256"], "session": str(work_dir.resolve()),
                   "size": {"full": [int(reference_state["fw"]), int(reference_state["fh"])],
                            "analysis": [int(reference_state["aw"]), int(reference_state["ah"])]},
                   "params": {"max_dim": common.MAX_DIM, "min_area": round(float(min_area), 3)},
                   "grip_params": reference_state.get("params") or {},
                   "selected_cluster": selected if isinstance(selected, int) and selected >= 0 else None,
                   "n_excluded": sum(1 for h in hold_rows if h["state"] == "removed")},
        "width": int(reference_state["fw"]), "height": int(reference_state["fh"]), "n_holds": len(kept),
        "clusters": [{k: c[k] for k in ("id", "name", "kind", "rgb", "color_hex", "n_holds", "area_frac")} for c in clusters if c["n_holds"] > 0],
        "holds": [{k: h[k] for k in ("id", "cluster", "kind", "x", "y", "bbox", "area", "usable", "color_hex", "contours", "outline_source")}
                  for h in kept],
    }
    common.write_json(out_map, map_doc, indent=1)
    common.write_json(out_holds, holds_doc, indent=1)
    return map_doc, holds_doc


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="run.py map", description="GRIP 关键帧 × 配准 × 密集检测 -> hold_map.json + holds.json")
    parser.add_argument("--motion", required=True, help="sample 产出的 motion.jsonl")
    parser.add_argument("--work-dir", required=True, help="sample 用的同一工作目录（GRIP 会话写在其下）")
    parser.add_argument("--out-holds", required=True, help="<项目>/holds/holds.json（climbing_holds_v1）")
    parser.add_argument("--out-map", required=True, help="<项目>/holds/hold_map.json")
    parser.add_argument("--detections", default=None, help="hold_detect_gpu.py 产出的 detections.jsonl")
    parser.add_argument("--grip-cli", default=None, help=f"GRIP 的 climb-cli；缺省回退环境变量 {common.ENV_GRIP_CLI}")
    parser.add_argument("--pose-ledger", default=None, help="只作来源记录的姿态账本路径")
    parser.add_argument("--reanalyse", action="store_true", help="不用已有 GRIP 会话，重新 analyze")
    parser.add_argument("--rebuild", action="store_true", help="不用已有 hold_map.json，id 与历史重新来")
    parser.add_argument("--min-area", type=float, default=None, help=f"可作接触目标的最小面积（显示像素²）；缺省按分析栅格 {common.MIN_AREA_RASTER_PX2:g} 像素² 换算")
    for side in ("left", "right", "top", "bottom"):
        parser.add_argument(f"--mask-{side}", type=float, default=0.0, help=f"画面 {side} 侧排除的比例（相邻墙面、地垫、天花板）")
    args = parser.parse_args(argv)
    try:
        mask = {side: max(0.0, getattr(args, f"mask_{side}")) for side in ("left", "right", "top", "bottom")}
        map_doc, holds_doc = build(args.motion, args.work_dir, args.out_holds, args.out_map, args.detections, args.grip_cli,
                                   args.reanalyse, args.rebuild, args.min_area, mask, args.pose_ledger)
    except (common.MotionError, common.InputError) as exc:
        print(f"run.py map: {exc}", file=sys.stderr)
        return 2
    except common.ToolError as exc:
        print(f"run.py map: {exc}", file=sys.stderr)
        return 3
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
        print(f"run.py map: malformed input ({exc!r})", file=sys.stderr)
        return 2
    kept = [h for h in map_doc["holds"] if h["state"] == "kept"]
    print(f"map: {len(kept)} kept holds ({sum(h['usable'] for h in kept)} usable), {len(holds_doc['clusters'])} clusters, "
          f"{len(map_doc['orphans'])} orphans ({sum(o['resolved'] for o in map_doc['orphans'])} resolved), "
          f"camera {map_doc['camera']['kind']} -> {args.out_map}")
    for item in map_doc["triggers"]:
        print(f"  trigger {item['kind']}: {item['detail']}")
    print(f"holds: {holds_doc['n_holds']} holds -> {args.out_holds}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
