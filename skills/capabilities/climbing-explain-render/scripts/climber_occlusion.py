#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""climber_occlusion.py — 攀岩者防遮挡引擎（Climber Occlusion Guard）。

第一性原理双层深度与避让架构：
  1. 墙面叠加层（岩点高亮、力/拉向箭头、张力虚线、细重心流动线）属于岩壁空间，
     经 30 fps 混合人像前景抠像（YOLO-seg retina_masks + 固定机位空墙 CIE-LAB
     边缘精细化 + 轻度羽化）乘以 (1 - alpha_climber) 合成到攀岩者身后；
     facing 箭头由上游 annotate 等向移至零遮挡净空墙面，保持人工确证方向；无候选即收起。
  2. 屏幕 HUD 与文字标签层（N 点支撑、技术卡、原理条、图例、箭头标签）属于 UI 空间，
     主片保持可编辑 PNG，不随墙面层烘焙；按窗口人物掩码实测 HUD 重叠并拒绝超阈值产物。
     主片与难点段均记录构造证据、编码后像素、抽帧和完整解码结果，不写固定零值。

两个子命令：
  crux  对已渲染的 segments/<crux_id>/ 执行 30 fps 攀岩者前景还原（支持静态与追踪机位
        B.cam_dx），实测审计通过才更新 final.mp4 与 meta.json；失败保留原交付并返回非零。
  main  按源片帧率与尺寸只烘焙 overlay_plan 的 wall_image，保留 hud_image 可编辑，
        产出派生 main.mp4、六字段 media.json、HUD-only overlay_plan 与 occlusion_audit.json。

权重与解释器通过参数或环境变量给出，不写死机器路径：
  --seg-weights / CLIMBING_YOLO_SEG_WEIGHTS
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import stage_cache

HERE = Path(__file__).resolve().parent
DEFAULT_TOKENS = HERE.parent / "assets" / "tokens.json"
ENV_SEG_WEIGHTS = "CLIMBING_YOLO_SEG_WEIGHTS"
W, H = 1080, 1920


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def probe_video_meta(path: Path, ffprobe: str = "ffprobe") -> dict:
    """Return six-field media_description dict for an encoded MP4."""
    cmd = [
        ffprobe, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,avg_frame_rate,duration:format=duration",
        "-of", "json", str(path),
    ]
    raw = subprocess.check_output(cmd, text=True, encoding="utf-8")
    doc = json.loads(raw)
    stream = (doc.get("streams") or [{}])[0]
    rate = str(stream.get("avg_frame_rate") or "30/1")
    num, den = rate.split("/", 1) if "/" in rate else (rate, "1")
    fps = float(num) / float(den) if float(den) else 30.0
    duration = float((doc.get("format") or {}).get("duration") or stream.get("duration") or 0.0)
    return {
        "path": str(Path(path).resolve()),
        "sha256": sha256_file(Path(path)),
        "duration": duration,
        "width": int(stream["width"]),
        "height": int(stream["height"]),
        "fps": fps,
    }


# ----------------------------------------------------------------------------- pure-math placement & arrow offset
def rects_intersect(a, b) -> bool:
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])


def rect_overlap_mask(mask_u8, rect) -> int:
    x0 = max(0, int(math.floor(rect[0])))
    y0 = max(0, int(math.floor(rect[1])))
    x1 = min(mask_u8.shape[1], int(math.ceil(rect[2])))
    y1 = min(mask_u8.shape[0], int(math.ceil(rect[3])))
    if x1 <= x0 or y1 <= y0:
        return 0
    return int((mask_u8[y0:y1, x0:x1] > 0).sum())


def clear_side_arrow_pts(p0, p1, alpha_climber, canvas=(W, H), max_shift: float = 82.0,
                         top_guard: float = 325.0):
    """If an arrow (p0->p1) is >35% occluded by climber matte, nudge perpendicularly
    along ±normal to the clear wall side while keeping the exact physical force vector."""
    cw, ch = canvas
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    length = math.hypot(dx, dy)
    if length < 8.0:
        return p0, p1
    nx, ny = -dy / length, dx / length

    def occ_fraction(q0, q1):
        hits, samples = 0, 24
        for k in range(samples + 1):
            u = k / samples
            x = int(round(q0[0] + (q1[0] - q0[0]) * u))
            y = int(round(q0[1] + (q1[1] - q0[1]) * u))
            if 0 <= x < cw and 0 <= y < ch and float(alpha_climber[y, x]) > 0.20:
                hits += 1
        return hits / (samples + 1)

    base_occ = occ_fraction(p0, p1)
    if base_occ <= 0.35:
        return p0, p1

    best = (base_occ, 0.0, p0, p1)
    for shift in (24, -24, 44, -44, 62, -62, 82, -82):
        if abs(shift) > max_shift:
            continue
        q0 = (p0[0] + nx * shift, p0[1] + ny * shift)
        q1 = (p1[0] + nx * shift, p1[1] + ny * shift)
        if not (20 <= q0[0] <= cw - 20 and top_guard <= q0[1] <= ch - 40
                and 20 <= q1[0] <= cw - 20 and top_guard <= q1[1] <= ch - 40):
            continue
        occ = occ_fraction(q0, q1)
        cand = (occ, abs(shift), q0, q1)
        if cand < best:
            best = cand
        if occ == 0.0:
            break
    return best[2], best[3]


def choose_zero_overlap_slot(box_size, candidate_origins, climber_mask, hud_rects, canvas=(W, H)):
    """Pick the first candidate (x0, y0) with zero HUD intersection and minimum (ideally 0)
    pixel overlap with climber_mask. Returns (overlap_px, (x0, y0, x1, y1))."""
    bw, bh = box_size
    cw, ch = canvas
    best = None
    for x0, y0 in candidate_origins:
        rect = (max(0.0, float(x0)), max(0.0, float(y0)),
                min(float(cw), float(x0) + bw), min(float(ch), float(y0) + bh))
        if any(rects_intersect(rect, hr) for hr in hud_rects):
            continue
        ov = rect_overlap_mask(climber_mask, rect)
        if best is None or ov < best[0]:
            best = (ov, rect)
        if ov == 0:
            break
    if best is None:
        x0, y0 = candidate_origins[0]
        rect = (float(x0), float(y0), float(x0) + bw, float(y0) + bh)
        best = (rect_overlap_mask(climber_mask, rect), rect)
    return best


