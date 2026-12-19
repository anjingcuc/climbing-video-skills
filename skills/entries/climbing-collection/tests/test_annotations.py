"""箭头 / 力量流动标注：清单里声明 hud.annotations 的线路（源是派生主片）→ 核对叠加图层计划与生成它的抱石标注清单，
保留区间按标注窗的 t0/t1 切成不短于 0.4 s 的子段（<线路id>_c01_a01……），每窗的 hud_image 铺在一轨 annotations 上、
按子段绑定；钩子不切不铺；没有标注的线路一字不差。

只测公开接口（命令行）：Guard 的产物目录、叠加图层计划与抱石标注清单都由 support.py 按生产者契约的形状现写，
不调真实引擎。
"""
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from support import (BLACK_HEX, make_project, read_json, run_capability, run_cli, schema,
                     sha256_file, single_route_list, validate, write_badges, write_card,
                     write_declaration, write_derived, write_json, write_overlay_plan, write_reveal)

PLAN = "hud/annotations/overlay_plan.json"
DECLARATION = "draft/annotations.aligned.json"


class AnnotationProject(unittest.TestCase):
    """黑 V3 一条线路（boulder 5.55–28.38 s），源换成派生主片 derived/main/；三个标注窗：
    8.0–9.2 箭头 pull、12.0–14.5 岩点高亮 crux-holds、20.0–24.0 张力 oppose。"""

    WINDOWS = [(8.0, 9.2, ["pull"]), (12.0, 14.5, ["crux-holds"]), (20.0, 24.0, ["oppose"])]
    GROUPS = {"arrows": [("pull", 8.0, 9.2)], "highlights": [("crux-holds", 12.0, 14.5)],
              "tension": [("oppose", 20.0, 24.0)]}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = make_project(Path(tmp.name))
        self.root = self.project["project"]
        self.derived = write_derived(self.root)
        self.plan_doc = write_overlay_plan(self.root, "black-v3", "boulder", self.WINDOWS)
        self.declaration = write_declaration(self.root / DECLARATION, "black-v3", "boulder", **self.GROUPS)

    def annotated_list(self, **route):
        """最小清单：源是派生主片，黑 V3 声明 hud.annotations（项目内相对路径）。"""
        collection = single_route_list()
        collection["sources"][0]["media"] = "derived/main/media.json"
        collection["routes"][0]["hud"] = {"annotations": {"overlay_plan": PLAN, "declaration": DECLARATION}}
        collection["routes"][0].update(route)
        return collection

    def build(self, collection, *extra):
        write_json(self.project["list_path"], collection)
        return run_cli("build_plan", self.project["list_path"], *extra)

    def segments(self, plan):
        return [(segment["id"], segment["src"], segment["in"], segment["out"], segment["role"])
                for segment in plan["segments"]]

    def track(self, plan, name):
        """某一轨的片段 → [(片段 id, 绑定的时间线段, 图片路径)]；没有这一轨返回 None。"""
        overlay = [overlay for overlay in plan.get("overlays", []) if overlay["name"] == name]
        if not overlay:
            return None
        return [(clip["id"], clip["segment"], clip["image"]["path"]) for clip in overlay[0]["clips"]]

    def build_ok(self, collection, *extra):
        result = self.build(collection, *extra)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = read_json(self.project["plan_path"])
        validate(plan, schema("climbing-jianying-draft", "chapter_plan_v1.schema.json"))
        return result, plan

    def hud_image(self, index):
        return self.plan_doc["clips"][index]["hud_image"]["path"]


