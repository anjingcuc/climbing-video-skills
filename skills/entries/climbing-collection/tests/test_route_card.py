"""线路图卡与切点预吸附：清单里声明 card 的线路 → 章首一段静帧、首尾切点按词级账本预吸附。

只测公开接口（命令行）：build_plan.py 吃 support.make_project 搭的临时项目（假媒体、样例字幕），
图卡 PNG 与词级账本在这里现写；产出的 plan 再交给 climbing-jianying-draft 的 audit_draft.py 与
build_draft.py（按仓库内相对路径引用兄弟技能的脚本，不 import）。
"""
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from support import (FIXTURES, make_project, norm, read_json, run_capability, run_cli,
                     schema, sha256_file, single_route_list, validate, write_card,
                     write_json, write_words)

# 黑 V3 的切点是 5.55–28.38：窗外一个词首（4.0）、窗内最近的词首（5.0）与词尾（28.9）、窗外更远的词
BOULDER_WORDS = [(4.0, 4.3), (5.0, 5.3), (6.0, 6.3), (27.5, 27.9), (28.2, 28.9), (29.7, 30.0)]


class CollectionProject(unittest.TestCase):
    """临时项目（两条线路的样例字幕、假媒体）加一张黑 V3 的图卡；词级账本按测试需要重写。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = make_project(Path(tmp.name))
        self.root = self.project["project"]
        self.card = write_card(self.root / "draft" / "cards" / "card_black-v3.png")
        # 样例词级账本里有个词首离切点 5.55 只有 1.15 s：默认把词挪远，各测试自己写回
        write_words(self.root / "subs" / "boulder", [(10.0, 10.4)])

    def card_list(self, **card):
        """最小清单加上黑 V3 的图卡（项目内相对路径）；card 是要覆盖或追加的字段。"""
        collection = single_route_list()
        collection["routes"][0]["card"] = dict(
            {"image": "draft/cards/card_black-v3.png"}, **card)
        return collection

    def build(self, collection, *extra):
        write_json(self.project["list_path"], collection)
        return run_cli("build_plan", self.project["list_path"], *extra)

    def plan(self):
        return read_json(self.project["plan_path"])

    def segments(self, plan):
        return [(segment["id"], segment["src"], segment["in"], segment["out"],
                 segment["role"]) for segment in plan["segments"]]

    def words(self, subs, spans):
        return write_words(self.root / "subs" / subs, spans)

    def two_routes(self, first_cuts=None):
        """黑 V3（无图卡，boulder）在前、白 5.10c（有图卡，difficulty）在后。"""
        collection = self.card_list()
        del collection["routes"][0]["card"]
        if first_cuts is not None:
            collection["routes"][0]["cuts"] = first_cuts
        write_card(self.root / "draft" / "cards" / "card_white-510c.png")
        collection["sources"].append({"id": "difficulty", "media": "assets/route-difficulty.mp4",
                                      "subs": "subs/difficulty"})
        collection["routes"].append({
            "id": "white-510c", "title": "白 5.10c", "color": "#F4F4F4",
            "card": {"image": "draft/cards/card_white-510c.png"},
            "cuts": [{"source": "difficulty", "in": 3.0, "out": 20.0}]})
        return collection


class RouteCardTests(CollectionProject):
    def test_card_is_a_still_segment_first_in_the_route_chapter(self):
        """声明 card 的线路：章首多一段静帧源（图卡内嵌 path、sha256、尺寸），停留 1.5 s，
        随后才是保留区间；静帧 id 不与任何源、时间线段重名。"""
        result = self.build(self.card_list())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = self.plan()
        validate(plan, schema("climbing-jianying-draft", "chapter_plan_v1.schema.json"))

        still = plan["sources"][1]
        self.assertEqual(still["id"], "card_black-v3")
        self.assertEqual(still["kind"], "still")
        self.assertEqual(norm(still["media"]["path"]), norm(self.card))
        self.assertEqual(still["media"]["sha256"], sha256_file(self.card))
        self.assertEqual((still["media"]["width"], still["media"]["height"]), (1080, 1920))
        self.assertEqual(self.segments(plan), [
            ("card_black-v3", "card_black-v3", 0, 1.5, "card"),
            ("black-v3_c01", "boulder", 5.55, 28.38, "main")])
        self.assertEqual(plan["chapters"], [
            {"id": "black-v3", "title": "黑 V3", "short": "黑 V3",
             "segment_ids": ["card_black-v3", "black-v3_c01"]}])
        # 静帧 id 自己占一个：不与别的源、别的时间线段重名（源与时间线段各是一个 id 空间）
        source_ids = [source["id"] for source in plan["sources"]]
        segment_ids = [segment["id"] for segment in plan["segments"]]
        self.assertEqual(len(source_ids), len(set(source_ids)), source_ids)
        self.assertEqual(len(segment_ids), len(set(segment_ids)), segment_ids)

    def test_card_duration_comes_from_the_list(self):
        """停留秒数写了就用写的（最短 0.4 s 由 schema 管）。"""
        result = self.build(self.card_list(duration=2.0))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.segments(self.plan())[0],
                         ("card_black-v3", "card_black-v3", 0, 2.0, "card"))

    def test_a_source_may_not_take_the_name_of_a_route_card_still(self):
        """静帧 id 是 card_<线路id>：源片不能叫这个名字，否则 plan 里两个源重名。"""
        collection = self.card_list()
        collection["sources"][0]["id"] = "card_black-v3"
        collection["routes"][0]["cuts"][0]["source"] = "card_black-v3"
        result = self.build(collection)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("sources[0] (card_black-v3)", result.stdout)
        self.assertIn("留给 black-v3 的线路图卡", result.stdout)
        self.assertIn("合集清单不合规，未写计划", result.stdout)
        self.assertFalse(self.project["plan_path"].exists())

    def assert_card_rejected(self, card, *fragments):
        """图卡不合格：退出码 2（上游产物不合格，不是清单形状）、说明指向这条线路的 card、不写 plan。"""
        result = self.build(self.card_list(**card))
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        for fragment in fragments:
            self.assertIn(fragment, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(self.project["plan_path"].exists())
        return result

    def test_a_missing_card_image_stops_before_writing(self):
        self.assert_card_rejected(
            {"image": "draft/assets/nope.png"},
            "routes[0] (black-v3).card: 图卡 draft/assets/nope.png 不存在", "climbing-explain-render")

    def test_a_card_that_is_not_a_full_canvas_png_is_rejected(self):
        """图卡必须正好是 1080×1920 的 PNG：尺寸不对、或尺寸对但不是 PNG，都不收。"""
        write_card(self.root / "draft" / "assets" / "small.png", size=(1080, 720))
        self.assert_card_rejected(
            {"image": "draft/assets/small.png"},
            "routes[0] (black-v3).card: 图卡 draft/assets/small.png 是 PNG 1080×720",
            "1080×1920")
        jpeg = self.root / "draft" / "assets" / "card.jpg"
        Image.new("RGB", (1080, 1920), (31, 31, 31)).save(jpeg, format="JPEG")
        self.assert_card_rejected(
            {"image": "draft/assets/card.jpg"},
            "routes[0] (black-v3).card: 图卡 draft/assets/card.jpg 是 JPEG 1080×1920")

    def test_every_bad_card_is_listed_at_once(self):
        """两条线路的图卡都不合格：一次列全，不用改一个再跑一次。"""
        collection = read_json(FIXTURES / "collection_list.valid.json")
        collection["routes"][0]["card"] = {"image": "draft/assets/nope.png"}
        write_card(self.root / "draft" / "assets" / "card_white-510c.png", size=(720, 1080))
        collection["routes"][1]["card"] = {"image": "draft/assets/card_white-510c.png"}
        result = self.build(collection)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("routes[0] (black-v3).card: 图卡 draft/assets/nope.png 不存在", result.stdout)
        self.assertIn("routes[1] (white-510c).card: 图卡 draft/assets/card_white-510c.png"
                      " 是 PNG 720×1080", result.stdout)
        self.assertFalse(self.project["plan_path"].exists())

    def test_cards_count_the_card_in_the_bar_and_stay_full_canvas(self):
        """--cards：图卡的停留秒数计入章时长，这条线路的进度条段随之变宽；
        章节卡照旧是全画布 1080×1920 的 PNG，图卡静帧排在保留区间之前。"""
        collection = read_json(FIXTURES / "collection_list.valid.json")
        collection["routes"][0]["card"] = {"image": "draft/cards/card_black-v3.png"}
        result = self.build(collection, "--cards")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = self.plan()
        validate(plan, schema("climbing-jianying-draft", "chapter_plan_v1.schema.json"))

        self.assertEqual([(s["id"], s["role"]) for s in plan["segments"]], [
            ("hook_01", "hook"), ("title_card", "title"), ("card_black-v3", "card"),
            ("black-v3_c01", "main"), ("black-v3_c02", "main"), ("white-510c_c01", "main")])
        self.assertEqual(plan["chapters"][1]["segment_ids"],
                         ["card_black-v3", "black-v3_c01", "black-v3_c02"])
        # 第一章 41.3 s 加图卡 1.5 s 是 42.8 s，第二章 82.05 s：48 + 984 × 42.8 / 124.85 = 385
        # （没有图卡时是 377，见 test_build_plan.py）
        clips = {overlay["name"]: overlay["clips"] for overlay in plan["overlays"]}
        self.assertEqual([(clip["id"], clip["sweep_left"]) for clip in clips["bar-fill"]],
                         [("bar_fill_black-v3", 48), ("bar_fill_white-510c", 385)])

        images = [clip["image"] for layer in clips.values() for clip in layer]
        stills = {source["id"]: source["media"] for source in plan["sources"]
                  if source["kind"] == "still"}
        self.assertEqual(sorted(stills), ["card_black-v3", "title_card"])
        images += list(stills.values())
        self.assertEqual(len(images), 8)
        for image in images:
            with self.subTest(image=image["path"]):
                self.assertEqual(sha256_file(image["path"]), image["sha256"])
                self.assertEqual((image["width"], image["height"]), (1080, 1920))
                with Image.open(image["path"]) as png:
                    self.assertEqual((png.format, png.size), ("PNG", (1080, 1920)))
        # draft/assets 里只有脚本自己出的 7 张章节卡；图卡是读线能力的产物，原样引用
        self.assertEqual(
            sorted(path.stem.rsplit("_", 1)[0]
                   for path in self.project["assets_dir"].glob("*.png")),
            ["bar_base", "bar_chip_black-v3", "bar_chip_white-510c",
             "bar_cum_white-510c", "bar_fill_black-v3", "bar_fill_white-510c", "title_card"])
        self.assertEqual(norm(stills["card_black-v3"]["path"]), norm(self.card))


class PresnapTests(CollectionProject):
    """图卡是静帧，装配器遇到静帧邻居就不吸附相邻切点：build_plan.py 自己先吸附。
    只动被图卡关掉的两处：声明 card 的线路的首个入点、下一条线路声明 card 时前一条的末个出点。"""

    def test_the_in_point_after_a_card_snaps_to_the_nearest_word_start_before(self):
        """首个入点吸附到计划入点之前最近的词首（1.2 s 内），词首前再留 0.04 s；窗外更远的词不取。
        末条线路的出点后面没有图卡，装配器本来也不吸，保持计划位置。"""
        self.words("boulder", BOULDER_WORDS)
        result = self.build(self.card_list())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.segments(self.plan()), [
            ("card_black-v3", "card_black-v3", 0, 1.5, "card"),
            ("black-v3_c01", "boulder", 4.96, 28.38, "main")])
        self.assertIn("presnap: black-v3_c01:in 5.55->4.96", result.stdout)
        self.assertNotIn("presnap: black-v3_c01:out", result.stdout)

    def test_the_out_point_before_a_card_route_snaps_to_the_nearest_word_end_after(self):
        """下一条线路有图卡时，前一条线路的末个出点吸附到计划出点之后最近的词尾，再留 0.04 s；
        这条线路自己没有图卡，入点不动（词首 5.0 就在窗内也不取）。"""
        collection = self.two_routes()
        self.words("boulder", BOULDER_WORDS)
        self.words("difficulty", [(2.5, 2.9), (21.0, 21.3)])
        result = self.build(collection)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.segments(self.plan()), [
            ("black-v3_c01", "boulder", 5.55, 28.94, "main"),
            ("card_white-510c", "card_white-510c", 0, 1.5, "card"),
            ("white-510c_c01", "difficulty", 2.46, 20.0, "main")])
        self.assertIn("presnap: black-v3_c01:out 28.38->28.94", result.stdout)
        self.assertIn("presnap: white-510c_c01:in 3.0->2.46", result.stdout)
        self.assertEqual(result.stdout.count("presnap:"), 2)

    def test_points_already_on_word_boundaries_stay(self):
        """入点已经在词首、出点已经在词尾：不动，也不记吸附。"""
        self.words("boulder", [(5.55, 5.9), (28.0, 28.38)])
        self.words("difficulty", [(3.0, 3.4), (20.0, 20.3)])
        result = self.build(self.two_routes())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.segments(self.plan()), [
            ("black-v3_c01", "boulder", 5.55, 28.38, "main"),
            ("card_white-510c", "card_white-510c", 0, 1.5, "card"),
            ("white-510c_c01", "difficulty", 3.0, 20.0, "main")])
        self.assertNotIn("presnap:", result.stdout)

    def test_a_word_on_the_wrong_side_of_the_window_does_not_count(self):
        """只向外扩：入点之后的词首、出点之前的词尾都不取；窗外没有词就保持计划切点。"""
        self.words("boulder", [(27.0, 27.1)])          # 词尾在出点之前
        self.words("difficulty", [(4.3, 4.6)])         # 词首在入点之后
        result = self.build(self.two_routes())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("presnap:", result.stdout)
        self.assertEqual([(s[1], s[2], s[3]) for s in self.segments(self.plan())],
                         [("boulder", 5.55, 28.38), ("card_white-510c", 0, 1.5),
                          ("difficulty", 3.0, 20.0)])

    def test_a_cut_running_to_the_source_end_snaps_only_its_in_point(self):
        """out 写 null 表示用到源尾，没有切点：只吸附入点。"""
        self.words("boulder", BOULDER_WORDS)
        collection = self.card_list()
        collection["routes"][0]["cuts"][0]["out"] = None
        result = self.build(collection)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.segments(self.plan()), [
            ("card_black-v3", "card_black-v3", 0, 1.5, "card"),
            ("black-v3_c01", "boulder", 4.96, None, "main")])

    def test_a_shared_boundary_on_the_same_source_is_left_alone(self):
        """同一份源片上首尾相接的区间不吸附——两条线路中间隔了图卡也算：黑 V3 的出点 20.0 与
        粉 V2 的入点 20.0 都不动，免得刚说完的词在图卡之后再响一遍；章内的共享切点照旧不动。"""
        self.words("boulder", [(11.6, 11.9), (19.6, 19.9), (20.0, 20.4), (21.0, 21.3)])
        collection = single_route_list()
        collection["routes"][0]["cuts"] = [
            {"source": "boulder", "in": 5.0, "out": 12.0},
            {"source": "boulder", "in": 12.0, "out": 20.0}]
        collection["routes"].append({
            "id": "pink-v2", "title": "粉 V2", "color": "#F0A0C0",
            "card": {"image": "draft/cards/card_black-v3.png"},
            "cuts": [{"source": "boulder", "in": 20.0, "out": 30.0}]})
        result = self.build(collection)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.segments(self.plan()), [
            ("black-v3_c01", "boulder", 5.0, 12.0, "main"),
            ("black-v3_c02", "boulder", 12.0, 20.0, "main"),
            ("card_pink-v2", "card_pink-v2", 0, 1.5, "card"),
            ("pink-v2_c01", "boulder", 20.0, 30.0, "main")])
        self.assertNotIn("presnap:", result.stdout)

    def test_a_route_never_replays_what_the_previous_route_just_played(self):
        """入点不早于前一段吸附后的出点：黑 V3 的出点吸到 20.44，粉 V2 从 20.5 起就不能再吸回
        20.0 的词首；前一段离得远（10.0 结束）时，粉 V2 照常吸附。"""
        self.words("boulder", [(20.0, 20.4), (21.0, 21.3)])

        def two_same_source_routes(first_out):
            collection = single_route_list()
            collection["routes"][0]["cuts"] = [{"source": "boulder", "in": 5.0, "out": first_out}]
            collection["routes"].append({
                "id": "pink-v2", "title": "粉 V2", "color": "#F0A0C0",
                "card": {"image": "draft/cards/card_black-v3.png"},
                "cuts": [{"source": "boulder", "in": 20.5, "out": 30.0}]})
            return collection

        result = self.build(two_same_source_routes(20.0))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.segments(self.plan()), [
            ("black-v3_c01", "boulder", 5.0, 20.44, "main"),
            ("card_pink-v2", "card_pink-v2", 0, 1.5, "card"),
            ("pink-v2_c01", "boulder", 20.5, 30.0, "main")])
        self.assertEqual(result.stdout.count("presnap:"), 1)

        result = self.build(two_same_source_routes(10.0))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.segments(self.plan()), [
            ("black-v3_c01", "boulder", 5.0, 10.0, "main"),
            ("card_pink-v2", "card_pink-v2", 0, 1.5, "card"),
            ("pink-v2_c01", "boulder", 19.96, 30.0, "main")])
        self.assertEqual(result.stdout.count("presnap:"), 1)

    def test_hooks_are_left_to_the_assembler(self):
        """钩子自己不动（装配器照旧吸附它）；取自源片后段、晚于线路入点的钩子不是刚播过的前一段，
        不挡线路的入点。"""
        collection = read_json(FIXTURES / "collection_list.valid.json")
        collection["routes"][0]["card"] = {"image": "draft/cards/card_black-v3.png"}
        self.words("boulder", [(4.4, 5.0), (56.0, 56.4)])   # 词首 56.0 在钩子入点之后
        result = self.build(collection)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.segments(self.plan()), [
            ("hook_01", "boulder", 55.0, 58.6, "hook"),
            ("card_black-v3", "card_black-v3", 0, 1.5, "card"),
            ("black-v3_c01", "boulder", 4.36, 28.38, "main"),
            ("black-v3_c02", "boulder", 28.38, 46.85, "main"),
            ("white-510c_c01", "difficulty", 3.0, None, "main")])
        self.assertEqual(result.stdout.count("presnap:"), 1)

    def test_a_hook_on_the_same_source_bounds_the_in_point_after_a_card(self):
        """钩子与线路取自同一份源片：钩子播到 5.5 s，图卡之后线路的入点就不能吸回 4.5 s 的词首——
        否则刚播过的那 1 s 画面会在图卡之后再放一遍；出点之内没有词首，入点保持计划位置。
        词首在钩子出点之后（5.3 s）照常吸附：下界只挡回放，不是一概不吸。"""
        collection = self.card_list()
        collection["opening"] = {"hooks": [{"source": "boulder", "in": 5.0, "out": 5.5}]}
        self.words("boulder", [(4.5, 4.9), (10.0, 10.4)])
        result = self.build(collection)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.segments(self.plan()), [
            ("hook_01", "boulder", 5.0, 5.5, "hook"),
            ("card_black-v3", "card_black-v3", 0, 1.5, "card"),
            ("black-v3_c01", "boulder", 5.55, 28.38, "main")])
        self.assertNotIn("presnap:", result.stdout)

        collection["opening"]["hooks"][0]["out"] = 5.2
        self.words("boulder", [(4.5, 4.9), (5.3, 5.5)])
        result = self.build(collection)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.segments(self.plan())[-1], ("black-v3_c01", "boulder", 5.26, 28.38, "main"))
        self.assertEqual(result.stdout.count("presnap:"), 1)

    def test_a_source_without_words_keeps_the_planned_points_and_says_so(self):
        """词级账本里没有词：切点保持计划位置，照常出 plan，并提示哪份源片没吸。"""
        self.words("boulder", [])
        result = self.build(self.card_list())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.segments(self.plan()), [
            ("card_black-v3", "card_black-v3", 0, 1.5, "card"),
            ("black-v3_c01", "boulder", 5.55, 28.38, "main")])
        self.assertNotIn("presnap:", result.stdout)
        self.assertIn("切点未吸附：sources[0] (boulder) 的词级账本里没有词，"
                      "routes[0] (black-v3) 保持计划切点", result.stdout)

    def test_without_a_card_nothing_is_snapped(self):
        """没有图卡的清单不出吸附：词界就在窗内也不动，plan 与加图卡功能之前一字不差。"""
        self.words("boulder", BOULDER_WORDS)
        self.words("difficulty", [(2.5, 2.9)])
        result = self.build(single_route_list())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.segments(self.plan()),
                         [("black-v3_c01", "boulder", 5.55, 28.38, "main")])
        self.assertEqual(len(self.plan()["sources"]), 1)

        collection = self.two_routes()
        del collection["routes"][1]["card"]
        result = self.build(collection)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([(s[1], s[2], s[3]) for s in self.segments(self.plan())],
                         [("boulder", 5.55, 28.38), ("difficulty", 3.0, 20.0)])
        self.assertNotIn("presnap:", result.stdout)

    def test_a_snap_never_leaves_the_source(self):
        """吸附不越过源片两端：入点不早于 0，出点不晚于媒体描述里的时长。"""
        collection = self.two_routes(first_cuts=[{"source": "boulder", "in": 5.0, "out": 89.5}])
        collection["routes"][1]["cuts"][0]["in"] = 0.5
        self.words("boulder", [(89.9, 89.99)])
        self.words("difficulty", [(0.01, 0.3)])
        result = self.build(collection)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        media = read_json(self.project["identity_path"])[0]["media"]
        self.assertEqual([(s[1], s[2], s[3]) for s in self.segments(self.plan())],
                         [("boulder", 5.0, round(media["duration"], 3)),
                          ("card_white-510c", 0, 1.5), ("difficulty", 0.0, 20.0)])

    def test_an_unreadable_ledger_stops_only_when_a_card_needs_it(self):
        """有图卡要吸附的源片，词级账本读不了就停（退出码 2、不写 plan）并指回 climbing-transcribe；
        没有图卡的清单不读词级账本，坏账本照旧不在这里拦。"""
        collection = self.two_routes()
        ledger = self.root / "subs" / "boulder" / "transcript.json"
        for broken, fragment in (("这不是 JSON", "词级账本读不了"),
                                 (json.dumps({"segments": [{"words": []}]}), "要有顶层 words 数组")):
            with self.subTest(broken=broken):
                ledger.write_text(broken, encoding="utf-8")
                result = self.build(collection)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("sources[0] (boulder)", result.stdout)
                self.assertIn(fragment, result.stdout)
                self.assertIn("climbing-transcribe", result.stdout)
                self.assertNotIn("Traceback", result.stderr)
                self.assertFalse(self.project["plan_path"].exists())
        result = self.build(single_route_list())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class CardPlanThroughTheDraftTests(CollectionProject):
    """带图卡的 plan 交给 climbing-jianying-draft：先按 plan 审计，再装一份暂存草稿审。
    装配只信 plan 里的媒体描述、从不开打媒体，所以假字节的「视频」照样装得出草稿。
    用两条线路：只有一条时 bar-cum 图层没有片段，过不了 chapter_plan_v1 的 minItems（既有缺陷，不在本票）。"""

    def setUp(self):
        super().setUp()
        self.words("boulder", BOULDER_WORDS)
        self.words("difficulty", [(2.5, 2.9)])
        # 真字幕条夹具里有一条 19 字的长句，没有 producer 的 lines 布局时装配器折成 3 行、拒收
        # （既有问题，不在本票）；这里只验图卡与切点，换成两句短的
        write_json(self.root / "subs" / "boulder" / "cues.json", [
            {"start": 6.0, "end": 8.0, "text": "这条黑 V3"},
            {"start": 26.0, "end": 28.0, "text": "挂脚要高"}])
        result = self.build(self.two_routes(), "--cards")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_the_plan_passes_the_draft_audit(self):
        audit = run_capability("climbing-jianying-draft", "audit_draft.py",
                               "--plan", self.project["plan_path"])
        self.assertEqual(audit.returncode, 0, audit.stdout + audit.stderr)
        self.assertIn("通过", audit.stdout)

    def test_a_staging_draft_with_the_card_builds_and_audits(self):
        """图卡是一段静音的 photo 片段，铺在该线路保留区间之前；预吸附后的切点原样进草稿，
        装配器不再二次吸附；进度条关键帧照旧每章各一组。"""
        staging = self.root / "draft" / "staging"
        built = run_capability("climbing-jianying-draft", "build_draft.py",
                               "--plan", self.project["plan_path"], "--out", staging)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        self.assertIn("audit: 通过", built.stdout)
        self.assertNotIn("breath:", built.stdout)      # 切点已在词界上，装配器没有再吸
        self.assertEqual(read_json(staging / "timeline.json")["breath_snaps"], [])

        audit = run_capability("climbing-jianying-draft", "audit_draft.py",
                               staging, "--plan", self.project["plan_path"])
        self.assertEqual(audit.returncode, 0, audit.stdout + audit.stderr)
        self.assertIn("keyframes: KFTypePositionX×2 KFTypeScaleX×2", audit.stdout)
        self.assertIn("protected_atoms: verified", audit.stdout)

        content = read_json(staging / "draft_content.json")
        footage = next(track for track in content["tracks"]
                       if track["name"] == "footage")["segments"]
        videos = {video["id"]: video for video in content["materials"]["videos"]}
        self.assertEqual([(videos[s["material_id"]]["type"], s["volume"]) for s in footage],
                         [("video", 1), ("photo", 0), ("video", 1)])
        self.assertEqual(norm(videos[footage[1]["material_id"]]["path"]),
                         norm(self.root / "draft" / "cards" / "card_white-510c.png"))
        self.assertEqual(footage[1]["source_timerange"], {"start": 0, "duration": 1_500_000})

        def frame_of(microseconds):
            return round(microseconds * 30 / 1_000_000)

        # 源片上的帧：黑 V3 5.55–28.94 s → 166–868（5.55×30 = 166.5 落到偶数帧），
        # 图卡 0–45，白 5.10c 2.46–20.0 s → 74–600
        self.assertEqual([(frame_of(s["source_timerange"]["start"]),
                           frame_of(s["source_timerange"]["start"]
                                    + s["source_timerange"]["duration"])) for s in footage],
                         [(166, 868), (0, 45), (74, 600)])
        # 成片上首尾相接：黑 V3 占 702 帧（23 400 000 µs），图卡紧接其后占 1.5 s
        self.assertEqual([s["target_timerange"]["start"] for s in footage],
                         [0, 23_400_000, 24_900_000])


if __name__ == "__main__":
    unittest.main()
