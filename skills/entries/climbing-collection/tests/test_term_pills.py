"""术语药丸：清单里声明 hud.pills 的线路 → 核对术语高亮、字幕条与生物力学摘要（生产者契约）；只取术语节的命中、
同一术语只出首次、每条线路不超过 8 枚、从词首显示到所在字幕条结束且不短于 1.2 s；保留区间与牌、标注取同批子段边界，
每枚药丸按子段铺在一轨 term-pills 上；药丸画在全画布透明 PNG 里，攀爬者躯干占着槽位时退到字幕带上方右侧，
仍冲突则不显示；钩子不铺；没有药丸的线路一字不差。

只测公开接口（命令行）：术语高亮、字幕条与生物力学摘要由 support.py 按生产者契约的形状现写，不调真实生产者。
"""
import copy
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from support import (FIXTURES, bright_pixels, make_project, read_json, run_capability, run_cli,
                     schema, sha256_file, single_route_list, validate, write_badges, write_biomech,
                     write_card, write_json, write_pill_cues, write_reveal, write_terms)

TERMS, CUES, BIOMECH = "subs/boulder/terms.json", "subs/boulder/cues.json", "pose/boulder/biomech.json"
WHERE = "routes[0] (black-v3).hud.pills"


class PillProject(unittest.TestCase):
    """黑 V3 一条线路（boulder 5.55–28.38 s）：8 条字幕条、7 处术语高亮命中；躯干默认在画面左下角，离两个药丸槽位都远。"""

    # 每条 (起, 止, 词…)：词等分这一条
    CUES_DOC = [(6.0, 7.0, "我们来看"), (8.0, 8.6, "挂脚"), (9.0, 11.0, "然后", "换脚"), (12.0, 12.5, "Tiffany"),
                (13.0, 15.0, "贴墙"), (16.0, 18.0, "挂脚", "再来"), (20.0, 20.4, "勾脚"), (22.0, 24.0, "V3")]
    # 每处 (term, gid, start, end, cue, section)：挂脚两处（首次在 cue 2）、换脚、勾脚是术语；Tiffany 是专名；
    # 贴墙的命中没有 section（旧项目的 terms.json）；V3 是项目词。能出药丸的是前三枚
    HITS = [("挂脚", 1, 8.0, 8.6, 2, "术语"), ("换脚", 3, 10.0, 11.0, 3, "术语"), ("Tiffany", 4, 12.0, 12.5, 4, "专名"),
            ("贴墙", 5, 13.0, 15.0, 5, None), ("挂脚", 6, 16.0, 17.0, 6, "术语"), ("勾脚", 8, 20.0, 20.4, 7, "术语"),
            ("V3", 9, 22.0, 24.0, 8, "项目")]
    PILLS = [("挂脚", 8.0, 8.6), ("换脚", 10.0, 11.0), ("勾脚", 20.0, 21.2)]     # 勾脚的字幕条只有 0.4 s，拉到 1.2 s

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
                              "（8.00–8.60 s）之外" % WHERE, "同一次 recut")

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


if __name__ == "__main__":
    unittest.main()
