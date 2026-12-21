# -*- coding: utf-8 -*-
"""合集形状的章节计划过本技能的装配：线路图卡静帧、按子段绑定的 progress-badges / annotations /
term-pills 三轨与章节进度条四层——climbing-collection 的 build_plan.py 交给本技能的就是这一种。

夹具 chapter_plan_v1.collection.json 按合规样例的约定手写（媒体与图片是几字节假文件），
不调合集入口的脚本；这里只验本技能的契约：先按 plan 审计，再装一份暂存草稿审。
"""
import json
import tempfile
import unittest
from pathlib import Path

import _support

FPS = 30

# v01 源片本地时间上的字幕：钩子里那一句在白 5.10c 的保留区间里再出现一次；黑 V3 的三句各自
# 落在一个子段之内（5.55–7.5、12.0–15.0、22.0–28.38），不被子段边界裁开；词界都离切点 1.2 s 以上。
COLLECTION_CUES = [
    {"start": 55.1, "end": 56.4, "text": "这一甩"},
    {"start": 5.8, "end": 7.4, "text": "这条黑 V3"},
    {"start": 13.0, "end": 14.6, "text": "挂脚要高"},
    {"start": 23.0, "end": 24.5, "text": "换脚再来"},
    {"start": 60.0, "end": 62.0, "text": "白 5.10c"},
    {"start": 80.0, "end": 82.3, "text": "站起来"},
]
SUB_SEGMENTS = ["black-v3_c01_w%02d" % index for index in range(1, 12)]
# 夹具里的三条 HUD 轨：片段 id 前缀 → 各自绑定的子段
BOUND = {
    "term-pills": ("pill_", ["w03", "w04", "w06", "w09"]),
    "annotations": ("annotation_", ["w02", "w03", "w09", "w10"]),
    "progress-badges": ("badge_", ["w03", "w04", "w05", "w06", "w07", "w08", "w09", "w10", "w11"]),
}


class CollectionPlanThroughTheDraftTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root, self.plan = _support.make_project(
            Path(self._tmp.name) / "project",
            fixture="chapter_plan_v1.collection.json", cues=COLLECTION_CUES)
        self.plan_path = self.root / "draft" / "plan.json"
        self.staging = self.root / "draft" / "staging"

    def build(self):
        return _support.run_cli("build_draft.py", "--plan", self.plan_path,
                                "--out", self.staging)

    def test_the_collection_plan_audits_before_and_after_a_staging_build(self):
        """先按 plan 审计，再装一份暂存草稿审：三处都退出码 0；进度条关键帧照旧每章各一组，
        图卡两侧的切点不在词界上也不再吸附（静帧邻居），词账本通过保护原子核验。"""
        audit = _support.run_cli("audit_draft.py", "--plan", self.plan_path)
        self.assertEqual(audit.returncode, 0, audit.stdout + audit.stderr)
        self.assertIn("通过", audit.stdout)

        built = self.build()
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        self.assertIn("audit: 通过", built.stdout)
        self.assertNotIn("breath:", built.stdout)

        audit = _support.run_cli("audit_draft.py", self.staging, "--plan", self.plan_path)
        self.assertEqual(audit.returncode, 0, audit.stdout + audit.stderr)
        self.assertIn("keyframes: KFTypePositionX×2 KFTypeScaleX×2", audit.stdout)
        self.assertIn("protected_atoms: verified", audit.stdout)
        self.assertEqual(_support.read_json(self.staging / "timeline.json")["breath_snaps"], [])

    def test_each_hud_clip_lays_exactly_over_its_bound_sub_segment(self):
        """自底向上：footage、term-pills、annotations、progress-badges、进度条四层。每枚牌、每张 HUD、
        每枚药丸铺满它绑定的子段（成片上的起止与那段 footage 逐帧相同）；同一轨上的片段不重叠；
        同一枚药丸跨两段（w03、w04）用同一张图，三枚药丸三张不同的图。"""
        self.assertEqual(self.build().returncode, 0)
        timeline = _support.read_json(self.staging / "timeline.json")
        tracks = {track["name"]: track["clips"] for track in timeline["video"]}
        self.assertEqual(list(tracks), ["footage", "term-pills", "annotations", "progress-badges",
                                        "bar-base", "bar-cum", "bar-fill", "bar-chip"])
        footage = {clip["id"]: clip for clip in tracks["footage"]}
        # 图卡 1.5 s = 45 帧；入点到第一个标注窗 1.95 s = 59 帧；w03 是 8.0–9.0 s = 30 帧
        self.assertEqual([(footage[segment]["start"], footage[segment]["end"])
                          for segment in ("hook_01", "card_black-v3", "black-v3_c01_w01", "black-v3_c01_w03")],
                         [(0, 108), (108, 153), (153, 212), (227, 257)])
        for name, (prefix, bound) in BOUND.items():
            clips = tracks[name]
            self.assertEqual([clip["id"][len(prefix):] for clip in clips],
                             ["black-v3_c01_%s" % piece for piece in bound], name)
            for clip in clips:
                segment = footage[clip["id"][len(prefix):]]
                self.assertEqual((clip["start"], clip["end"]), (segment["start"], segment["end"]), clip["id"])
            self.assertTrue(all(earlier["end"] <= later["start"] for earlier, later in zip(clips, clips[1:])), name)
        path_of = {entry["id"]: entry["path"] for entry in timeline["files"]}
        pills = tracks["term-pills"]
        self.assertEqual(path_of[pills[0]["file_id"]], path_of[pills[1]["file_id"]])
        self.assertEqual(len({path_of[clip["file_id"]] for clip in pills}), 3)
        # 草稿 JSON：三条轨的片段与 footage 里被绑定的段占同一成片时间；图卡是静音的 photo 片段
        content = _support.read_json(self.staging / "draft_content.json")
        tracks = {track["name"]: track["segments"] for track in content["tracks"]}
        footage_spans = [segment["target_timerange"] for segment in tracks["footage"]]
        self.assertEqual([segment["target_timerange"] for segment in tracks["term-pills"]],
                         [footage_spans[index] for index in (4, 5, 7, 10)])
        self.assertEqual([segment["target_timerange"] for segment in tracks["progress-badges"]],
                         [footage_spans[index] for index in (4, 5, 6, 7, 8, 9, 10, 11, 12)])
        videos = {video["id"]: video for video in content["materials"]["videos"]}
        cards = [segment for segment in tracks["footage"] if videos[segment["material_id"]]["type"] == "photo"]
        self.assertEqual([(segment["volume"], segment["source_timerange"]) for segment in cards],
                         [(0, {"start": 0, "duration": 1_500_000})] * 2)
        self.assertEqual(len(tracks["bar-base"]), 1)
        self.assertEqual(tracks["bar-base"][0]["target_timerange"]["duration"], 1858 * 1_000_000 // FPS)

    def test_sub_segments_stay_in_the_route_chapter_and_the_bar_sweeps_each_chapter(self):
        """子段不拆章：黑 V3 的一章从图卡起、含十一个子段；章仍是线路章，进度条的关键帧与章节窗口
        照旧每章各一组，章界跟着子段走。字幕全部进原生文本轨，钩子里那一句正片里再出现一次。"""
        self.assertEqual(self.build().returncode, 0)
        timeline = _support.read_json(self.staging / "timeline.json")
        self.assertEqual([chapter["segment_ids"] for chapter in timeline["chapters"]], [
            ["hook_01"], ["card_black-v3"] + SUB_SEGMENTS, ["card_white-510c", "white-510c_c01"]])
        self.assertEqual([(chapter["start"], chapter["end"]) for chapter in timeline["chapters"]],
                         [(0, 108), (108, 838), (838, 1858)])
        content = _support.read_json(self.staging / "draft_content.json")
        fills = next(track for track in content["tracks"] if track["name"] == "bar-fill")["segments"]
        self.assertEqual([round(segment["target_timerange"]["start"] * FPS / 1_000_000) for segment in fills],
                         [108, 838])
        for segment in fills:
            groups = {group["property_type"] for group in segment["common_keyframes"]}
            self.assertEqual(groups, {"KFTypePositionX", "KFTypeScaleX"})   # 取值由 test_build_draft 逐值验过
        materials = {item["id"]: item for item in content["materials"]["texts"]}
        subtitles = next(track for track in content["tracks"] if track["name"] == "Subtitles")["segments"]
        texts = [json.loads(materials[segment["material_id"]]["content"])["text"] for segment in subtitles]
        self.assertEqual(texts, ["这一甩", "这条黑 V3", "挂脚要高", "换脚再来", "这一甩", "白 5.10c", "站起来"])

    def test_collection_upstream_evidence_is_rechecked_by_plan_and_staging_audits(self):
        """plan 写完后只改 phases：不写新计划，原 plan 与已建 staging 也都必须失效。"""
        evidence_path = _support.make_file(self.root / "holds" / "phases.json", b"reviewed-phases-v1")
        self.plan["evidence"] = [{
            "route": "black-v3", "kind": "phases", "path": "holds/phases.json",
            "sha256": _support.sha256_file(evidence_path)}]
        _support.write_json(self.plan_path, self.plan)

        before = _support.run_cli("audit_draft.py", "--plan", self.plan_path)
        self.assertEqual(before.returncode, 0, before.stdout + before.stderr)
        self.assertEqual(self.build().returncode, 0)
        staged = _support.run_cli("audit_draft.py", self.staging, "--plan", self.plan_path)
        self.assertEqual(staged.returncode, 0, staged.stdout + staged.stderr)

        evidence_path.write_bytes(b"reviewed-phases-v2")
        for target in ((), (self.staging,)):
            with self.subTest(target=target):
                result = _support.run_cli("audit_draft.py", *target, "--plan", self.plan_path)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("evidence[0]", result.stdout)
                self.assertIn("phases", result.stdout)
                self.assertIn("旧章节计划已失效", result.stdout)

    def test_a_degraded_route_keeps_the_other_collection_chapter_auditable(self):
        """合集形状允许一条显式降级：白线路去掉图卡并记原因，黑线路 HUD 与两条进度关键帧不受影响。"""
        self.plan["sources"] = [source for source in self.plan["sources"]
                                if source["id"] != "card_white-510c"]
        self.plan["segments"] = [segment for segment in self.plan["segments"]
                                 if segment["id"] != "card_white-510c"]
        white = next(chapter for chapter in self.plan["chapters"] if chapter["id"] == "white-510c")
        white["segment_ids"].remove("card_white-510c")
        self.plan["notes"] = {"degradations": {"white-510c": {
            "reason": "reference_review_required", "note": "唯一参考攀爬遍尚未批准；不回退全片 v1"}}}
        _support.write_json(self.plan_path, self.plan)

        before = _support.run_cli("audit_draft.py", "--plan", self.plan_path)
        self.assertEqual(before.returncode, 0, before.stdout + before.stderr)
        built = self.build()
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        after = _support.run_cli("audit_draft.py", self.staging, "--plan", self.plan_path)
        self.assertEqual(after.returncode, 0, after.stdout + after.stderr)
        self.assertIn("KFTypePositionX×2 KFTypeScaleX×2", after.stdout)
        timeline = _support.read_json(self.staging / "timeline.json")
        self.assertEqual([chapter["id"] for chapter in timeline["chapters"]],
                         ["opening", "black-v3", "white-510c"])
        self.assertIn("progress-badges", {track["name"] for track in timeline["video"]})


if __name__ == "__main__":
    unittest.main()
