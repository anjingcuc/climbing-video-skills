# -*- coding: utf-8 -*-
"""plan 校验（audit_draft.validate_plan）：先查契约形状，再查跨字段规则。

装配只信 plan，所以 plan 必须在装配前被查透：媒体、字幕、词账本都要真实存在，
入出点落在媒体时长内，章节按顺序覆盖全部时间线段。
"""
import copy
import json
import tempfile
import unittest
from pathlib import Path

import _support
import audit_draft


class ValidatePlanTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root, self.plan = _support.make_project(
            Path(self._tmp.name) / "project")

    def errors(self, plan=None, **options):
        return audit_draft.validate_plan(self.plan if plan is None else plan,
                                        self.root, **options)

    def assert_mentions(self, errors, *needles):
        joined = "\n".join(errors)
        for needle in needles:
            self.assertIn(needle, joined, errors)
        return errors

    def test_valid_project_plan_has_no_errors(self):
        self.assertEqual(self.errors(), [])

    def test_shape_errors_come_first_and_name_the_field(self):
        """形状不对就不再查跨字段规则（查了也会崩），错误点名字段。"""
        for label, break_shape, needle in [
                ("没有 chapters", lambda p: p.pop("chapters"), "chapters"),
                ("源片没有媒体描述",
                 lambda p: p["sources"][0].pop("media"), "media"),
                ("未知顶层字段",
                 lambda p: p.update(explain_subtitle_x=1.0), "explain_subtitle_x")]:
            with self.subTest(label):
                plan = copy.deepcopy(self.plan)
                break_shape(plan)
                errors = self.errors(plan)
                self.assertTrue(errors)
                self.assertTrue(all(error.startswith("schema:")
                                    for error in errors), errors)
                self.assert_mentions(errors, needle)

    def test_segment_must_reference_a_declared_source(self):
        plan = copy.deepcopy(self.plan)
        plan["segments"][0]["src"] = "ghost"
        self.assert_mentions(self.errors(plan), "segments[0]", "ghost")

    def test_ids_must_be_unique(self):
        for label, mutate, duplicate in [
                ("sources", lambda p: p["sources"].append(
                    dict(p["sources"][0], id="v01")), "v01"),
                ("segments", lambda p: p["segments"][1].update(
                    id=p["segments"][0]["id"]), "hook_swing"),
                ("chapters", lambda p: p["chapters"][1].update(
                    id=p["chapters"][0]["id"]), "hook")]:
            with self.subTest(label):
                plan = copy.deepcopy(self.plan)
                mutate(plan)
                self.assert_mentions(self.errors(plan),
                                     "%s: id 重复" % label, duplicate)

    def test_a_source_no_segment_plays_is_rejected(self):
        plan = copy.deepcopy(self.plan)
        plan["sources"].append({"id": "v99", "kind": "source",
                                "media": dict(plan["sources"][0]["media"])})
        self.assert_mentions(self.errors(plan), "v99")

    def test_chapters_cover_every_timeline_segment_once_in_order(self):
        missing = copy.deepcopy(self.plan)
        missing["chapters"][2]["segment_ids"] = ["crux_flow"]
        missing["chapters"][3]["segment_ids"] = ["crux_replay", "coach_review"]
        self.assert_mentions(self.errors(missing), "chapters", "main_start")

        reordered = copy.deepcopy(self.plan)
        reordered["chapters"][3]["segment_ids"] = [
            "crux_replay", "crux_flow", "coach_review"]
        self.assert_mentions(self.errors(reordered),
                             "chapters", "顺序与播放顺序不一致")

        repeated = copy.deepcopy(self.plan)
        repeated["chapters"][4]["segment_ids"] = ["main_flow", "main_flow"]
        self.assert_mentions(self.errors(repeated), "chapters", "重复 main_flow")

    def test_hook_main_and_replay_must_play_raw_footage(self):
        plan = copy.deepcopy(self.plan)
        plan["segments"][5]["src"] = "crux_01"
        self.assert_mentions(self.errors(plan), "crux_replay", "replay", "crux_01")

    def test_review_follows_replay_then_returns_to_main(self):
        plan = copy.deepcopy(self.plan)
        plan["segments"][5], plan["segments"][6] = (
            plan["segments"][6], plan["segments"][5])
        self.assert_mentions(self.errors(plan), "coach_review",
                             "紧跟在 replay 之后", "回到 main 或结束")

    def test_review_must_play_an_explain_segment(self):
        plan = copy.deepcopy(self.plan)
        plan["segments"][6].update(src="v01", **{"in": 0.0, "out": 5.0})
        self.assert_mentions(self.errors(plan), "coach_review", "讲解段")

    def test_title_card_must_be_a_still(self):
        plan = copy.deepcopy(self.plan)
        plan["segments"][1].update(src="v01", **{"in": 10.0, "out": 12.6})
        self.assert_mentions(self.errors(plan), "title_card", "静帧")

    def test_cut_points_must_stay_inside_the_media(self):
        """装配只信媒体描述里的时长：出点最多容一帧，入点必须落在媒体内。"""
        plan = copy.deepcopy(self.plan)
        plan["segments"][2]["out"] = 90.02          # v01：90.0 s @ 30 fps，一帧之内
        self.assertEqual(self.errors(plan), [])

        plan = copy.deepcopy(self.plan)
        plan["segments"][2]["out"] = 91.0
        self.assert_mentions(self.errors(plan), "segments[2]", "出点", "90.0")

        plan = copy.deepcopy(self.plan)
        plan["segments"][2].update(**{"in": 90.0, "out": None})
        self.assert_mentions(self.errors(plan), "segments[2]", "入点")

        plan = copy.deepcopy(self.plan)
        plan["segments"][2].update(**{"in": 30.0, "out": 30.0})
        self.assert_mentions(self.errors(plan), "segments[2]", "出点必须大于入点")

    def test_segments_need_at_least_twelve_frames_on_the_source(self):
        plan = copy.deepcopy(self.plan)
        plan["segments"][0]["out"] = 55.2
        self.assert_mentions(self.errors(plan), "segments[0]", "不足")

    def test_still_needs_an_explicit_length_starting_at_zero(self):
        plan = copy.deepcopy(self.plan)
        plan["segments"][1]["out"] = None
        self.assert_mentions(self.errors(plan), "title_card", "静帧")

        plan = copy.deepcopy(self.plan)
        plan["segments"][1]["in"] = 0.5
        self.assert_mentions(self.errors(plan), "title_card", "静帧", "0")

    def test_explain_segments_need_their_own_captions(self):
        """讲解段的口播必须进原生字幕轨，所以讲解段源必须自带字幕。"""
        plan = copy.deepcopy(self.plan)
        plan["captions"] = [cap for cap in plan["captions"]
                            if cap["src"] != "crux_01"]
        self.assert_mentions(self.errors(plan), "crux_01", "字幕")

    def test_captioned_footage_needs_a_word_ledger(self):
        """有口播字幕的源片必须给词级账本，否则切点无法按气口吸附。"""
        plan = copy.deepcopy(self.plan)
        plan.pop("breaths")
        self.assert_mentions(self.errors(plan), "v01", "词级")

    def test_captions_and_breaths_name_declared_sources(self):
        plan = copy.deepcopy(self.plan)
        plan["captions"][0]["src"] = "ghost"
        plan["breaths"]["phantom"] = "subs/transcript.json"
        self.assert_mentions(self.errors(plan), "ghost", "phantom")

    def test_explain_subtitle_line_stays_on_canvas(self):
        for value in (1800.0, -300.0):
            with self.subTest(value):
                plan = copy.deepcopy(self.plan)
                plan["explain_subtitle_y"] = value
                self.assert_mentions(self.errors(plan), "explain_subtitle_y")
        plan = copy.deepcopy(self.plan)
        plan["explain_subtitle_y"] = -62.0              # 讲解片底部说明之上
        self.assertEqual(self.errors(plan), [])

    def test_overlay_images_must_be_full_canvas(self):
        """叠加图层靠恒等变换落位，只有全画布图片才铺得准。"""
        plan = copy.deepcopy(self.plan)
        plan["overlays"][0]["clips"][0]["image"]["width"] = 1000
        self.assert_mentions(self.errors(plan), "hud_base_all", "全画布")

    def test_overlay_clips_lay_over_a_named_chapter_or_the_whole_timeline(self):
        plan = copy.deepcopy(self.plan)
        plan["overlays"][1]["clips"][0]["chapter"] = "nope"
        self.assert_mentions(self.errors(plan), "hud_fill_start", "nope")

    def test_segment_overlay_must_reference_a_declared_segment(self):
        plan = copy.deepcopy(self.plan)
        clip = plan["overlays"][1]["clips"][0]
        clip.pop("chapter")
        clip["segment"] = "nope"
        self.assert_mentions(self.errors(plan), "hud_fill_start", "segment", "nope")

    def test_overlay_names_and_clip_ids_are_unique(self):
        plan = copy.deepcopy(self.plan)
        plan["overlays"][1]["name"] = "hud-base"
        self.assert_mentions(self.errors(plan), "图层名重复", "hud-base")

        plan = copy.deepcopy(self.plan)
        plan["overlays"][1]["clips"][0]["id"] = "hook_swing"
        self.assert_mentions(self.errors(plan), "id 重复", "hook_swing")

    def test_progress_sweeps_stay_on_canvas_and_belong_to_a_chapter(self):
        plan = copy.deepcopy(self.plan)
        plan["overlays"][1]["clips"][0]["sweep_left"] = 2000.0
        self.assert_mentions(self.errors(plan), "hud_fill_start", "sweep_left")

        plan = copy.deepcopy(self.plan)
        plan["overlays"][0]["clips"][0]["sweep_left"] = 48.0
        self.assert_mentions(self.errors(plan), "hud_base_all", "sweep_left", "按章")

    def test_missing_files_are_reported_with_their_path(self):
        for relative in ("draft/assets/title_card_v1.png", "subs/cues.json",
                         "subs/transcript.json", "draft/assets/hud_base_v1.png"):
            with self.subTest(relative):
                victim = self.root / relative
                payload = victim.read_bytes()
                victim.unlink()
                errors = self.errors()
                self.assertEqual(len(errors), 1, errors)
                self.assert_mentions(errors, relative)
                _support.make_file(victim, payload)

    def test_stale_media_is_reported_only_when_hashes_are_verified(self):
        """装配只信 plan；哈希核对是审计的事（--plan）。"""
        source = self.root / "assets" / "source.mp4"
        _support.make_file(source, b"re-rendered-since-the-plan-was-written")
        self.assertEqual(self.errors(), [])
        self.assert_mentions(self.errors(verify_sha256=True),
                             "v01", "sha256")

    def test_file_exists_reads_directory_metadata_without_opening(self):
        self.assertTrue(audit_draft.file_exists(self.root / "assets" / "source.mp4"))
        self.assertFalse(audit_draft.file_exists(self.root / "assets" / "gone.mp4"))
        self.assertFalse(audit_draft.file_exists(self.root / "assets"))


class ValidatePlanCliTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root, self.plan = _support.make_project(
            Path(self._tmp.name) / "project")
        self.plan_path = self.root / "draft" / "plan.json"

    def test_valid_plan_passes_with_exit_code_zero(self):
        result = _support.run_cli("audit_draft.py", "--plan", self.plan_path)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("通过", result.stdout)

    def test_broken_plan_fails_and_names_the_rule(self):
        plan = copy.deepcopy(self.plan)
        plan["chapters"][0]["segment_ids"] = ["title_card"]
        _support.write_json(self.plan_path, plan)
        result = _support.run_cli("audit_draft.py", "--plan", self.plan_path)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("chapters", result.stdout)

    def test_json_output_lists_every_error(self):
        (self.root / "subs" / "cues.json").unlink()
        result = _support.run_cli("audit_draft.py", "--plan", self.plan_path,
                                  "--json")
        self.assertEqual(result.returncode, 1, result.stdout)
        report = json.loads(result.stdout)
        self.assertFalse(report["ok"])
        self.assertTrue(any("subs/cues.json" in error
                            for error in report["errors"]), report)

    def test_skip_media_and_unreadable_plan(self):
        (self.root / "subs" / "cues.json").unlink()
        result = _support.run_cli("audit_draft.py", "--plan", self.plan_path,
                                  "--skip-media")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        result = _support.run_cli("audit_draft.py", "--plan",
                                  self.root / "draft" / "nope.json")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
