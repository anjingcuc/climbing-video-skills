"""Dense hold detection over a fixed-camera climbing video -> detections.jsonl (climbing_hold_detections_v1).

Standalone on purpose (ultralytics + OpenCV only, no skill imports), so it runs on any GPU box:

    python hold_detect_gpu.py <video> -o detections.jsonl --weights chalkgpt_holds_best.pt \
        --person-weights yolo11n.pt --stride 15 --imgsz 2560 --conf 0.2 --device 0

Every stride-th frame is decoded and run through the ChalkGPT YOLO11s hold detector
(the same weights GRIP uses) and a COCO person detector; boxes come out in display
px of their own frame. The map warps them onto the reference frame and uses them for
recall and visibility only: masks and colours stay GRIP's. Frames must be decoded
one by one here for the same reason the pose ledger does it: a loader that ends the
stream early would shift every later frame time.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

SCHEMA = "climbing_hold_detections_v1"


def sha256_file(path, chunk=8 << 20):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()


def probe(video):
    import cv2
    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise SystemExit(f"detect: cannot open video: {video}")
    fps, count = capture.get(cv2.CAP_PROP_FPS), int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    ok, frame = capture.read()
    capture.release()
    if not ok or frame is None:
        raise SystemExit(f"detect: cannot decode the first frame: {video}")
    return float(fps), count, frame.shape[1], frame.shape[0]


def run(video, out, weights, person_weights=None, stride=15, imgsz=2560, conf=0.2, device="0", verbose=True):
    import cv2
    from ultralytics import YOLO
    video = Path(video)
    if not video.is_file():
        raise SystemExit(f"detect: video not found: {video}")
    if stride < 1:
        raise SystemExit("detect: --stride must be at least 1")
    fps, count, width, height = probe(video)
    hold = YOLO(weights)
    person = YOLO(person_weights) if person_weights else None
    meta = {
        "schema": SCHEMA, "kind": "meta", "video": str(video.resolve()), "video_sha256": sha256_file(video),
        "width": width, "height": height, "fps": round(fps, 4), "n_frames": count, "stride": stride,
        "hold_model": {"path": str(Path(weights).resolve()), "sha256": sha256_file(weights), "imgsz": imgsz,
                       "conf": conf, "device": str(device)},
        "person_model": ({"path": str(Path(person_weights).resolve()), "sha256": sha256_file(person_weights), "conf": 0.25}
                         if person else None),
    }
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary = out.with_name(out.name + ".tmp")
    started, n, n_decoded = time.time(), 0, 0
    with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(meta, ensure_ascii=False, separators=(",", ":")) + "\n")
        capture = cv2.VideoCapture(str(video))
        index = 0
        while capture.grab():
            ok, frame = capture.retrieve()
            if not ok or frame is None:
                capture.release()
                temporary.unlink(missing_ok=True)
                raise SystemExit(f"detect: cannot decode frame {index}: the copy is damaged or memory is short")
            n_decoded = index + 1
            if index % stride == 0:
                boxes = []
                results = hold.predict(frame, imgsz=imgsz, conf=conf, device=device, verbose=False)[0]
                if results.boxes is not None:
                    xyxy = results.boxes.xyxy.cpu().numpy()
                    cf = results.boxes.conf.cpu().numpy()
                    boxes = [[round(float(b[0]), 1), round(float(b[1]), 1), round(float(b[2]), 1), round(float(b[3]), 1), round(float(c), 3)]
                             for b, c in zip(xyxy.tolist(), cf.tolist())]
                people = []
                if person:
                    pr = person.predict(frame, conf=0.25, classes=[0], device=device, verbose=False)[0]
                    if pr.boxes is not None:
                        xyxy = pr.boxes.xyxy.cpu().numpy()
                        cf = pr.boxes.conf.cpu().numpy()
                        people = [[round(float(b[0]), 1), round(float(b[1]), 1), round(float(b[2]), 1), round(float(b[3]), 1), round(float(c), 3)]
                                  for b, c in zip(xyxy.tolist(), cf.tolist())]
                handle.write(json.dumps({"schema": SCHEMA, "kind": "frame", "i": index, "t": round(index / fps, 4),
                                         "ok": True, "boxes": boxes, "person_boxes": people},
                                        ensure_ascii=False, separators=(",", ":")) + "\n")
                n += 1
                if verbose and n % 20 == 0:
                    print(f"detect: {n} frames ({index + 1}/{count}) {time.time() - started:.0f}s", file=sys.stderr, flush=True)
            index += 1
        capture.release()
        meta["n_frames"] = n_decoded
    # meta line was written before the count was known: rewrite it with the decoded count
    with open(temporary, "r", encoding="utf-8") as handle:
        lines = handle.readlines()
    lines[0] = json.dumps(meta, ensure_ascii=False, separators=(",", ":")) + "\n"
    out.write_text("".join(lines), encoding="utf-8", newline="\n")
    temporary.unlink(missing_ok=True)
    return meta, n


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="Dense YOLO hold detection over a climbing video (GPU).")
    parser.add_argument("video")
    parser.add_argument("-o", "--out", required=True)
    parser.add_argument("--weights", required=True, help="ChalkGPT YOLO11s hold weights (.pt)")
    parser.add_argument("--person-weights", default=None, help="COCO YOLO weights for person boxes (optional)")
    parser.add_argument("--stride", type=int, default=15)
    parser.add_argument("--imgsz", type=int, default=2560)
    parser.add_argument("--conf", type=float, default=0.2)
    parser.add_argument("--device", default="0")
    args = parser.parse_args(argv)
    meta, n = run(args.video, args.out, args.weights, args.person_weights, args.stride, args.imgsz, args.conf, args.device)
    print(f"detect: {n} frames, {meta['width']}x{meta['height']}, stride {args.stride}, imgsz {args.imgsz} -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
