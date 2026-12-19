"""build_plan.py：合集清单 + 身份记录 + 每条线路的字幕 → 章节计划（chapter_plan_v1）。

只测公开接口（命令行）：测试不调真实生产者，身份记录、字幕条、词级账本都是现成的样例；
产出的 plan 用 climbing-jianying-draft 的 schema 校验，按仓库内相对路径引用它。
"""
import copy
import os
import tempfile
import unittest
from pathlib import Path

from support import (FIXTURES, make_project, norm, read_json, run_cli, schema,
                     sha256_file, single_route_list, validate, write_json)


class BuildPlanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = make_project(Path(tmp.name))

    def build(self, *extra):
        return run_cli("build_plan", self.project["list_path"], *extra)

    def test_plan_of_a_single_route_passes_the_chapter_plan_schema(self):
        write_json(self.project["list_path"], single_route_list())
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = read_json(self.project["plan_path"])
        validate(plan, schema("climbing-jianying-draft", "chapter_plan_v1.schema.json"))

    def test_source_embeds_the_identity_media_untouched(self):
        """装配只信 plan 里内嵌的媒体描述：这里必须原样抄身份记录，不自己探测。"""
        write_json(self.project["list_path"], single_route_list())
        self.build()
        plan = read_json(self.project["plan_path"])
        record = read_json(self.project["identity_path"])[0]
        self.assertEqual(plan["sources"],
                         [{"id": "boulder", "kind": "source", "media": record["media"]}])

    def test_source_fit_passes_through_to_the_plan_verbatim(self):
        """清单源上的 fit（横屏源填满画布）原样进 plan 的源条目，不画图、不补默认；
        不写 fit 时 plan 的源条目与从前一样没有这个键。"""
        collection = single_route_list()
        fit = {"mode": "fill", "anchor": [960, 540]}
        collection["sources"][0]["fit"] = fit
        write_json(self.project["list_path"], collection)
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = read_json(self.project["plan_path"])
        validate(plan, schema("climbing-jianying-draft", "chapter_plan_v1.schema.json"))
        self.assertEqual(plan["sources"][0]["fit"], fit)
        # 只透传：源条目其余字段不变
        self.assertEqual(sorted(plan["sources"][0]), ["fit", "id", "kind", "media"])
        self.assertEqual({k: v for k, v in plan["sources"][0].items() if k != "fit"},
                         {"id": "boulder", "kind": "source",
                          "media": read_json(self.project["identity_path"])[0]["media"]})

        write_json(self.project["list_path"], single_route_list())
        self.build()
        self.assertNotIn("fit", read_json(self.project["plan_path"])["sources"][0])

    def test_hooks_then_routes_each_with_their_own_captions(self):
        """钩子排在片头、线路按清单顺序成章；每个源挂自己那份字幕条与词级账本。"""
        collection = read_json(FIXTURES / "collection_list.valid.json")
        del collection["opening"]["title_card"]
        write_json(self.project["list_path"], collection)
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = read_json(self.project["plan_path"])
        validate(plan, schema("climbing-jianying-draft", "chapter_plan_v1.schema.json"))

        self.assertEqual(plan["route_id"], "mellow-new-1207")
        self.assertEqual(plan["series"], "MELLOW · 新线")
        self.assertEqual(
            [(s["id"], s["src"], s["in"], s["out"], s["role"])
             for s in plan["segments"]],
            [("hook_01", "boulder", 55.0, 58.6, "hook"),
             ("black-v3_c01", "boulder", 5.55, 28.38, "main"),
             ("black-v3_c02", "boulder", 28.38, 46.85, "main"),
             ("white-510c_c01", "difficulty", 3.0, None, "main")])
        self.assertEqual(plan["chapters"], [
            {"id": "opening", "title": "开场", "segment_ids": ["hook_01"]},
            {"id": "black-v3", "title": "黑 V3", "short": "黑 V3",
             "segment_ids": ["black-v3_c01", "black-v3_c02"]},
            {"id": "white-510c", "title": "白 5.10c",
             "segment_ids": ["white-510c_c01"]}])
        # 章节按序全覆盖全部时间线段：装配前查的硬规则，这里按清单独立核对一遍
        self.assertEqual([sid for chapter in plan["chapters"]
                          for sid in chapter["segment_ids"]],
                         [segment["id"] for segment in plan["segments"]])

        subs = self.project["project"] / "subs"
        self.assertEqual(
            [(c["src"], norm(c["file"])) for c in plan["captions"]],
            [("boulder", norm(subs / "boulder" / "cues.json")),
             ("difficulty", norm(subs / "difficulty" / "cues.json"))])
        self.assertEqual(
            {key: norm(value) for key, value in plan["breaths"].items()},
            {"boulder": norm(subs / "boulder" / "transcript.json"),
             "difficulty": norm(subs / "difficulty" / "transcript.json")})

    def assert_rejected(self, mutate, *fragments):
        """把清单改坏一处：退出码 1、逐条说明里带着这几个片段、不写 plan。"""
        collection = read_json(FIXTURES / "collection_list.valid.json")
        mutate(collection)
        write_json(self.project["list_path"], collection)
        result = self.build()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        for fragment in fragments:
            self.assertIn(fragment, result.stdout)
        self.assertIn("合集清单不合规，未写计划", result.stdout)
        self.assertFalse(self.project["plan_path"].exists())
        return result

    def test_cut_points_and_references_are_checked_before_writing(self):
        """schema 表达不了的规则在这里查：切点、引用、用不到的源、重名、保留字。"""
        def cut_out_not_after_in(c):
            c["routes"][0]["cuts"][0]["out"] = 5.55
        self.assert_rejected(
            cut_out_not_after_in,
            "routes[0] (black-v3).cuts[0]", "出点 5.55 必须大于入点 5.55")

        def cut_from_undeclared_source(c):
            c["routes"][1]["cuts"][0]["source"] = "nope"
        self.assert_rejected(
            cut_from_undeclared_source,
            "routes[1] (white-510c).cuts[0]", "未在 sources 声明：nope")

        def hook_from_undeclared_source(c):
            c["opening"]["hooks"][0]["source"] = "nope"
        self.assert_rejected(
            hook_from_undeclared_source, "opening.hooks[0]", "未在 sources 声明：nope")

        def source_used_past_its_end(c):
            # 第二条线路用到了源尾，后面又有同一源的区间：源尾之后没有画面了
            c["routes"][1]["cuts"].append(
                {"source": "difficulty", "in": 10.0, "out": 20.0})
        self.assert_rejected(
            source_used_past_its_end,
            "routes[1] (white-510c).cuts[1]", "difficulty 已经用到源尾")

    def test_unused_or_clashing_ids_are_rejected(self):
        def spare_source(c):
            c["sources"].append({"id": "spare", "media": "assets/route-boulder.mp4",
                                 "subs": "subs/boulder"})
        self.assert_rejected(
            spare_source, "sources[2] (spare)", "没有被任何保留区间引用")

        def repeated_route_id(c):
            c["routes"][1]["id"] = "black-v3"
        self.assert_rejected(repeated_route_id, "routes: id 重复：black-v3")

        def repeated_source_id(c):
            c["sources"][1]["id"] = "boulder"
        self.assert_rejected(repeated_source_id, "sources: id 重复：boulder")

        def source_named_like_the_title_card(c):
            c["sources"][0]["id"] = "title_card"
            for cut in c["routes"][0]["cuts"]:
                cut["source"] = "title_card"
            c["opening"]["hooks"][0]["source"] = "title_card"
        self.assert_rejected(
            source_named_like_the_title_card, "sources[0] (title_card)", "留给片头标题卡")

        def route_named_like_the_opening(c):
            c["routes"][0]["id"] = "opening"
        self.assert_rejected(
            route_named_like_the_opening, "routes[0] (opening)", "留给开场")

    def test_shape_errors_are_listed_with_their_json_path(self):
        """形状不对只报形状错误，带 JSON 路径，方便照着改。"""
        def unknown_key(c):
            c["routes"][0]["colour"] = "#1F1F1F"
        result = self.assert_rejected(unknown_key, "schema: $.routes[0].colour")

        def not_an_object(c):
            c["opening"] = ["hook"]
        self.assert_rejected(not_an_object, "schema: $.opening")

    def test_unreadable_list_exits_2(self):
        self.project["list_path"].write_text("{这不是 JSON", encoding="utf-8")
        result = self.build()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("合集清单读不了", result.stdout)
        self.assertFalse(self.project["plan_path"].exists())

    def test_missing_upstream_products_exit_2(self):
        """上游没备齐就停：说清缺的是哪一步的产物，退出码 2，不写 plan。"""
        def assert_stops(fragment, *fragments):
            result = self.build()
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            for expected in (fragment,) + fragments:
                self.assertIn(expected, result.stdout)
            self.assertNotIn("Traceback", result.stderr)
            self.assertFalse(self.project["plan_path"].exists())
            return result

        identity = self.project["identity_path"]
        records = read_json(identity)

        unverified = copy.deepcopy(records)
        unverified[0]["match"] = False
        write_json(identity, unverified)
        assert_stops("sources[0] (boulder)", "没有核对通过")

        write_json(identity, {"not": "an array"})
        assert_stops("身份记录读不了", "不是身份记录的数组")

        identity.unlink()
        assert_stops("身份记录读不了", "identity.json")

        write_json(identity, records)                 # 清单指的副本在身份记录里没有
        valid = read_json(FIXTURES / "collection_list.valid.json")
        renamed = copy.deepcopy(valid)
        renamed["sources"][1]["media"] = "assets/renamed.mp4"
        write_json(self.project["list_path"], renamed)
        assert_stops("sources[1] (difficulty)", "没有身份记录", "climbing-media-prep")
        write_json(self.project["list_path"], valid)

        folder = self.project["project"] / "subs" / "difficulty"
        for name in ("cues.json", "transcript.json"):
            with self.subTest(missing=name):
                gone = folder / name
                keep = gone.read_bytes()
                gone.unlink()
                assert_stops("sources[1] (difficulty)", name, "climbing-transcribe")
                gone.write_bytes(keep)

    def test_without_cards_the_plan_says_it_has_none(self):
        """不带 --cards 的 plan 没有章节卡：打印里说清它只用来给出图定几何。"""
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("未加 --cards", result.stdout)
        self.assertNotIn("overlays", read_json(self.project["plan_path"]))

    def test_cards_flag_lays_the_bar_and_the_title_card_into_the_plan(self):
        """--cards：出章节卡并铺进 plan——四条叠加图层，每章的填充条带进度条左缘，
        片头标题卡成为静帧源与一段 title。"""
        result = self.build("--cards")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = read_json(self.project["plan_path"])
        validate(plan, schema("climbing-jianying-draft", "chapter_plan_v1.schema.json"))

        self.assertEqual([overlay["name"] for overlay in plan["overlays"]],
                         ["bar-base", "bar-cum", "bar-fill", "bar-chip"])
        clips = {overlay["name"]: overlay["clips"] for overlay in plan["overlays"]}
        self.assertEqual([(clip["id"], clip.get("span")) for clip in clips["bar-base"]],
                         [("bar_base", "all")])
        self.assertEqual([(clip["id"], clip["chapter"]) for clip in clips["bar-cum"]],
                         [("bar_cum_white-510c", "white-510c")])     # 第一章没有已播的段
        # 第一章 41.3 s、第二章 82.05 s：48 + 984 × 41.3 / 123.35 = 377
        self.assertEqual(
            [(clip["id"], clip["chapter"], clip["sweep_left"]) for clip in clips["bar-fill"]],
            [("bar_fill_black-v3", "black-v3", 48),
             ("bar_fill_white-510c", "white-510c", 377)])
        self.assertEqual(
            [(clip["id"], clip["chapter"]) for clip in clips["bar-chip"]],
            [("bar_chip_black-v3", "black-v3"), ("bar_chip_white-510c", "white-510c")])

        # 片头标题卡：静帧源 + 一段 role=title，排在钩子之后、线路之前
        still = [source for source in plan["sources"] if source["id"] == "title_card"]
        self.assertEqual(len(still), 1)
        self.assertEqual(still[0]["kind"], "still")
        self.assertEqual(
            [(segment["id"], segment["role"]) for segment in plan["segments"]],
            [("hook_01", "hook"), ("title_card", "title"), ("black-v3_c01", "main"),
             ("black-v3_c02", "main"), ("white-510c_c01", "main")])
        self.assertEqual((plan["segments"][1]["src"], plan["segments"][1]["in"],
                          plan["segments"][1]["out"]), ("title_card", 0, 2.8))
        self.assertEqual(plan["chapters"][0],
                         {"id": "opening", "title": "开场",
                          "segment_ids": ["hook_01", "title_card"]})
        self.assertEqual([sid for chapter in plan["chapters"]
                          for sid in chapter["segment_ids"]],
                         [segment["id"] for segment in plan["segments"]])

        # 每张图都在 draft/assets/ 里，描述与文件一致：路径、sha256、全画布尺寸
        images = [clip["image"] for clips_ in clips.values() for clip in clips_]
        images.append(still[0]["media"])
        self.assertEqual(len(images), 7)
        for image in images:
            with self.subTest(image=image["path"]):
                self.assertEqual(norm(Path(image["path"]).parent), norm(self.project["assets_dir"]))
                self.assertEqual(sha256_file(image["path"]), image["sha256"])
                self.assertEqual((image["width"], image["height"]), (1080, 1920))


if __name__ == "__main__":
    unittest.main()
