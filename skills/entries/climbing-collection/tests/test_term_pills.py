"""术语药丸：清单里声明 hud.pills 的线路 → 核对术语高亮、字幕条与生物力学摘要（生产者契约）；只取术语节的命中、
同一术语只出首次、每条线路不超过 8 枚、从词首显示到所在字幕条结束且不短于 1.2 s；保留区间与牌、标注取同批子段边界，
每枚药丸按子段铺在一轨 term-pills 上；药丸画在全画布透明 PNG 里，攀爬者躯干占着槽位时退到字幕带上方右侧，
仍冲突则不显示；钩子不铺；没有药丸的线路一字不差。

只测公开接口（命令行）：术语高亮、字幕条与生物力学摘要由 support.py 按生产者契约的形状现写，不调真实生产者。
"""
import shutil
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from support import (BLACK_HEX, FIXTURES, bright_pixels, make_project, read_json, run_capability, run_cli,
                     schema, sha256_file, single_route_list, validate, write_badges, write_biomech,
                     write_card, write_declaration, write_derived, write_json, write_overlay_plan, write_pill_cues,
                     write_reveal, write_terms)
from test_progress_badges import GOLDEN_SINGLE, normalized_plan_text

TERMS, CUES, BIOMECH = "subs/boulder/terms.json", "subs/boulder/cues.json", "pose/boulder/biomech.json"
WHERE = "routes[0] (black-v3).hud.pills"


class PillProject(unittest.TestCase):
    """黑 V3 一条线路（boulder 5.55–28.38 s）：8 条字幕条、7 处术语高亮命中；躯干默认在画面左下角，离两个药丸槽位都远。"""

    # 每条 (起, 止, 词…)：词等分这一条
    CUES_DOC = [(6.0, 7.0, "我们来看"), (8.0, 9.4, "挂脚"), (10.0, 12.0, "换脚", "然后"), (13.0, 13.5, "Tiffany"),
                (14.0, 16.0, "贴墙"), (17.0, 19.0, "挂脚", "再来"), (20.0, 20.4, "勾脚"), (22.0, 24.0, "V3")]
    # 每处 (term, gid, start, end, cue, section)：挂脚两处（首次在 cue 2）、换脚、勾脚是术语；Tiffany 是专名；
    # 贴墙的命中没有 section（旧项目的 terms.json）；V3 是项目词。能出药丸的是前三枚
    HITS = [("挂脚", 1, 8.0, 9.4, 2, "术语"), ("换脚", 2, 10.0, 11.0, 3, "术语"), ("Tiffany", 4, 13.0, 13.5, 4, "专名"),
            ("贴墙", 5, 14.0, 16.0, 5, None), ("挂脚", 6, 17.0, 18.0, 6, "术语"), ("勾脚", 8, 20.0, 20.4, 7, "术语"),
            ("V3", 9, 22.0, 24.0, 8, "项目")]
    # 窗是 [词首, 所在字幕条的止)：换脚的字幕条到 12.0 s；勾脚的字幕条只有 0.4 s，拉到 1.2 s
    PILLS = [("挂脚", 8.0, 9.4), ("换脚", 10.0, 12.0), ("勾脚", 20.0, 21.2)]
    SEGMENTS = [("black-v3_c01_p01", "boulder", 5.55, 8.0, "main"),
                ("black-v3_c01_p02", "boulder", 8.0, 9.4, "main"),
                ("black-v3_c01_p03", "boulder", 9.4, 10.0, "main"),
                ("black-v3_c01_p04", "boulder", 10.0, 12.0, "main"),
                ("black-v3_c01_p05", "boulder", 12.0, 20.0, "main"),
                ("black-v3_c01_p06", "boulder", 20.0, 21.2, "main"),
                ("black-v3_c01_p07", "boulder", 21.2, 28.38, "main")]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = make_project(Path(tmp.name))
        self.root = self.project["project"]
        self.media = read_json(self.project["identity_path"])[0]["media"]
        write_pill_cues(self.root / "subs" / "boulder", *self.CUES_DOC)
        write_terms(self.root / "subs" / "boulder", self.HITS)
        write_biomech(self.root / BIOMECH, self.media["duration"])

    def pill_list(self, **route):
        """最小清单加上黑 V3 的 hud.pills（项目内相对路径）。"""
        collection = single_route_list()
        collection["routes"][0]["hud"] = {"pills": {
            "terms": TERMS, "cues": CUES, "biomech": BIOMECH}}
        collection["routes"][0].update(route)
        return collection

    def build(self, collection, *extra):
        write_json(self.project["list_path"], collection)
        return run_cli("build_plan", self.project["list_path"], *extra)

    def plan(self):
        return read_json(self.project["plan_path"])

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
        plan = self.plan()
        validate(plan, schema("climbing-jianying-draft", "chapter_plan_v1.schema.json"))
        return result, plan

    def pills_of(self, plan):
        return self.track(plan, "term-pills")

    def notes_of(self, plan):
        return plan["notes"]["pills"]["black-v3"]


