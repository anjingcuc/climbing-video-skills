# -*- coding: utf-8 -*-
"""草稿审计（audit_draft.py <草稿目录>）：装配产物要过同一份审计才能交付。

被审的草稿由 build_draft.py 真实装配出来，再逐项改坏，确认每类问题都被点名。
"""
import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import _support
import audit_draft
import build_draft

THREE = ("draft_content.json", "draft_info.json", "draft_meta_info.json")


class AuditDraftCliTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root, self.plan = _support.make_project(
            Path(self._tmp.name) / "project")
        self.plan_path = self.root / "draft" / "plan.json"
        self.staging = self.root / "draft" / "staging"
        self.area = Path(self._tmp.name) / "drafts"
        result = _support.run_cli("build_draft.py", "--plan", self.plan_path,
                                  "--out", self.staging)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def draft_copy(self, label):
        """暂存草稿三份 JSON 的副本，随便改。"""
        target = self.area / label
        target.mkdir(parents=True)
        for name in THREE:
            shutil.copy2(self.staging / name, target / name)
        return target

    def rewrite(self, target, mutate):
        """改 draft_content.json 与 draft_info.json（两份必须一致）。"""
        content = _support.read_json(target / "draft_content.json")
        mutate(content)
        for name in ("draft_content.json", "draft_info.json"):
            (target / name).write_text(
                json.dumps(content, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8")

    def audit(self, target, *extra):
        return _support.run_cli("audit_draft.py", target, *extra)

    def assert_rejected(self, target, *needles, **options):
        result = self.audit(target, *options.pop("extra", ()))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        for needle in needles:
            self.assertIn(needle, result.stdout, result.stdout)
        return result

    def track(self, content, name):
        return next(item for item in content["tracks"] if item["name"] == name)

    def replace_subtitle(self, content, text, position=0):
        """只改指定原生字幕的换行文本，并同步其样式与底框容量。"""
        segment = self.track(content, "Subtitles")["segments"][position]
        material = next(item for item in content["materials"]["texts"]
                        if item["id"] == segment["material_id"])
        data = json.loads(material["content"])
        data["text"] = text
        data["styles"][0]["range"] = [0, len(text)]
        material["content"] = json.dumps(
            data, ensure_ascii=False, separators=(",", ":"))
        material["recognize_text"] = text
        material["background_width"] = 0.8
        material["background_height"] = 0.4

    def rebuild_with_cue_text(self, text):
        """让第一条源 cue 含指定文本，再用真实 writer 重建临时草稿。"""
        cues = _support.read_json(self.root / "subs" / "cues.json")
        cues[0]["text"] = text
        _support.write_json(self.root / "subs" / "cues.json", cues)
        result = _support.run_cli("build_draft.py", "--plan", self.plan_path,
                                  "--out", self.staging)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def subtitle_position(self, content, text):
        materials = {item["id"]: item for item in content["materials"]["texts"]}
        for position, segment in enumerate(self.track(content, "Subtitles")["segments"]):
            if materials[segment["material_id"]]["recognize_text"] == text:
                return position
        self.fail("找不到字幕：%r" % text)

    def test_a_freshly_built_draft_passes(self):
        result = self.audit(self.staging)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("通过", result.stdout)
        self.assertIn("footage(video,8)", result.stdout)
        self.assertIn("hud-fill(video,2)", result.stdout)
        self.assertIn("Subtitles(text,12)", result.stdout)

    def test_forbidden_keyframe_types_are_rejected(self):
        """关键帧类型走白名单：KFTypeAlpha 禁用（实机黑场），没验证过的也不放行。"""
        for property_type in ("KFTypeAlpha", "KFTypeSaturation"):
            with self.subTest(property_type):
                target = self.draft_copy("kf_" + property_type)

                def plant(content, property_type=property_type):
                    segment = self.track(content, "hud-fill")["segments"][0]
                    segment["common_keyframes"].append(
                        {"id": "x", "material_id": "",
                         "property_type": property_type, "keyframe_list": []})
                self.rewrite(target, plant)
                needles = [property_type]
                if property_type == "KFTypeAlpha":
                    needles.append("黑场")
                self.assert_rejected(target, *needles)

    def test_keyframes_must_stay_inside_their_segment(self):
        target = self.draft_copy("kf_outside")

        def push_out(content):
            segment = self.track(content, "hud-fill")["segments"][0]
            segment["common_keyframes"][0]["keyframe_list"][1][
                "time_offset"] += 1000
        self.rewrite(target, push_out)
        self.assert_rejected(target, "time_offset", "hud-fill")

    def test_media_must_be_absolute_and_present(self):
        target = self.draft_copy("media_relative")

        def make_relative(content):
            content["materials"]["videos"][0]["path"] = "assets/source.mp4"
        self.rewrite(target, make_relative)
        self.assert_rejected(target, "绝对路径")

        target = self.draft_copy("media_missing")

        def point_away(content):
            for material in content["materials"]["videos"]:
                material["path"] = str(self.area / "gone" / material["path"].replace(":", "").replace("\\", "_"))
        self.rewrite(target, point_away)
        self.assert_rejected(target, "不存在")
        result = self.audit(target, "--skip-media")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_footage_must_be_gapless_and_end_at_the_duration(self):
        target = self.draft_copy("gap")

        def open_gap(content):
            segment = self.track(content, "footage")["segments"][1]
            segment["target_timerange"]["start"] += 40
        self.rewrite(target, open_gap)
        self.assert_rejected(target, "footage", "间隙")

        target = self.draft_copy("overlap")

        def overlap(content):
            segment = self.track(content, "footage")["segments"][1]
            segment["target_timerange"]["start"] -= 40
        self.rewrite(target, overlap)
        self.assert_rejected(target, "footage", "重叠")

        target = self.draft_copy("short")

        def shorten(content):
            segment = self.track(content, "footage")["segments"][-1]
            segment["target_timerange"]["duration"] -= 30
        self.rewrite(target, shorten)
        self.assert_rejected(target, "footage", "duration")

    def test_footage_clips_take_on_the_film_what_they_take_from_the_source(self):
        """倍速为 1 的片段，源片上取多少帧、成片上就占多少帧——差出来的就是黑场或重叠。"""
        target = self.draft_copy("frames")

        def desync(content):
            segment = self.track(content, "footage")["segments"][2]
            segment["source_timerange"]["duration"] += 33_333
        self.rewrite(target, desync)
        self.assert_rejected(target, "footage", "源片")

    def test_overlay_layers_must_not_overlap(self):
        target = self.draft_copy("layer_overlap")

        def widen(content):
            segment = self.track(content, "hud-fill")["segments"][0]
            segment["target_timerange"]["duration"] += 30
        self.rewrite(target, widen)
        self.assert_rejected(target, "hud-fill", "重叠")

    def test_subtitles_must_not_overlap_and_stay_on_the_canvas(self):
        target = self.draft_copy("subs_overlap")

        def stretch(content):
            segment = self.track(content, "Subtitles")["segments"][0]
            segment["target_timerange"]["duration"] += 2_000_000
        self.rewrite(target, stretch)
        self.assert_rejected(target, "Subtitles", "字幕", "重叠")

        for label, axis in (("subs_below", "y"), ("subs_aside", "x")):
            with self.subTest(label):
                target = self.draft_copy(label)

                def move(content, axis=axis):
                    segment = self.track(content, "Subtitles")["segments"][0]
                    segment["clip"]["transform"][axis] = -1.5
                self.rewrite(target, move)
                self.assert_rejected(target, "字幕", "画布")

    def test_subtitles_must_use_xinqingnian_size_10(self):
        for mode, needle in (("font", "字体"), ("size", "字号"),
                             ("font_path", "字体路径")):
            with self.subTest(mode):
                target = self.draft_copy("subtitle_" + mode)

                def restyle(content, mode=mode):
                    data = json.loads(content["materials"]["texts"][0]["content"])
                    style = data["styles"][0]
                    if mode == "font":
                        style["font"]["id"] = "wrong-font"
                    elif mode == "size":
                        style["size"] = 2.4
                    else:
                        style["font"]["path"] = ["not", "a", "path"]
                    content["materials"]["texts"][0]["content"] = json.dumps(
                        data, ensure_ascii=False, separators=(",", ":"))
                self.rewrite(target, restyle)
                self.assert_rejected(target, "字幕", needle)

    def test_subtitle_wrap_width_and_background_are_audited(self):
        cases = (("unwrap", "超宽"), ("width", "底框宽度"),
                 ("box_overflow", "底框宽度"), ("height", "底框高度"),
                 ("line_max", "折行宽度"))
        for mode, needle in cases:
            with self.subTest(mode):
                target = self.draft_copy("subtitle_" + mode)

                def damage(content, mode=mode):
                    material = content["materials"]["texts"][0]
                    if mode == "unwrap":
                        for candidate in content["materials"]["texts"]:
                            data = json.loads(candidate["content"])
                            if "\n" in data["text"]:
                                material = candidate
                                break
                        data["text"] = data["text"].replace("\n", "")
                        data["styles"][0]["range"] = [0, len(data["text"])]
                        material["recognize_text"] = data["text"]
                        material["content"] = json.dumps(
                            data, ensure_ascii=False, separators=(",", ":"))
                    elif mode == "width":
                        material["background_width"] = 0.01
                    elif mode == "box_overflow":
                        material["background_width"] = 1.0
                    elif mode == "height":
                        material["background_height"] = 0.01
                    else:
                        material["line_max_width"] = 1.0
                self.rewrite(target, damage)
                self.assert_rejected(target, "字幕", needle)

    def test_a_compliant_two_line_temporary_draft_passes(self):
        target = self.draft_copy("subtitle_two_lines")
        self.rewrite(target, lambda content: self.replace_subtitle(
            content, "5.10c\n10c"))
        result = self.audit(target)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("通过", result.stdout)

    def test_a_native_subtitle_with_more_than_two_lines_is_named(self):
        target = self.draft_copy("subtitle_three_lines")
        text = "第一行\n第二行\n第三行"
        self.rewrite(target, lambda content: self.replace_subtitle(content, text))
        result = self.assert_rejected(
            target, "Subtitles).segments[0]", "原生字幕单条最多 2 行",
            "实际 3 行", repr(text))
        self.assertEqual(result.stdout.count("原生字幕单条最多 2 行"), 1)

    def test_atom_verification_is_explicitly_not_verified_without_a_plan(self):
        result = self.audit(self.staging, "--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["summary"]["protected_atoms"], "not_verified")
        self.assertIn("not_verified", self.audit(self.staging).stdout)

    def test_plan_audit_rejects_newlines_inside_every_protected_atom_kind(self):
        cases = (("10c", "1\n0c"), ("5.10c", "5.\n10c"),
                 ("3.14", "3.\n14"), ("Campus", "Cam\npus"),
                 ("a@b.c", "a@\nb.c"), ("x://a.b", "x:\n//a.b"))
        for index, (source, damaged) in enumerate(cases):
            with self.subTest(source):
                self.rebuild_with_cue_text(source)
                target = self.draft_copy("source_atom_%d" % index)
                position = self.subtitle_position(
                    _support.read_json(target / "draft_content.json"), source)
                self.rewrite(target, lambda content: self.replace_subtitle(
                    content, damaged, position))
                result = self.audit(
                    target, "--plan", self.plan_path, "--json")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                report = json.loads(result.stdout)
                atom_errors = [error for error in report["errors"]
                               if "保护原子" in error]
                self.assertEqual(len(atom_errors), 1, report["errors"])
                self.assertIn(repr(source), atom_errors[0])
                self.assertIn("segments[%d]" % position, atom_errors[0])
                self.assertEqual(report["summary"]["protected_atoms"], "verified")

    def test_plan_audit_allows_source_and_layout_breaks_between_atoms(self):
        # 源 cue 已有的换行不是 writer 新增断行，不能把相邻合法原子拼起来误报。
        self.rebuild_with_cue_text("5.10c\n10c")
        result = self.audit(self.staging, "--plan", self.plan_path, "--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["summary"]["protected_atoms"],
                         "verified")

        # writer 在两个独立原子之间新增换行同样合法。
        self.rebuild_with_cue_text("5.10c 10c")
        target = self.draft_copy("between_atoms")
        position = self.subtitle_position(
            _support.read_json(target / "draft_content.json"), "5.10c 10c")
        self.rewrite(target, lambda content: self.replace_subtitle(
            content, "5.10c\n 10c", position))
        result = self.audit(target, "--plan", self.plan_path, "--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["summary"]["protected_atoms"],
                         "verified")

    def test_speed_material_must_match_the_segment(self):
        target = self.draft_copy("speed")

        def desync(content):
            next(item for item in content["materials"]["speeds"])["speed"] = 4.0
        self.rewrite(target, desync)
        self.assert_rejected(target, "倍速")

    def test_three_jsons_must_agree_and_parse(self):
        target = self.draft_copy("name")
        meta = _support.read_json(target / "draft_meta_info.json")
        meta["draft_name"] = "别的名字"
        _support.write_json(target / "draft_meta_info.json", meta)
        self.assert_rejected(target, "草稿名")

        target = self.draft_copy("broken")
        (target / "draft_content.json").write_text("{", encoding="utf-8")
        self.assert_rejected(target, "读不了")

        (target / "draft_meta_info.json").unlink()
        self.assert_rejected(target, "draft_meta_info.json")

    def test_plan_cross_check_catches_stale_media_and_stray_clips(self):
        """--plan：草稿引用的媒体必须正是 plan 描述的那些（哈希也要对得上），
        footage 的段数必须等于 plan 的时间线段数。"""
        result = self.audit(self.staging, "--plan", self.plan_path)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        self.plan["sources"][0]["media"]["sha256"] = "ab" * 32
        _support.write_json(self.plan_path, self.plan)
        self.assert_rejected(self.staging, "sha256", extra=("--plan", self.plan_path))

        self.plan["sources"][0]["media"]["sha256"] = _support.sha256_file(
            self.root / "assets" / "source.mp4")
        # plan 改了（一段拆成两段）而草稿没重装
        last = self.plan["segments"][-1]
        self.plan["segments"][-1] = dict(last, id="main_flow_a", **{"out": 60.0})
        self.plan["segments"].append(dict(last, id="main_flow_b", **{"in": 60.0}))
        self.plan["chapters"][4]["segment_ids"] = ["main_flow_a", "main_flow_b"]
        _support.write_json(self.plan_path, self.plan)
        self.assert_rejected(self.staging, "时间线段", extra=("--plan", self.plan_path))


class BuildAuditsItsOwnStagingTest(unittest.TestCase):
    """建完就审：审计不过的草稿不交付（纵深防御，即使 writer 出了错）。"""

    def test_build_fails_when_its_staging_would_fail_the_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, _plan = _support.make_project(Path(tmp) / "project")
            real_writer = build_draft.jianying_writer.write_jianying_draft

            def leaky_writer(timeline, name, folder, draft_root):
                real_writer(timeline, name, folder, draft_root)
                path = Path(folder) / "draft_content.json"
                content = _support.read_json(path)
                content["tracks"][1]["segments"][0]["common_keyframes"].append(
                    {"id": "leak", "material_id": "",
                     "property_type": "KFTypeAlpha", "keyframe_list": []})
                build_draft.jianying_writer.write_json(path, content)

            build_draft.jianying_writer.write_jianying_draft = leaky_writer
            try:
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    code = build_draft.main(
                        ["--plan", str(root / "draft" / "plan.json")])
            finally:
                build_draft.jianying_writer.write_jianying_draft = real_writer
            self.assertEqual(code, 1)
            self.assertIn("KFTypeAlpha", out.getvalue())
            self.assertIn("未通过审计", out.getvalue())

    def test_a_clean_build_reports_that_it_audited_the_staging(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, _plan = _support.make_project(Path(tmp) / "project")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = build_draft.main(
                    ["--plan", str(root / "draft" / "plan.json")])
            self.assertEqual(code, 0)
            self.assertIn("audit: 通过", out.getvalue())


if __name__ == "__main__":
    unittest.main()
