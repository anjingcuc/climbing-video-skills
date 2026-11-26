# -*- coding: utf-8 -*-
"""qa_strip.py — annotated frame strip for contact/hold QA (G2 抽帧核对).

Draws GRIP route hold boxes (cyan), confirmed contacts (green ring at the
limb endpoint), inferred anchors (red dashed), the CoM (green dot) and the
skeleton, cropped around the climber; one row per time list.

Usage:
  python qa_strip.py analysis_route.json route.json <video> --times 118.5,121.5 --out strip.jpg
"""
import argparse
import json

import cv2
import numpy as np

CT = {"lh": 9, "rh": 10, "lf": 15, "rf": 16}
BONES = ((5, 6), (5, 7), (7, 9), (6, 8), (8, 10), (5, 11), (6, 12),
         (11, 12), (11, 13), (13, 15), (12, 14), (14, 16))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("analysis")
    ap.add_argument("route")
    ap.add_argument("video")
    ap.add_argument("--times", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--crop-h", type=float, default=1500, help="crop height in source px")
    ap.add_argument("--tile-h", type=int, default=640)
    ap.add_argument("--anchors", default=None)
    a = ap.parse_args()
    an = json.loads(open(a.analysis, encoding="utf-8").read())
    rt = json.loads(open(a.route, encoding="utf-8").read())
    anchors = json.loads(open(a.anchors, encoding="utf-8").read()) if a.anchors else []
    F, fps = an["frames"], an["stats"]["fps"]
    holds = rt.get("candidate_holds", []) + rt.get("holds", [])
    cap = cv2.VideoCapture(a.video)
    tiles = []
    for t in [float(x) for x in a.times.split(",")]:
        f = F[int(round(t * fps))]
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(t * fps)))
        ok, fr = cap.read()
        if not ok:
            continue
        H, W = fr.shape[:2]
        K = f["kpts"]
        pts = np.array([p[:2] for p in K if p]) if K else np.zeros((1, 2))
        cx, cy = pts[:, 0].mean(), pts[:, 1].mean()
        ch = a.crop_h
        cw = ch * 0.75
        x0 = int(max(0, min(W - cw, cx - cw / 2)))
        y0 = int(max(0, min(H - ch, cy - ch / 2)))
        x1, y1 = int(min(W, x0 + cw)), int(min(H, y0 + ch))
        crop = fr[y0:y1, x0:x1].copy()
        s = a.tile_h / (y1 - y0)
        crop = cv2.resize(crop, (int((x1 - x0) * s), a.tile_h))

        def P(p):
            return (int((p[0] - x0) * s), int((p[1] - y0) * s))
        for h in holds:
            b = h["bbox"]
            p0, p1 = P((b[0], b[1])), P((b[2], b[3]))
            on = h.get("status") == "confirmed"
            cv2.rectangle(crop, p0, p1, (255, 200, 0) if on else (255, 160, 160), 1)
            cv2.putText(crop, str(h["id"]), (p0[0], p0[1] - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.4,
                        (255, 200, 0) if on else (200, 200, 200), 1)
        for an_ in anchors:
            if an_["t0"] - 0.5 <= t <= an_["t1"] + 0.5:
                c = P((an_["x"], an_["y"]))
                cv2.circle(crop, c, int(an_["r"] * s), (0, 0, 255), 1, lineType=cv2.LINE_AA)
                cv2.putText(crop, an_["id"], (c[0] + 6, c[1] - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 255), 1)
        for i, j in BONES:
            if K[i] and K[j]:
                cv2.line(crop, P(K[i]), P(K[j]), (255, 255, 0), 1, cv2.LINE_AA)
        for lim, j in CT.items():
            if not K[j]:
                continue
            stt = f["contact_evidence"].get(lim, {}).get("status")
            col = (0, 255, 0) if stt == "on" else ((0, 165, 255) if stt == "off" else (200, 200, 200))
            cv2.circle(crop, P(K[j]), 7, col, 2, cv2.LINE_AA)
            cv2.putText(crop, "%s:%s" % (lim, stt or "?"), (P(K[j])[0] + 8, P(K[j])[1] + 4),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.42, col, 1)
        if f.get("com"):
            cv2.circle(crop, P(f["com"]), 6, (0, 255, 0), -1)
        label = "t=%.1fs n=%d %s" % (t, f["n"], f.get("state", ""))
        cv2.rectangle(crop, (0, 0), (crop.shape[1], 22), (0, 0, 0), -1)
        cv2.putText(crop, label, (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1)
        tiles.append(crop)
    cap.release()
    H = max(t.shape[0] for t in tiles)
    tiles = [cv2.copyMakeBorder(t, 0, H - t.shape[0], 0, 0, cv2.BORDER_CONSTANT) for t in tiles]
    img = np.hstack(tiles)
    cv2.imwrite(a.out, img, [cv2.IMWRITE_JPEG_QUALITY, 88])
    print("wrote", a.out, img.shape)


if __name__ == "__main__":
    main()