def place_zero_overlap_box(anchor, box_size, climber_mask, hud_rects,
                           canvas=(W, H), top_guard: float = 325.0,
                           subtitle_band=(1285.0, 1545.0), pad: float = 8.0):
    """Radiating spiral search returning the box nearest anchor with zero overlap on
    climber_mask, hud_rects, top_guard, and subtitle_band."""
    bw, bh = box_size
    cw, ch = canvas
    forbidden = list(hud_rects) + [(0.0, 0.0, float(cw), float(top_guard))]
    if subtitle_band:
        forbidden.append((0.0, float(subtitle_band[0]), float(cw), float(subtitle_band[1])))

    angles = [math.radians(a) for a in (
        -90, 0, 180, -45, -135, 90, 45, 135, -22, -67, -112, -157, 22, 67, 112, 157
    )]
    best = None
    for rad in range(30, 520, 22):
        for ang in angles:
            cx = anchor[0] + math.cos(ang) * rad
            cy = anchor[1] + math.sin(ang) * rad
            x0 = max(28.0, min(cw - 28.0 - bw, cx - bw / 2.0))
            y0 = max(top_guard + 4.0, min(ch - 60.0 - bh, cy - bh / 2.0))
            padded = (x0 - pad, y0 - pad, x0 + bw + pad, y0 + bh + pad)
            if any(rects_intersect(padded, fr) for fr in forbidden):
                continue
            ov = rect_overlap_mask(climber_mask, padded)
            dist = math.hypot((x0 + bw / 2.0) - anchor[0], (y0 + bh / 2.0) - anchor[1])
            score = (ov, dist)
            if best is None or score < best[0]:
                best = (score, (x0, y0, x0 + bw, y0 + bh))
        if best is not None and best[0][0] == 0 and rad >= 90:
            break
    if best is None:
        x0 = max(28.0, min(cw - 28.0 - bw, anchor[0] - bw / 2.0))
        y0 = max(top_guard + 4.0, min(ch - 60.0 - bh, anchor[1] - bh / 2.0))
        box = (x0, y0, x0 + bw, y0 + bh)
        return rect_overlap_mask(climber_mask, box), box
    return best[0][0], best[1]


# ----------------------------------------------------------------------------- hybrid neural + clean-plate matte
class ClimberMatteExtractor:
    """Hybrid YOLO-seg (retina_masks=True) + Fixed-Camera Clean-Plate CIE-LAB refinement."""

    def __init__(self, weights_path: Path, imgsz: int = 960, device=None):
        import cv2
        import torch
        from ultralytics import YOLO
        self.cv2 = cv2
        self.device = device
        self.runtime = {"python": sys.executable, "torch": torch.__version__,
                        "cuda": bool(torch.cuda.is_available()), "requested_device": str(device or "auto"),
                        "actual_device": str(device or "auto")}
        if device not in (None, "cpu") and not torch.cuda.is_available():
            raise ValueError("Guard 默认需要 CUDA；请使用 CLIMBING_PYTHON_POSE 的解释器，或显式 --seg-device cpu")
        self.model = YOLO(str(weights_path))
        self.imgsz = imgsz
        self._k_erode = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
        self._k_dilate = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21))
        self._k_clean = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))

    @staticmethod
    def _bbox_iou(a, b) -> float:
        ix0, iy0 = max(a[0], b[0]), max(a[1], b[1])
        ix1, iy1 = min(a[2], b[2]), min(a[3], b[3])
        inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
        area_a = max(1.0, (a[2] - a[0]) * (a[3] - a[1]))
        area_b = max(1.0, (b[2] - b[0]) * (b[3] - b[1]))
        return inter / max(1.0, area_a + area_b - inter)

    def extract_alpha(self, frame_bgr, clean_bg_bgr=None, target_bbox=None):
        import numpy as np
        cv2 = self.cv2
        h, w = frame_bgr.shape[:2]
        res = self.model.predict(
            frame_bgr, classes=[0], conf=0.20, imgsz=self.imgsz,
            retina_masks=True, verbose=False, device=self.device,
        )[0]
        self.runtime["actual_device"] = str(getattr(res.boxes, "device", self.device or "auto"))
        if res.masks is None or len(res.masks.data) == 0:
            return np.zeros((h, w), dtype=np.float32)

        boxes = res.boxes.xyxy.cpu().numpy()
        confs = res.boxes.conf.cpu().numpy()
        if target_bbox is not None:
            scores = [self._bbox_iou(b, target_bbox) * 2.0 + float(c) * 0.2 for b, c in zip(boxes, confs)]
            best = int(np.argmax(scores))
        else:
            areas = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
            best = int(np.argmax(areas * confs))

        yolo_mask = (res.masks.data[best].cpu().numpy() > 0.45).astype(np.uint8)
        if yolo_mask.shape != (h, w):
            yolo_mask = cv2.resize(yolo_mask, (w, h), interpolation=cv2.INTER_NEAREST)

        if clean_bg_bgr is not None:
            bx0, by0, bx1, by1 = boxes[best]
            rx0, ry0 = max(0, int(bx0) - 24), max(0, int(by0) - 24)
            rx1, ry1 = min(w, int(bx1) + 24), min(h, int(by1) + 24)
            roi_m = yolo_mask[ry0:ry1, rx0:rx1]
            sure_fg = cv2.erode(roi_m, self._k_erode, iterations=1)
            wide = cv2.dilate(roi_m, self._k_dilate, iterations=1)
            band = (wide > 0) & (sure_fg == 0)

            lab_f = cv2.cvtColor(frame_bgr[ry0:ry1, rx0:rx1], cv2.COLOR_BGR2LAB).astype(np.float32)
            lab_b = cv2.cvtColor(clean_bg_bgr[ry0:ry1, rx0:rx1], cv2.COLOR_BGR2LAB).astype(np.float32)
            dL = np.abs(lab_f[:, :, 0] - lab_b[:, :, 0])
            da = lab_f[:, :, 1] - lab_b[:, :, 1]
            db = lab_f[:, :, 2] - lab_b[:, :, 2]
            chroma = np.sqrt(da * da + db * db)
            is_shadow = (lab_f[:, :, 0] < lab_b[:, :, 0]) & (dL < 32.0) & (chroma < 7.0)
            de = np.sqrt((dL * 0.85) ** 2 + (chroma * 1.5) ** 2)
            edge_fg = (de > 16.0) & (~is_shadow)

            refined_roi = ((sure_fg > 0) | (band & edge_fg)).astype(np.uint8)
            refined_roi = cv2.morphologyEx(refined_roi, cv2.MORPH_CLOSE, self._k_clean)
            refined_roi = cv2.morphologyEx(refined_roi, cv2.MORPH_OPEN, self._k_clean)
            n_cc, cc_lbl = cv2.connectedComponents(refined_roi)
            if n_cc > 2:
                keep = np.zeros_like(refined_roi)
                for cid in range(1, n_cc):
                    comp = cc_lbl == cid
                    if np.any(comp & (sure_fg > 0)) or comp.sum() >= 300:
                        keep[comp] = 1
                refined_roi = keep
            refined_roi = cv2.dilate(refined_roi, self._k_clean, iterations=1)
            alpha = np.zeros((h, w), dtype=np.float32)
            alpha[ry0:ry1, rx0:rx1] = cv2.GaussianBlur(refined_roi.astype(np.float32), (5, 5), 1.0)
            return alpha

        refined = cv2.dilate(yolo_mask, self._k_clean, iterations=1)
        return cv2.GaussianBlur(refined.astype(np.float32), (5, 5), 1.0)