class AnnotationSegmentTests(AnnotationProject):
    def test_the_cut_is_split_at_the_annotation_windows_and_each_hud_image_binds_its_sub_segment(self):
        """保留区间按三个标注窗的 t0/t1 切成七段：窗外没有片段，窗内每段绑那张 hud_image；
        线路章仍是章（进度条照旧按线路章铺），图卡（若有）仍是章首一段。"""
        result, plan = self.build_ok(self.annotated_list())
        self.assertEqual(self.segments(plan), [
            ("black-v3_c01_a01", "boulder", 5.55, 8.0, "main"),
            ("black-v3_c01_a02", "boulder", 8.0, 9.2, "main"),
            ("black-v3_c01_a03", "boulder", 9.2, 12.0, "main"),
            ("black-v3_c01_a04", "boulder", 12.0, 14.5, "main"),
            ("black-v3_c01_a05", "boulder", 14.5, 20.0, "main"),
            ("black-v3_c01_a06", "boulder", 20.0, 24.0, "main"),
            ("black-v3_c01_a07", "boulder", 24.0, 28.38, "main")])
        self.assertEqual(plan["chapters"], [{"id": "black-v3", "title": "黑 V3", "short": "黑 V3", "segment_ids": [
            "black-v3_c01_a01", "black-v3_c01_a02", "black-v3_c01_a03", "black-v3_c01_a04",
            "black-v3_c01_a05", "black-v3_c01_a06", "black-v3_c01_a07"]}])
        # 只有一轨，片段按时间线段铺设，图就是叠加图层计划里的 hud_image（path、sha256、尺寸原样）
        self.assertEqual([overlay["name"] for overlay in plan["overlays"]], ["annotations"])
        self.assertEqual(self.track(plan, "annotations"), [
            ("annotation_black-v3_c01_a02", "black-v3_c01_a02", self.hud_image(0)),
            ("annotation_black-v3_c01_a04", "black-v3_c01_a04", self.hud_image(1)),
            ("annotation_black-v3_c01_a06", "black-v3_c01_a06", self.hud_image(2))])
        clips = plan["overlays"][0]["clips"]
        for clip, window in zip(clips, self.plan_doc["clips"]):
            self.assertEqual(clip["image"], window["hud_image"])
            self.assertEqual(sorted(clip), ["id", "image", "segment"])
        # id 空间：时间线段与叠加片段各不重名、彼此也不重名
        ids = [segment["id"] for segment in plan["segments"]] + [clip["id"] for clip in clips]
        self.assertEqual(len(ids), len(set(ids)), ids)
        # 源是派生主片的媒体描述，一字不改
        self.assertEqual(plan["sources"][0]["media"], self.derived["descriptor"])
        self.assertNotIn("progress:", result.stdout)
        self.assertNotIn("annotations:", result.stdout)

    def test_notes_record_the_products_and_the_annotations_they_carry(self):
        """plan 的 notes 记下这条线路的标注来自哪份计划、哪份清单（路径与 sha256）、哪几个标注；装配不读。"""
        _, plan = self.build_ok(self.annotated_list())
        self.assertEqual(plan["notes"], {"annotations": {"black-v3": {
            "source": "boulder", "annotations": ["pull", "crux-holds", "oppose"], "clips": 3,
            "overlay_plan": str(self.root / PLAN), "overlay_plan_sha256": sha256_file(self.root / PLAN),
            "declaration": str(self.root / DECLARATION),
            "declaration_sha256": sha256_file(self.root / DECLARATION)}}})

    def test_windows_outside_the_kept_cut_bind_nothing(self):
        """标注窗全在保留区间之外：区间不切、没有片段，也就没有这一轨；子段仍按 _a01 命名。"""
        write_overlay_plan(self.root, "black-v3", "boulder", [(30.0, 32.0, ["pull"]), (40.0, 42.0, ["pull"])])
        _, plan = self.build_ok(self.annotated_list())
        self.assertEqual(self.segments(plan), [("black-v3_c01_a01", "boulder", 5.55, 28.38, "main")])
        self.assertNotIn("overlays", plan)

    def test_a_window_straddling_the_cut_start_extends_to_the_cut(self):
        """标注窗从保留区间之前就开始（3.0–10.0 s）：这张 HUD 从区间入点铺到 10.0 s；
        末窗 27.9 s 才开始、到出点 28.38 s 还剩 0.48 s，够一段，照常成段。"""
        windows = [(3.0, 10.0, ["pull"]), (27.9, 28.3, ["crux-holds"])]
        write_overlay_plan(self.root, "black-v3", "boulder", windows)
        _, plan = self.build_ok(self.annotated_list())
        self.assertEqual(self.segments(plan), [
            ("black-v3_c01_a01", "boulder", 5.55, 10.0, "main"),
            ("black-v3_c01_a02", "boulder", 10.0, 27.9, "main"),
            ("black-v3_c01_a03", "boulder", 27.9, 28.38, "main")])
        self.assertEqual([clip[1] for clip in self.track(plan, "annotations")],
                         ["black-v3_c01_a01", "black-v3_c01_a03"])

    def test_a_window_starting_just_after_the_cut_leaves_a_short_lead_piece_without_hud(self):
        """窗在入点后 0.45 s 才开始（6.0 s）：入点到窗头够一段，这一段没有 HUD，窗从 6.0 s 起铺。"""
        write_overlay_plan(self.root, "black-v3", "boulder", [(6.0, 10.0, ["pull"])])
        _, plan = self.build_ok(self.annotated_list())
        self.assertEqual(self.segments(plan), [
            ("black-v3_c01_a01", "boulder", 5.55, 6.0, "main"),
            ("black-v3_c01_a02", "boulder", 6.0, 10.0, "main"),
            ("black-v3_c01_a03", "boulder", 10.0, 28.38, "main")])
        self.assertEqual([clip[1] for clip in self.track(plan, "annotations")], ["black-v3_c01_a02"])

    def test_short_edges_merge_like_badges_and_say_so(self):
        """窗在入点后 0.1 s 才开始：入点到窗不够一段，这张 HUD 从入点铺起（最多早显示不到 0.4 s）；
        窗在出点前 0.2 s 结束：零头并入前一段，这张 HUD 铺到出点。stdout 的 annotations: 行记下两处。"""
        write_overlay_plan(self.root, "black-v3", "boulder", [(9.9, 20.0, ["pull"]), (26.0, 28.2, ["crux-holds"])])
        result, plan = self.build_ok(self.annotated_list(cuts=[{"source": "boulder", "in": 9.8, "out": 28.38}]))
        self.assertEqual(self.segments(plan), [
            ("black-v3_c01_a01", "boulder", 9.8, 20.0, "main"),
            ("black-v3_c01_a02", "boulder", 20.0, 26.0, "main"),
            ("black-v3_c01_a03", "boulder", 26.0, 28.38, "main")])
        self.assertEqual([clip[1] for clip in self.track(plan, "annotations")],
                         ["black-v3_c01_a01", "black-v3_c01_a03"])
        self.assertIn("annotations: routes[0] (black-v3).hud.annotations cuts[0] 入点到标注窗 boulder_000"
                      " 只有 0.10 s，不足 0.4 s，boulder_000 从入点 9.80 铺起", result.stdout)
        self.assertIn("annotations: routes[0] (black-v3).hud.annotations cuts[0] 标注窗 boulder_001"
                      " 之后只剩 0.18 s，不足 0.4 s，boulder_001 铺到 28.38", result.stdout)

    def test_each_cut_is_split_on_its_own_and_a_cut_to_the_source_end_keeps_null(self):
        """两刀各自切子段、各自从 _a01 数起；用到源尾的那一刀，末段的 out 仍是 null。"""
        write_overlay_plan(self.root, "black-v3", "boulder", [(8.0, 9.0, ["pull"]), (14.0, 16.0, ["crux-holds"])])
        _, plan = self.build_ok(self.annotated_list(cuts=[
            {"source": "boulder", "in": 5.0, "out": 12.0},
            {"source": "boulder", "in": 12.5, "out": None}]))
        self.assertEqual(self.segments(plan), [
            ("black-v3_c01_a01", "boulder", 5.0, 8.0, "main"),
            ("black-v3_c01_a02", "boulder", 8.0, 9.0, "main"),
            ("black-v3_c01_a03", "boulder", 9.0, 12.0, "main"),
            ("black-v3_c02_a01", "boulder", 12.5, 14.0, "main"),
            ("black-v3_c02_a02", "boulder", 14.0, 16.0, "main"),
            ("black-v3_c02_a03", "boulder", 16.0, None, "main")])
        self.assertEqual([(clip[0], clip[1]) for clip in self.track(plan, "annotations")], [
            ("annotation_black-v3_c01_a02", "black-v3_c01_a02"),
            ("annotation_black-v3_c02_a02", "black-v3_c02_a02")])

    def test_hooks_are_never_annotated(self):
        """钩子从同一份派生主片截取，窗口压着标注窗也不切、不铺：标注只绑线路的子段。"""
        collection = self.annotated_list()
        collection["opening"] = {"hooks": [{"source": "boulder", "in": 7.0, "out": 9.5}]}
        _, plan = self.build_ok(collection)
        self.assertEqual(self.segments(plan)[:2], [("hook_01", "boulder", 7.0, 9.5, "hook"),
                                                   ("black-v3_c01_a01", "boulder", 5.55, 8.0, "main")])
        self.assertEqual([clip[1] for clip in self.track(plan, "annotations")],
                         ["black-v3_c01_a02", "black-v3_c01_a04", "black-v3_c01_a06"])

    def test_a_hook_over_an_annotation_window_of_a_derived_film_warns_about_the_baked_wall_layer(self):
        """钩子取自派生主片、窗口压着这条线路的标注窗（7.0–9.5 s 压着 8.0–9.2 s 的 boulder_000）：墙面层
        已烘进画面，这段预告会带着箭头播出——stdout 点名钩子、标注窗与重叠，退出码不变，plan 照出；
        不压标注窗的钩子不提。"""
        collection = self.annotated_list()
        collection["opening"] = {"hooks": [
            {"source": "boulder", "in": 7.0, "out": 9.5}, {"source": "boulder", "in": 25.0, "out": 27.0}]}
        result, plan = self.build_ok(collection)
        self.assertEqual([segment["id"] for segment in plan["segments"]][:2], ["hook_01", "hook_02"])
        self.assertIn("hooks: hook_01（boulder 7.00–9.50 s）压着 black-v3 的标注窗 boulder_000（8.00–9.20 s），"
                      "重叠 8.00–9.20 s 共 1.20 s——钩子取自派生主片，墙面层已烘进画面，这段预告会带着"
                      "箭头 / 岩点高亮播出；要干净的钩子，换一个不压标注窗的窗口", result.stdout)
        self.assertEqual(result.stdout.count("hooks:"), 1)

    def test_the_card_stays_first_and_the_annotations_track_sits_under_the_bar(self):
        """--cards：图卡仍是章首一段；annotations 一轨在进度条四层之下。"""
        write_card(self.root / "draft" / "cards" / "card_black-v3.png")
        write_card(self.root / "draft" / "cards" / "card_white-510c.png")
        collection = self.annotated_list(card={"image": "draft/cards/card_black-v3.png"})
        collection["sources"].append({"id": "difficulty", "media": "assets/route-difficulty.mp4",
                                      "subs": "subs/difficulty"})
        collection["routes"].append({
            "id": "white-510c", "title": "白 5.10c", "color": "#F4F4F4",
            "card": {"image": "draft/cards/card_white-510c.png"},
            "cuts": [{"source": "difficulty", "in": 3.0, "out": 20.0}]})
        _, plan = self.build_ok(collection, "--cards")
        self.assertEqual([(segment["id"], segment["role"]) for segment in plan["segments"]][:3],
                         [("card_black-v3", "card"), ("black-v3_c01_a01", "main"), ("black-v3_c01_a02", "main")])
        self.assertEqual([overlay["name"] for overlay in plan["overlays"]],
                         ["annotations", "bar-base", "bar-cum", "bar-fill", "bar-chip"])

    def test_a_route_without_annotations_keeps_the_plain_plan_even_on_a_derived_film(self):
        """去掉 hud.annotations：派生主片上的这条线路照旧每刀一段、名字不带 _a、没有叠加轨、没有 notes。"""
        collection = self.annotated_list()
        del collection["routes"][0]["hud"]
        _, plan = self.build_ok(collection)
        self.assertEqual(self.segments(plan), [("black-v3_c01", "boulder", 5.55, 28.38, "main")])
        self.assertNotIn("overlays", plan)
        self.assertNotIn("notes", plan)


