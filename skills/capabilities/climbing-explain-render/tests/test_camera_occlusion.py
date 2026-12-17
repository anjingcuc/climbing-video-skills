# -*- coding: utf-8 -*-
"""Unit tests for auto/tracking camera, principle-bar typography/avoidance, and Climber Occlusion Guard pure-math."""
import sys
import unittest
from pathlib import Path

import numpy as np

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import boulder_style  # noqa: E402
import climber_occlusion as co  # noqa: E402
import gen_explainer as ge  # noqa: E402


def _make_pose_frames(xs, y=1200.0):
    frames = []
    for i, x in enumerate(xs):
        kpts = [[x, y - 220, 0.9]] * 5 + [
            [x - 50, y - 120, 0.9], [x + 50, y - 120, 0.9],
            [x - 80, y - 40, 0.9], [x + 80, y - 40, 0.9],
            [x - 100, y + 20, 0.9], [x + 100, y + 20, 0.9],
            [x - 40, y + 60, 0.9], [x + 40, y + 60, 0.9],
            [x - 50, y + 180, 0.9], [x + 50, y + 180, 0.9],
            [x - 60, y + 300, 0.9], [x + 60, y + 300, 0.9],
        ]
        frames.append({"i": i, "t": i / 30.0, "kpts": kpts, "com": [x, y]})
    return frames