class PillProductTests(PillProject):
    """声明了 hud.pills，三份产物就按生产者契约核对：缺失、读不了退出码 2；对不上退出码 1（清单不合规）；都不写 plan。"""

    def assert_stops(self, code, *fragments):
        result = self.build(self.pill_list())
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        for fragment in fragments:
            self.assertIn(fragment, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(self.project["plan_path"].exists())
        if code == 1:
            self.assertIn("合集清单不合规，未写计划", result.stdout)
        else:
            self.assertNotIn("合集清单不合规", result.stdout)

    def test_missing_products_stop_before_writing(self):
        """三份产物缺一不可：各说清缺哪一份、哪个技能出它（字幕条缺失由源片的字幕目录检查先报出来）。"""
        for label, fragments in (
                ("术语高亮", ["%s: 术语高亮 %s 不存在——" % (WHERE, TERMS), "climbing-transcribe"]),
                ("字幕条", ["sources[0] (boulder): 字幕目录 subs/boulder 里没有 cues.json", "climbing-transcribe"]),
                ("生物力学摘要", ["%s: 生物力学摘要 %s 不存在——" % (WHERE, BIOMECH), "climbing-pose-tracking"])):
            with self.subTest(label):
                written = {"术语高亮": TERMS, "字幕条": CUES, "生物力学摘要": BIOMECH}[label]
                path = self.root / written
                keep = path.read_bytes()
                path.unlink()
                try:
                    self.assert_stops(2, *fragments)
                finally:
                    path.write_bytes(keep)

    def test_products_are_checked_against_their_producer_contracts(self):
        """terms 与 cues 按 climbing-transcribe 的契约、biomech 按 climbing-pose-tracking 的契约查形状。"""
        write_json(self.root / TERMS, {"n_glossary": 1, "terms": []})
        self.assert_stops(1, "%s: 术语高亮 %s 不符合 climbing-transcribe 的 terms 契约" % (WHERE, TERMS),
                          "schema: $：'n_kept' is a required property")
        write_terms(self.root / "subs" / "boulder", self.HITS)
        write_terms(self.root / "subs" / "boulder", [self.HITS[0][:-1] + ("热词",)])
        self.assert_stops(1, "%s: 术语高亮 %s 不符合 climbing-transcribe 的 terms 契约" % (WHERE, TERMS),
                          "schema: $.terms[0].section")
        write_terms(self.root / "subs" / "boulder", self.HITS)
        write_json(self.root / CUES, [{"id": 1, "start": 1.0, "end": 2.0, "text": "x"}])
        self.assert_stops(1, "%s: 字幕条 %s 不符合 climbing-transcribe 的 cues 契约" % (WHERE, CUES),
                          "schema: $[0]：'reason' is a required property")
        write_pill_cues(self.root / "subs" / "boulder", *self.CUES_DOC)
        write_json(self.root / CUES, {"id": 1})
        self.assert_stops(2, "%s: 字幕条 %s 不是 JSON 数组" % (WHERE, CUES))
        write_pill_cues(self.root / "subs" / "boulder", *self.CUES_DOC)
        biomech = read_json(self.root / BIOMECH)
        del biomech["events"]
        write_json(self.root / BIOMECH, biomech)
        self.assert_stops(1, "%s: 生物力学摘要 %s 不符合 climbing_biomech_v1" % (WHERE, BIOMECH),
                          "schema: $：'events' is a required property")

    def test_cues_must_be_the_subs_directory_of_a_source_the_route_cuts(self):
        """药丸的时间是那份源片上的秒：cues 必须是这条线路某一刀所用源片在清单里声明的字幕目录。"""
        write_pill_cues(self.root / "subs" / "difficulty", *self.CUES_DOC)
        write_terms(self.root / "subs" / "difficulty", self.HITS)
        write_biomech(self.root / "pose" / "difficulty" / "biomech.json", 85.0)
        collection = self.pill_list()
        collection["sources"].append({"id": "difficulty", "media": "assets/route-difficulty.mp4",
                                      "subs": "subs/difficulty"})
        collection["opening"] = {"hooks": [{"source": "boulder", "in": 40.0, "out": 42.0}]}
        collection["routes"].append({
            "id": "white-510c", "title": "白 5.10c", "color": "#F4F4F4",
            "cuts": [{"source": "difficulty", "in": 3.0, "out": 20.0}]})
        collection["routes"][0]["hud"]["pills"].update({
            "terms": "subs/difficulty/terms.json", "cues": "subs/difficulty/cues.json"})
        result = self.build(collection)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("%s: cues subs/difficulty/cues.json 不是这条线路任一刀所用源片的字幕目录"
                      "（boulder：subs/boulder）" % WHERE, result.stdout)
        self.assertFalse(self.project["plan_path"].exists())
        # 这条线路的刀也取 difficulty：它的字幕目录就对上了
        collection["routes"][0]["cuts"] = [{"source": "difficulty", "in": 30.0, "out": 50.0}]
        self.build_ok(collection)

    def test_terms_and_cues_must_come_from_the_same_batch(self):
        """terms.json 的命中要能指回 cues.json 里的字幕条、时间也落在那条之内：对不上就是两份不同批，不收。"""
        write_terms(self.root / "subs" / "boulder", [("挂脚", 1, 8.0, 8.6, 99, "术语")] + self.HITS[1:])
        self.assert_stops(1, "%s: terms.json 的命中「挂脚」指回 cue 99，cues.json 里没有这一条" % WHERE,
                          "同一次 recut")
        write_terms(self.root / "subs" / "boulder", [("挂脚", 1, 8.0, 8.6, None, "术语")] + self.HITS[1:])
        self.assert_stops(1, "%s: terms.json 的命中「挂脚」不在任何字幕条里（cue 为 null）" % WHERE)
        write_terms(self.root / "subs" / "boulder", [("挂脚", 1, 7.5, 8.6, 2, "术语")] + self.HITS[1:])
        self.assert_stops(1, "%s: terms.json 的命中「挂脚」的时间 7.50–8.60 s 落在它所指的 cue 2"
                              "（8.00–9.40 s）之外" % WHERE, "同一次 recut")

    def test_terms_next_to_another_cues_file_is_refused(self):
        """terms.json 与 cues.json 是同一次 recut 写在同一字幕目录的：分在两处不收。"""
        write_terms(self.root / "subs" / "other", self.HITS)
        collection = self.pill_list()
        collection["routes"][0]["hud"]["pills"]["terms"] = "subs/other/terms.json"
        result = self.build(collection)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("%s: 术语高亮 subs/other/terms.json 与字幕条 %s 不在同一字幕目录" % (WHERE, CUES),
                      result.stdout)
        self.assertFalse(self.project["plan_path"].exists())


class PillSelectionTests(PillProject):
    """只取术语节的命中、同一术语只出首次、每条线路不超过 8 枚、从词首显示到所在字幕条结束且不短于 1.2 s；
    保留区间按药丸窗切成子段（_p），每枚药丸按子段铺在一轨 term-pills 上。"""

    def test_pills_come_from_the_term_section_first_occurrence_only_and_bind_their_sub_segments(self):
        """7 处命中里只有术语节的首次出药丸：挂脚（第二处不出）、换脚、勾脚；Tiffany 是专名、V3 是项目词、
        贴墙的命中没有分节。保留区间按三枚药丸的窗切成七段 _p01…_p07，每枚药丸铺在自己的子段上；
        勾脚的字幕条只有 0.4 s，拉到 1.2 s。"""
        result, plan = self.build_ok(self.pill_list())
        self.assertEqual(self.segments(plan), self.SEGMENTS)
        self.assertEqual(plan["chapters"], [{"id": "black-v3", "title": "黑 V3", "short": "黑 V3", "segment_ids": [
            "black-v3_c01_p%02d" % index for index in range(1, 8)]}])
        self.assertEqual([overlay["name"] for overlay in plan["overlays"]], ["term-pills"])
        clips = self.pills_of(plan)
        self.assertEqual([(clip[0], clip[1]) for clip in clips], [
            ("pill_black-v3_c01_p02", "black-v3_c01_p02"),
            ("pill_black-v3_c01_p04", "black-v3_c01_p04"),
            ("pill_black-v3_c01_p06", "black-v3_c01_p06")])
        # 图片描述与文件一致：全画布 PNG，sha256 对得上；文件名带内容哈希
        images = [clip[2] for clip in clips]
        self.assertEqual([Path(path).name.rsplit("_", 1)[0] for path in images],
                         ["pill_black-v3_01", "pill_black-v3_02", "pill_black-v3_03"])
        for path, clip in zip(images, plan["overlays"][0]["clips"]):
            self.assertEqual(Path(path).parent, self.root / "draft" / "assets")
            self.assertEqual(sha256_file(path), clip["image"]["sha256"])
            with Image.open(path) as image:
                self.assertEqual((image.width, image.height), (1080, 1920))
                # 全画布透明底：只有药丸盒子处不透明，四角都是透明的（靠恒等变换落位）
                self.assertEqual(image.mode, "RGBA")
                self.assertEqual([image.getpixel(point)[3] for point in
                                  ((0, 0), (1079, 0), (0, 1919), (1079, 1919), (540, 960))], [0] * 5)
                self.assertEqual(bright_pixels(image, (48, 120, 300, 190)) > 0, True)
        self.assertEqual(result.stdout.count("presnap:"), 0)
        self.assertIn("pills: %s 命中 7 处：术语 4、专名 1、项目 1、未分节 1；铺 3 枚" % WHERE, result.stdout)
        self.assertNotIn("不铺", result.stdout)

    def test_two_terms_in_one_cue_get_consecutive_pieces_each_bound_to_its_own_pill(self):
        """同一条字幕条里说到两个术语（8–12 s，挂脚 8.0 s、换脚 10.0 s）：挂脚的窗到换脚的词首为止，
        换脚铺到字幕条结束——两枚药丸前后相接，各绑自己那一段，各用自己的图；不会两段都铺挂脚、
        换脚画了却铺不上。"""
        write_pill_cues(self.root / "subs" / "boulder", (8.0, 12.0, "挂脚", "换脚"))
        write_terms(self.root / "subs" / "boulder",
                    [("挂脚", 0, 8.0, 10.0, 1, "术语"), ("换脚", 1, 10.0, 12.0, 1, "术语")])
        result, plan = self.build_ok(self.pill_list())
        self.assertEqual([(pill["term"], pill["start"], pill["end"]) for pill in self.notes_of(plan)["kept"]],
                         [("挂脚", 8.0, 10.0), ("换脚", 10.0, 12.0)])
        self.assertEqual(self.segments(plan), [
            ("black-v3_c01_p01", "boulder", 5.55, 8.0, "main"),
            ("black-v3_c01_p02", "boulder", 8.0, 10.0, "main"),
            ("black-v3_c01_p03", "boulder", 10.0, 12.0, "main"),
            ("black-v3_c01_p04", "boulder", 12.0, 28.38, "main")])
        clips = self.pills_of(plan)
        self.assertEqual([(clip[0], clip[1]) for clip in clips],
                         [("pill_black-v3_c01_p02", "black-v3_c01_p02"),
                          ("pill_black-v3_c01_p03", "black-v3_c01_p03")])
        images = [clip["image"] for clip in plan["overlays"][0]["clips"]]
        self.assertEqual(images, [pill["image"] for pill in self.notes_of(plan)["kept"]])
        self.assertNotEqual(images[0]["path"], images[1]["path"])
        self.assertIn("pills: %s 命中 2 处：术语 2、专名 0、项目 0、未分节 0；铺 2 枚" % WHERE, result.stdout)

    def test_notes_record_the_products_and_every_decision(self):
        """plan 的 notes 记下三份产物（路径与 sha256）、药丸源片、每枚药丸的词、窗、槽位与图；装配不读。"""
        _, plan = self.build_ok(self.pill_list())
        images = [clip["image"] for clip in plan["overlays"][0]["clips"]]
        self.assertEqual(self.notes_of(plan), {
            "source": "boulder",
            "terms": str(self.root / TERMS), "terms_sha256": sha256_file(self.root / TERMS),
            "cues": str(self.root / CUES), "cues_sha256": sha256_file(self.root / CUES),
            "biomech": str(self.root / BIOMECH), "biomech_sha256": sha256_file(self.root / BIOMECH),
            "kept": [{"term": term, "start": start, "end": end, "slot": "top-left",
                      "occupied": {"top-left": 0.0, "bottom-right": 0.0}, "image": images[index]}
                     for index, (term, start, end) in enumerate(self.PILLS)],
            "dropped": []})
        for kept, image in zip(self.notes_of(plan)["kept"], plan["overlays"][0]["clips"]):
            self.assertEqual(kept["image"], image["image"])
        self.assertEqual(sorted(plan["notes"]), ["pills"])

    def test_at_most_eight_pills_per_route_and_the_rest_are_dropped_by_name(self):
        """十个不同的术语：前 8 枚铺，第 9、10 枚丢掉并点名；notes 记下原因。"""
        cues = [(6.0 + 2.0 * index, 7.5 + 2.0 * index, "词%d" % index) for index in range(10)]
        hits = [("词%d" % index, index, 6.0 + 2.0 * index, 7.5 + 2.0 * index, index + 1, "术语")
                for index in range(10)]
        write_pill_cues(self.root / "subs" / "boulder", *cues)
        write_terms(self.root / "subs" / "boulder", hits)
        result, plan = self.build_ok(self.pill_list())
        # 每枚药丸一段、药丸之间各一段：入点到第一枚是 _p01，八枚药丸在偶数段上
        self.assertEqual([clip[1] for clip in self.pills_of(plan)],
                         ["black-v3_c01_p%02d" % index for index in range(2, 18, 2)])
        self.assertEqual([pill["term"] for pill in self.notes_of(plan)["kept"]], ["词%d" % index for index in range(8)])
        self.assertEqual(self.notes_of(plan)["dropped"], [
            {"term": "词8", "start": 22.0, "why": "cap", "reason": "超出 8 枚"},
            {"term": "词9", "start": 24.0, "why": "cap", "reason": "超出 8 枚"}])
        self.assertIn("pills: %s 超出 8 枚，不铺：词8（22.00 s）、词9（24.00 s）" % WHERE, result.stdout)

    def test_a_short_cue_is_stretched_but_never_past_the_next_pill_or_the_cut_end(self):
        """够不到 1.2 s 的药丸不铺，并说出被什么挡住：下一枚药丸的词首，或保留区间的出点。"""
        # 勾脚 20.0 s 起、字幕条到 20.4 s；交叉手 20.8 s 起：勾脚最多到 20.8 s，只有 0.8 s，不铺；交叉手拉到 22.0 s
        write_pill_cues(self.root / "subs" / "boulder", *self.CUES_DOC[:6], (20.0, 20.4, "勾脚"), (20.8, 21.0, "交叉手"))
        write_terms(self.root / "subs" / "boulder", self.HITS[:5] + [
            ("勾脚", 8, 20.0, 20.4, 7, "术语"), ("交叉手", 9, 20.8, 21.0, 8, "术语")])
        result, plan = self.build_ok(self.pill_list())
        self.assertEqual([(pill["term"], pill["start"], pill["end"]) for pill in self.notes_of(plan)["kept"]],
                         [("挂脚", 8.0, 9.4), ("换脚", 10.0, 12.0), ("交叉手", 20.8, 22.0)])
        self.assertEqual(self.notes_of(plan)["dropped"], [{
            "term": "勾脚", "start": 20.0, "why": "short",
            "reason": "下一枚药丸「交叉手」20.80 s 就开始，够不到 1.2 s"}])
        self.assertIn("pills: %s 「勾脚」20.00 s 起，下一枚药丸「交叉手」20.80 s 就开始，够不到 1.2 s，不铺它"
                      % WHERE, result.stdout)
        # 勾脚被丢掉就不切它的窗：换脚之后到交叉手是一段
        self.assertEqual(self.segments(plan)[-3:], [
            ("black-v3_c01_p05", "boulder", 12.0, 20.8, "main"),
            ("black-v3_c01_p06", "boulder", 20.8, 22.0, "main"),
            ("black-v3_c01_p07", "boulder", 22.0, 28.38, "main")])

        # 末尾的药丸：27.9 s 起、字幕条到 28.2 s，保留区间 28.38 s 就结束——拉不到 1.2 s，不铺
        write_pill_cues(self.root / "subs" / "boulder", *self.CUES_DOC[:6], (27.9, 28.2, "勾脚"))
        write_terms(self.root / "subs" / "boulder", self.HITS[:5] + [("勾脚", 8, 27.9, 28.2, 7, "术语")])
        result, plan = self.build_ok(self.pill_list())
        self.assertEqual([pill["term"] for pill in self.notes_of(plan)["kept"]], ["挂脚", "换脚"])
        self.assertEqual(self.notes_of(plan)["dropped"], [{
            "term": "勾脚", "start": 27.9, "why": "short", "reason": "保留区间 28.38 s 就结束，够不到 1.2 s"}])
        self.assertIn("pills: %s 「勾脚」27.90 s 起，保留区间 28.38 s 就结束，够不到 1.2 s，不铺它" % WHERE,
                      result.stdout)
        # 它被丢掉后前面的子段照旧：最后一枚铺着的药丸（换脚）之后到出点是一段
        self.assertEqual(self.segments(plan)[-1], ("black-v3_c01_p05", "boulder", 12.0, 28.38, "main"))

    def test_the_window_is_clipped_to_the_cut_and_may_fail_to_reach_1_2_seconds(self):
        """字幕条比保留区间长时窗裁到出点；裁完够 1.2 s 照铺（正好 1.2 s 也算），不够就不铺。"""
        # 勾脚 20.0 s 起拉到 21.2 s，保留区间正好 21.2 s 结束：铺（末段就是药丸自己）
        result, plan = self.build_ok(self.pill_list(cuts=[{"source": "boulder", "in": 5.55, "out": 21.2}]))
        self.assertEqual([(pill["term"], pill["end"]) for pill in self.notes_of(plan)["kept"]][-1], ("勾脚", 21.2))
        self.assertEqual(self.segments(plan)[-1], ("black-v3_c01_p06", "boulder", 20.0, 21.2, "main"))
        # 出点 21.1 s：只有 1.1 s，不铺
        result, plan = self.build_ok(self.pill_list(cuts=[{"source": "boulder", "in": 5.55, "out": 21.1}]))
        self.assertEqual([pill["term"] for pill in self.notes_of(plan)["kept"]], ["挂脚", "换脚"])
        self.assertIn("「勾脚」20.00 s 起，保留区间 21.10 s 就结束，够不到 1.2 s", result.stdout)
        # 换脚的字幕条 10.0–12.0 s，出点 10.5 s：窗裁到 10.5 s 只有 0.5 s，也不铺
        result, plan = self.build_ok(self.pill_list(cuts=[{"source": "boulder", "in": 5.55, "out": 10.5}]))
        self.assertEqual([(pill["term"], pill["end"]) for pill in self.notes_of(plan)["kept"]], [("挂脚", 9.4)])
        self.assertEqual(self.segments(plan), [
            ("black-v3_c01_p01", "boulder", 5.55, 8.0, "main"),
            ("black-v3_c01_p02", "boulder", 8.0, 9.4, "main"),
            ("black-v3_c01_p03", "boulder", 9.4, 10.5, "main")])

    def test_hits_outside_the_kept_cuts_are_counted_but_laid_nowhere(self):
        """词首不在任何保留区间内的命中不出药丸：stdout 点名，notes 记下；区间里的照铺。"""
        result, plan = self.build_ok(self.pill_list(cuts=[
            {"source": "boulder", "in": 7.0, "out": 9.8},
            {"source": "boulder", "in": 19.6, "out": 28.38}]))
        # 第一刀 7.0–9.8：挂脚 8.0 s 起铺到 9.4 s；第二刀从 19.6 s 起：勾脚 20.0 s 起拉到 21.2 s。
        # 换脚 10.0 s、第二处挂脚、Tiffany、贴墙、V3 都在区间之外
        self.assertEqual(self.segments(plan), [
            ("black-v3_c01_p01", "boulder", 7.0, 8.0, "main"),
            ("black-v3_c01_p02", "boulder", 8.0, 9.4, "main"),
            ("black-v3_c01_p03", "boulder", 9.4, 9.8, "main"),
            ("black-v3_c02_p01", "boulder", 19.6, 20.0, "main"),
            ("black-v3_c02_p02", "boulder", 20.0, 21.2, "main"),
            ("black-v3_c02_p03", "boulder", 21.2, 28.38, "main")])
        self.assertEqual([(clip[0], clip[1]) for clip in self.pills_of(plan)],
                         [("pill_black-v3_c01_p02", "black-v3_c01_p02"), ("pill_black-v3_c02_p02", "black-v3_c02_p02")])
        self.assertIn("pills: %s 命中 7 处：术语 4、专名 1、项目 1、未分节 1；铺 2 枚" % WHERE, result.stdout)
        self.assertIn("pills: %s 词首落在保留区间之外，不出药丸：换脚（10.00 s）" % WHERE, result.stdout)
        self.assertEqual([drop for drop in self.notes_of(plan)["dropped"] if drop["why"] == "outside"],
                         [{"term": "换脚", "start": 10.0, "why": "outside", "reason": "词首落在保留区间之外"}])

    def test_hooks_and_routes_without_pills_are_left_unsplit(self):
        """钩子不切、不铺药丸；没有声明药丸的线路照旧每刀一段、名字不带 _p。"""
        collection = read_json(FIXTURES / "collection_list.valid.json")
        collection["routes"][0]["hud"] = {"pills": {"terms": TERMS, "cues": CUES, "biomech": BIOMECH}}
        _, plan = self.build_ok(collection)
        self.assertEqual(self.segments(plan), [
            ("hook_01", "boulder", 55.0, 58.6, "hook")] + self.SEGMENTS + [
            ("black-v3_c02_p01", "boulder", 28.38, 46.85, "main"),
            ("white-510c_c01", "difficulty", 3.0, None, "main")])
        self.assertEqual([clip[1] for clip in self.pills_of(plan)],
                         ["black-v3_c01_p02", "black-v3_c01_p04", "black-v3_c01_p06"])
        self.assertEqual(list(plan["notes"]["pills"]), ["black-v3"])

    def test_a_route_without_pills_keeps_the_plain_plan_even_when_the_products_exist(self):
        """项目里有术语高亮、字幕条与生物力学摘要，但线路没有声明 hud.pills：plan 一字不差。"""
        _, plain = self.build_ok(single_route_list())
        reference = normalized_plan_text(self.project)
        self.assertNotIn("overlays", plain)
        self.assertEqual(reference, GOLDEN_SINGLE)
        collection = self.pill_list()
        del collection["routes"][0]["hud"]
        self.build_ok(collection)
        self.assertEqual(normalized_plan_text(self.project), reference)

    def test_a_route_may_not_take_the_name_of_a_pill_clip(self):
        """药丸片段叫 pill_<时间线段 id>：线路不能叫 pill_<另一条有药丸的线路 id>。"""
        collection = self.pill_list()
        collection["sources"].append({"id": "difficulty", "media": "assets/route-difficulty.mp4",
                                      "subs": "subs/difficulty"})
        collection["routes"].append({
            "id": "pill_black-v3", "title": "粉 V2", "color": "#F0A0C0",
            "cuts": [{"source": "difficulty", "in": 3.0, "out": 20.0}]})
        result = self.build(collection)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("routes[1] (pill_black-v3): id 留给 black-v3 的术语药丸片段，换一个", result.stdout)
        self.assertFalse(self.project["plan_path"].exists())

    def test_pills_need_a_cjk_font(self):
        """药丸由入口画：找不到中文字体退出码 2，说清是哪一处。"""
        write_json(self.project["list_path"], self.pill_list())
        result = run_cli("build_plan", self.project["list_path"],
                         env={"CLIMBING_CARD_FONT": str(self.root / "nope.ttf")})
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("环境变量 CLIMBING_CARD_FONT 指的字体文件不存在", result.stdout)
        self.assertFalse(self.project["plan_path"].exists())


class PillSlotTests(PillProject):
    """药丸默认在章节牌之下的槽位；攀爬者躯干在窗口里过半时间经过那里，就退到字幕带上方右侧；两处都被占就不铺。
    躯干取自生物力学摘要每帧的肩、髋与重心（源片显示像素，按源片的 fit 映射到画布）。"""

    # 躯干框（源片 2160×3840 的显示像素，contain 缩到画布要 ÷2）
    IN_TOP_LEFT = (200.0, 300.0, 400.0, 320.0)            # 画布 (100,150)–(200,160)：章节牌之下的槽位里
    IN_BOTTOM_RIGHT = (1700.0, 3180.0, 1900.0, 3200.0)    # 画布 (850,1590)–(950,1600)：字幕带之上的槽位里
    IN_BOTH = (200.0, 300.0, 1900.0, 3200.0)              # 一大块躯干，两个槽位都在里面

    def kept_of(self, plan):
        return self.notes_of(plan)["kept"]

    def slot_boxes(self, plan, term):
        """按 notes 里这枚药丸的图片路径打开 PNG，返回两个槽位盒子里的亮像素数。"""
        image = next(pill["image"] for pill in self.kept_of(plan) if pill["term"] == term)
        with Image.open(image["path"]) as opened:
            top = bright_pixels(opened, (48, 120, 300, 190))
            bottom = bright_pixels(opened, (700, 1540, 1032, 1624))
        return top, bottom

    def test_a_torso_away_from_both_slots_leaves_the_pill_under_the_bar(self):
        """躯干全程在画面左下角：药丸留在章节牌之下，两个槽位的占用都记 0。"""
        _, plan = self.build_ok(self.pill_list())
        self.assertEqual([(pill["slot"], pill["occupied"]) for pill in self.kept_of(plan)],
                         [("top-left", {"top-left": 0.0, "bottom-right": 0.0})] * 3)
        for term in ("挂脚", "换脚", "勾脚"):
            top, bottom = self.slot_boxes(plan, term)
            self.assertGreater(top, 0, term)       # 字写在章节牌之下的槽位里
            self.assertEqual(bottom, 0, term)      # 字幕带之上什么都没有

    def test_the_pill_moves_above_the_subtitles_when_the_torso_passes_the_slot_for_most_of_its_window(self):
        """挂脚的窗口 8.0–9.4 s 里躯干有 0.8 s（过半）在章节牌之下的槽位：退到字幕带上方右侧——图里的字在右下，
        左上没有；正好一半（0.7 s）不算占，照旧在左上。"""
        write_biomech(self.root / BIOMECH, self.media["duration"], spans=[(8.0, 8.8, self.IN_TOP_LEFT)])
        _, plan = self.build_ok(self.pill_list())
        self.assertEqual([(pill["term"], pill["slot"]) for pill in self.kept_of(plan)],
                         [("挂脚", "bottom-right"), ("换脚", "top-left"), ("勾脚", "top-left")])
        self.assertEqual(self.kept_of(plan)[0]["occupied"], {"top-left": 0.57, "bottom-right": 0.0})
        top, bottom = self.slot_boxes(plan, "挂脚")
        self.assertEqual(top, 0)
        self.assertGreater(bottom, 0)

        write_biomech(self.root / BIOMECH, self.media["duration"], spans=[(8.0, 8.7, self.IN_TOP_LEFT)])
        _, plan = self.build_ok(self.pill_list())
        self.assertEqual([(pill["term"], pill["slot"], pill["occupied"]["top-left"]) for pill in self.kept_of(plan)][0],
                         ("挂脚", "top-left", 0.5))

    def test_the_pill_is_dropped_when_both_slots_are_occupied_for_most_of_its_window(self):
        """一大块躯干压着两个槽位：挂脚没地方放，不铺它并说出两个槽位各占了多少；它的窗不再切子段。"""
        write_biomech(self.root / BIOMECH, self.media["duration"], spans=[(8.0, 9.4, self.IN_BOTH)])
        result, plan = self.build_ok(self.pill_list())
        self.assertEqual([(pill["term"], pill["slot"]) for pill in self.kept_of(plan)],
                         [("换脚", "top-left"), ("勾脚", "top-left")])
        self.assertEqual(self.notes_of(plan)["dropped"], [{
            "term": "挂脚", "start": 8.0, "why": "slot",
            "reason": "两个槽位都被躯干占着（章节牌之下 100%、字幕带之上 100%），没有地方放"}])
        self.assertIn("pills: %s 「挂脚」8.00 s 起，两个槽位都被躯干占着（章节牌之下 100%%、字幕带之上 100%%），"
                      "没有地方放，不铺它" % WHERE, result.stdout)
        self.assertIn("pills: %s 命中 7 处：术语 4、专名 1、项目 1、未分节 1；铺 2 枚" % WHERE, result.stdout)
        self.assertEqual(self.segments(plan)[:3], [
            ("black-v3_c01_p01", "boulder", 5.55, 10.0, "main"),
            ("black-v3_c01_p02", "boulder", 10.0, 12.0, "main"),
            ("black-v3_c01_p03", "boulder", 12.0, 20.0, "main")])
        self.assertEqual([clip[1] for clip in self.pills_of(plan)],
                         ["black-v3_c01_p02", "black-v3_c01_p04"])

    def test_frames_without_a_pose_do_not_count_as_occupied_and_uncovered_time_is_reported(self):
        """窗口里没有姿态的帧不算占着；生物力学摘要没覆盖到的那段窗口按没遮挡算，并在 stdout 说一声。"""
        write_biomech(self.root / BIOMECH, self.media["duration"], spans=[(8.0, 9.0, None)])
        result, plan = self.build_ok(self.pill_list())
        self.assertEqual(self.kept_of(plan)[0]["slot"], "top-left")
        self.assertNotIn("只覆盖", result.stdout)

        write_biomech(self.root / BIOMECH, 8.5, spans=[(8.0, 8.4, self.IN_TOP_LEFT)])
        result, plan = self.build_ok(self.pill_list())
        # 8.0–8.4 s 在槽位里（0.4 s）、8.4–8.5 s 躯干离开、9.4 之前的其余时间没有帧：窗口 1.4 s 里占 0.29，不动
        self.assertEqual(self.kept_of(plan)[0]["slot"], "top-left")
        self.assertIn("pills: %s 「挂脚」的窗口 8.00–9.40 s 里生物力学摘要只覆盖 0.50 s，没覆盖的时刻按没遮挡算"
                      % WHERE, result.stdout)

    def test_the_torso_is_mapped_through_the_source_fit(self):
        """躯干坐标是源片的显示像素：横屏源 contain 时上下留黑，躯干在源片顶部够不到画布顶部的槽位；
        fill 并把锚点放在中心时画面放大，源片顶部的躯干落进章节牌之下的槽位，药丸退到右下。映射与装配器写片段变换同一口径。"""
        landscape = {"duration": 90.0, "width": 3840, "height": 2160, "fps": 30.0}
        records = read_json(self.project["identity_path"])
        records[0]["media"] = dict(landscape, path=records[0]["media"]["path"],
                                   sha256=records[0]["media"]["sha256"])
        write_json(self.project["identity_path"], records)
        # 源片 (1380,140)–(1480,190)：fill（k=0.28125，s=3.16，锚点在中心）后是画布 (60,124)–(149,169)
        write_biomech(self.root / BIOMECH, 90.0, spans=[(8.0, 9.4, (1380.0, 140.0, 1480.0, 190.0))])
        _, plan = self.build_ok(self.pill_list())
        self.assertEqual(self.kept_of(plan)[0]["slot"], "top-left")           # contain：躯干在画布 y≈696
        collection = self.pill_list()
        collection["sources"][0]["fit"] = {"mode": "fill", "anchor": [1920, 1080]}
        _, plan = self.build_ok(collection)
        self.assertEqual([(pill["term"], pill["slot"]) for pill in self.kept_of(plan)][0], ("挂脚", "bottom-right"))


class PillUnionTests(PillProject):
    """同一条线路同时有接触进度牌、箭头标注与术语药丸：三种窗口的边界取并集切成同一批子段（有牌仍用 _w），
    三条轨绑的是同一批子段——药丸在最底下，标注压着药丸，牌压着标注。源是派生主片，钩子从它截取也不切不铺。"""

    EVENTS = [(103, 8.0, 9.0), (16, 9.6, 10.0), (23, 15.0, 16.0)]       # 牌：首次接触 8.0、9.6、15.0 s
    WINDOWS = [(7.5, 9.0, ["pull"]), (20.0, 22.0, ["oppose"])]           # 标注窗：7.5–9.0、20.0–22.0 s
    REVEAL, BADGES = "holds/reveal.json", "hud/badges/progress_badges.json"
    OVERLAY, DECLARATION = "hud/annotations/overlay_plan.json", "draft/annotations.aligned.json"

    def setUp(self):
        super().setUp()
        self.derived = write_derived(self.root)
        write_overlay_plan(self.root, "black-v3", "boulder", self.WINDOWS)
        write_declaration(self.root / self.DECLARATION, "black-v3", "boulder",
                          arrows=[("pull", 7.5, 9.0)], tension=[("oppose", 20.0, 22.0)])
        write_reveal(self.root / self.REVEAL, self.EVENTS)
        self.badges = write_badges(self.root, self.EVENTS, self.derived["descriptor"])

    def all_list(self, **route):
        """黑 V3 在派生主片上同时有牌、标注与药丸。"""
        collection = self.pill_list()
        collection["sources"][0]["media"] = "derived/main/media.json"
        collection["routes"][0]["color"] = BLACK_HEX
        collection["routes"][0]["hud"] = {
            "progress": {"reveal": self.REVEAL, "badges": self.BADGES},
            "annotations": {"overlay_plan": self.OVERLAY, "declaration": self.DECLARATION},
            "pills": {"terms": TERMS, "cues": CUES, "biomech": BIOMECH}}
        collection["routes"][0].update(route)
        return collection

    def white_route(self, collection, with_pills=True):
        """第二条线路白 5.10c（difficulty 3.0–20.0）：只有药丸（它的字幕目录里换一套同样的术语高亮）。"""
        write_pill_cues(self.root / "subs" / "difficulty", *self.CUES_DOC)
        write_terms(self.root / "subs" / "difficulty", self.HITS)
        write_biomech(self.root / "pose" / "difficulty" / "biomech.json", 85.0)
        collection["sources"].append({"id": "difficulty", "media": "assets/route-difficulty.mp4",
                                      "subs": "subs/difficulty"})
        route = {"id": "white-510c", "title": "白 5.10c", "color": "#F4F4F4",
                 "cuts": [{"source": "difficulty", "in": 3.0, "out": 20.0}]}
        if with_pills:
            route["hud"] = {"pills": {"terms": "subs/difficulty/terms.json", "cues": "subs/difficulty/cues.json",
                                      "biomech": "pose/difficulty/biomech.json"}}
        collection["routes"].append(route)
        return collection

    def test_three_families_share_one_set_of_pieces_and_each_track_binds_its_own(self):
        """牌的边界（8.0、9.6、15.0）、标注窗的边界（7.5、9.0、20.0、22.0）与药丸窗的边界（8.0、9.4、10.0、12.0、20.0、21.2）
        取并集切成十一段 `_w01…_w11`；每枚牌、每张 HUD、每枚药丸各绑自己盖住的那几段，钩子不切不铺。"""
        collection = self.all_list()
        collection["opening"] = {"hooks": [{"source": "boulder", "in": 7.0, "out": 9.5}]}
        result, plan = self.build_ok(collection)
        self.assertEqual(self.segments(plan), [
            ("hook_01", "boulder", 7.0, 9.5, "hook"),
            ("black-v3_c01_w01", "boulder", 5.55, 7.5, "main"),
            ("black-v3_c01_w02", "boulder", 7.5, 8.0, "main"),
            ("black-v3_c01_w03", "boulder", 8.0, 9.0, "main"),
            ("black-v3_c01_w04", "boulder", 9.0, 9.6, "main"),     # 9.4–9.6 的零头并入：药丸铺到 9.6
            ("black-v3_c01_w05", "boulder", 9.6, 10.0, "main"),
            ("black-v3_c01_w06", "boulder", 10.0, 12.0, "main"),
            ("black-v3_c01_w07", "boulder", 12.0, 15.0, "main"),
            ("black-v3_c01_w08", "boulder", 15.0, 20.0, "main"),
            ("black-v3_c01_w09", "boulder", 20.0, 21.2, "main"),
            ("black-v3_c01_w10", "boulder", 21.2, 22.0, "main"),
            ("black-v3_c01_w11", "boulder", 22.0, 28.38, "main")])
        self.assertEqual([overlay["name"] for overlay in plan["overlays"]],
                         ["term-pills", "annotations", "progress-badges"])
        self.assertEqual([(clip[0], clip[1]) for clip in self.pills_of(plan)], [
            ("pill_black-v3_c01_w03", "black-v3_c01_w03"), ("pill_black-v3_c01_w04", "black-v3_c01_w04"),
            ("pill_black-v3_c01_w06", "black-v3_c01_w06"), ("pill_black-v3_c01_w09", "black-v3_c01_w09")])
        self.assertEqual([clip[1] for clip in self.track(plan, "annotations")],
                         ["black-v3_c01_w02", "black-v3_c01_w03", "black-v3_c01_w09", "black-v3_c01_w10"])
        self.assertEqual([clip[1] for clip in self.track(plan, "progress-badges")],
                         ["black-v3_c01_w%02d" % index for index in range(3, 12)])
        # 牌盖到下一个事件为止：第一枚到 9.6、第二枚到 15.0、第三枚到出点
        self.assertEqual([clip[2] for clip in self.track(plan, "progress-badges")],
                         [self.badges["events"][index]["image"]["path"] for index in (0, 0, 1, 1, 1, 2, 2, 2, 2)])
        # 药丸图片：同一枚药丸盖住的两段用同一张图
        self.assertEqual([clip[2] for clip in self.pills_of(plan)][0], [clip[2] for clip in self.pills_of(plan)][1])
        ids = [segment["id"] for segment in plan["segments"]] + [
            clip["id"] for overlay in plan["overlays"] for clip in overlay["clips"]]
        self.assertEqual(len(ids), len(set(ids)), ids)
        self.assertEqual(sorted(plan["notes"]), ["annotations", "pills", "progress"])
        self.assertEqual([(pill["term"], pill["end"]) for pill in self.notes_of(plan)["kept"]],
                         [("挂脚", 9.4), ("换脚", 12.0), ("勾脚", 21.2)])
        self.assertIn("pills: %s cuts[0] 药丸「挂脚」 之后只剩 0.20 s，不足 0.4 s，「挂脚」 铺到 9.60" % WHERE,
                      result.stdout)

    def test_a_refused_list_writes_nothing_not_even_pill_pngs(self):
        """清单的颜色与 reveal 的簇对不上：退出码 1，不写 plan，draft/assets 里也不留药丸（加 --cards 时
        也不留章节卡）——所有写都在全部校验之后，被拒的清单一个文件都不留。"""
        collection = self.all_list(color="#1F1F1F")
        shutil.rmtree(self.project["assets_dir"], ignore_errors=True)
        self.project["plan_path"].unlink(missing_ok=True)
        for extra in ((), ("--cards",)):
            with self.subTest(extra=extra):
                result = self.build(collection, *extra)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("routes[0] (black-v3).color: #1F1F1F 与 reveal 被选中颜色簇的", result.stdout)
                self.assertIn("合集清单不合规，未写计划", result.stdout)
                self.assertFalse(self.project["plan_path"].exists())
                self.assertEqual(sorted(self.project["assets_dir"].glob("**/*.png")), [])
                self.assertFalse(self.project["assets_dir"].exists())

    def test_two_routes_with_pills_and_cards_keep_the_bar_on_top(self):
        """--cards：两条线路，黑 V3 三种 HUD 都有、白 5.10c 只有药丸（子段用 _p）；药丸一轨在最底下，
        进度条四层压在牌上面，照旧按线路章铺设。"""
        write_card(self.root / "draft" / "cards" / "card_black-v3.png")
        write_card(self.root / "draft" / "cards" / "card_white-510c.png")
        collection = self.white_route(self.all_list(card={"image": "draft/cards/card_black-v3.png"}))
        collection["routes"][1]["card"] = {"image": "draft/cards/card_white-510c.png"}
        _, plan = self.build_ok(collection, "--cards")
        self.assertEqual([(segment["id"], segment["role"]) for segment in plan["segments"]][:2],
                         [("card_black-v3", "card"), ("black-v3_c01_w01", "main")])
        # 白 5.10c 的保留区间 3.0–20.0：挂脚、换脚在区间内（勾脚 20.0 s 起正好在出点上，不算）
        self.assertEqual(self.segments(plan)[-5:], [
            ("white-510c_c01_p01", "difficulty", 3.0, 8.0, "main"),
            ("white-510c_c01_p02", "difficulty", 8.0, 9.4, "main"),
            ("white-510c_c01_p03", "difficulty", 9.4, 10.0, "main"),
            ("white-510c_c01_p04", "difficulty", 10.0, 12.0, "main"),
            ("white-510c_c01_p05", "difficulty", 12.0, 20.0, "main")])
        self.assertEqual([overlay["name"] for overlay in plan["overlays"]],
                         ["term-pills", "annotations", "progress-badges", "bar-base", "bar-cum", "bar-fill", "bar-chip"])
        self.assertEqual([(clip[0], clip[1]) for clip in self.pills_of(plan)][-2:], [
            ("pill_white-510c_c01_p02", "white-510c_c01_p02"), ("pill_white-510c_c01_p04", "white-510c_c01_p04")])
        self.assertEqual(sorted(plan["notes"]["pills"]), ["black-v3", "white-510c"])
        self.assertEqual(plan["notes"]["pills"]["white-510c"]["source"], "difficulty")
        # 两条线路的药丸图各有自己的文件名
        self.assertEqual(sorted(Path(clip["image"]["path"]).name.split("_")[1] for clip in plan["overlays"][0]["clips"]),
                         ["black-v3"] * 4 + ["white-510c"] * 2)


class PillPlanThroughTheDraftTests(PillUnionTests):
    """带图卡、牌、标注与药丸的 plan 交给 climbing-jianying-draft：先按 plan 审计，再装一份暂存草稿审。
    用两条线路：黑 V3 三种 HUD 都有，白 5.10c 只有图卡（只有一条时 bar-cum 没有片段，过不了 chapter_plan_v1 的
    minItems，既有缺陷，不在本票）。字幕条不落在子段零头上。"""

    def setUp(self):
        super().setUp()
        write_card(self.root / "draft" / "cards" / "card_black-v3.png")
        write_card(self.root / "draft" / "cards" / "card_white-510c.png")
        # 字幕条换成一套不在零头里的；三枚药丸仍是挂脚 8.0–9.4、换脚 10.0–12.0、勾脚 20.0–21.2
        write_pill_cues(self.root / "subs" / "boulder", (6.0, 7.0, "我们来看"), (8.0, 9.4, "挂脚"),
                        (10.0, 12.0, "换脚", "然后"), (13.0, 14.0, "Tiffany"), (16.0, 19.0, "贴墙"),
                        (20.0, 20.4, "勾脚"), (23.0, 24.0, "V3"))
        write_terms(self.root / "subs" / "boulder", [
            ("挂脚", 1, 8.0, 9.4, 2, "术语"), ("换脚", 2, 10.0, 11.0, 3, "术语"), ("Tiffany", 4, 13.0, 14.0, 4, "专名"),
            ("贴墙", 5, 16.0, 19.0, 5, None), ("勾脚", 6, 20.0, 20.4, 6, "术语"), ("V3", 7, 23.0, 24.0, 7, "项目")])
        write_json(self.root / "subs" / "difficulty" / "cues.json", [{"start": 3.1, "end": 7.0, "text": "白 5.10c"}])
        collection = self.white_route(self.all_list(card={"image": "draft/cards/card_black-v3.png"}), with_pills=False)
        collection["routes"][1]["card"] = {"image": "draft/cards/card_white-510c.png"}
        result = self.build(collection, "--cards")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_the_plan_passes_the_draft_audit(self):
        audit = run_capability("climbing-jianying-draft", "audit_draft.py", "--plan", self.project["plan_path"])
        self.assertEqual(audit.returncode, 0, audit.stdout + audit.stderr)
        self.assertIn("通过", audit.stdout)

    def test_a_staging_draft_lays_each_pill_over_its_pieces(self):
        """每枚药丸铺满它绑定的子段（成片上的起止与那段 footage 逐帧相同）；同一轨上的药丸不重叠；
        term-pills 在 annotations 与 progress-badges 之下，三者都在进度条之下；进度条关键帧照旧每章各一组。
        挂脚盖住 8.0–9.0 与 9.0–9.6 两段（标注窗的 9.0 边界切开它的窗，9.4–9.6 的零头并入后一段）。"""
        staging = self.root / "draft" / "staging"
        built = run_capability("climbing-jianying-draft", "build_draft.py",
                               "--plan", self.project["plan_path"], "--out", staging)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        self.assertIn("audit: 通过", built.stdout)
        audit = run_capability("climbing-jianying-draft", "audit_draft.py", staging, "--plan", self.project["plan_path"])
        self.assertEqual(audit.returncode, 0, audit.stdout + audit.stderr)
        self.assertIn("keyframes: KFTypePositionX×2 KFTypeScaleX×2", audit.stdout)

        timeline = read_json(staging / "timeline.json")
        tracks = {track["name"]: track["clips"] for track in timeline["video"]}
        self.assertEqual(list(tracks), ["footage", "term-pills", "annotations", "progress-badges",
                                        "bar-base", "bar-cum", "bar-fill", "bar-chip"])
        footage = {clip["id"]: clip for clip in tracks["footage"]}
        self.assertEqual([clip["id"] for clip in tracks["footage"]][:5], [
            "card_black-v3", "black-v3_c01_w01", "black-v3_c01_w02", "black-v3_c01_w03", "black-v3_c01_w04"])
        pills = tracks["term-pills"]
        self.assertEqual([clip["id"] for clip in pills], [
            "pill_black-v3_c01_w03", "pill_black-v3_c01_w04", "pill_black-v3_c01_w06", "pill_black-v3_c01_w09"])
        for clip in pills:
            bound = footage[clip["id"][len("pill_"):]]
            self.assertEqual((clip["start"], clip["end"]), (bound["start"], bound["end"]), clip["id"])
        self.assertTrue(all(earlier["end"] <= later["start"] for earlier, later in zip(pills, pills[1:])))
        # 同一枚药丸盖住的两段（w03、w04）用同一张图：两段的素材路径相同；三枚药丸三张不同的图
        path_of = {entry["id"]: entry["path"] for entry in timeline["files"]}
        self.assertEqual(path_of[pills[0]["file_id"]], path_of[pills[1]["file_id"]])
        self.assertEqual(len({path_of[clip["file_id"]] for clip in pills}), 3)
        # 草稿 JSON：term-pills 轨的片段与 footage 里被绑定的段占同一成片时间
        content = read_json(staging / "draft_content.json")
        footage_spans = [segment["target_timerange"] for segment in next(
            track for track in content["tracks"] if track["name"] == "footage")["segments"]]
        pill_spans = [segment["target_timerange"] for segment in next(
            track for track in content["tracks"] if track["name"] == "term-pills")["segments"]]
        self.assertEqual(pill_spans, [footage_spans[index] for index in (3, 4, 6, 9)])


if __name__ == "__main__":
    unittest.main()