def _read_gray(path: Path):
    import cv2

    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    return image[:, :, 0] if image is not None and image.ndim == 3 else image


def measure_encoded_samples(video_path, samples, snapshot_dir, pixel_threshold):
    import cv2
    import numpy as np

    snapshot_dir = Path(snapshot_dir)
    capture = cv2.VideoCapture(str(video_path))
    decoded_frames = 0
    encoded_max = 0
    encoded_total = 0
    by_frame = {sample["frame"]: sample for sample in samples}
    while True:
        ok, encoded = capture.read()
        if not ok:
            break
        sample = by_frame.get(decoded_frames)
        if sample is not None:
            stem = sample["stem"]
            cv2.imwrite(str(snapshot_dir / (stem + ".encoded.png")), encoded)
            source = cv2.imread(str(snapshot_dir / (stem + ".source.png")), cv2.IMREAD_COLOR)
            climber = _read_gray(snapshot_dir / (stem + ".climber.png")) > 127
            wall_mask = _read_gray(snapshot_dir / (stem + ".wall.png")) > 12
            difference = np.max(np.abs(
                encoded.astype(np.int16) - source.astype(np.int16)), axis=2)
            covered = int(np.count_nonzero(
                climber & wall_mask & (difference > pixel_threshold)))
            sample["wall_overlay_on_climber_px"] = covered
            encoded_max = max(encoded_max, covered)
            encoded_total += covered
        decoded_frames += 1
    capture.release()
    return {
        "decoded_frames": decoded_frames, "sampled_frames": len(samples),
        "measurement_scope": "sampled_frames", "pixel_difference_threshold": pixel_threshold,
        "wall_overlay_on_climber_px": encoded_total,
        "max_wall_overlay_on_climber_px": encoded_max,
    }


def evaluate_occlusion_gate(encoded, constructed_frames, expected_frames, construction_max,
                            max_hud, max_wall_on_climber_px=0, max_hud_on_climber_px=0,
                            hud_complete=True):
    decoded_frames = encoded["decoded_frames"]
    decode_complete = (decoded_frames == constructed_frames
                       and (expected_frames <= 0 or constructed_frames == expected_frames))
    passed = (decode_complete and construction_max <= max_wall_on_climber_px
              and encoded["max_wall_overlay_on_climber_px"] <= max_wall_on_climber_px
              and hud_complete and max_hud <= max_hud_on_climber_px)
    return decode_complete, passed


# ----------------------------------------------------------------------------- crux foreground matting
def crux_output_args(n_fin, fps):
    return [
        "-c:v", "libx264", "-profile:v", "high", "-crf", "1",
        "-preset", "fast", "-pix_fmt", "yuv420p",
        "-c:a", "copy", "-movflags", "+faststart",
        "-frames:v", str(n_fin), "-t", f"{n_fin / fps:.8f}",
    ]


def _read_crux_data(seg_dir: Path) -> dict:
    data_js = seg_dir / "data.js"
    if not data_js.is_file():
        return {}
    text = data_js.read_text(encoding="utf-8").strip()
    prefix = "window.__EXPL = "
    if text.startswith(prefix):
        text = text[len(prefix):].rstrip(";")
    try:
        return json.loads(text)
    except ValueError:
        return {}


def _read_crux_cam_dx(seg_dir: Path) -> list[float] | None:
    """Read optional boulder.cam_dx from data.js so tracked crux segments warp in exact lockstep."""
    b = _read_crux_data(seg_dir).get("boulder") or {}
    dx = b.get("cam_dx")
    return [float(v) for v in dx] if isinstance(dx, list) and dx else None