class CameraAndOcclusionTest(unittest.TestCase):
    def test_auto_camera_stays_static_for_compact_vertical_crux(self):
        xs = [1950.0 + 30.0 * (i / 60.0) for i in range(60)]
        frames = _make_pose_frames(xs, y=1000.0)
        rows = [(0, i / 30.0) for i in range(60)]
        ge.BONE_MED[0] = None
        ge.BODY_TORSO[0] = 220.0
        _cam, _scene, _crop, cam_dx, mode = ge.tracking_camera(
            frames, rows, [1800, 700, 2150, 1350], 220.0, 3840, 2160, mode="auto"
        )
        self.assertEqual(mode, "static")
        self.assertIsNone(cam_dx)

    def test_auto_camera_tracks_wide_horizontal_traverse_with_zero_black_edges(self):
        xs = [900.0 + 1400.0 * (i / 89.0) for i in range(90)]
        frames = _make_pose_frames(xs, y=1300.0)
        rows = [(0, i / 30.0) for i in range(90)]
        ge.BONE_MED[0] = None
        ge.BODY_TORSO[0] = 220.0
        (cx0, cy, wh), _scene, crop, cam_dx, mode = ge.tracking_camera(
            frames, rows, [750, 1000, 2500, 1850], 220.0, 3840, 2160, mode="auto"
        )
        self.assertEqual(mode, "track")
        self.assertIsNotNone(cam_dx)
        self.assertEqual(len(cam_dx), 90)
        # Camera must pan rightward (dx decreases as scene shifts left)
        self.assertGreater(cam_dx[0], cam_dx[-1] + 400.0)
        # Zero black side bars: transformed crop covers [0, 1080] on every frame
        k = ge.CANVAS_H / wh
        ax = ge.CANVAS_W * ge.ANCHOR_X
        fx = ax + (crop[0] - cx0) * k
        fw = (crop[2] - crop[0]) * k
        for dx in cam_dx:
            self.assertLessEqual(fx + dx, 1.0)
            self.assertGreaterEqual(fx + fw + dx, ge.CANVAS_W - 1.0)

    def test_zoom_card_uses_a_narrow_two_line_layout_for_close_ups(self):
        cues = [
            {"role": "zoom", "text": "脚到位 髋跟过去", "start": 0.0, "end": 1.0},
            {"role": "principle", "text": "重心跟上", "start": 1.1, "end": 2.0},
        ]
        beats = {"beats": {"zoom": {"label": "脚到位 髋跟过去", "sub": "第二只高脚连续接上"},
                           "principle": {"label": "重心跟上"}}}
        builder = boulder_style.Builder(
            [{"k": []}], cues, beats, {},
            {"short": "重心跟上", "citation": "《攀岩圣经》p.58"},
            None, 1.0, 96, 30, [], 30,
        )
        layout, cards = builder.layout()
        zoom = cards[0]
        self.assertLessEqual(zoom["w"], 360)
        self.assertGreater(len(zoom["title"]), 1)
        self.assertEqual(layout["card_h"], 260)
        self.assertEqual(builder.errors, [])

    def test_principle_bar_uses_principle_short_as_title_and_avoids_climber_head(self):
        # Climber sits high in top-center (y=320..620) during principle cue -> bar must move off head
        payload = []
        for fi in range(60):
            k = [[540.0, 340.0]] * 17
            k[5], k[6] = [460.0, 340.0], [620.0, 340.0]
            k[11], k[12] = [480.0, 560.0], [600.0, 560.0]
            k[15], k[16] = [460.0, 820.0], [620.0, 820.0]
            payload.append({
                "fi": fi, "t": fi / 30.0, "k": k, "com": [540.0, 480.0],
                "c": {l: {"s": "on", "h": 1} for l in ("lh", "rh", "lf", "rf")},
                "cam": [540.0, 960.0, 1920.0], "seg": 0,
            })
        cues = [{"role": "principle", "text": "高脚点用挂脚向内拉", "start": 0.2, "end": 1.8}]
        beats = {"beats": {"principle": {"label": "挂脚提髋省臂力", "sub": "核心原理"}}, "arrows": []}
        holds = {1: {"id": 1, "x": 540, "y": 500, "bbox": [500, 460, 580, 540],
                     "contour": [[500, 460], [580, 460], [580, 540], [500, 540]]}}
        principle = {"short": "高脚点用挂脚向内拉，提近重心省臂力", "citation": "《攀岩圣经》p.108、p.110"}
        frames_src = [{"contact_evidence": {l: {"status": "on", "hold_id": 1} for l in ("lh", "rh", "lf", "rf")}}
                      for _ in range(60)]
        B, audit = boulder_style.build(
            payload, cues, beats, holds, {}, [], principle, [0, 0, 1080, 1920],
            (1080, 1920), (0.5, 0.5), 1.0, 0, 30, frames_src, 30,
            reveal_hold_ids={1},
        )
        self.assertTrue(audit["ok"], audit["errors"])
        pr = B["principle"]
        # Core principle content is in big title t[], citation line carries "核心原理 ·"
        self.assertIn("高脚点用挂脚向内拉", "".join(pr["t"]))
        self.assertIn("核心原理", "".join(pr["c"]))
        self.assertIn("p.108", "".join(pr["c"]))
        # Moved down to bottom clear wall above subtitle band, off the climber's head!
        self.assertGreater(pr["y"], 1000)

    def test_clear_side_arrow_nudges_off_climber_while_preserving_direction(self):
        alpha = np.zeros((1920, 1080), dtype=np.float32)
        # Climber shoulder blocks y=400..470 across x=400..650
        alpha[400:470, 400:650] = 1.0
        p0, p1 = (420.0, 435.0), (580.0, 435.0)
        q0, q1 = co.clear_side_arrow_pts(p0, p1, alpha)
        # Direction vector preserved verbatim
        self.assertAlmostEqual(q1[0] - q0[0], p1[0] - p0[0], places=3)
        self.assertAlmostEqual(q1[1] - q0[1], p1[1] - p0[1], places=3)
        # Nudged out of occluded shoulder band
        self.assertEqual(alpha[int(round(q0[1])), int(round(q0[0]))], 0.0)
        self.assertEqual(alpha[int(round(q1[1])), int(round(q1[0]))], 0.0)

    def test_zero_overlap_legend_and_label_avoid_climber_mask(self):
        mask = np.zeros((1920, 1080), dtype=np.uint8)
        # Climber head occupies top-right default legend slot (560..1030, 320..440)
        mask[320:480, 520:980] = 1
        hud = [(44, 44, 456, 170), (540, 44, 1036, 170), (44, 176, 1036, 314)]
        ov, rect = co.choose_zero_overlap_slot(
            (470, 108), [(562, 322), (48, 322), (48, 1157)], mask, hud
        )
        self.assertEqual(ov, 0)
        self.assertEqual(rect[0], 48.0)

        ov_lbl, lbox = co.place_zero_overlap_box((650.0, 400.0), (240.0, 54.0), mask, hud)
        self.assertEqual(ov_lbl, 0)
        self.assertEqual(co.rect_overlap_mask(mask, lbox), 0)

    def test_crux_output_args_keep_high_profile_and_exact_frame_count(self):
        args = co.crux_output_args(586, 30.0)
        self.assertEqual(args[args.index("-profile:v") + 1], "high")
        self.assertEqual(args[args.index("-frames:v") + 1], "586")
        self.assertNotIn("-shortest", args)
        self.assertNotIn("High 4:4:4 Predictive", args)


if __name__ == "__main__":
    unittest.main()
