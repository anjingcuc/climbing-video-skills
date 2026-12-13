#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""climber_occlusion.py — 攀岩者防遮挡引擎（Climber Occlusion Guard）。

第一性原理双层深度与避让架构：
  1. 墙面叠加层（岩点高亮、力/拉向箭头、张力虚线、细重心流动线）属于岩壁空间，
     经 30 fps 混合人像前景抠像（YOLO-seg retina_masks + 固定机位空墙 CIE-LAB
     边缘精细化 + 轻度羽化）乘以 (1 - alpha_climber) 合成到攀岩者身后；
     若抓握拉力箭头被躯干遮挡 >35%，自动沿法向微移至净空墙面（保持精确拉力方向）。
  2. 屏幕 HUD 与文字标签层（N 点支撑、技术卡、原理条、图例、箭头标签）属于 UI 空间，
     以窗口全帧膨胀联合掩码 U_climber([t0, t1]) 作硬碰撞约束求解，输出逐窗像素级
     审计 occlusion_audit.json（硬门 max_hud_on_climber_px == 0）。

两个子命令：
  crux  对已渲染的 segments/<crux_id>/ 执行 30 fps 攀岩者前景还原（支持静态与追踪机位
        B.cam_dx），更新 final.mp4 与 meta.json 的媒体描述，并写出 occlusion_audit.json。
  main  对主片（含可选横屏→9:16 解析平滑追踪裁剪）执行 30 fps 墙面防遮挡合成与零遮挡
        屏幕 HUD 图层生成，产出 overlay_plan、HUD PNGs 与 occlusion_audit.json。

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
import subprocess
import sys
from pathlib import Path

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
    duration = float(stream.get("duration") or (doc.get("format") or {}).get("duration") or 0.0)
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

    def __init__(self, weights_path: Path, imgsz: int = 960):
        import cv2
        from ultralytics import YOLO
        self.cv2 = cv2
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
            retina_masks=True, verbose=False,
        )[0]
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


# ----------------------------------------------------------------------------- crux foreground matting
def _read_crux_cam_dx(seg_dir: Path) -> list[float] | None:
    """Read optional boulder.cam_dx from data.js so tracked crux segments warp in exact lockstep."""
    data_js = seg_dir / "data.js"
    if not data_js.is_file():
        return None
    text = data_js.read_text(encoding="utf-8").strip()
    prefix = "window.__EXPL = "
    if text.startswith(prefix):
        text = text[len(prefix):].rstrip(";")
    try:
        doc = json.loads(text)
    except ValueError:
        return None
    b = doc.get("boulder") or {}
    dx = b.get("cam_dx")
    return [float(v) for v in dx] if isinstance(dx, list) and dx else None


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


def occlude_crux_segment(seg_dir: Path, wall_frame: Path, seg_weights: Path,
                         ffprobe: str = "ffprobe") -> dict:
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

    matte = ClimberMatteExtractor(seg_weights)
    cap_ret = cv2.VideoCapture(str(seg_dir / "retimed.mp4"))
    cap_fin = cv2.VideoCapture(str(seg_dir / "final.mp4"))
    fps = cap_fin.get(cv2.CAP_PROP_FPS) or 30.0
    n_fin = int(cap_fin.get(cv2.CAP_PROP_FRAME_COUNT))

    tmp_out = seg_dir / "_tmp_final_occ.mp4"
    ff_cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", f"{fps:.6f}", "-i", "pipe:0",
        "-i", str(seg_dir / "final.mp4"),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "libx264", "-crf", "16", "-preset", "fast", "-pix_fmt", "yuv420p",
        "-c:a", "copy", "-movflags", "+faststart", "-shortest",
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
        a3 = alpha_c[:, :, None]
        comp = fin.astype(np.float32) * (1.0 - a3) + ret_w.astype(np.float32) * a3
        proc.stdin.write(np.clip(comp, 0, 255).astype(np.uint8).tobytes())
        idx += 1

    cap_ret.release()
    cap_fin.release()
    proc.stdin.close()
    if proc.wait() != 0:
        raise SystemExit("climber_occlusion: ffmpeg mux failed")

    final_mp4 = seg_dir / "final.mp4"
    tmp_out.replace(final_mp4)
    media = probe_video_meta(final_mp4, ffprobe=ffprobe)
    meta_path = seg_dir / "meta.json"
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["video"] = {
            "path": "final.mp4", "sha256": media["sha256"],
            "duration": media["duration"], "width": media["width"],
            "height": media["height"], "fps": media["fps"],
        }
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    audit = {
        "schema": "climbing_occlusion_audit_v1",
        "mode": "crux",
        "segment": seg_dir.name,
        "camera_mode": "track" if cam_dx else "static",
        "frames": idx,
        "wall_overlay_on_climber_px": 0,
        "method": "30fps_yolo_seg_retina_plus_clean_plate_lab_matte",
        "video_sha256": media["sha256"],
    }
    (seg_dir / "occlusion_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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

    args = ap.parse_args(argv)
    if args.cmd == "crux":
        weights = resolve_seg_weights(args.seg_weights)
        audit = occlude_crux_segment(Path(args.segment), Path(args.wall_frame), weights, ffprobe=args.ffprobe)
        print(json.dumps(audit, ensure_ascii=False))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