def _crux_hud_windows(document: dict, duration: float, fps: float, frame_count: int):
    boulder = document.get("boulder") if isinstance(document, dict) else None
    if not isinstance(boulder, dict) or not boulder:
        return [], "data.js 缺少 boulder HUD 数据"
    required = ("layout", "cards", "contacts", "arrows", "speed_pill")
    missing = [key for key in required if key not in boulder]
    if missing:
        return [], "boulder HUD 数据缺少：" + ", ".join(missing)
    windows = []

    def add(clip_id, t0, t1, rect):
        windows.append({
            "clip_id": clip_id, "t0": max(0.0, float(t0)), "t1": min(duration, float(t1)),
            "rect": [float(value) for value in rect], "frames_with_overlap": 0,
            "total_hud_on_climber_px": 0, "max_hud_on_climber_px": 0, "max_frame": None,
        })

    try:
        layout = boulder["layout"]
        if not isinstance(layout, dict):
            raise TypeError("layout 不是对象")
        top = float(document.get("top_offset") or 0)
        margin = float(layout.get("margin_x", 48))
        row_y = top + float(layout.get("row_y", 0))
        row_h = float(layout.get("row_h", 48))
        support_w = float(layout.get("support_pill_w", 190))
        add("support", 0.0, duration,
            (margin, row_y, margin + support_w, row_y + row_h))
        if boulder["speed_pill"] is True:
            speed_w = float(layout.get("speed_pill_w", 360)) + 40.0
            add("speed", 0.0, duration,
                (W - margin - speed_w, row_y, W - margin, row_y + row_h))

        card_y = top + float(layout.get("card_y", 44))
        card_h = float(layout.get("card_h", 0))
        for index, card in enumerate(boulder["cards"]):
            add("card:%s" % card.get("role", index), float(card["t0"]) - 0.15,
                float(card["t1"]) + 0.45,
                (margin, card_y - 8.0, margin + float(card["w"]),
                 card_y + card_h + 14.0))
        principle = boulder.get("principle")
        if principle:
            principle_y = top + float(principle["y"])
            add("principle", principle["t0"], duration,
                (principle["x"], principle_y,
                 float(principle["x"]) + float(principle["w"]),
                 principle_y + float(principle["h"]) + 16.0))

        for arrow in boulder["arrows"]:
            if not arrow.get("label") or "home" not in arrow:
                continue
            visible = arrow.get("vis")
            if isinstance(visible, list) and len(visible) == 2:
                frames = range(max(0, int(visible[0])), min(frame_count - 1, int(visible[1])) + 1)
            else:
                f0 = int(arrow["f0"])
                frames = [f0 + offset for offset, points in enumerate(arrow["s"])
                          if points and 0 <= f0 + offset < frame_count]
            runs = []
            for frame in frames:
                position = arrow["home"]
                moved = False
                for move in arrow.get("moves") or []:
                    if int(move[0]) <= frame <= int(move[1]):
                        position = [move[2], move[3]]
                        moved = True
                        break
                key = (tuple(position), moved)
                if runs and runs[-1][2] == key and runs[-1][1] == frame - 1:
                    runs[-1][1] = frame
                else:
                    runs.append([frame, frame, key])
            width, height = float(arrow["label_w"]), float(arrow["label_h"])
            for index, (first, last, (position, moved)) in enumerate(runs):
                cx, cy = float(position[0]), float(position[1])
                kind = "move" if moved else "home"
                add("arrow_label:%s:%s:%d" % (arrow.get("id"), kind, index),
                    first / fps, (last + 1) / fps,
                    (cx - width / 2, cy - height / 2, cx + width / 2, cy + height / 2))
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        return [], "boulder HUD 数据无法解析：%s" % exc
    return [window for window in windows if window["t1"] > window["t0"]], None


def _warp_crux_frame(raw_bgr, left: float, top: float, w_css: float, h_css: float, dx: float = 0.0):
    import cv2
    import numpy as np
    sh, sw = raw_bgr.shape[:2]
    mat = np.array([
        [w_css / sw, 0.0, left + dx],
        [0.0, h_css / sh, top],
    ], dtype=np.float32)
    return cv2.warpAffine(raw_bgr, mat, (W, H), flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=(10, 12, 16))


def crux_cache_identity(seg_dir: Path, wall_frame: Path, seg_weights: Path) -> str:
    inputs = {"retimed": seg_dir / "retimed.mp4", "wall": wall_frame, "weights": seg_weights,
              "index": seg_dir / "index.html", "data": seg_dir / "data.js",
              "draft_meta": seg_dir / "meta.draft.json"}
    for name in ("narration_track.wav", "gsap.min.js"):
        path = seg_dir / name
        if path.is_file():
            inputs[name] = path
    audit_path = seg_dir / "occlusion_audit.json"
    rendered = None
    if audit_path.is_file():
        try:
            rendered = json.loads(audit_path.read_text(encoding="utf-8")).get("rendered_sha256")
        except ValueError:
            pass
    return stage_cache.fingerprint(
        inputs, {"rendered_sha256": rendered},
        {"guard": __file__, "cache": stage_cache.__file__})


def cached_crux_guard(seg_dir: Path, identity: str):
    if stage_cache.load_valid(seg_dir / "guard.cache.json", identity) is None:
        return None
    try:
        meta = json.loads((seg_dir / "meta.json").read_text(encoding="utf-8"))
        audit = json.loads((seg_dir / "occlusion_audit.json").read_text(encoding="utf-8"))
        video = meta["video"]
        decode = audit["decode"]
        construction = audit["construction"]
        encoded = audit["encoded"]
        if (meta.get("schema") != "climbing_explain_segment_v1"
                or meta.get("crux_id") != seg_dir.name
                or meta.get("n_frames") != audit.get("frames")
                or video.get("path") != "final.mp4"
                or (video.get("width"), video.get("height")) != (W, H)
                or not math.isclose(float(video["duration"]), decode["frames"] / decode["fps"],
                                    rel_tol=0.0, abs_tol=0.05)
                or meta.get("style") == "boulder" and not meta.get("screen_reserved")
                or audit.get("schema") != "climbing_occlusion_audit_v1"
                or audit.get("passed") is not True or audit.get("mode") != "crux"
                or audit.get("segment") != seg_dir.name
                or decode.get("complete") is not True
                or decode.get("frames") != audit.get("frames")
                or construction.get("frames") != audit.get("frames")
                or encoded.get("decoded_frames") != audit.get("frames")
                or construction.get("hud_status") != "measured"
                or construction.get("hud_missing_reason") is not None
                or not construction.get("hud_windows")
                or construction.get("max_hud_on_climber_px") != 0
                or encoded.get("max_wall_overlay_on_climber_px") != 0
                or not audit.get("samples")
                or audit.get("video_sha256") != sha256_file(seg_dir / "final.mp4")
                or video.get("sha256") != audit.get("video_sha256")):
            return None
        return dict(audit, reused=True)
    except (OSError, ValueError, TypeError, KeyError):
        return None


