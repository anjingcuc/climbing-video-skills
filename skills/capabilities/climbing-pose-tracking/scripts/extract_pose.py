"""Extract every person's pose from each frame of a fixed-camera video (YOLO11x-pose + BoT-SORT).

Writes the pose ledger (`pose.jsonl`): one meta line, then one line per video
frame holding every detection of that frame - track id, box confidence, bbox and
COCO-17 keypoints as [x, y, conf]. Coordinates are display-frame pixels (phone
rotation metadata already applied), origin top-left, y down.

The ledger keeps every detection on purpose: picking the main track is a
separate, GPU-free step (select_subject.py), and the rejected tracks stay
auditable.

Frames are decoded by this script, one at a time, and handed to the tracker
individually: the tracker's own video loader ends the stream silently when a
frame fails to decode (seen under memory pressure), which would shift every
later frame time. Here a failed frame is retried, then reported.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

import poseio

DEFAULT_CONF = 0.25
DEFAULT_IOU = 0.5
DEFAULT_IMGSZ = 1280
DEFAULT_DEVICE = "0"
TRACKER = "botsort.yaml"
ENV_WEIGHTS = "CLIMBING_YOLO_WEIGHTS"
COMMON_FPS = (23.976, 24.0, 25.0, 29.97, 30.0, 48.0, 50.0, 59.94, 60.0)


def resolve_source(video, attempts=6, delay=1.0):
    """Canonical absolute source path; never lose a finished GPU run to a lock.

    Path.resolve() opens the file to read its final path name. On a network
    share (Synology SMB) that fails with PermissionError [WinError 33] while
    another reader (ffprobe/ffmpeg on the same clip) holds part of it. The
    lock is transient, so retry; only then fall back to the plain absolute
    path, because the downstream contract compares resolved source identity.
    """
    last = None
    for _ in range(max(1, attempts)):
        try:
            return str(Path(video).resolve())
        except OSError as exc:          # PermissionError is an OSError
            last = exc
            time.sleep(delay)
    fallback = os.path.abspath(str(video))
    print(f"WARNING: source path could not be resolved ({last}); using {fallback}", file=sys.stderr)
    return fallback


def nominal_fps(measured):
    """Snap a measured average frame rate to the common rate it jitters around.

    Phone clips report a jittery average (30.034 for a 30 fps clip); left alone
    it drifts the ledger's frame times 0.1 s per 90 s against the source. Rates
    that are genuinely different (NTSC 29.97, 23.5) are kept as measured.
    """
    measured = float(measured)
    common = min(COMMON_FPS, key=lambda value: abs(measured - value))
    return float(common) if abs(measured - common) <= 0.05 else measured


def probe_video(video):
    """(fps, width, height) of the display frame.

    OpenCV >= 4.5 applies the rotation metadata of phone portrait video, so the
    keypoints come out in the same (display) coordinate system.
    """
    import cv2  # deferred: keeps unit tests import-light
    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise SystemExit(f"extract: cannot open video: {video}")
    fps = nominal_fps(capture.get(cv2.CAP_PROP_FPS)) or 30.0
    ok, frame = capture.read()
    capture.release()
    if not ok or frame is None:
        raise SystemExit(
            f"extract: cannot decode the first frame: {video}\n"
            "A mapped network drive corrupts even sequential reads; make a byte-level "
            "local copy first (climbing-media-prep) and extract from the copy.")
    height, width = frame.shape[:2]
    return fps, int(width), int(height)


def frame_record(i, fps, ids, xyxy, confs, kpts):
    """Ledger frame record from per-detection arrays (all indexed alike, possibly empty)."""
    people = []
    for k in range(len(xyxy)):
        people.append({
            "track_id": None if ids is None else int(ids[k]),
            "conf": round(float(confs[k]), 3),
            "bbox": [round(float(v), 1) for v in xyxy[k]],
            "kpts": [[round(float(x), 1), round(float(y), 1), round(float(c), 3)]
                     for x, y, c in kpts[k]],
        })
    return {"kind": "frame", "i": i, "t": round(i / fps, 4), "people": people}


def collect(results, fps):
    """Yield one ledger frame record per tracker result, in video order."""
    empty_box, empty_conf = np.zeros((0, 4)), np.zeros((0,))
    empty_kpts = np.zeros((0, 17, 3))
    for i, r in enumerate(results):
        n = 0 if r.boxes is None else len(r.boxes)
        if n == 0 or r.keypoints is None:
            yield frame_record(i, fps, None, empty_box, empty_conf, empty_kpts)
            continue
        ids = r.boxes.id.int().cpu().numpy() if r.boxes.id is not None else None
        xyxy = r.boxes.xyxy.cpu().numpy()
        confs = r.boxes.conf.cpu().numpy()
        kpts = r.keypoints.data.cpu().numpy()
        yield frame_record(i, fps, ids, xyxy, confs, kpts)


def run_track(source, model_path, conf, iou, imgsz, device):
    """Tracker results over the whole video (ultralytics is imported only here)."""
    from ultralytics import YOLO  # deferred: keeps unit tests import-light
    model = YOLO(model_path)
    return model.track(
        source=source, stream=True, persist=True, tracker=TRACKER,
        conf=conf, iou=iou, imgsz=imgsz, device=device, classes=[0], verbose=False)


def decode_frames(capture, retries=3, retry_wait=0.5, video=""):
    """Yield (index, frame) for every frame of an OpenCV capture, in order.

    The frame loop is ours, not the tracker's: `grab()` false is the end of the
    stream, a failed `retrieve()` is a decode or allocation error (a 4K frame
    that could not be allocated happens under memory pressure). A failure is
    retried a few times, then reported - never swallowed into a shorter clip,
    which would shift every later frame time.
    """
    index = 0
    while capture.grab():
        for _ in range(retries + 1):
            ok, frame = capture.retrieve()
            if ok and frame is not None:
                break
            gc.collect()                      # the allocation may succeed once memory is back
            time.sleep(retry_wait)
        else:
            capture.release()
            raise SystemExit(
                f"extract: cannot decode frame {index} of {video or 'the clip'}: the file is damaged "
                "or memory is short. Free memory (or close other GPU / decoder jobs) and run again; "
                "a ledger with missing frames is never written.")
        yield index, frame
        index += 1
    capture.release()


def iter_tracks(video, model_path, conf, iou, imgsz, device):
    """One tracker result per decoded video frame (ultralytics is imported only here)."""
    import cv2  # deferred: keeps unit tests import-light
    from ultralytics import YOLO  # deferred: keeps unit tests import-light
    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise SystemExit(f"extract: cannot open video: {video}")
    model = YOLO(model_path)
    for _, frame in decode_frames(capture, video=video):
        yield model.track(frame, persist=True, tracker=TRACKER, conf=conf, iou=iou,
                          imgsz=imgsz, device=device, classes=[0], verbose=False)[0]


def file_identity(path):
    path = Path(path)
    return {"path": os.path.abspath(str(path)),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None}


def cache_identity(video, out_path, model, conf, iou, imgsz, device, fps):
    document = {
        "video": file_identity(video), "model": file_identity(model),
        "parameters": {"conf": conf, "iou": iou, "imgsz": imgsz, "device": str(device),
                       "fps": fps, "output": os.path.abspath(str(out_path))},
        "engines": {path.name: file_identity(path)["sha256"]
                    for path in (Path(__file__), Path(poseio.__file__))},
    }
    raw = json.dumps(document, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    document["fingerprint"] = hashlib.sha256(raw).hexdigest()
    return document


def cached_ledger(out_path, identity):
    if identity["video"]["sha256"] is None:
        return None
    try:
        out_path = Path(out_path)
        cache = json.loads(out_path.with_suffix(".cache.json").read_text(encoding="utf-8"))
        if (cache.get("schema") != "climbing_pose_extract_cache_v1"
                or cache.get("fingerprint") != identity["fingerprint"]
                or cache.get("output_sha256") != hashlib.sha256(out_path.read_bytes()).hexdigest()):
            return None
        meta, frames = poseio.read_ledger(out_path)
        if meta["video"] != identity["video"]["path"]:
            return None
        return meta, frames
    except (OSError, ValueError, TypeError, KeyError):
        return None


def write_cache(out_path, identity):
    path = Path(out_path).with_suffix(".cache.json")
    temporary = path.with_name(".%s.%s.tmp" % (path.name, os.getpid()))
    document = {"schema": "climbing_pose_extract_cache_v1",
                "fingerprint": identity["fingerprint"],
                "output_sha256": hashlib.sha256(Path(out_path).read_bytes()).hexdigest()}
    temporary.write_text(json.dumps(document, ensure_ascii=False, indent=1) + "\n",
                         encoding="utf-8", newline="\n")
    os.replace(temporary, path)


def extract(video, out_path, model, conf=DEFAULT_CONF, iou=DEFAULT_IOU,
            imgsz=DEFAULT_IMGSZ, device=DEFAULT_DEVICE, fps=None, identity=None):
    """Run the tracker over `video` and write the ledger; returns (meta, frames).

    `fps` is the source frame rate when it is already known (the identity record
    of climbing-media-prep); otherwise it is measured from the file. Either way
    a jittery average is snapped to the nominal rate.
    """
    source = resolve_source(video)        # fail before the GPU run, not after it
    measured, width, height = probe_video(source)
    fps = nominal_fps(float(fps)) if fps else measured
    frames = list(collect(iter_tracks(source, model, conf, iou, imgsz, device), fps))
    meta = {
        "kind": "meta", "schema": poseio.LEDGER_SCHEMA, "video": source,
        "fps": fps, "n_frames": len(frames), "width": width, "height": height,
        "model": model, "conf": conf, "imgsz": imgsz, "tracker": TRACKER,
        "device": str(device), "keypoints": list(poseio.KEYPOINT_NAMES),
    }
    poseio.write_jsonl(out_path, [meta, *frames])
    identity = identity or cache_identity(source, out_path, model, conf, iou, imgsz, device, fps)
    write_cache(out_path, identity)
    return meta, frames


def _summary(meta, frames):
    """One-line health report: detection coverage and the tracks by frame count."""
    seen, track_frames = 0, {}
    for frame in frames:
        people = frame["people"]
        seen += bool(people)
        for p in people:
            if p["track_id"] is not None:
                track_frames[p["track_id"]] = track_frames.get(p["track_id"], 0) + 1
    top = sorted(track_frames.items(), key=lambda kv: -kv[1])[:8]
    rate = 100.0 * seen / max(1, len(frames))
    return (f"frames={meta['n_frames']} fps={meta['fps']:.3f} display={meta['width']}x{meta['height']} "
            f"with_person={seen} ({rate:.1f}%) tracks={len(track_frames)} "
            f"top_tracks={top}")


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(
        description="Extract every person's per-frame pose into the pose ledger (pose.jsonl).")
    ap.add_argument("video", help="fixed-camera video, a local byte copy rather than a mapped drive")
    ap.add_argument("-o", "--out", required=True, help="ledger path, e.g. <project>/pose/pose.jsonl")
    ap.add_argument("--model", default=os.environ.get(ENV_WEIGHTS),
                    help=f"YOLO11x-pose weights (.pt); default: env {ENV_WEIGHTS}")
    ap.add_argument("--conf", type=float, default=DEFAULT_CONF, help="person detection confidence floor")
    ap.add_argument("--iou", type=float, default=DEFAULT_IOU, help="NMS IoU threshold")
    ap.add_argument("--imgsz", type=int, default=DEFAULT_IMGSZ, help="inference image size (long side)")
    ap.add_argument("--device", default=DEFAULT_DEVICE, help="GPU id or 'cpu'")
    ap.add_argument("--fps", type=float, default=None,
                    help="source frame rate when already probed (climbing-media-prep); default: measured")
    ap.add_argument("--no-resume", action="store_true", help="ignore a matching complete ledger and track again")
    args = ap.parse_args(argv)
    if not args.model:
        ap.error(f"--model is required when env {ENV_WEIGHTS} is unset (point it at yolo11x-pose.pt)")
    source = resolve_source(args.video)
    measured = probe_video(source)[0] if args.fps is None else args.fps
    fps = nominal_fps(float(measured))
    identity = cache_identity(source, args.out, args.model, args.conf, args.iou,
                              args.imgsz, args.device, fps)
    cached = None if args.no_resume else cached_ledger(args.out, identity)
    if cached is not None:
        meta, frames = cached
        print(f"ledger reused: {args.out}")
    else:
        meta, frames = extract(source, args.out, args.model, args.conf, args.iou, args.imgsz,
                               args.device, fps, identity=identity)
        print(f"ledger: {args.out}")
    print(_summary(meta, frames))


if __name__ == "__main__":
    main()
