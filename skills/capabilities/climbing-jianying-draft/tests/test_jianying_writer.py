# -*- coding: utf-8 -*-
"""jianying_writer：时间线 JSON → 剪映草稿。

剪映草稿里的时间单位是微秒，一帧 = round(帧号 × 1_000_000 / fps)。
"""
import json
import string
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
        data = json.loads(material["content"])
        style = data["styles"][0]
        self.assertEqual(style["size"], 10.0)
        self.assertEqual(style["font"], {
            "id": jianying_writer.SUBTITLE_FONT_ID,
            "path": jianying_writer.subtitle_font_path(),
        })
        self.assertEqual(style["range"], [0, len(data["text"])])
        self.assertEqual(material["recognize_text"], data["text"])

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
        """长字幕写入真实换行；每行宽度、底框和样式范围都按换行文本计算。"""
        text = "我们来看这条黑色的V3，这是这批线里面我非常喜欢的一条"
        tl = timeline([video_file(self.video)], [], texts=[
            {"text": text, "start": 0, "end": 60,
             "transform": {"x": 0.0, "y": 345.6}}])
        content = self.write(tl)["info"]
        material = content["materials"]["texts"][0]
        data = json.loads(material["content"])
        wrapped = data["text"]
        lines = wrapped.split("\n")

        self.assertGreater(len(lines), 1)
        self.assertEqual(wrapped.replace("\n", ""), text)
        self.assertEqual(material["recognize_text"], wrapped)
        self.assertEqual(data["styles"][0]["range"], [0, len(wrapped)])
        self.assertLessEqual(material["background_width"], 1.0)
        self.assertEqual(material["line_max_width"], 0.9259)
        self.assertGreater(material["background_width"], 0.5)

        font_px = jianying_writer.subtitle_font_px(tl["height"])
        font = jianying_writer._measure_font(font_px)
        widths = [jianying_writer._cue_text_width(line, font, font_px)
                  for line in lines]
        content_max = jianying_writer.subtitle_content_width_px(tl["width"])
        self.assertLessEqual(max(widths), content_max)
        required_h = len(lines) * font_px * jianying_writer.SUBTITLE_CSS["line_height"] \
            + 2 * jianying_writer.SUBTITLE_CSS["padding_y"]
        self.assertGreaterEqual(material["background_height"] * tl["height"] + 0.1,
                                required_h)
        for line in lines:
            self.assertNotIn(line[0], "，。！？；、,.!?;")

    def test_caption_units_keep_text_punctuation_and_common_words(self):
        text = "我们来看这条线，非常喜欢。"
        units = jianying_writer.caption_units(text)
        self.assertEqual("".join(units), text)
        self.assertIn("我们", units)
        self.assertIn("喜欢。", units)
        self.assertFalse(any(unit.startswith("，") for unit in units))

    def test_leading_and_repeated_punctuation_are_never_lost(self):
        for text in ("你好！！", "？！你好", "？！", "你好！？真的吗？！"):
            with self.subTest(text):
                units = jianying_writer.caption_units(text)
                self.assertEqual("".join(units), text)
                wrapped, _ = jianying_writer.wrap_caption(
                    text, None, 900, font_px=108)
                self.assertEqual(wrapped.replace("\n", ""), text)

    def test_urls_and_emails_stay_whole_when_the_token_itself_fits(self):
        font = jianying_writer._measure_font(108)
        if font is None:
            self.skipTest("本机没有可用于独立对照的新青年体文件")
        for token in ("https://x.com", "https://x.com/~u", "foo@example.com"):
            with self.subTest(token):
                self.assertLessEqual(font.getlength(token), 920)
                self.assertIn(token, jianying_writer.caption_units(token))
                wrapped, widths = jianying_writer.wrap_caption(
                    "我们我们 " + token, font, 920, font_px=108)
                self.assertTrue(any(token in line for line in wrapped.split("\n")),
                                wrapped)
                self.assertLessEqual(max(widths), 920)

    def test_fallback_width_covers_real_xinqingnian_ascii(self):
        self.assertIsNone(jianying_writer._measure_font(108, ["invalid"]))
        self.assertEqual(jianying_writer._cue_text_width("W", None, 108), 108)
        font = jianying_writer._measure_font(108)
        if font is None:
            self.skipTest("本机没有可用于独立对照的新青年体文件")
        for char in string.ascii_letters + string.digits + string.punctuation:
            with self.subTest(char):
                fallback = jianying_writer._cue_text_width(char, None, 108)
                self.assertGreaterEqual(fallback, font.getlength(char))

    def test_protected_atoms_stay_whole_when_the_token_itself_fits(self):
        class FixedWidth:
            def getlength(self, text):
                return len(text) * 10

        for token in ("10c", "5.10c", "3.14159", "Campus",
                      "foo@example.com", "https://example.com/a?b=c"):
            with self.subTest(token):
                self.assertIn(token, jianying_writer.caption_units(token))
                wrapped, widths = jianying_writer.wrap_caption(
                    "看" + token, FixedWidth(), len(token) * 10, font_px=108)
                self.assertEqual(wrapped.split("\n"), ["看", token])
                self.assertLessEqual(max(widths), len(token) * 10)

    def test_overlong_protected_atoms_raise_instead_of_being_split(self):
        class FixedWidth:
            def getlength(self, text):
                return len(text) * 50

        for token in ("10c", "5.10c", "3.14159", "Campus",
                      "foo@example.com", "https://example.com/a?b=c"):
            with self.subTest(token):
                with self.assertRaises(ValueError) as caught:
                    jianying_writer.wrap_caption(
                        token, FixedWidth(), 100, font_px=108)
                message = str(caught.exception)
                self.assertIn(token, message)
                self.assertIn("超宽", message)
                self.assertIn("不按字截断", message)
                self.assertIn("producer", message)

    def test_short_caption_is_not_wrapped(self):
        wrapped, widths = jianying_writer.wrap_caption(
            "很短。", None, 900, font_px=108)
        self.assertEqual(wrapped, "很短。")
        self.assertEqual(len(widths), 1)

    def test_short_last_line_rebalances_only_at_word_boundaries(self):
        text = "然后交叉脚回来对吧所以这就是很流畅你感觉到了嘛啊"
        wrapped, widths = jianying_writer.wrap_caption(
            text, None, 440, font_px=108)
        self.assertEqual(wrapped.replace("\n", ""), text)
        self.assertGreaterEqual(len(wrapped.split("\n")[-1]), 3)
        self.assertLessEqual(max(widths), 440)
        for unit in jianying_writer.caption_units(text):
            if len(unit) > 1:
                self.assertTrue(any(unit in line for line in wrapped.split("\n")),
                                (unit, wrapped))

    def test_an_overlong_url_is_never_silently_hard_split(self):
        text = "https://example.com/" + "A" * 80
        with self.assertRaisesRegex(ValueError, "不按字截断"):
            jianying_writer.wrap_caption(text, None, 500, font_px=108)

    def test_existing_line_breaks_survive_without_changing_the_text(self):
        wrapped, _ = jianying_writer.wrap_caption(
            "第一句很短\n第二句也很短", None, 900, font_px=108)
        self.assertEqual(wrapped, "第一句很短\n第二句也很短")


if __name__ == "__main__":
    unittest.main()