def occlude_crux_segment(seg_dir: Path, wall_frame: Path, seg_weights: Path,
                         ffprobe: str = "ffprobe", device="0") -> dict:
    """Restore 30fps climber foreground from retimed.mp4 strictly ON TOP of final.mp4 wall overlays,
    supporting both locked-off static and tracked (boulder.cam_dx) crux segments."""
    import cv2
    import numpy as np

    seg_dir = Path(seg_dir)
    html = (seg_dir / "index.html").read_text(encoding="utf-8")
    m = re.search(
        r'style="left:\s*([-\d.]+)px;\s*top:\s*([-\d.]+)px;\s*width:\s*([-\d.]+)px;\s*height:\s*([-\d.]+)px"',
        html,
    )
    if not m:
        raise SystemExit(f"climber_occlusion: cannot parse #film CSS box in {seg_dir / 'index.html'}")
    left, top, w_css, h_css = [float(g) for g in m.groups()]
    draft_meta = json.loads((seg_dir / "meta.draft.json").read_text(encoding="utf-8"))
    cx0, cy0, cx1, cy1 = [int(v) for v in draft_meta["crop_source_px"]]
    cam_dx = _read_crux_cam_dx(seg_dir)

    wall_bgr = cv2.imread(str(wall_frame))
    if wall_bgr is None:
        raise SystemExit(f"climber_occlusion: cannot read wall frame {wall_frame}")
    clean_crop = wall_bgr[cy0:cy1, cx0:cx1]
    static_bg = _warp_crux_frame(clean_crop, left, top, w_css, h_css, 0.0) if not cam_dx else None

    matte = ClimberMatteExtractor(seg_weights, device=device)
    cap_ret = cv2.VideoCapture(str(seg_dir / "retimed.mp4"))
    cap_fin = cv2.VideoCapture(str(seg_dir / "final.mp4"))
    fps = cap_fin.get(cv2.CAP_PROP_FPS) or 30.0
    n_fin = int(cap_fin.get(cv2.CAP_PROP_FRAME_COUNT))

    tmp_out = seg_dir / "_tmp_final_occ.mp4"
    temp_snapshots = Path(tempfile.mkdtemp(prefix=".crux-occlusion-", dir=seg_dir))
    sample_indices = {0, max(0, n_fin // 2), max(0, n_fin - 1)}
    samples = []
    construction_max = 0
    construction_total = 0
    hud_stats, hud_missing_reason = _crux_hud_windows(
        _read_crux_data(seg_dir), n_fin / fps if n_fin > 0 else 1e12, fps, n_fin)
    rendered_sha256 = sha256_file(seg_dir / "final.mp4")
    ff_cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", f"{fps:.6f}", "-i", "pipe:0",
        "-i", str(seg_dir / "final.mp4"),
        "-map", "0:v:0", "-map", "1:a:0?",
        *crux_output_args(n_fin, fps),
        str(tmp_out),
    ]
    proc = subprocess.Popen(ff_cmd, stdin=subprocess.PIPE)

    idx, last_ret = 0, None
    while True:
        ok_f, fin = cap_fin.read()
        if not ok_f:
            break
        ok_r, ret = cap_ret.read()
        if ok_r:
            last_ret = ret
        elif last_ret is None:
            last_ret = fin
        dx = cam_dx[idx] if (cam_dx and idx < len(cam_dx)) else 0.0
        ret_w = _warp_crux_frame(last_ret, left, top, w_css, h_css, dx)
        bg = static_bg if static_bg is not None else _warp_crux_frame(clean_crop, left, top, w_css, h_css, dx)
        alpha_c = matte.extract_alpha(ret_w, bg)
        climber_mask = alpha_c > 0.5
        for window in hud_stats:
            if not window["t0"] <= idx / fps < window["t1"]:
                continue
            overlap = rect_overlap_mask(climber_mask, window["rect"])
            window["total_hud_on_climber_px"] += overlap
            if overlap:
                window["frames_with_overlap"] += 1
            if overlap > window["max_hud_on_climber_px"]:
                window["max_hud_on_climber_px"] = overlap
                window["max_frame"] = idx
        a3 = alpha_c[:, :, None]
        comp = fin.astype(np.float32) * (1.0 - a3) + ret_w.astype(np.float32) * a3
        constructed = np.clip(comp, 0, 255).astype(np.uint8)
        wall_mask = np.max(np.abs(
            fin.astype(np.int16) - ret_w.astype(np.int16)), axis=2) > 12
        changed = np.max(np.abs(
            constructed.astype(np.int16) - ret_w.astype(np.int16)), axis=2) > 1
        covered = int(np.count_nonzero((alpha_c >= 0.99) & wall_mask & changed))
        construction_max = max(construction_max, covered)
        construction_total += covered
        if idx in sample_indices:
            stem = f"frame_{idx:06d}"
            cv2.imwrite(str(temp_snapshots / (stem + ".source.png")), ret_w)
            cv2.imwrite(str(temp_snapshots / (stem + ".constructed.png")), constructed)
            cv2.imwrite(str(temp_snapshots / (stem + ".climber.png")),
                        (alpha_c >= 0.99).astype(np.uint8) * 255)
            cv2.imwrite(str(temp_snapshots / (stem + ".wall.png")), wall_mask.astype(np.uint8) * 255)
            samples.append({"frame": idx, "t": idx / fps, "stem": stem})
        proc.stdin.write(constructed.tobytes())
        idx += 1

    cap_ret.release()
    cap_fin.release()
    proc.stdin.close()
    if proc.wait() != 0:
        raise SystemExit("climber_occlusion: ffmpeg mux failed")

    encoded = measure_encoded_samples(tmp_out, samples, temp_snapshots, 24)
    decoded_frames = encoded["decoded_frames"]
    snapshot_root = seg_dir / "occlusion_snapshots"
    if snapshot_root.exists():
        shutil.rmtree(snapshot_root)
    shutil.copytree(temp_snapshots, snapshot_root)
    public_samples = []
    for sample in samples:
        stem = sample["stem"]
        public_samples.append({
            "frame": sample["frame"], "t": sample["t"],
            "source_path": str((snapshot_root / (stem + ".source.png")).resolve()),
            "constructed_path": str((snapshot_root / (stem + ".constructed.png")).resolve()),
            "encoded_path": str((snapshot_root / (stem + ".encoded.png")).resolve()),
            "climber_mask_path": str((snapshot_root / (stem + ".climber.png")).resolve()),
            "wall_mask_path": str((snapshot_root / (stem + ".wall.png")).resolve()),
            "wall_overlay_on_climber_px": sample.get("wall_overlay_on_climber_px"),
        })
    shutil.rmtree(temp_snapshots, ignore_errors=True)

    final_mp4 = seg_dir / "final.mp4"
    media = probe_video_meta(tmp_out, ffprobe=ffprobe)
    if hud_missing_reason is None and not hud_stats:
        hud_missing_reason = "boulder HUD 未产生可测量窗口"
    public_hud_windows = list(hud_stats)
    max_hud = max((window["max_hud_on_climber_px"] for window in hud_stats), default=0)
    decode_complete, passed = evaluate_occlusion_gate(
        encoded, idx, n_fin, construction_max, max_hud,
        hud_complete=hud_missing_reason is None)
    if passed:
        tmp_out.replace(final_mp4)
        meta_path = seg_dir / "meta.json"
        if meta_path.is_file():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["video"] = {
                "path": "final.mp4", "sha256": media["sha256"],
                "duration": media["duration"], "width": media["width"],
                "height": media["height"], "fps": media["fps"],
            }
            meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    else:
        tmp_out.unlink(missing_ok=True)

    audit = {
        "schema": "climbing_occlusion_audit_v1",
        "mode": "crux",
        "passed": passed,
        "segment": seg_dir.name,
        "camera_mode": "track" if cam_dx else "static",
        "frames": idx,
        "source_sha256": sha256_file(seg_dir / "retimed.mp4"),
        "rendered_sha256": rendered_sha256,
        "wall_overlay_on_climber_px": encoded["max_wall_overlay_on_climber_px"],
        "method": "30fps_yolo_seg_retina_plus_clean_plate_lab_matte",
        "runtime": matte.runtime,
        "video_sha256": media["sha256"],
        "construction": {
            "frames": idx,
            "wall_overlay_on_climber_px": construction_total,
            "max_wall_overlay_on_climber_px": construction_max,
            "hud_status": "measured" if hud_missing_reason is None else "unknown",
            "hud_missing_reason": hud_missing_reason,
            "hud_windows": public_hud_windows,
            "max_hud_on_climber_px": max_hud,
        },
        "encoded": encoded,
        "decode": {
            "expected_frames": idx, "frames": decoded_frames,
            "width": W, "height": H, "fps": fps,
            "complete": decode_complete,
        },
        "samples": public_samples,
    }
    (seg_dir / "occlusion_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if passed:
        stage_cache.write(seg_dir / "guard.cache.json",
                          crux_cache_identity(seg_dir, wall_frame, seg_weights),
                          [seg_dir / "final.mp4", seg_dir / "meta.json", seg_dir / "occlusion_audit.json"])
    return audit


def _read_layer(descriptor, label):
    import cv2
    import numpy as np

    if not isinstance(descriptor, dict):
        raise SystemExit(f"climber_occlusion: {label} must be an image descriptor")
    path = Path(descriptor.get("path", ""))
    if not path.is_file():
        raise SystemExit(f"climber_occlusion: {label} not found: {path}")
    if descriptor.get("sha256") != sha256_file(path):
        raise SystemExit(f"climber_occlusion: {label} sha256 mismatch: {path}")
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if image is None:
        raise SystemExit(f"climber_occlusion: cannot decode {label}: {path}")
    if image.ndim != 3 or image.shape[2] not in (3, 4):
        raise SystemExit(f"climber_occlusion: {label} must be RGB/RGBA: {path}")
    if image.shape[2] == 3:
        image = np.dstack([image, np.full(image.shape[:2], 255, dtype=np.uint8)])
    if [image.shape[1], image.shape[0]] != [descriptor.get("width"), descriptor.get("height")]:
        raise SystemExit(f"climber_occlusion: {label} dimensions disagree with descriptor: {path}")
    return image


def _publish_snapshots(temp_snapshots, output):
    destination = output / "snapshots"
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(temp_snapshots, destination)


def occlude_main_video(video_path: Path, overlay_plan_path: Path, wall_frame: Path,
                       seg_weights: Path, output: Path, ffmpeg: str = "ffmpeg",
                       ffprobe: str = "ffprobe", pixel_threshold: int = 24,
                       max_wall_on_climber_px: int = 0, max_hud_on_climber_px: int = 0,
                       device="0") -> dict:
    import cv2
    import numpy as np

    video_path = Path(video_path).resolve()
    overlay_plan_path = Path(overlay_plan_path).resolve()
    output = Path(output).resolve()
    if not video_path.is_file():
        raise SystemExit(f"climber_occlusion: source video not found: {video_path}")
    wall_bgr = cv2.imread(str(wall_frame), cv2.IMREAD_COLOR)
    if wall_bgr is None:
        raise SystemExit(f"climber_occlusion: cannot read wall frame {wall_frame}")
    plan = json.loads(overlay_plan_path.read_text(encoding="utf-8"))
    clips = plan.get("clips")
    if not isinstance(clips, list):
        raise SystemExit("climber_occlusion: overlay_plan.clips must be an array")
    for clip in clips:
        if "wall_image" not in clip or "hud_image" not in clip:
            raise SystemExit(
                "climber_occlusion: main requires wall_image + hud_image; regenerate legacy image plans with annotate.py")

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise SystemExit(f"climber_occlusion: cannot decode source video {video_path}")
    fps = float(cap.get(cv2.CAP_PROP_FPS))
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    expected_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if fps <= 0 or width <= 0 or height <= 0 or width % 2 or height % 2:
        cap.release()
        raise SystemExit("climber_occlusion: source must have positive fps and even encoded dimensions")
    duration = expected_frames / fps if expected_frames > 0 else float("inf")
    clean_bg = cv2.resize(wall_bgr, (width, height), interpolation=cv2.INTER_AREA)
    loaded = []
    for clip in clips:
        t0, t1 = float(clip["t0"]), float(clip["t1"])
        if t0 < 0 or t1 <= t0 or t0 >= duration or t1 > duration + 1.0 / fps:
            cap.release()
            raise SystemExit(f"climber_occlusion: overlay window outside source: {clip.get('id')}")
        wall = _read_layer(clip["wall_image"], f"{clip.get('id')}.wall_image")
        hud = _read_layer(clip["hud_image"], f"{clip.get('id')}.hud_image")
        hud = cv2.resize(hud, (width, height), interpolation=cv2.INTER_AREA)
        ys, xs = np.nonzero(hud[:, :, 3] > 12)
        hud_rect = ([int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
                    if len(xs) else [0, 0, 0, 0])
        loaded.append({
            "id": clip["id"], "t0": t0, "t1": t1, "hud_rect": hud_rect,
            "wall": cv2.resize(wall, (width, height), interpolation=cv2.INTER_AREA),
            "hud": hud,
        })
    sample_indices = {0, max(0, expected_frames // 2), max(0, expected_frames - 1)}
    for clip in loaded:
        sample_indices.add(min(expected_frames - 1, max(0, int(((clip["t0"] + clip["t1"]) / 2) * fps))))
    sample_indices.discard(-1)

    output.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix=".main-occlusion-", dir=output.parent))
    temp_main = temp / "main.mp4"
    temp_snapshots = temp / "snapshots"
    temp_snapshots.mkdir()
    matte = ClimberMatteExtractor(seg_weights, device=device)
    # Never -shortest here: the piped rawvideo stream defines the output length. Audio is
    # copied as-is and may end a few ms before the last frame; -shortest would drop that
    # frame and the completeness gate below would (correctly) refuse the derived film.
    command = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}",
        "-r", f"{fps:.6f}", "-i", "pipe:0", "-i", str(video_path),
        "-map", "0:v:0", "-map", "1:a:0?", "-c:v", "libx264", "-crf", "16",
        "-preset", "fast", "-pix_fmt", "yuv420p", "-c:a", "copy",
        "-movflags", "+faststart", str(temp_main),
    ]
    try:
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError:
        cap.release()
        shutil.rmtree(temp, ignore_errors=True)
        raise
    hud_stats = {clip["id"]: {
        "clip_id": clip["id"], "t0": clip["t0"], "t1": clip["t1"],
        "rect": clip["hud_rect"], "frames_with_overlap": 0,
        "total_hud_on_climber_px": 0, "max_hud_on_climber_px": 0,
        "max_frame": None,
    } for clip in loaded}
    construction_max = 0
    construction_total = 0
    samples = []
    index = 0
    inactive_passthrough_frames = 0
    try:
        while True:
            ok, source = cap.read()
            if not ok:
                break
            t = index / fps
            active = [clip for clip in loaded if clip["t0"] <= t < clip["t1"]]
            if not active and index not in sample_indices:
                proc.stdin.write(source.tobytes())
                index += 1
                inactive_passthrough_frames += 1
                continue
            alpha = matte.extract_alpha(source, clean_bg)
            climber_mask = alpha > 0.5
            composite = source.astype(np.float32)
            wall_union = np.zeros((height, width), dtype=np.uint8)
            for clip in active:
                wall = clip["wall"]
                wall_alpha = wall[:, :, 3].astype(np.float32) / 255.0
                wall_union = np.maximum(wall_union, wall[:, :, 3])
                effective = wall_alpha * (1.0 - alpha)
                e3 = effective[:, :, None]
                composite = wall[:, :, :3].astype(np.float32) * e3 + composite * (1.0 - e3)

                hud_alpha = clip["hud"][:, :, 3]
                overlap = int(np.count_nonzero(climber_mask & (hud_alpha > 12)))
                stat = hud_stats[clip["id"]]
                stat["total_hud_on_climber_px"] += overlap
                if overlap:
                    stat["frames_with_overlap"] += 1
                if overlap > stat["max_hud_on_climber_px"]:
                    stat["max_hud_on_climber_px"] = overlap
                    stat["max_frame"] = index

            constructed = np.clip(composite, 0, 255).astype(np.uint8)
            changed = np.max(np.abs(
                constructed.astype(np.int16) - source.astype(np.int16)), axis=2) > 1
            covered = int(np.count_nonzero((alpha >= 0.99) & (wall_union > 12) & changed))
            construction_max = max(construction_max, covered)
            construction_total += covered
            if index in sample_indices:
                stem = f"frame_{index:06d}"
                cv2.imwrite(str(temp_snapshots / (stem + ".source.png")), source)
                cv2.imwrite(str(temp_snapshots / (stem + ".constructed.png")), constructed)
                cv2.imwrite(str(temp_snapshots / (stem + ".climber.png")), (alpha >= 0.99).astype(np.uint8) * 255)
                cv2.imwrite(str(temp_snapshots / (stem + ".wall.png")), wall_union)
                samples.append({"frame": index, "t": t, "stem": stem})
            proc.stdin.write(constructed.tobytes())
            index += 1
    finally:
        cap.release()
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()
    encode_error = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    encode_return = proc.wait()
    if encode_return != 0:
        shutil.rmtree(temp, ignore_errors=True)
        raise SystemExit(f"climber_occlusion: ffmpeg main encode failed: {encode_error.strip()}")
    if index == 0:
        shutil.rmtree(temp, ignore_errors=True)
        raise SystemExit("climber_occlusion: source decoded zero frames")

    encoded = measure_encoded_samples(temp_main, samples, temp_snapshots, pixel_threshold)
    decoded_frames = encoded["decoded_frames"]
    max_hud = max((stat["max_hud_on_climber_px"] for stat in hud_stats.values()), default=0)
    decode_complete, passed = evaluate_occlusion_gate(
        encoded, index, expected_frames, construction_max, max_hud,
        max_wall_on_climber_px, max_hud_on_climber_px)
    video_sha256 = sha256_file(temp_main)
    public_samples = []
    for sample in samples:
        stem = sample["stem"]
        public_samples.append({
            "frame": sample["frame"], "t": sample["t"],
            "source_path": str((output / "snapshots" / (stem + ".source.png")).resolve()),
            "constructed_path": str((output / "snapshots" / (stem + ".constructed.png")).resolve()),
            "encoded_path": str((output / "snapshots" / (stem + ".encoded.png")).resolve()),
            "climber_mask_path": str((output / "snapshots" / (stem + ".climber.png")).resolve()),
            "wall_mask_path": str((output / "snapshots" / (stem + ".wall.png")).resolve()),
            "wall_overlay_on_climber_px": sample.get("wall_overlay_on_climber_px"),
        })
    matte.runtime["inactive_passthrough_frames"] = inactive_passthrough_frames
    audit = {
        "schema": "climbing_occlusion_audit_v1", "mode": "main", "passed": passed,
        "frames": index, "source_sha256": sha256_file(video_path),
        "derived_from": {"path": str(video_path), "sha256": sha256_file(video_path)},
        "derivative": {"path": str((output / "main.mp4").resolve()), "sha256": video_sha256},
        "wall_frame_sha256": sha256_file(Path(wall_frame)),
        "seg_weights_sha256": sha256_file(Path(seg_weights)),
        "video_sha256": video_sha256,
        "wall_overlay_on_climber_px": encoded["max_wall_overlay_on_climber_px"],
        "method": "source_fps_yolo_seg_retina_plus_clean_plate_lab_matte",
        "runtime": matte.runtime,
        "construction": {
            "frames": index,
            "wall_overlay_on_climber_px": construction_total,
            "max_wall_overlay_on_climber_px": construction_max,
            "hud_status": "measured",
            "hud_missing_reason": None,
            "hud_windows": list(hud_stats.values()),
            "max_hud_on_climber_px": max_hud,
        },
        "encoded": encoded,
        "decode": {
            "expected_frames": index, "frames": decoded_frames,
            "width": width, "height": height, "fps": fps,
            "complete": decode_complete,
        },
        "samples": public_samples,
    }
    output.mkdir(parents=True, exist_ok=True)
    _publish_snapshots(temp_snapshots, output)
    if passed:
        final_main = output / "main.mp4"
        os.replace(temp_main, final_main)
        media = probe_video_meta(final_main, ffprobe=ffprobe)
        (output / "media.json").write_text(
            json.dumps(media, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        output_plan = json.loads(overlay_plan_path.read_text(encoding="utf-8"))
        for clip in output_plan["clips"]:
            clip["image"] = dict(clip["hud_image"])
        (output / "overlay_plan.json").write_text(
            json.dumps(output_plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        for name in ("main.mp4", "media.json", "overlay_plan.json"):
            path = output / name
            if path.exists():
                path.unlink()
    (output / "occlusion_audit.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    shutil.rmtree(temp, ignore_errors=True)
    return audit


def resolve_seg_weights(flag: str | None) -> Path:
    val = flag or os.environ.get(ENV_SEG_WEIGHTS, "").strip()
    if not val:
        raise SystemExit(f"climber_occlusion: specify --seg-weights or set {ENV_SEG_WEIGHTS}")
    path = Path(val)
    if not path.is_file():
        raise SystemExit(f"climber_occlusion: segmentation weights not found: {path}")
    return path


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_crux = sub.add_parser("crux", help="对已渲染难点精讲段执行 30fps 攀岩者前景防遮挡并更新 meta.json")
    p_crux.add_argument("--segment", required=True, help="ready 段目录（segments/<crux_id>）")
    p_crux.add_argument("--wall-frame", required=True, help="固定机位空墙参考帧 PNG（GRIP 识点帧）")
    p_crux.add_argument("--seg-weights", default=None, help=f"YOLO-seg 权重路径（缺省读 {ENV_SEG_WEIGHTS}）")
    p_crux.add_argument("--ffprobe", default="ffprobe")
    p_crux.add_argument("--seg-device", default="0", help="分割设备，默认 CUDA 0；显式 cpu 才允许 CPU")
    p_crux.add_argument("--no-resume", action="store_true", help="忽略输入匹配的已通过 Guard 产物")

    p_main = sub.add_parser("main", help="烘焙主片墙面层并保留可编辑 HUD，输出派生媒体与实测遮挡审计")
    p_main.add_argument("--video", required=True, help="项目内本地源片")
    p_main.add_argument("--overlay-plan", required=True, help="含 wall_image/hud_image 的 overlay_plan.json")
    p_main.add_argument("--wall-frame", required=True, help="固定机位空墙参考帧 PNG")
    p_main.add_argument("--seg-weights", default=None, help=f"YOLO-seg 权重路径（缺省读 {ENV_SEG_WEIGHTS}）")
    p_main.add_argument("--output", required=True, help="派生主片输出目录")
    p_main.add_argument("--ffmpeg", default="ffmpeg")
    p_main.add_argument("--ffprobe", default="ffprobe")
    p_main.add_argument("--seg-device", default="0", help="分割设备，默认 CUDA 0；显式 cpu 才允许 CPU")
    p_main.add_argument("--pixel-threshold", type=int, default=24,
                        help="编码帧与源帧的最大通道差阈值，默认 24")
    p_main.add_argument("--max-wall-on-climber-px", type=int, default=0)
    p_main.add_argument("--max-hud-on-climber-px", type=int, default=0)

    args = ap.parse_args(argv)
    try:
        weights = resolve_seg_weights(args.seg_weights)
        if args.cmd == "main":
            audit = occlude_main_video(
                Path(args.video), Path(args.overlay_plan), Path(args.wall_frame), weights,
                Path(args.output), ffmpeg=args.ffmpeg, ffprobe=args.ffprobe,
                pixel_threshold=args.pixel_threshold,
                max_wall_on_climber_px=args.max_wall_on_climber_px,
                max_hud_on_climber_px=args.max_hud_on_climber_px,
                device=args.seg_device,
            )
        else:
            segment = Path(args.segment)
            identity = crux_cache_identity(segment, Path(args.wall_frame), weights)
            audit = None if args.no_resume else cached_crux_guard(segment, identity)
            if audit is None:
                audit = occlude_crux_segment(
                    segment, Path(args.wall_frame), weights, ffprobe=args.ffprobe,
                    device=args.seg_device)
    except SystemExit as exc:
        if isinstance(exc.code, str):
            print(exc.code, file=sys.stderr)
            return 2
        raise
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print("climber_occlusion: %s" % exc, file=sys.stderr)
        return 2
    print(json.dumps(audit, ensure_ascii=False))
    return 0 if audit["passed"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
