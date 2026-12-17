# -*- coding: utf-8 -*-
"""build_draft.py：章节计划 → 暂存草稿。

装配只信 plan：媒体描述里的时长就是它用的时长，不开打、不探测媒体
（测试里的「视频」是几字节假文件，照样装得出草稿）。
"""
import copy
import json
import tempfile
import unittest
from pathlib import Path

import _support

FPS = 30
ONE_FRAME_US = 1_000_000 // FPS


def us(seconds):
    return seconds * 1_000_000


class BuildDraftCliTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root, self.plan = _support.make_project(
            Path(self._tmp.name) / "project")
        self.plan_path = self.root / "draft" / "plan.json"
        self.staging = self.root / "draft" / "staging"

    def build(self, *extra):
        return _support.run_cli("build_draft.py", "--plan", self.plan_path,
                                "--out", self.staging, *extra)

    def save_plan(self):
        _support.write_json(self.plan_path, self.plan)

    def content(self):
        return _support.read_json(self.staging / "draft_content.json")

    def track(self, content, name):
        return next(item for item in content["tracks"] if item["name"] == name)

    def texts(self, content):
        """原生字幕轨：(文案, 起始微秒, 时长微秒, 纵向位置)。"""
        materials = {item["id"]: item
                     for item in content["materials"]["texts"]}
        segments = self.track(content, "Subtitles")["segments"]
        return [(json.loads(materials[segment["material_id"]]["content"])["text"],
                 segment["target_timerange"]["start"],
                 segment["target_timerange"]["duration"],
                 segment["clip"]["transform"]["y"])
                for segment in segments]

    def test_media_are_linked_by_absolute_path_and_cut_by_in_out(self):
        """零转码：媒体按绝对路径链接，裁剪只落在入出点上，暂存草稿里没有副本。"""
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        for name in ("draft_content.json", "draft_info.json",
                     "draft_meta_info.json"):
            self.assertTrue((self.staging / name).is_file(), name)
        self.assertFalse([path for path in self.staging.rglob("*.mp4")])

        content = self.content()
        footage = self.track(content, "footage")
        self.assertEqual(len(footage["segments"]), 8)
        hook = footage["segments"][0]
        self.assertEqual(hook["source_timerange"],
                         {"start": 55_000_000, "duration": 3_600_000})
        self.assertEqual(hook["target_timerange"],
                         {"start": 0, "duration": 3_600_000})
        source = self.root / "assets" / "source.mp4"
        self.assertEqual(
            [item["path"] for item in content["materials"]["videos"]
             if item["type"] == "video" and item["path"].endswith("source.mp4")],
            [str(source)])

    def test_segments_run_back_to_back_to_the_end_of_the_timeline(self):
        """时间线段首尾相接；out=null 的段用到媒体描述里的时长；
        倍速为 1 的段，源片上取多少帧，成片上就占多少帧（不差一帧黑场）。"""
        self.assertEqual(self.build().returncode, 0)
        footage = self.track(self.content(), "footage")["segments"]
        def frame_of(microseconds):
            return round(microseconds * FPS / 1_000_000)
        bounds = [(frame_of(segment["target_timerange"]["start"]),
                   frame_of(segment["target_timerange"]["start"]
                            + segment["target_timerange"]["duration"]))
                  for segment in footage]
        self.assertEqual(bounds, [(0, 108), (108, 186), (186, 871), (871, 1426),
                                  (1426, 1786), (1786, 1884), (1884, 2124),
                                  (2124, 3099)])
        self.assertEqual(self.content()["duration"], us(3099 / FPS))
        for segment in footage:
            self.assertEqual(
                frame_of(segment["source_timerange"]["duration"]),
                frame_of(segment["target_timerange"]["duration"]),
                segment["extra_material_refs"])
        # 28.38–46.85 落到帧上是 851–1406：源片上 555 帧，成片上也是 555 帧
        self.assertEqual(frame_of(footage[3]["source_timerange"]["start"]), 851)
        self.assertEqual(frame_of(footage[3]["target_timerange"]["duration"]), 555)

    def test_title_card_is_a_muted_still_and_speech_keeps_its_audio(self):
        self.assertEqual(self.build().returncode, 0)
        content = self.content()
        segments = self.track(content, "footage")["segments"]
        videos = {item["id"]: item for item in content["materials"]["videos"]}
        title = segments[1]
        self.assertEqual(videos[title["material_id"]]["type"], "photo")
        self.assertEqual(title["volume"], 0)
        self.assertEqual([segment["volume"] for segment in segments],
                         [1, 0, 1, 1, 1, 1, 1, 1])

    def test_captions_become_native_subtitles_in_film_time(self):
        """字幕进原生文本轨：源片本地时间映射到成片时间；源片口播在 72% 线，
        讲解段口播在 88% 线；钩子里预告的那一句，正片里再出现一次。"""
        self.assertEqual(self.build().returncode, 0)
        content = self.content()
        self.assertEqual(content["tracks"][-1]["name"], "Subtitles")

        texts = self.texts(content)
        self.assertEqual([text.replace("\n", "") for text, _, _, _ in texts], [
            "这一甩", "力量就流动起来了", "这条线其实没有大动态", "起步挂脚要高",
            "重心先压到左脚", "再反手去抓这个点", "回放这一下",
            "做得好的是重心压得低", "可以改进的是出手再果断一点",
            "这一甩", "力量就流动起来了", "站起来"])

        def assert_starts(text, seconds, line):
            for index, (label, start, _, y) in enumerate(texts):
                if index == text:
                    self.assertAlmostEqual(start, us(seconds), delta=ONE_FRAME_US)
                    self.assertAlmostEqual(y, line, places=5)
                    return label
            self.fail(texts)

        source_line = -0.8 + 345.6 / 960
        explain_line = -0.8 + 38.4 / 960
        self.assertEqual(assert_starts(0, 0.10, source_line), "这一甩")
        assert_starts(2, 186 / FPS + 5.95 - 166 / FPS, source_line)
        assert_starts(3, 871 / FPS + 31.0 - 851 / FPS, source_line)
        assert_starts(4, 1426 / FPS + 0.2, explain_line)
        assert_starts(7, 1884 / FPS + 0.1, explain_line)
        assert_starts(11, 2124 / FPS + 30.0, source_line)

        spans = [(start, start + duration) for _, start, duration, _ in texts]
        self.assertEqual(spans, sorted(spans))
        for (_, end), (next_start, _) in zip(spans, spans[1:]):
            self.assertLessEqual(end, next_start)

    def test_laser_and_numbered_readline_use_the_source_caption_line(self):
        for role in ("laser_readline", "numbered_readline"):
            with self.subTest(role=role):
                self.setUp()
                self.plan["segments"][4]["role"] = role
                self.save_plan()
                result = self.build()
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                texts = self.texts(self.content())
                readline = next(item for item in texts if item[0] == "回放这一下")
                review = next(item for item in texts
                              if item[0].replace("\n", "") == "做得好的是重心压得低")
                self.assertAlmostEqual(readline[3], -0.8 + 345.6 / 960, places=5)
                self.assertAlmostEqual(review[3], -0.8 + 38.4 / 960, places=5)

    def write_cues(self, extra):
        _support.write_json(self.root / "subs" / "cues.json",
                            _support.CUES + extra)

    def test_producer_two_line_layout_survives_real_assembly_verbatim(self):
        text = "左往这边往这边这里有一个难点啊"
        lines = ["左往这边往这边", "这里有一个难点啊"]
        cues = _support.read_json(self.root / "subs" / "cues.json")
        cues[0].update({"text": text, "lines": lines, "line_count": 2})
        _support.write_json(self.root / "subs" / "cues.json", cues)

        result = self.build()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        expected = "左往这边往这边\n这里有一个难点啊"
        self.assertIn(expected, [item[0] for item in self.texts(self.content())])
        timeline = _support.read_json(self.staging / "timeline.json")
        placed = next(item for item in timeline["texts"] if item["text"] == text)
        self.assertEqual(placed["lines"], lines)

    def test_invalid_producer_lines_fail_real_assembly(self):
        long_line = "超" * 20
        cases = (
            ("mismatched_text", "甲乙", ["甲", "丙"], 2, "不一致"),
            ("mismatched_count", "甲乙", ["甲", "乙"], 1, "line_count"),
            ("three_lines", "甲乙丙", ["甲", "乙", "丙"], 3, "最多 2 行"),
            ("overwide", long_line, [long_line], 1, "超宽"),
            ("split_atom", "5.10c", ["5.", "10c"], 2, "保护原子"),
        )
        for label, text, lines, line_count, needle in cases:
            with self.subTest(label):
                cues = _support.read_json(self.root / "subs" / "cues.json")
                cues[0].update({"text": text, "lines": lines,
                                "line_count": line_count})
                _support.write_json(self.root / "subs" / "cues.json", cues)
                result = self.build()
                self.assertNotEqual(result.returncode, 0,
                                    result.stdout + result.stderr)
                self.assertIn(needle, result.stdout + result.stderr)

    def test_a_caption_cut_by_a_segment_ends_exactly_at_the_cut(self):
        """跨过切点的半句裁到段边界：正好结束在这一段的最后一帧，
        不会压到下一段的字幕上（实测：真实字幕条曾压后一条一帧）。"""
        self.write_cues([{"start": 46.0, "end": 47.5, "text": "跨过切点的半句"}])
        self.assertEqual(self.build().returncode, 0)
        content = self.content()
        footage = self.track(content, "footage")["segments"]
        cut_end = footage[3]["target_timerange"]["start"] + footage[3]["target_timerange"]["duration"]
        cut_start = footage[5]["target_timerange"]["start"]
        halves = [(start, start + duration) for text, start, duration, _ in
                  self.texts(content) if text == "跨过切点的半句"]
        self.assertEqual(len(halves), 2)
        self.assertEqual((halves[0][0] < cut_end, halves[0][1]), (True, cut_end))
        self.assertEqual((halves[1][0], halves[1][1] > cut_start), (cut_start, True))

    def test_overlapping_cue_files_are_an_input_error(self):
        """字幕条自己在源片时间上就重叠的，同一轨上放不下：报错指回字幕条。"""
        self.write_cues([{"start": 31.5, "end": 33.0, "text": "重叠的那条"}])
        result = self.build()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("重叠", result.stdout)
        self.assertIn("cues.json", result.stdout)
        self.assertIn("重叠的那条", result.stdout)

    def test_speed_shortens_the_timeline_but_not_the_source_range(self):
        self.plan["segments"][2]["speed"] = 2
        self.save_plan()
        self.assertEqual(self.build().returncode, 0)
        content = self.content()
        segment = self.track(content, "footage")["segments"][2]
        speeds = {item["id"]: item["speed"]
                  for item in content["materials"]["speeds"]}
        self.assertEqual(segment["speed"], 2.0)
        self.assertEqual([speeds[ref] for ref in segment["extra_material_refs"]],
                         [2.0])
        # 源片上的入出点不变，成片上的时长减半，后面的段整体前移
        self.assertAlmostEqual(segment["source_timerange"]["duration"],
                               us(685 / FPS), delta=ONE_FRAME_US)
        self.assertAlmostEqual(segment["target_timerange"]["duration"],
                               us((28.38 - 5.55) / 2), delta=ONE_FRAME_US)
        following = self.track(content, "footage")["segments"][3]
        self.assertAlmostEqual(following["target_timerange"]["start"],
                               us(186 / FPS + (28.38 - 5.55) / 2),
                               delta=ONE_FRAME_US)

    def test_broken_plan_stops_the_build_before_anything_is_written(self):
        self.plan.pop("chapters")
        self.save_plan()
        result = self.build()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("chapters", result.stdout)
        self.assertFalse(self.staging.exists())

    def test_retired_nested_word_ledger_is_rejected_with_a_pointer(self):
        """旧的 words.json（segments[].words 嵌套）已退役，错误要说清换成什么。"""
        _support.write_json(self.root / "subs" / "transcript.json",
                            {"segments": [{"words": [
                                {"word": "起", "start": 5.9, "end": 6.1}]}]})
        result = self.build()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("嵌套", result.stdout)
        self.assertIn("transcript.json", result.stdout)
        self.assertFalse(self.staging.exists())

    # 各切点附近的词（词首, 词尾）：46.85 是「主体 → 讲解段」的切出点，也是
    # 「讲解段 → 回放」的切回点；50.15 是回放的出点；50.0 是点评之后回到主体的入点。
    WORDS_NEAR_CUTS = [
        (46.00, 46.62), (46.70, 47.30), (47.40, 47.90),
        (49.80, 50.00), (50.30, 50.60), (50.70, 51.00), (51.10, 51.40),
    ]

    def write_words(self, spans):
        _support.write_json(self.root / "subs" / "transcript.json", {
            "engine": "test",
            "words": [{"text": "词", "start": start, "end": end}
                      for start, end in spans]})

    def source_seconds(self, content, index):
        timerange = self.track(content, "footage")["segments"][index][
            "source_timerange"]
        return timerange["start"] / 1_000_000, (
            timerange["start"] + timerange["duration"]) / 1_000_000

    def test_cuts_snap_to_word_boundaries_around_the_explain(self):
        """气口：切出到讲解段，吸附到词尾之后（观众听完这句再进讲解段）；
        切回源片，吸附到新词词首之前，且不早于同一源片上一段的出点；
        回放的窗口只向外扩——离切点更近的那个词尾在窗口之外，不取。"""
        self.write_words(self.WORDS_NEAR_CUTS)
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for line in ("breath: main_start:out 46.85->46.66",
                     "breath: crux_replay:in 46.85->46.66",
                     "breath: crux_replay:out 50.15->50.64",
                     "breath: main_flow:in 50.0->50.66"):
            self.assertIn(line, result.stdout)

        content = self.content()
        # 入出点落到帧上，比较时容一帧
        self.assertAlmostEqual(self.source_seconds(content, 3)[1], 46.66, delta=1 / FPS)
        replay_start, replay_end = self.source_seconds(content, 5)
        self.assertAlmostEqual(replay_start, 46.66, delta=1 / FPS)
        self.assertAlmostEqual(replay_end, 50.64, delta=1 / FPS)
        self.assertAlmostEqual(self.source_seconds(content, 7)[0], 50.66, delta=1 / FPS)

        timeline = _support.read_json(self.staging / "timeline.json")
        self.assertEqual(timeline["breath_snaps"], [
            {"segment": "main_start", "edge": "out", "from": 46.85, "to": 46.66},
            {"segment": "crux_replay", "edge": "in", "from": 46.85, "to": 46.66},
            {"segment": "crux_replay", "edge": "out", "from": 50.15, "to": 50.64},
            {"segment": "main_flow", "edge": "in", "from": 50.0, "to": 50.66}])

    def test_cuts_stay_put_without_a_word_boundary_in_the_search_window(self):
        self.write_words([(10.0, 10.4)])
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("breath:", result.stdout)
        timeline = _support.read_json(self.staging / "timeline.json")
        self.assertEqual(timeline["breath_snaps"], [])
        self.assertAlmostEqual(self.source_seconds(self.content(), 3)[1], 46.85,
                               delta=1 / FPS)

    def test_a_snap_that_would_empty_a_segment_is_an_input_error(self):
        """切点附近只有一个更早的词尾时，主体段会被吸到早于自己的入点：
        不悄悄装出一段空的，报错并点名时间线段。"""
        self.write_words([(28.10, 28.30)])
        plan = copy.deepcopy(self.plan)
        plan["segments"][3].update(**{"out": 29.0})
        plan["segments"][5].update(**{"in": 29.0, "out": 33.0})
        _support.write_json(self.plan_path, plan)
        result = self.build()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("main_start", result.stdout)
        self.assertIn("气口", result.stdout)
        self.assertFalse(self.staging.exists())

    def keyframes(self, content, track_name):
        return [group for segment in self.track(content, track_name)["segments"]
                for group in segment["common_keyframes"]]

    def test_timeline_records_each_chapter_window_on_the_film(self):
        """章节窗口跟着实际装配走：气口吸附挪了切点，章节边界跟着挪。"""
        self.assertEqual(self.build().returncode, 0)
        chapters = _support.read_json(self.staging / "timeline.json")["chapters"]
        self.assertEqual([(chapter["id"], chapter["index"],
                           chapter["start"], chapter["end"])
                          for chapter in chapters], [
            ("hook", 1, 0, 108), ("opening", 2, 108, 871), ("start", 3, 871, 1426),
            ("crux", 4, 1426, 2124), ("flow", 5, 2124, 3099)])
        self.assertEqual(chapters[2]["title"], "起步")
        self.assertEqual(chapters[2]["short"], "挂脚要高")
        self.assertAlmostEqual(chapters[2]["start_s"], 871 / FPS, places=3)

        self.write_words(self.WORDS_NEAR_CUTS)
        self.assertEqual(self.build().returncode, 0)
        chapters = _support.read_json(self.staging / "timeline.json")["chapters"]
        self.assertAlmostEqual(chapters[2]["end_s"], 871 / FPS + 46.66 - 28.38,
                               delta=1 / FPS)

    def test_overlays_become_still_layers_above_the_footage(self):
        """叠加图层各成一条静帧轨，叠在 footage 之上、字幕之下，次序同 plan。"""
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("tracks: footage > hud-base > hud-fill > Subtitles",
                      result.stdout)
        content = self.content()
        self.assertEqual([track["name"] for track in content["tracks"]],
                         ["footage", "hud-base", "hud-fill", "Subtitles"])

        base = self.track(content, "hud-base")["segments"]
        self.assertEqual(len(base), 1)
        self.assertEqual(base[0]["target_timerange"],
                         {"start": 0, "duration": 3099 * 1_000_000 // FPS})
        self.assertEqual(base[0]["volume"], 0)
        self.assertEqual(base[0]["common_keyframes"], [])

        fills = self.track(content, "hud-fill")["segments"]
        self.assertEqual([(round(segment["target_timerange"]["start"] * FPS / 1_000_000),
                          round((segment["target_timerange"]["start"]
                                 + segment["target_timerange"]["duration"])
                                * FPS / 1_000_000))
                         for segment in fills], [(871, 1426), (1426, 2124)])
        videos = {item["id"]: item for item in content["materials"]["videos"]}
        self.assertEqual(
            [videos[segment["material_id"]]["path"] for segment in fills],
            [str(self.root / "draft" / "assets" / "hud_fill_03_v1.png"),
             str(self.root / "draft" / "assets" / "hud_fill_04_v1.png")])

    def test_segment_overlay_uses_the_footage_window_inside_its_chapter(self):
        image = dict(self.plan["overlays"][0]["clips"][0]["image"])
        self.plan["overlays"].append({"name": "boulder-annotations", "clips": [{
            "id": "annotation_main_start", "segment": "main_start", "image": image,
        }]})
        self.save_plan()

        result = self.build()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        content = self.content()
        footage = self.track(content, "footage")["segments"]
        main_start = footage[3]
        annotations = self.track(content, "boulder-annotations")["segments"]
        self.assertEqual(len(annotations), 1)
        annotation = annotations[0]
        self.assertEqual(annotation["target_timerange"], main_start["target_timerange"])
        chapters = _support.read_json(self.staging / "timeline.json")["chapters"]
        self.assertEqual(len(chapters), 5)

    def test_progress_fill_gets_native_left_pinned_sweep_keyframes(self):
        """进度条填充是原生关键帧：每章两帧线性——ScaleX 0.001→1，
        PositionX 把左缘钉在 sweep_left；两份草稿 JSON 都带上，不写 alpha。"""
        self.assertEqual(self.build().returncode, 0)
        content = self.content()
        fills = self.track(content, "hud-fill")["segments"]
        for segment, left in zip(fills, (48.0, 309.3)):
            self.assertFalse(segment["uniform_scale"]["on"])
            duration = segment["target_timerange"]["duration"]
            groups = {group["property_type"]: group["keyframe_list"]
                      for group in segment["common_keyframes"]}
            self.assertEqual(sorted(groups), ["KFTypePositionX", "KFTypeScaleX"])
            self.assertEqual([(frame["time_offset"], frame["values"])
                              for frame in groups["KFTypeScaleX"]],
                             [(0, [0.001]), (duration, [1.0])])
            dx0 = round((left - 540.0) / 540.0, 6)
            self.assertEqual([(frame["time_offset"], frame["values"])
                              for frame in groups["KFTypePositionX"]],
                             [(0, [dx0]), (duration, [0.0])])
        self.assertEqual(_support.read_json(self.staging / "draft_info.json"),
                         content)

    def test_unreadable_caption_file_is_an_input_error(self):
        (self.root / "narration" / "cues_crux_01.json").write_text(
            "not json", encoding="utf-8")
        result = self.build()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("cues_crux_01.json", result.stdout)

    def test_defaults_put_staging_next_to_the_plan_under_the_route_id(self):
        result = _support.run_cli("build_draft.py", "--plan", self.plan_path)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.staging / "draft_content.json").is_file())
        self.assertEqual(self.content()["name"], "mellow-black-v3-example")
        self.assertEqual(
            _support.read_json(self.staging / "draft_meta_info.json")["draft_name"],
            "mellow-black-v3-example")

        result = _support.run_cli("build_draft.py", "--plan", self.plan_path,
                                  "--name", "冒烟草稿")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.content()["name"], "冒烟草稿")


if __name__ == "__main__":
    unittest.main()
