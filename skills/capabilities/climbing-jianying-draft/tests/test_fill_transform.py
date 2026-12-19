# -*- coding: utf-8 -*-
"""横屏填充变换：横屏源在竖屏草稿里填满画布而不是留黑边（零转码，剪映里可改）。

plan 的源声明 fit=fill 时，装配把「放大到盖住画布 + 按锚点平移」写进片段的
scale 与 transform，审计按同一算式独立复算。期望值全部按纸面算式写成字面量，
不由装配代码推导：

  画布 1080×1920，源 3840×2160。
  contain 倍率 k = min(1080/3840, 1920/2160) = 0.28125，contain 后 1080×607.5。
  填充倍率 s = max(1080/1080, 1920/607.5) = 1920/607.5 = 3.1604938271604937。
  放大后 3413.33×1920：纵向恰好盖满，横向多出 3413.33 − 1080 = 2333.33 px。
  锚点 (ax, ay) 是源像素（图像坐标，y 向下）。片段的位移以它自己的中心为基准：
  锚点离源片中心多远，片段就往反方向挪多远，锚点才落在画布中心——
      画布像素位移 = ((源宽/2 − ax)·k·s, (源高/2 − ay)·k·s)   （纵向以图像坐标计）
  剪映的 transform 原点在画布中心、单位是半画布、y 向上为正，所以纵向取反：
      transform.x = (源宽/2 − ax)·k·s / 540，transform.y = −(源高/2 − ay)·k·s / 960
"""
import json
import tempfile
import unittest
from pathlib import Path

import _support

SRC_W, SRC_H = 3840, 2160
# 1920 / 607.5
FILL_SCALE = 3.1604938271604937
# 锚点 (960, 540)：在源片中心的左上。锚点离中心 (960, 540) 源像素，片段就往右下挪
# (960×0.28125×s, 540×0.28125×s) = (853.333, 480) 画布像素
# → transform.x = 853.333/540 = 1.5802469135802468，transform.y = −480/960 = −0.5
ANCHOR_LEFT_UPPER = (960, 540)
ANCHOR_LEFT_UPPER_TRANSFORM = {"x": 1.5802469135802468, "y": -0.5}


class FillTransformCliTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root, self.plan = _support.make_project(Path(self._tmp.name) / "project")
        self.plan_path = self.root / "draft" / "plan.json"
        self.staging = self.root / "draft" / "staging"

    def test_a_plan_without_fit_keeps_the_identity_transform_on_every_clip(self):
        """回归：不写 fit 的 plan（竖屏夹具）与改动前完全一致——每个片段仍是恒等变换，
        scale 1、位移 0、uniform_scale 1。fit 是纯增量字段。"""
        result = _support.run_cli("build_draft.py", "--plan", self.plan_path,
                                  "--out", self.staging)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        content = _support.read_json(self.staging / "draft_content.json")
        videos = [track for track in content["tracks"] if track["type"] == "video"]
        clips = [segment for track in videos for segment in track["segments"]]
        self.assertEqual(len(clips), 8 + 1 + 2)        # footage 8 + hud-base 1 + hud-fill 2
        for segment in clips:
            self.assertEqual(segment["clip"]["scale"], {"x": 1.0, "y": 1.0})
            self.assertEqual(segment["clip"]["transform"], {"x": 0.0, "y": 0.0})
            self.assertEqual(segment["uniform_scale"]["value"], 1.0)
        # uniform_scale.on 由进度条填充关键帧各自决定（test_build_draft.py 已覆盖），与 fit 无关

    def landscape(self, fit=None):
        """把源片 v01 换成 3840×2160 的横屏源（同一份假文件），可带 fit。"""
        source = self.plan["sources"][0]
        source["media"].update(width=SRC_W, height=SRC_H)
        if fit is not None:
            source["fit"] = fit
        _support.write_json(self.plan_path, self.plan)

    def build(self):
        return _support.run_cli("build_draft.py", "--plan", self.plan_path,
                                "--out", self.staging)

    def footage(self):
        """footage 轨上引用横屏源 v01 的片段 (scale, transform)。"""
        content = _support.read_json(self.staging / "draft_content.json")
        videos = {item["id"]: item for item in content["materials"]["videos"]}
        track = next(track for track in content["tracks"] if track["name"] == "footage")
        return [(segment["clip"]["scale"], segment["clip"]["transform"])
                for segment in track["segments"]
                if videos[segment["material_id"]]["path"].endswith("source.mp4")]

    def test_centre_anchor_fills_the_canvas_and_passes_the_audit(self):
        """横屏源 fill、锚在画面中心：放大到盖住画布高度，位移为 0；审计通过。"""
        self.landscape(fit={"mode": "fill", "anchor": [1920, 1080]})
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("audit: 通过", result.stdout)

        clips = self.footage()
        self.assertEqual(len(clips), 5)        # hook、main_theme、main_start、crux_replay、main_flow
        for scale, transform in clips:
            self.assertAlmostEqual(scale["x"], FILL_SCALE, places=6)
            self.assertAlmostEqual(scale["y"], FILL_SCALE, places=6)
            self.assertAlmostEqual(transform["x"], 0.0, places=6)
            self.assertAlmostEqual(transform["y"], 0.0, places=6)

        audit = _support.run_cli("audit_draft.py", self.staging, "--plan", self.plan_path)
        self.assertEqual(audit.returncode, 0, audit.stdout + audit.stderr)

    def test_off_centre_anchor_shifts_the_clip_so_the_anchor_sits_on_the_canvas_centre(self):
        """锚点在源片中心的左上：片段往右下挪，锚点落到画布中心；审计通过。"""
        anchor_x, anchor_y = ANCHOR_LEFT_UPPER
        self.landscape(fit={"mode": "fill", "anchor": [anchor_x, anchor_y]})
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        expected = ANCHOR_LEFT_UPPER_TRANSFORM
        for scale, transform in self.footage():
            self.assertAlmostEqual(scale["x"], FILL_SCALE, places=6)
            self.assertAlmostEqual(transform["x"], expected["x"], places=6)
            self.assertAlmostEqual(transform["y"], expected["y"], places=6)

        audit = _support.run_cli("audit_draft.py", self.staging, "--plan", self.plan_path)
        self.assertEqual(audit.returncode, 0, audit.stdout + audit.stderr)

    def test_fill_without_an_anchor_uses_the_frame_centre(self):
        """fit 只写 mode 不写 anchor：锚点取画面中心，位移为 0。"""
        self.landscape(fit={"mode": "fill"})
        self.assertEqual(self.build().returncode, 0)
        for _, transform in self.footage():
            self.assertAlmostEqual(transform["x"], 0.0, places=6)
            self.assertAlmostEqual(transform["y"], 0.0, places=6)

    def tampered_copy(self, label, mutate):
        """暂存草稿的副本，改坏 fill 片段的 scale 或 transform（两份 JSON 一起改）。"""
        target = Path(self._tmp.name) / "drafts" / label
        target.mkdir(parents=True)
        for name in ("draft_content.json", "draft_info.json", "draft_meta_info.json"):
            (target / name).write_bytes((self.staging / name).read_bytes())
        content = _support.read_json(target / "draft_content.json")
        mutate(content)
        for name in ("draft_content.json", "draft_info.json"):
            (target / name).write_text(
                json.dumps(content, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8")
        return target

    def test_audit_rejects_a_tampered_fill_scale_or_transform(self):
        """审计按同一算式独立复算 fill 片段的 scale 与 transform：改坏了就点名。"""
        self.landscape(fit={"mode": "fill", "anchor": list(ANCHOR_LEFT_UPPER)})
        self.assertEqual(self.build().returncode, 0)
        untouched = _support.run_cli("audit_draft.py", self.staging, "--plan", self.plan_path)
        self.assertEqual(untouched.returncode, 0, untouched.stdout)

        def footage_clip(content):
            videos = {item["id"]: item for item in content["materials"]["videos"]}
            track = next(track for track in content["tracks"]
                         if track["name"] == "footage")
            return next(segment for segment in track["segments"]
                        if videos[segment["material_id"]]["path"].endswith("source.mp4"))

        cases = (
            ("scale", lambda c: footage_clip(c)["clip"]["scale"].update(x=1.0, y=1.0), "scale"),
            ("scale_x", lambda c: footage_clip(c)["clip"]["scale"].update(x=1.5), "scale"),
            ("transform_x", lambda c: footage_clip(c)["clip"]["transform"].update(x=0.0), "transform"),
            ("transform_y", lambda c: footage_clip(c)["clip"]["transform"].update(y=0.3), "transform"),
            ("uniform", lambda c: footage_clip(c)["uniform_scale"].update(value=1.0), "uniform_scale"),
        )
        for label, mutate, needle in cases:
            with self.subTest(label):
                target = self.tampered_copy("tamper_" + label, mutate)
                audit = _support.run_cli("audit_draft.py", target, "--plan", self.plan_path)
                self.assertEqual(audit.returncode, 1, audit.stdout + audit.stderr)
                self.assertIn(needle, audit.stdout)
                self.assertIn("fill", audit.stdout)


if __name__ == "__main__":
    unittest.main()
