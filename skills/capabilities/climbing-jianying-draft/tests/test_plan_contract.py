# -*- coding: utf-8 -*-
"""chapter_plan_v1 契约 schema：合规样例必过，反例必拒，每条形状规则各有一份反例。

fixtures/ 里的四份文件：
- chapter_plan_v1.valid.json    合规样例（契约夹具的「合规样例」）
- chapter_plan_v1.invalid.json  旧难点讲解的 director plan 原样（「必须被拒绝的反例」）
- old_boulder_chapter_plan.json / old_difficulty_chapter_plan.json
  两个旧项目的真实 plan（去掉了个人机器路径），用来证明本契约
  在补上媒体描述后装得下真实计划。
"""
import json
import unittest
from pathlib import Path

import jsonschema
from referencing import Registry, Resource

import _support

FIXTURES = Path(__file__).resolve().parent / "fixtures"
VALID = "chapter_plan_v1.valid.json"


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def fake_media(path, duration):
    """转换旧 plan 时用的占位媒体描述（格式合规，不是真实探测值）。
    媒体描述的 path 是绝对路径（源片准备产出的就是绝对路径）；旧 plan 里的
    目录路径落到目录里的成片文件。"""
    if not path.lower().endswith(".mp4"):
        path = path.rstrip("/") + "/final.mp4"
    return {"path": "/" + path.lstrip("/"), "sha256": "ab" * 32,
            "duration": duration, "width": 2160, "height": 3840,
            "fps": 30.0}


def convert_old_plan(old, durations):
    """旧 chapter_plan_v1 → 本契约的转换（与 references/plan-contract.md 的迁移节一致）：
    每个源补媒体描述（目录路径落到具体成片文件）、anim 改叫 explain、
    anim_subtitle_y 改叫 explain_subtitle_y、源片身份字段并入媒体描述后删除。"""
    plan = {"schema": "climbing_chapter_plan_v1",
            "route_id": old["route_id"], "series": old["series"]}
    plan["sources"] = [
        {"id": source["id"],
         "kind": "explain" if source["kind"] == "anim" else "source",
         "media": fake_media(source["path"], durations[source["id"]])}
        for source in old["sources"]]
    plan["segments"] = [dict(segment) for segment in old["segments"]]
    plan["chapters"] = old["chapters"]
    plan["captions"] = old["captions"]
    plan["breaths"] = old["breaths"]
    if "anim_subtitle_y" in old:
        plan["explain_subtitle_y"] = old["anim_subtitle_y"]
    return plan


class PlanSchemaTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.schema = json.loads(_support.SCHEMA.read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(cls.schema)
        media_path = (_support.SKILL.parent / "climbing-media-prep" / "contracts"
                      / "media_description.schema.json")
        media = json.loads(media_path.read_text(encoding="utf-8"))
        registry = Registry().with_resource(media["$id"], Resource.from_contents(media))
        cls.validator = jsonschema.Draft202012Validator(cls.schema, registry=registry)

    def errors(self, document):
        return [(error.json_path, error.message)
                for error in self.validator.iter_errors(document)]

    def assert_rejected(self, document, needle):
        errors = self.errors(document)
        self.assertTrue(errors, "应当被 schema 拒绝")
        self.assertTrue(any(needle in path or needle in message
                            for path, message in errors),
                        "没有一条错误提到 %r：%s" % (needle, errors))

    def test_media_description_is_reused_from_its_producer(self):
        media = self.schema["$defs"]["media"]
        self.assertEqual(
            media.get("$ref"),
            "../../climbing-media-prep/contracts/media_description.schema.json",
        )
        self.assertNotIn("required", media)
        document = load(VALID)
        document["sources"][0]["media"]["seven_field"] = True
        self.assert_rejected(document, "seven_field")

    def test_valid_sample_passes(self):
        self.assertEqual(self.errors(load(VALID)), [])

    def test_retired_director_plan_is_rejected(self):
        """旧的 crux plan / director plan 不再支持：没有 chapters、源片没有媒体描述、
        动画源还叫 anim、标题卡是独立字段。"""
        errors = self.errors(load("chapter_plan_v1.invalid.json"))

        def reported(path, needle):
            return any(item_path == path and needle in message
                       for item_path, message in errors)

        # 缺必填字段的错误报在父节点上
        self.assertTrue(reported("$", "'schema' is a required property"), errors)
        self.assertTrue(reported("$", "'chapters' is a required property"), errors)
        self.assertTrue(reported("$.sources[0]", "'media' is a required"), errors)
        self.assertTrue(reported("$.sources[1].kind", "'anim'"), errors)
        self.assertTrue(reported("$.segments[2]", "Additional properties"), errors)

    def test_each_shape_rule_has_a_counterexample(self):
        cases = [
            ("没有 chapters", lambda p: p.pop("chapters"), "chapters"),
            ("章节没有 segment_ids",
             lambda p: p["chapters"][0].pop("segment_ids"), "segment_ids"),
            ("schema 名不是 climbing_chapter_plan_v1",
             lambda p: p.update(schema="climbing_crux_plan_v1"),
             "climbing_chapter_plan_v1"),
            ("源片没有媒体描述", lambda p: p["sources"][0].pop("media"), "media"),
            ("媒体描述缺 sha256",
             lambda p: p["sources"][0]["media"].pop("sha256"), "sha256"),
            ("媒体描述缺 fps", lambda p: p["sources"][0]["media"].pop("fps"), "fps"),
            ("sha256 不是 64 位小写十六进制",
             lambda p: p["sources"][0]["media"].update(sha256="ABC"), "does not match"),
            ("媒体描述的 path 写成了相对路径（源片准备产出的是绝对路径）",
             lambda p: p["sources"][0]["media"].update(path="assets/source.mp4"),
             "assets/source.mp4"),
            ("讲解段源的 kind 还叫 anim",
             lambda p: p["sources"][1].update(kind="anim"), "'anim'"),
            ("静帧源带的是视频媒体描述",
             lambda p: p["sources"][3]["media"].update(duration=2.6, fps=30.0),
             "sources[3].media"),
            ("静帧图片描述缺 width",
             lambda p: p["sources"][3]["media"].pop("width"), "width"),
            ("时间线段没有入点", lambda p: p["segments"][0].pop("in"), "'in'"),
            ("时间线段写了未声明的字段",
             lambda p: p["segments"][0].update(src_id="v01"), "src_id"),
            ("时间线段的角色含大写与连字符",
             lambda p: p["segments"][0].update(role="Main-Body"), "does not match"),
            ("叠加图层片段同时写了 chapter 与 span",
             lambda p: p["overlays"][1]["clips"][0].update(span="all"),
             "overlays[1].clips[0]"),
            ("叠加图层片段既没有 chapter 也没有 span",
             lambda p: p["overlays"][1]["clips"][0].pop("chapter"),
             "overlays[1].clips[0]"),
            ("叠加图层片段没有图片描述",
             lambda p: p["overlays"][1]["clips"][0].pop("image"), "image"),
            ("叠图层名占用 footage",
             lambda p: p["overlays"][0].update(name="footage"), "footage"),
            ("叠图层名占用 Subtitles",
             lambda p: p["overlays"][0].update(name="Subtitles"), "Subtitles"),
            ("plan 里有未知顶层字段",
             lambda p: p.update(revision_v3={"date": "2026-12-07"}), "revision_v3"),
        ]
        for label, mutate, needle in cases:
            with self.subTest(label):
                document = load(VALID)
                mutate(document)
                self.assert_rejected(document, needle)

    def test_segment_scoped_overlay_is_valid_and_exclusive(self):
        document = load(VALID)
        clip = document["overlays"][1]["clips"][0]
        clip.pop("chapter")
        clip["segment"] = document["chapters"][2]["segment_ids"][0]
        self.assertEqual(self.errors(document), [])
        clip["span"] = "all"
        self.assert_rejected(document, "overlays[1].clips[0]")

    def test_old_plans_fit_once_media_descriptors_are_embedded(self):
        """两份旧项目的真实 plan：补上媒体描述、改两个名字后必须合规。"""
        boulder = load("old_boulder_chapter_plan.json")
        self.assertEqual(self.errors(convert_old_plan(
            boulder, {"v01": 90.0})), [])

        difficulty = load("old_difficulty_chapter_plan.json")
        self.assertEqual(self.errors(convert_old_plan(
            difficulty, {"v01": 223.5, "readline": 43.5, "flow01": 21.0})), [])

    def test_fit_is_optional_additive_and_only_fill_with_a_pixel_anchor(self):
        """fit 是纯增量字段：不写即 contain；写了只能是 mode=fill，anchor 是两个数的源像素。
        其它 mode、三维锚点、多出的键一律拒绝（additionalProperties 仍为 false）。"""
        document = load(VALID)
        self.assertEqual(self.errors(document), [])
        document["sources"][0]["fit"] = {"mode": "fill", "anchor": [960, 540]}
        self.assertEqual(self.errors(document), [])
        document["sources"][0]["fit"] = {"mode": "fill"}
        self.assertEqual(self.errors(document), [])

        for label, fit, needle in (
                ("mode 不是 fill", {"mode": "contain"}, "fit.mode"),
                ("缺 mode", {"anchor": [1, 2]}, "fit"),
                ("锚点三个数", {"mode": "fill", "anchor": [1, 2, 3]}, "anchor"),
                ("锚点一个数", {"mode": "fill", "anchor": [1]}, "anchor"),
                ("锚点不是数", {"mode": "fill", "anchor": ["a", 2]}, "anchor"),
                ("fit 里多出的键", {"mode": "fill", "crop": 0.5}, "crop")):
            with self.subTest(label):
                document = load(VALID)
                document["sources"][0]["fit"] = fit
                self.assert_rejected(document, needle)

    def test_collection_evidence_is_optional_but_strongly_shaped_when_present(self):
        document = load("chapter_plan_v1.collection.json")
        self.assertEqual(self.errors(document), [])
        for label, mutate, needle in (
                ("证据缺 sha256", lambda p: p["evidence"][0].pop("sha256"), "sha256"),
                ("证据缺线路", lambda p: p["evidence"][0].pop("route"), "route"),
                ("证据 kind 含大写", lambda p: p["evidence"][0].update(kind="Reveal"), "kind"),
                ("证据多出字段", lambda p: p["evidence"][0].update(note="x"), "note")):
            with self.subTest(label):
                broken = load("chapter_plan_v1.collection.json")
                mutate(broken)
                self.assert_rejected(broken, needle)


if __name__ == "__main__":
    unittest.main()
