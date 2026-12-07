# -*- coding: utf-8 -*-
"""jianying_writer：时间线 JSON → 剪映草稿。

剪映草稿里的时间单位是微秒，一帧 = round(帧号 × 1_000_000 / fps)。
"""
import json
import tempfile
import unittest
from pathlib import Path

import _support  # noqa: F401  (把 scripts/ 放进 import 路径)
import jianying_writer

FPS = 30


def us(frame):
    return round(frame * 1_000_000 / FPS)


def clip(clip_id, file_id, start, end, src_in, src_out, **extra):
    return {"id": clip_id, "name": file_id, "file_id": file_id,
            "start": start, "end": end, "in": src_in, "out": src_out,
            "enabled": True, "volume": 1, "speed": 1.0,
            "transform": {"x": 0.0, "y": 0.0, "scale": 1.0}, **extra}


def timeline(files, tracks, texts=(), total=150):
    return {"fps": FPS, "width": 1080, "height": 1920,
            "duration_frames": total, "files": files, "video": tracks,
            "audio": [], "texts": list(texts)}


def video_file(path, frames=2700, w=2160, h=3840):
    return {"id": "v01", "path": str(path), "duration_frames": frames,
            "video": {"w": w, "h": h}}


class WriterTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.video = _support.make_file(self.root / "assets" / "source.mp4")
        # 与源技能一致：输出目录由调用方建好，writer 只写三份 JSON。
        self.out = self.root / "staging"
        self.out.mkdir()

    def write(self, tl, name="冒烟草稿"):
        return jianying_writer.write_jianying_draft(tl, name, self.out, self.out)

    def track(self, content, name):
        return next(t for t in content["tracks"] if t["name"] == name)

    def test_tracks_keep_timeline_order_and_cut_media_by_in_out(self):
        """零转码：媒体按绝对路径链接，裁剪只落在 source_timerange 的入出点上；
        轨序 = 时间线顺序（自底向上），字幕轨最后、在最上层。"""
        tl = timeline(
            [video_file(self.video)],
            [{"name": "footage", "enabled": True, "clips": [
                clip("s1", "v01", 0, 90, 30, 120, speed=2.0)]},
             {"name": "hud-chip", "enabled": True, "clips": [
                clip("chip_1", "card", 90, 150, 0, 60)]}])
        tl["files"].append({"id": "card", "path": str(self.root / "chip.png"),
                            "duration_frames": 60,
                            "video": {"w": 1080, "h": 1920, "still": True}})
        tl["texts"].append({"text": "挂脚要高", "start": 0, "end": 45,
                            "transform": {"x": 0.0, "y": 345.6}})
        draft = self.write(tl)
        content = draft["info"]

        self.assertEqual([(t["name"], t["type"]) for t in content["tracks"]],
                         [("footage", "video"), ("hud-chip", "video"),
                          ("Subtitles", "text")])
        first = self.track(content, "footage")["segments"][0]
        self.assertEqual(first["source_timerange"],
                         {"start": us(30), "duration": us(120) - us(30)})
        self.assertEqual(first["target_timerange"],
                         {"start": 0, "duration": us(90)})
        self.assertEqual([t["segments"][0]["render_index"]
                          for t in content["tracks"]], [0, 1, 2])

        material = next(m for m in content["materials"]["videos"]
                        if m["type"] == "video")
        self.assertEqual(material["path"], str(self.video))
        library = next(g for g in draft["meta"]["draft_materials"]
                       if g["type"] == 0)["value"]
        self.assertIn(str(self.video),
                      [item["file_Path"] for item in library])
        speeds = {s["id"]: s["speed"]
                  for s in content["materials"]["speeds"]}
        self.assertEqual([speeds[ref] for ref in first["extra_material_refs"]],
                         [2.0])
        self.assertEqual(first["speed"], 2.0)

    def test_still_image_is_a_photo_with_a_target_length_source_range(self):
        tl = timeline(
            [{"id": "card", "path": str(self.root / "title.png"),
              "duration_frames": 60, "video": {"w": 1080, "h": 1920,
                                               "still": True}}],
            [{"name": "footage", "enabled": True, "clips": [
                clip("title", "card", 0, 78, 0, 60, volume=0)]}])
        _support.make_file(self.root / "title.png")
        content = self.write(tl)["info"]

        segment = self.track(content, "footage")["segments"][0]
        self.assertEqual(segment["source_timerange"],
                         {"start": 0, "duration": us(78)})
        self.assertEqual(segment["volume"], 0)
        material = next(m for m in content["materials"]["videos"]
                        if m["id"] == segment["material_id"])
        self.assertEqual(material["type"], "photo")

    def test_captions_become_native_subtitles_on_the_requested_line(self):
        """字幕进原生文本轨，文案可逐条编辑；纵向位置 = -0.8 + 像素偏移 / 半画布高。"""
        tl = timeline([video_file(self.video)], [], texts=[
            {"text": "挂脚要高", "start": 10, "end": 55,
             "transform": {"x": 0.0, "y": 345.6}},
            {"text": "  ", "start": 0, "end": 5, "transform": {"x": 0, "y": 0}},
        ])
        content = self.write(tl)["info"]
        segments = self.track(content, "Subtitles")["segments"]

        self.assertEqual(len(segments), 1)   # 空白文案不成段
        self.assertEqual(segments[0]["target_timerange"],
                         {"start": us(10), "duration": us(55) - us(10)})
        self.assertAlmostEqual(segments[0]["clip"]["transform"]["y"],
                               -0.8 + 345.6 / 960, places=6)
        material = next(m for m in content["materials"]["texts"]
                        if m["id"] == segments[0]["material_id"])
        self.assertEqual(json.loads(material["content"])["text"], "挂脚要高")

    def test_alpha_keyframes_never_reach_the_draft(self):
        """alpha 通道的变化不写成关键帧（实机证据：KFTypeAlpha 让不透明视频段
        整段黑场）；位置变化照常成关键帧。"""
        moving = clip("s1", "v01", 0, 90, 0, 90, keyframes=[
            {"frame": 0, "transform": {"x": 0.0, "y": 0.0, "scale": 1.0,
                                       "rotation": 0.0, "alpha": 0.0}},
            {"frame": 90, "transform": {"x": 120.0, "y": 0.0, "scale": 1.0,
                                        "rotation": 0.0, "alpha": 1.0}}])
        content = self.write(timeline([video_file(self.video)], [
            {"name": "footage", "enabled": True, "clips": [moving]}]))["info"]

        groups = self.track(content, "footage")["segments"][0]["common_keyframes"]
        types = sorted(group["property_type"] for group in groups)
        self.assertEqual(types, ["KFTypePositionX"])
        values = [frame["values"][0]
                  for frame in groups[0]["keyframe_list"]]
        self.assertEqual(values[0], 0.0)
        self.assertAlmostEqual(values[1], 120.0 / 540, places=6)

    def test_subtitle_box_and_wrap_stay_inside_the_canvas(self):
        """1080 宽的竖屏画布上，字幕底框与折行宽度不超过画布。"""
        text = "这一条字幕特别长，用来验证底框不会超出竖屏画布的宽度限制" * 2
        tl = timeline([video_file(self.video)], [], texts=[
            {"text": text, "start": 0, "end": 60,
             "transform": {"x": 0.0, "y": 345.6}}])
        content = self.write(tl)["info"]
        material = content["materials"]["texts"][0]

        self.assertLessEqual(material["background_width"], 1.0)
        self.assertLessEqual(material["line_max_width"], 1.0)
        self.assertGreater(material["background_width"], 0.5)


if __name__ == "__main__":
    unittest.main()