class AnnotationRejectionTests(AnnotationProject):
    """标注的两份产物读不了退出码 2；与这条线路、抱石标注清单对不上退出码 1（清单不合规）；都不写 plan。"""

    def assert_stops(self, code, *fragments):
        result = self.build(self.annotated_list())
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        for fragment in fragments:
            self.assertIn(fragment, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(self.project["plan_path"].exists())
        if code == 1:
            self.assertIn("routes[0] (black-v3).hud.annotations", result.stdout)
            self.assertIn("合集清单不合规，未写计划", result.stdout)
        else:
            self.assertNotIn("合集清单不合规", result.stdout)
        return result

    def rewrite_plan(self, **change):
        self.plan_doc.update(change)
        return write_json(self.root / PLAN, self.plan_doc)

    def rewrite_plan_clips(self, index, **change):
        self.plan_doc["clips"][index].update(change)
        return write_json(self.root / PLAN, self.plan_doc)

    def test_read_failures_exit_2(self):
        """计划或清单缺失、坏掉，hud_image 缺失或不是图：上游产物读不了。"""
        hud = Path(self.hud_image(0))
        keep = hud.read_bytes()
        cases = ("missing_plan", "malformed_plan", "missing_declaration", "malformed_declaration",
                 "missing_hud_image", "unreadable_hud_image")
        for case in cases:
            with self.subTest(case=case):
                if case == "missing_plan":
                    (self.root / PLAN).unlink()
                elif case == "malformed_plan":
                    (self.root / PLAN).write_text("{not-json", encoding="utf-8")
                elif case == "missing_declaration":
                    (self.root / DECLARATION).unlink()
                elif case == "malformed_declaration":
                    (self.root / DECLARATION).write_text("{not-json", encoding="utf-8")
                elif case == "missing_hud_image":
                    hud.unlink()
                else:
                    hud.write_bytes(b"\x89PNG\r\n\x1a\n" + b"garbage" * 20)
                self.assert_stops(2, "hud.annotations")
                write_overlay_plan(self.root, "black-v3", "boulder", self.WINDOWS)
                write_declaration(self.root / DECLARATION, "black-v3", "boulder", **self.GROUPS)

    def test_annotations_need_a_derived_film_as_the_route_source(self):
        """墙面层由主片 Guard 烘进派生主片：源还是本地副本的线路不能声明标注。"""
        collection = self.annotated_list()
        collection["sources"][0]["media"] = "assets/route-boulder.mp4"
        result = self.build(collection)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("routes[0] (black-v3).hud.annotations: 这条线路的 cuts 取自 boulder，是本地副本不是派生主片",
                      result.stdout)
        self.assertIn("合集清单不合规，未写计划", result.stdout)
        self.assertFalse(self.project["plan_path"].exists())

    def test_the_plan_must_name_this_route_and_its_sources(self):
        """route_id 是这条线路的 id，src 与每窗的 src 是这条线路 cuts 所用的源：对不上就不收。"""
        self.rewrite_plan(route_id="white-510c")
        self.assert_stops(1, "叠加图层计划的 route_id 是 white-510c，不是这条线路的 id black-v3")
        write_overlay_plan(self.root, "black-v3", "difficulty", self.WINDOWS)
        self.assert_stops(1, "叠加图层计划的 src 是 difficulty，不是这条线路 cuts 所用的源（boulder）")
        write_overlay_plan(self.root, "black-v3", "boulder", self.WINDOWS)
        self.rewrite_plan_clips(1, src="difficulty")
        self.assert_stops(1, "clips[1] (boulder_001) 的 src 是 difficulty，不是这条线路 cuts 所用的源（boulder）")

    def test_technique_cards_and_principle_bars_are_refused_by_name(self):
        """合集只声明箭头、力量流动与岩点高亮：窗口里画了技术卡或原理条就拒绝，并点名是哪一条。"""
        write_declaration(self.root / DECLARATION, "black-v3", "boulder",
                          prompts=[("steady", 8.0, 9.2)], highlights=self.GROUPS["highlights"],
                          tension=self.GROUPS["tension"])
        self.rewrite_plan_clips(0, annotation_ids=["steady"])
        self.assert_stops(1, "标注 steady 是技术卡——合集不做技术卡与原理条（那是抱石讲解的深度）")

        write_declaration(self.root / DECLARATION, "black-v3", "boulder",
                          arrows=self.GROUPS["arrows"], highlights=self.GROUPS["highlights"],
                          principle=[("cite", 20.0, 24.0)])
        self.rewrite_plan_clips(0, annotation_ids=["pull"])
        self.rewrite_plan_clips(2, annotation_ids=["cite"])
        result = self.assert_stops(1, "标注 cite 是原理条——合集不做技术卡与原理条")
        self.assertNotIn("steady", result.stdout)

    def test_every_other_kind_is_accepted_including_sampled_force_flow_windows(self):
        """箭头、岩点高亮、facing、tension、flow、contact 六类都收；facing / tension / contact 被引擎按 0.4 s
        采样切成不足 1.2 s 的小窗也算一条标注——1.2 s 量的是清单里声明的窗口。"""
        windows = [(8.0, 9.2, ["pull"]), (12.0, 14.5, ["crux-holds"]), (20.0, 20.4, ["grip"]),
                   (20.4, 20.8, ["grip"]), (20.8, 21.2, ["grip"]), (21.2, 21.6, ["grip"]),
                   (30.0, 31.5, ["band"]), (40.0, 42.0, ["contact_0"]), (50.0, 52.0, ["oppose"])]
        write_overlay_plan(self.root, "black-v3", "boulder", windows)
        write_declaration(self.root / DECLARATION, "black-v3", "boulder",
                          arrows=self.GROUPS["arrows"], highlights=self.GROUPS["highlights"],
                          facing=[("grip", 20.0, 21.6)], flow=[("band", 30.0, 31.5)],
                          contact=[(40.0, 42.0)], tension=[("oppose", 50.0, 52.0)])
        _, plan = self.build_ok(self.annotated_list())
        # 20.0–21.6 的四个采样窗各自成段，都铺 facing 那张 HUD；40–42 的接触窗没有标注 id 也照铺
        self.assertEqual([(clip["id"], clip["segment"]) for clip in plan["overlays"][0]["clips"]], [
            ("annotation_black-v3_c01_a02", "black-v3_c01_a02"),
            ("annotation_black-v3_c01_a04", "black-v3_c01_a04"),
            ("annotation_black-v3_c01_a06", "black-v3_c01_a06"),
            ("annotation_black-v3_c01_a07", "black-v3_c01_a07"),
            ("annotation_black-v3_c01_a08", "black-v3_c01_a08"),
            ("annotation_black-v3_c01_a09", "black-v3_c01_a09")])
        self.assertEqual(plan["notes"]["annotations"]["black-v3"]["annotations"],
                         ["pull", "crux-holds", "grip", "band", "contact_0", "oppose"])
        self.assertEqual(plan["notes"]["annotations"]["black-v3"]["clips"], 9)

    def test_at_most_six_annotations_per_route(self):
        """第七条标注就拒绝：说出有几条、哪几条。"""
        windows = [(float(5 + 2 * i), 6.5 + 2 * i, ["a%d" % i]) for i in range(7)]
        write_overlay_plan(self.root, "black-v3", "boulder", windows)
        write_declaration(self.root / DECLARATION, "black-v3", "boulder",
                          arrows=[("a%d" % i, 5.0 + 2 * i, 6.5 + 2 * i) for i in range(7)])
        self.assert_stops(1, "这条线路有 7 条标注（a0、a1、a2、a3、a4、a5、a6），超过 6 条")
        write_overlay_plan(self.root, "black-v3", "boulder", windows[:6])
        write_declaration(self.root / DECLARATION, "black-v3", "boulder",
                          arrows=[("a%d" % i, 5.0 + 2 * i, 6.5 + 2 * i) for i in range(6)])
        _, plan = self.build_ok(self.annotated_list())
        self.assertEqual(len(plan["overlays"][0]["clips"]), 6)

    def test_each_annotation_lasts_at_least_1_2_seconds(self):
        """声明的窗口不足 1.2 s 就拒绝（即使引擎把 HUD 铺到了更长的窗）；没对齐的箭头（只有 cue、
        没有 t0/t1）也拒绝。"""
        write_declaration(self.root / DECLARATION, "black-v3", "boulder",
                          arrows=[("pull", 8.0, 9.0)], highlights=self.GROUPS["highlights"],
                          tension=self.GROUPS["tension"])
        self.assert_stops(1, "标注 pull 的窗口 8.00–9.00 s 只有 1.00 s，不足 1.2 s")
        declaration = read_json(self.root / DECLARATION)
        declaration["arrows"][0]["cue"] = ["发力"]
        for key in ("t0", "t1"):
            del declaration["arrows"][0][key]
        write_json(self.root / DECLARATION, declaration)
        self.assert_stops(1, "抱石标注清单里的 pull 没有 t0/t1", "annotations.aligned.json")

    def test_duplicate_annotation_ids_that_cannot_be_told_apart_are_refused(self):
        """抱石标注清单里三条箭头都叫 pull：标注引擎给第二处加组名前缀（arrows:pull），第三处就重名且
        无法区分、重不出计划；合集同样拒绝并点名，不悄悄按最后一条算。两处同名（引擎分得开）照收。"""
        write_declaration(self.root / DECLARATION, "black-v3", "boulder",
                          arrows=[("pull", 8.0, 9.2), ("pull", 10.0, 11.2), ("pull", 12.0, 13.2)],
                          highlights=self.GROUPS["highlights"], tension=self.GROUPS["tension"])
        self.assert_stops(1, "抱石标注清单里的标注 id 重复且无法区分：arrows:pull", "换 id")
        write_declaration(self.root / DECLARATION, "black-v3", "boulder",
                          arrows=[("pull", 8.0, 9.2), ("pull", 12.0, 13.2)],
                          highlights=self.GROUPS["highlights"], tension=self.GROUPS["tension"])
        _, plan = self.build_ok(self.annotated_list())
        self.assertEqual(plan["notes"]["annotations"]["black-v3"]["annotations"], ["pull", "crux-holds", "oppose"])

    def test_unknown_annotation_ids_and_legacy_single_layer_clips_are_refused(self):
        """窗口里的标注 id 在清单里找不到，或窗口只有旧的单层 image：都不收。"""
        self.rewrite_plan_clips(0, annotation_ids=["ghost"])
        self.assert_stops(1, "clips[0] (boulder_000) 画的标注 ghost 在抱石标注清单里找不到")
        write_overlay_plan(self.root, "black-v3", "boulder", self.WINDOWS)
        clip = self.plan_doc["clips"][0]
        for key in ("wall_image", "hud_image"):
            del clip[key]
        write_json(self.root / PLAN, self.plan_doc)
        self.assert_stops(1, "clips[0] (boulder_000) 只有旧的单层 image，没有 hud_image")

    def test_products_are_checked_against_their_producer_contracts(self):
        """计划按叠加图层计划契约、清单按抱石标注清单契约查形状。"""
        plan = dict(self.plan_doc)
        del plan["warnings"]
        write_json(self.root / PLAN, plan)
        self.assert_stops(1, "叠加图层计划 %s 不符合 climbing_boulder_overlay_plan_v1" % PLAN,
                          "schema: $：'warnings' is a required property")
        write_json(self.root / PLAN, self.plan_doc)
        declaration = dict(self.declaration)
        del declaration["src"]
        write_json(self.root / DECLARATION, declaration)
        self.assert_stops(1, "抱石标注清单 %s 不符合 climbing_boulder_annotations_v1" % DECLARATION,
                          "schema: $：'src' is a required property")

    def test_hud_images_must_be_full_canvas_pngs_matching_the_plan(self):
        """每窗的 hud_image 是全画布 1080×1920 的 PNG，尺寸与 sha256 与计划记录一致。"""
        hud = Path(self.hud_image(1))
        Image.new("RGBA", (720, 1280), (0, 0, 0, 0)).save(hud, format="PNG")
        self.assert_stops(1, "clips[1] (boulder_001) 的 hud_image", "PNG 720×1280", "1080×1920")
        Image.new("RGBA", (1080, 1920), (9, 30, 44, 255)).save(hud, format="PNG")
        self.assert_stops(1, "clips[1] (boulder_001) 的 hud_image", "sha256 与叠加图层计划记录的不符")

    def test_overlapping_windows_are_refused(self):
        """同一时刻只能铺一张 HUD：窗口重叠的计划不收。"""
        write_overlay_plan(self.root, "black-v3", "boulder", [(8.0, 10.0, ["pull"]), (9.0, 11.0, ["crux-holds"])])
        write_declaration(self.root / DECLARATION, "black-v3", "boulder",
                          arrows=[("pull", 8.0, 10.0)], highlights=[("crux-holds", 9.0, 11.0)])
        self.assert_stops(1, "标注窗 boulder_000（8.00–10.00 s）与 boulder_001（9.00–11.00 s）重叠")

    def test_a_route_may_not_take_the_name_of_an_annotation_clip(self):
        """标注片段叫 annotation_<时间线段 id>：线路不能叫 annotation_<另一条有标注的线路 id>。"""
        collection = self.annotated_list()
        collection["sources"].append({"id": "difficulty", "media": "assets/route-difficulty.mp4",
                                      "subs": "subs/difficulty"})
        collection["routes"].append({
            "id": "annotation_black-v3", "title": "粉 V2", "color": "#F0A0C0",
            "cuts": [{"source": "difficulty", "in": 3.0, "out": 20.0}]})
        result = self.build(collection)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("routes[1] (annotation_black-v3): id 留给 black-v3 的箭头标注片段，换一个", result.stdout)
        self.assertFalse(self.project["plan_path"].exists())

    def test_every_bad_annotation_route_is_listed_at_once(self):
        """两条线路的标注都不合格：一次列全。"""
        self.rewrite_plan_clips(0, annotation_ids=["ghost"])
        collection = self.annotated_list()
        collection["sources"].append({"id": "difficulty", "media": "assets/route-difficulty.mp4",
                                      "subs": "subs/difficulty"})
        collection["routes"].append({
            "id": "white-510c", "title": "白 5.10c", "color": "#F4F4F4",
            "cuts": [{"source": "difficulty", "in": 3.0, "out": 20.0}],
            "hud": {"annotations": {"overlay_plan": PLAN, "declaration": DECLARATION}}})
        result = self.build(collection)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("routes[0] (black-v3).hud.annotations: clips[0] (boulder_000) 画的标注 ghost", result.stdout)
        self.assertIn("routes[1] (white-510c).hud.annotations: 叠加图层计划的 route_id 是 black-v3", result.stdout)
        self.assertFalse(self.project["plan_path"].exists())


class BadgeAndAnnotationUnionTests(AnnotationProject):
    """同一条线路同时有接触进度牌与箭头标注：两种窗口的边界取并集切成同一批子段，两条轨绑的是同一批子段。"""

    EVENTS = [(103, 8.0, 9.0), (16, 9.6, 10.0), (23, 15.0, 16.0)]      # 牌：首次接触 8.0、9.6、15.0 s
    WINDOWS = [(7.5, 9.0, ["pull"]), (20.0, 22.0, ["oppose"])]           # 标注窗：7.5–9.0、20.0–22.0 s
    REVEAL = "holds/reveal.json"
    BADGES = "hud/badges/progress_badges.json"

    def setUp(self):
        super().setUp()
        write_overlay_plan(self.root, "black-v3", "boulder", self.WINDOWS)
        write_declaration(self.root / DECLARATION, "black-v3", "boulder",
                          arrows=[("pull", 7.5, 9.0)], tension=[("oppose", 20.0, 22.0)])
        write_reveal(self.root / self.REVEAL, self.EVENTS)
        self.badges = write_badges(self.root, self.EVENTS, self.derived["descriptor"])

    def both_list(self):
        collection = self.annotated_list()
        collection["routes"][0]["color"] = BLACK_HEX
        collection["routes"][0]["hud"]["progress"] = {"reveal": self.REVEAL, "badges": self.BADGES}
        return collection

    def test_badge_and_annotation_boundaries_are_united_and_both_tracks_bind_the_same_pieces(self):
        """牌的边界（8.0、9.6、15.0）与标注窗的边界（7.5、9.0、20.0、22.0）取并集切成八段 `_w01…_w08`
        （有进度牌的线路仍用 _w）；每枚牌与每张 HUD 各绑自己盖住的那几段，两轨都按同一批子段铺设。
        钩子从同一份派生主片截取、窗口压着牌与标注也不切不铺。"""
        collection = self.both_list()
        collection["opening"] = {"hooks": [{"source": "boulder", "in": 7.0, "out": 9.5}]}
        result, plan = self.build_ok(collection)
        self.assertEqual(self.segments(plan), [
            ("hook_01", "boulder", 7.0, 9.5, "hook"),
            ("black-v3_c01_w01", "boulder", 5.55, 7.5, "main"),
            ("black-v3_c01_w02", "boulder", 7.5, 8.0, "main"),
            ("black-v3_c01_w03", "boulder", 8.0, 9.0, "main"),
            ("black-v3_c01_w04", "boulder", 9.0, 9.6, "main"),
            ("black-v3_c01_w05", "boulder", 9.6, 15.0, "main"),
            ("black-v3_c01_w06", "boulder", 15.0, 20.0, "main"),
            ("black-v3_c01_w07", "boulder", 20.0, 22.0, "main"),
            ("black-v3_c01_w08", "boulder", 22.0, 28.38, "main")])
        self.assertEqual(plan["chapters"][1]["segment_ids"],
                         [segment["id"] for segment in plan["segments"][1:]])
        self.assertEqual([overlay["name"] for overlay in plan["overlays"]],
                         ["annotations", "progress-badges"])
        self.assertEqual([(clip[0], clip[1], clip[2]) for clip in self.track(plan, "annotations")], [
            ("annotation_black-v3_c01_w02", "black-v3_c01_w02", self.plan_doc["clips"][0]["hud_image"]["path"]),
            ("annotation_black-v3_c01_w03", "black-v3_c01_w03", self.plan_doc["clips"][0]["hud_image"]["path"]),
            ("annotation_black-v3_c01_w07", "black-v3_c01_w07", self.plan_doc["clips"][1]["hud_image"]["path"])])
        self.assertEqual([(clip[0], clip[1]) for clip in self.track(plan, "progress-badges")], [
            ("badge_black-v3_c01_w03", "black-v3_c01_w03"),
            ("badge_black-v3_c01_w04", "black-v3_c01_w04"),
            ("badge_black-v3_c01_w05", "black-v3_c01_w05"),
            ("badge_black-v3_c01_w06", "black-v3_c01_w06"),
            ("badge_black-v3_c01_w07", "black-v3_c01_w07"),
            ("badge_black-v3_c01_w08", "black-v3_c01_w08")])
        self.assertEqual([clip[2] for clip in self.track(plan, "progress-badges")],
                         [self.badges["events"][index]["image"]["path"] for index in (0, 0, 1, 2, 2, 2)])
        # 两类片段与时间线段共用一个 id 空间
        ids = [segment["id"] for segment in plan["segments"]] + [
            clip["id"] for overlay in plan["overlays"] for clip in overlay["clips"]]
        self.assertEqual(len(ids), len(set(ids)), ids)
        self.assertEqual(sorted(plan["notes"]), ["annotations", "progress"])
        self.assertEqual(plan["notes"]["progress"]["black-v3"]["color_hex"], BLACK_HEX)
        self.assertEqual(plan["notes"]["annotations"]["black-v3"]["annotations"], ["pull", "oppose"])
        self.assertNotIn("annotations:", result.stdout)
        self.assertNotIn("progress:", result.stdout)

    def test_a_piece_between_an_annotation_end_and_the_next_badge_shorter_than_0_4s_merges(self):
        """并集切出的子段仍守 0.4 s：标注窗 9.0 s 结束、牌 9.1 s 才换，中间 0.1 s 的零头并入前一段——
        前一张牌与那张 HUD 铺到 9.1 s，后一张牌从 9.1 s 铺起。"""
        events = [(103, 8.0, 9.0), (16, 9.1, 10.0), (23, 15.0, 16.0)]
        write_reveal(self.root / self.REVEAL, events)
        self.badges = write_badges(self.root, events, self.derived["descriptor"])
        result, plan = self.build_ok(self.both_list())
        self.assertEqual(self.segments(plan), [
            ("black-v3_c01_w01", "boulder", 5.55, 7.5, "main"),
            ("black-v3_c01_w02", "boulder", 7.5, 8.0, "main"),
            ("black-v3_c01_w03", "boulder", 8.0, 9.1, "main"),
            ("black-v3_c01_w04", "boulder", 9.1, 15.0, "main"),
            ("black-v3_c01_w05", "boulder", 15.0, 20.0, "main"),
            ("black-v3_c01_w06", "boulder", 20.0, 22.0, "main"),
            ("black-v3_c01_w07", "boulder", 22.0, 28.38, "main")])
        self.assertEqual([clip[1] for clip in self.track(plan, "annotations")],
                         ["black-v3_c01_w02", "black-v3_c01_w03", "black-v3_c01_w06"])
        self.assertEqual([clip[2] for clip in self.track(plan, "progress-badges")][:2],
                         [self.badges["events"][0]["image"]["path"], self.badges["events"][1]["image"]["path"]])
        self.assertNotIn("这一刀不显示它", result.stdout)      # 零头上的牌与前一段是同一张，没有被丢掉
        self.assertIn("annotations: routes[0] (black-v3).hud.annotations cuts[0] 标注窗 boulder_000"
                      " 之后只剩 0.10 s，不足 0.4 s，boulder_000 铺到 9.10", result.stdout)


class AnnotatedPlanThroughTheDraftTests(BadgeAndAnnotationUnionTests):
    """带图卡、接触进度牌与箭头标注的 plan 交给 climbing-jianying-draft：先按 plan 审计，再装一份暂存草稿审。
    用两条线路：黑 V3 在派生主片上有图卡、牌与标注，白 5.10c 只有图卡（只有一条时 bar-cum 没有片段，
    过不了 chapter_plan_v1 的 minItems，既有缺陷，不在本票）。字幕条都不跨子段边界。"""

    def setUp(self):
        super().setUp()
        write_card(self.root / "draft" / "cards" / "card_black-v3.png")
        write_card(self.root / "draft" / "cards" / "card_white-510c.png")
        write_json(self.root / "subs" / "boulder" / "cues.json", [
            {"start": 5.8, "end": 7.4, "text": "这条黑 V3"},
            {"start": 16.0, "end": 18.0, "text": "挂脚要高"}])
        write_json(self.root / "subs" / "difficulty" / "cues.json", [
            {"start": 5.0, "end": 7.0, "text": "白 5.10c"}])
        collection = self.both_list()
        collection["routes"][0]["card"] = {"image": "draft/cards/card_black-v3.png"}
        collection["sources"].append({"id": "difficulty", "media": "assets/route-difficulty.mp4",
                                      "subs": "subs/difficulty"})
        collection["routes"].append({
            "id": "white-510c", "title": "白 5.10c", "color": "#F4F4F4",
            "card": {"image": "draft/cards/card_white-510c.png"},
            "cuts": [{"source": "difficulty", "in": 3.0, "out": 20.0}]})
        result = self.build(collection, "--cards")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_the_plan_passes_the_draft_audit(self):
        audit = run_capability("climbing-jianying-draft", "audit_draft.py",
                               "--plan", self.project["plan_path"])
        self.assertEqual(audit.returncode, 0, audit.stdout + audit.stderr)
        self.assertIn("通过", audit.stdout)

    def test_a_staging_draft_lays_each_hud_and_badge_over_its_sub_segment(self):
        """两张标注 HUD 与每枚牌各铺满它绑定的子段（成片上的起止与那段 footage 逐帧相同）；同一轨上的片段
        不重叠；annotations 在 progress-badges 之下、两者都在进度条之下；进度条关键帧照旧每章各一组。"""
        staging = self.root / "draft" / "staging"
        built = run_capability("climbing-jianying-draft", "build_draft.py",
                               "--plan", self.project["plan_path"], "--out", staging)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        self.assertIn("audit: 通过", built.stdout)
        audit = run_capability("climbing-jianying-draft", "audit_draft.py",
                               staging, "--plan", self.project["plan_path"])
        self.assertEqual(audit.returncode, 0, audit.stdout + audit.stderr)
        self.assertIn("keyframes: KFTypePositionX×2 KFTypeScaleX×2", audit.stdout)

        timeline = read_json(staging / "timeline.json")
        tracks = {track["name"]: track["clips"] for track in timeline["video"]}
        self.assertEqual(list(tracks), ["footage", "annotations", "progress-badges",
                                        "bar-base", "bar-cum", "bar-fill", "bar-chip"])
        footage = {clip["id"]: clip for clip in tracks["footage"]}
        self.assertEqual([clip["id"] for clip in tracks["footage"]], [
            "card_black-v3", "black-v3_c01_w01", "black-v3_c01_w02", "black-v3_c01_w03",
            "black-v3_c01_w04", "black-v3_c01_w05", "black-v3_c01_w06", "black-v3_c01_w07",
            "black-v3_c01_w08", "card_white-510c", "white-510c_c01"])
        self.assertEqual([clip["id"] for clip in tracks["annotations"]], [
            "annotation_black-v3_c01_w02", "annotation_black-v3_c01_w03", "annotation_black-v3_c01_w07"])
        self.assertEqual([clip["id"] for clip in tracks["progress-badges"]], [
            "badge_black-v3_c01_w03", "badge_black-v3_c01_w04", "badge_black-v3_c01_w05",
            "badge_black-v3_c01_w06", "badge_black-v3_c01_w07", "badge_black-v3_c01_w08"])
        for name, prefix in (("annotations", "annotation_"), ("progress-badges", "badge_")):
            for clip in tracks[name]:
                bound = footage[clip["id"][len(prefix):]]
                self.assertEqual((clip["start"], clip["end"]), (bound["start"], bound["end"]), clip["id"])
            self.assertTrue(all(earlier["end"] <= later["start"]
                                for earlier, later in zip(tracks[name], tracks[name][1:])), name)
        # 两条轨在 w03（8.0–9.0 s）与 w07（20.0–22.0 s）上同时有片段：同一批子段
        self.assertEqual({clip["id"][11:] for clip in tracks["annotations"]} & {
            clip["id"][6:] for clip in tracks["progress-badges"]}, {"black-v3_c01_w03", "black-v3_c01_w07"})
        # 草稿 JSON：annotations 轨的片段与 footage 里被绑定的段占同一成片时间
        content = read_json(staging / "draft_content.json")
        footage_spans = [segment["target_timerange"] for segment in next(
            track for track in content["tracks"] if track["name"] == "footage")["segments"]]
        annotation_spans = [segment["target_timerange"] for segment in next(
            track for track in content["tracks"] if track["name"] == "annotations")["segments"]]
        self.assertEqual(annotation_spans, [footage_spans[index] for index in (2, 3, 7)])
        self.assertEqual([chapter["segment_ids"] for chapter in timeline["chapters"]], [
            ["card_black-v3"] + ["black-v3_c01_w%02d" % index for index in range(1, 9)],
            ["card_white-510c", "white-510c_c01"]])


if __name__ == "__main__":
    unittest.main()
