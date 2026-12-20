"""sample: pick the frames of the clip and register them -> motion.jsonl (+ PNGs, frames.json).

Behind `run.py sample`:

    python scripts/run.py sample <本地副本> --work-dir <项目>/work/hold-map [--pose-ledger pose.jsonl]
           [--n-keyframes 4] [--stride 15] [--person-weights yolo11n.pt] [--mask-right 0.08]

The reference frame is the sampled frame on which people cover the least wall
(usually the first frame); keyframes are the reference plus frames spread over
the climb where the climber stands elsewhere, so holds hidden behind the body
in one frame show in another; every stride-th frame is a dense frame for the
fast detector. Each frame is registered onto the reference with a similarity
transform (ECC affine projected to the nearest similarity, ORB + RANSAC as the
fallback) estimated on a downscaled grey raster with people masked out.

A fixed camera may be nudged: shifts up to 40 px and zoom within 2% are
compensated (micro_shift). A pan, a zoom or a handheld follow is `moving`:
motion.jsonl is still written for the audit, but the command exits 2.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import hold_common as common

STATIC_PX = 3.0
MICRO_SHIFT_PX = 40.0
ZOOM_TOL = 0.02
DOWNSCALE = 1080
DENSE_MAX_SIDE = 1080


def open_video(video):
    import cv2
    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise common.InputError(f"cannot open video: {video}")
    return capture


def probe_video(video):
    """(fps, width, height, n_frames) of the display frame; rotation metadata is applied by OpenCV."""
    import cv2
    capture = open_video(video)
    fps = capture.get(cv2.CAP_PROP_FPS)
    n = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    ok, frame = capture.read()
    capture.release()
    if not ok or frame is None:
        raise common.InputError(f"cannot decode the first frame of {video}")
    height, width = frame.shape[:2]
    return float(fps), int(width), int(height), n


def nominal_fps(measured):
    """Snap a jittery average to the common rate it sits around (as the pose ledger does)."""
    common_rates = (23.976, 24.0, 25.0, 29.97, 30.0, 48.0, 50.0, 59.94, 60.0)
    measured = float(measured)
    rate = min(common_rates, key=lambda value: abs(measured - value))
    return float(rate) if abs(measured - rate) <= 0.05 else measured


def iter_frames(video):
    """Yield (index, frame) for every frame; a failed decode is reported, never skipped silently."""
    capture = open_video(video)
    index = 0
    while capture.grab():
        ok, frame = capture.retrieve()
        if not ok or frame is None:
            capture.release()
            raise common.ToolError(f"cannot decode frame {index} of {video}: the copy is damaged or memory is short")
        yield index, frame
        index += 1
    capture.release()


def person_boxes_from_ledger(path, main_track_id=None):
    """{frame index: [boxes]} for every frame of the pose ledger; the main track only when its id is given."""
    boxes = {}
    for record in common.read_jsonl(path):
        if record.get("kind") != "frame":
            continue
        people = record.get("people") or []
        if main_track_id is not None:
            people = [p for p in people if p.get("track_id") == main_track_id]
        found = [list(map(float, p["bbox"])) for p in people if isinstance(p.get("bbox"), list) and len(p["bbox"]) == 4]
        if found:
            boxes[int(record["i"])] = found
    return boxes


def person_boxes_with_model(video, stride, weights, device, conf):
    """{frame index: [boxes]} with a COCO person detector on every stride-th frame (needs ultralytics)."""
    try:
        from ultralytics import YOLO
    except ImportError as exc:
        raise common.ToolError("--person-weights needs the ultralytics package in this Python") from exc
    model = YOLO(weights)
    boxes = {}
    for index, frame in iter_frames(video):
        if index % stride:
            continue
        result = model.predict(frame, conf=conf, classes=[0], device=device, verbose=False)[0]
        found = result.boxes.xyxy.cpu().numpy().tolist() if result.boxes is not None else []
        if found:
            boxes[index] = [list(map(float, b)) for b in found]
    return boxes


def overlap_frac(boxes, width, height):
    """Share of the frame covered by person boxes (union approximated by sum, clamped)."""
    import numpy as np
    mask = np.zeros((height // 16 + 1, width // 16 + 1), dtype=np.uint8)
    for x0, y0, x1, y1 in boxes:
        mask[max(0, int(y0 / 16)):int(y1 / 16) + 1, max(0, int(x0 / 16)):int(x1 / 16) + 1] = 1
    return float(mask.mean())


def choose_frames(candidates, person_boxes, width, height, n_keyframes):
    """(reference index, keyframe indices): the cleanest frame is the reference; the other
    keyframes are low-overlap frames on which the climber stands far from every keyframe chosen
    before, so different holds are exposed."""
    overlap, center = {}, {}
    for i in candidates:
        boxes = person_boxes.get(i, [])
        overlap[i] = overlap_frac(boxes, width, height)
        center[i] = common.box_center(max(boxes, key=common.box_area)) if boxes else None
    order = sorted(candidates, key=lambda i: (overlap[i], i))
    reference = order[0]
    chosen = [reference]

    def distance(a, b):
        ca, cb = center[a], center[b]
        if ca is None or cb is None:
            return 1.0  # an empty frame is as far from any as it gets
        return (((ca[0] - cb[0]) / width) ** 2 + ((ca[1] - cb[1]) / height) ** 2) ** 0.5

    # every chosen pair must differ in where the climber stands; on a tie, the cleaner frame wins
    pool = [i for i in order if center[i] is not None]  # frames with a climber expose different holds
    while len(chosen) < n_keyframes and pool:
        best = max(pool, key=lambda i: (min(distance(i, c) for c in chosen), -overlap[i]))
        chosen.append(best)
        pool.remove(best)
    chosen = sorted(set(chosen))
    return reference, chosen


def save_png(frame, path, max_side=None):
    import cv2
    height, width = frame.shape[:2]
    if max_side and max(width, height) > max_side:
        scale = max_side / float(max(width, height))
        frame = cv2.resize(frame, (int(width * scale) // 2 * 2, int(height * scale) // 2 * 2), interpolation=cv2.INTER_AREA)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(path), frame):
        raise common.ToolError(f"cannot write {path}")
    return path


def grey_small(frame, max_side):
    import cv2
    import numpy as np
    height, width = frame.shape[:2]
    scale = min(1.0, max_side / float(max(width, height)))
    small = cv2.resize(frame, (max(2, int(width * scale)), max(2, int(height * scale))), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0, scale


def nearest_similarity(a):
    """The rotation-scaling matrix nearest to a 2x2 linear part (least squares)."""
    return [[(a[0][0] + a[1][1]) / 2.0, (a[0][1] - a[1][0]) / 2.0],
            [-(a[0][1] - a[1][0]) / 2.0, (a[0][0] + a[1][1]) / 2.0]]


def register_pair(ref_small, frame_small, mask=None):
    """Similarity transform (2x3, small-raster px) taking frame onto reference: ECC affine
    projected to a similarity, else ORB + RANSAC. Returns (M, method, score) or (None, None, 0)."""
    import cv2
    import numpy as np
    warp = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32)
    try:
        criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 80, 1e-6)
        cc, warp = cv2.findTransformECC(ref_small, frame_small, warp, cv2.MOTION_AFFINE, criteria, mask, 5)
        if cc >= 0.5:
            lin = nearest_similarity(warp[:2, :2].tolist())
            return [[lin[0][0], lin[0][1], float(warp[0, 2])], [lin[1][0], lin[1][1], float(warp[1, 2])]], "ecc", float(cc)
    except cv2.error:
        pass
    orb = cv2.ORB_create(nfeatures=3000)
    kp1, des1 = orb.detectAndCompute(ref_small, mask)
    kp2, des2 = orb.detectAndCompute(frame_small, mask)
    if des1 is None or des2 is None or len(kp1) < 12 or len(kp2) < 12:
        return None, None, 0.0
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
    pairs = sorted(matcher.match(des1, des2), key=lambda m: m.distance)[:800]
    if len(pairs) < 12:
        return None, None, 0.0
    src = np.float32([kp2[m.trainIdx].pt for m in pairs])
    dst = np.float32([kp1[m.queryIdx].pt for m in pairs])
    matrix, inliers = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=3.0)
    if matrix is None:
        return None, None, 0.0
    score = float(inliers.mean()) if inliers is not None else 0.0
    return matrix.tolist(), "orb", score


def mask_for(shape, boxes, scale):
    """uchar mask on the small raster: 255 where the wall may be used, 0 on people and the border."""
    import cv2
    import numpy as np
    height, width = shape
    mask = np.full((height, width), 255, dtype=np.uint8)
    border = int(0.02 * max(width, height))
    mask[:border, :] = 0
    mask[-border:, :] = 0
    mask[:, :border] = 0
    mask[:, -border:] = 0
    for x0, y0, x1, y1 in boxes:
        pad = 0.03 * max(width, height)
        cv2.rectangle(mask, (int((x0 - pad) * scale), int((y0 - pad) * scale)),
                      (int((x1 + pad) * scale), int((y1 + pad) * scale)), 0, -1)
    return mask


def to_full(m_small, scale):
    """A transform measured on the small raster, as display px of the full frame."""
    return [[m_small[0][0], m_small[0][1], m_small[0][2] / scale],
            [m_small[1][0], m_small[1][1], m_small[1][2] / scale]]


def classify_camera(shifts, zooms):
    kind, max_shift = "static", 0.0
    if shifts:
        max_shift = float(max(shifts))
    if max_shift <= STATIC_PX:
        kind = "static"
    elif max_shift <= MICRO_SHIFT_PX and all(abs(z - 1.0) <= ZOOM_TOL for z in zooms):
        kind = "micro_shift"
    else:
        kind = "moving"
    return kind, round(max_shift, 2), [round(min(zooms), 5) if zooms else 1.0, round(max(zooms), 5) if zooms else 1.0]


def sample(video, work_dir, pose_ledger=None, subject=None, n_keyframes=4, stride=15,
           person_weights=None, device="0", downscale=DOWNSCALE, dense_max_side=DENSE_MAX_SIDE):
    """Write work_dir/motion.jsonl, frames/*.png and frames.json; return (meta, frames, kind)."""
    video = Path(video)
    if not video.is_file():
        raise common.InputError(f"video not found: {video}")
    if stride < 1 or n_keyframes < 1:
        raise common.InputError("--stride and --n-keyframes must be at least 1")
    work_dir = Path(work_dir)
    frames_dir = work_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    fps, width, height, declared = probe_video(video)
    fps = nominal_fps(fps)
    main_track = None
    if subject:
        doc = common.read_json(subject)
        main_track = doc.get("main_track_id")
    if pose_ledger:
        person_boxes = person_boxes_from_ledger(pose_ledger, main_track)
        ledger_meta = next((r for r in common.read_jsonl(pose_ledger) if r.get("kind") == "meta"), {})
        if (int(ledger_meta.get("width", width)), int(ledger_meta.get("height", height))) != (width, height):
            raise common.InputError("the pose ledger was measured on a different display size than this video")
        n_frames = int(ledger_meta.get("n_frames") or declared or 0)
    elif person_weights:
        person_boxes = person_boxes_with_model(video, stride, person_weights, device, 0.25)
        n_frames = max(person_boxes) + 1 if person_boxes else int(declared or 0)
    else:
        person_boxes, n_frames = {}, int(declared or 0)
    candidates = list(range(0, max(1, n_frames), stride))
    reference_i, keyframe_ids = choose_frames(candidates, person_boxes, width, height, n_keyframes)
    wanted = set(candidates) | set(keyframe_ids)
    print(f"sample: {len(wanted)} frames ({len(keyframe_ids)} keyframes, reference {reference_i}, stride {stride})", file=sys.stderr)
    frames, decoded = [], 0
    small_cache = {}
    for index, frame in iter_frames(video):
        decoded = index + 1
        if index not in wanted:
            continue
        is_key = index in keyframe_ids
        path = frames_dir / f"f{index:06d}.png"
        save_png(frame, path, None if is_key else dense_max_side)
        small, scale = grey_small(frame, downscale)
        small_cache[index] = (small, scale, person_boxes.get(index, []))
        frames.append({"i": index, "t": round(index / fps, 4), "path": str(path.resolve()),
                       "sha256": common.sha256_file(path),
                       "role": "reference" if index == reference_i else ("keyframe" if is_key else "dense"),
                       "person_boxes": [[round(v, 1) for v in b] for b in person_boxes.get(index, [])]})
    n_frames = decoded or n_frames
    ref_small, ref_scale, _ = small_cache[reference_i]
    shifts, zooms = [], []
    for record in frames:
        small, scale, boxes = small_cache[record["i"]]
        if record["role"] == "reference":
            m, method, score = common.identity_m(), "identity", 1.0
        else:
            ref_for_frame = ref_small if abs(ref_scale - scale) < 1e-9 else None
            if ref_for_frame is None:  # pragma: no cover - both rasters share the downscale rule
                raise common.ToolError("reference and frame rasters differ")
            m_small, method, score = register_pair(ref_for_frame, small, mask_for(small.shape, boxes, scale))
            m = to_full(m_small, scale) if m_small else None
        ok = m is not None and common.m_scale(m) > 0.5
        shift = round(common.shift_px(m, width, height), 2) if ok else None
        zoom = round(common.m_scale(m), 5) if ok else None
        if ok:
            shifts.append(shift)
            zooms.append(zoom)
        record.update({"ok": ok, "M": m, "shift_px": shift, "zoom": zoom, "method": method, "score": round(score, 4)})
    kind, max_shift, zoom_range = classify_camera(shifts, zooms)
    method = "ecc" if any(r["method"] == "ecc" for r in frames) else ("orb" if any(r["method"] == "orb" for r in frames) else "identity")
    reference = next(r for r in frames if r["role"] == "reference")
    meta = {
        "schema": common.MOTION_SCHEMA, "kind": "meta", "video": str(video.resolve()),
        "video_sha256": common.sha256_file(video), "width": width, "height": height, "fps": fps,
        "n_frames": n_frames, "reference": {"i": reference_i, "t": reference["t"], "path": reference["path"], "sha256": reference["sha256"]},
        "model": "similarity", "camera": {"kind": kind, "max_shift_px": max_shift, "zoom_range": zoom_range},
        "params": {"method": method, "downscale": downscale, "static_px": STATIC_PX,
                   "micro_shift_px": MICRO_SHIFT_PX, "zoom_tol": ZOOM_TOL},
    }
    records = [meta] + [{
        "schema": common.MOTION_SCHEMA, "kind": "frame", "i": r["i"], "t": r["t"], "path": r["path"], "sha256": r["sha256"],
        "role": r["role"], "ok": r["ok"], "M": r["M"], "shift_px": r["shift_px"], "zoom": r["zoom"],
        "person_boxes": r["person_boxes"]} for r in frames]
    common.write_jsonl(work_dir / "motion.jsonl", records)
    common.write_json(work_dir / "frames.json", {"schema": "climbing_hold_frames_v1", "meta": meta, "frames": frames}, indent=1)
    return meta, frames, kind


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="run.py sample", description="选帧并配准 -> motion.jsonl（固定机位微动补偿）")
    parser.add_argument("video", help="项目 assets/ 里的本地副本")
    parser.add_argument("--work-dir", required=True, help="产物目录，如 <项目>/work/hold-map")
    parser.add_argument("--pose-ledger", default=None, help="climbing-pose-tracking 的 pose.jsonl（人框来源）")
    parser.add_argument("--subject", default=None, help="subject.json：只把主跟踪当攀爬者")
    parser.add_argument("--n-keyframes", type=int, default=4, help="GRIP 分析的关键帧数（含参考帧，默认 4）")
    parser.add_argument("--stride", type=int, default=15, help="每多少帧取一个密集帧（默认 15）")
    parser.add_argument("--person-weights", default=None, help="无姿态账本时用 COCO 人检权重（需 ultralytics）")
    parser.add_argument("--device", default="0", help="人检的 GPU id 或 cpu")
    parser.add_argument("--downscale", type=int, default=DOWNSCALE, help=f"配准栅格长边（默认 {DOWNSCALE}）")
    args = parser.parse_args(argv)
    try:
        meta, frames, kind = sample(args.video, args.work_dir, args.pose_ledger, args.subject, args.n_keyframes,
                                    args.stride, args.person_weights, args.device, args.downscale)
    except common.InputError as exc:
        print(f"run.py sample: {exc}", file=sys.stderr)
        return 2
    except common.ToolError as exc:
        print(f"run.py sample: {exc}", file=sys.stderr)
        return 3
    shifts = [r["shift_px"] for r in frames if r["ok"]]
    print(f"motion: {len(frames)} frames, camera {kind} (max shift {max(shifts) if shifts else 0:.1f} px, "
          f"zoom {meta['camera']['zoom_range']}), reference {meta['reference']['i']} -> {args.work_dir}/motion.jsonl")
    if kind == "moving":
        print("run.py sample: the camera moved more than a fixed camera may (pan, zoom or handheld follow): "
              "跟拍与运镜不在本技能范围", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
