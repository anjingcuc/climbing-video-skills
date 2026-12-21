"""合集清单契约（contracts/collection_list.schema.json）：合规夹具通过，一处写坏的清单被拒。

这是本入口自己的输入，没有别的技能消费，所以合规与反例夹具都放在本技能的 tests/fixtures/。
"""
import copy
import json
import unittest

import jsonschema

from support import CONTRACTS, FIXTURES, read_json

SCHEMA = CONTRACTS / "collection_list.schema.json"


def valid_list():
    return read_json(FIXTURES / "collection_list.valid.json")


def set_path(doc, path, value):
    """按路径改一处：path[:-1] 是一路下来的键，末项是要改的键；value 为 DELETE 时删掉它。"""
    parent = doc
    for key in path[:-1]:
        parent = parent[key]
    if value is DELETE:
        del parent[path[-1]]
    else:
        parent[path[-1]] = value


DELETE = object()


class CollectionListSchemaTests(unittest.TestCase):
    def setUp(self):
        self.schema = read_json(SCHEMA)
        self.validator = jsonschema.Draft202012Validator(self.schema)

    def errors_of(self, doc):
        return [error.json_path for error in self.validator.iter_errors(doc)]

    def test_valid_list_passes_own_schema(self):
        self.assertEqual(self.errors_of(valid_list()), [])

    def test_one_defect_is_rejected(self):
        """每处写坏都是一条独立的反例：改掉合规夹具的一处，就必须被拒。"""
        # 「出点必须大于入点」schema 表达不了，由 build_plan.py 查（见 test_build_plan.py）。
        defects = {
            "多出顶层键": (["notes"], {"x": 1}),
            "契约名写错": (["schema"], "climbing_collection_v2"),
            "cut 多出 speed 键": (["routes", 0, "cuts", 0, "speed"], 2),
            "cut 缺 source": (["routes", 0, "cuts", 0, "source"], DELETE),
            "线路缺 cuts": (["routes", 0, "cuts"], DELETE),
            "颜色不是十六进制": (["routes", 0, "color"], "黑色"),
            "线路没有 id": (["routes", 0, "id"], DELETE),
            "钩子的出点为空": (["opening", "hooks", 0, "out"], None),
            "标题卡缺主标题": (["opening", "title_card", "heading"], DELETE),
            "源片缺字幕目录": (["sources", 0, "subs"], DELETE),
            "一条线路都没有": (["routes"], []),
            "保留区间为空": (["routes", 0, "cuts"], []),
            "图卡缺图片": (["routes", 0, "card"], {}),
            "图卡只有孤立 PNG": (["routes", 0, "card"],
                                 {"image": "draft/assets/card_black-v3.png"}),
            "图卡停留不足 0.4 秒": (["routes", 0, "card"],
                                   {"image": "draft/assets/card_black-v3.png",
                                    "manifest": "draft/cards/route_card.json",
                                    "duration": 0.2}),
            "图卡多出键": (["routes", 0, "card"],
                           {"image": "x.png", "manifest": "route_card.json", "style": "grey"}),
        }
        for name, (path, value) in defects.items():
            with self.subTest(defect=name):
                doc = copy.deepcopy(valid_list())
                set_path(doc, path, value)
                self.assertTrue(self.errors_of(doc), "写坏之后仍被放行：%s" % name)

    def test_list_without_opening_is_valid(self):
        """开场（钩子与片头标题卡）是可选的：只有线路的清单也合规。"""
        doc = valid_list()
        del doc["opening"]
        self.assertEqual(self.errors_of(doc), [])

    def test_list_with_a_route_card_is_valid(self):
        """线路图卡可选，但一经声明就必须同时引用 PNG 与同批 route_card.json。"""
        doc = valid_list()
        doc["routes"][0]["card"] = {"image": "draft/assets/card_black-v3.png",
                                     "manifest": "draft/cards/route_card.json"}
        doc["routes"][1]["card"] = {"image": "draft/assets/card_white-510c.png",
                                     "manifest": "draft/cards/route_card_white.json",
                                     "duration": 2.0}
        self.assertEqual(self.errors_of(doc), [])

    def test_list_with_progress_badges_is_valid(self):
        """接触进度牌是每条线路可选的 hud.progress：reveal 与图层集的项目内路径，两者都要写。"""
        doc = valid_list()
        doc["routes"][0]["hud"] = {"progress": {
            "reveal": "holds/reveal.json", "badges": "hud/badges/progress_badges.json"}}
        self.assertEqual(self.errors_of(doc), [])

    def test_progress_badges_need_both_products_and_nothing_else(self):
        """hud 只认 progress 与 annotations；progress 里 reveal 与 badges 缺一不可，也不收别的键。"""
        defects = {
            "进度牌缺 reveal": (["routes", 0, "hud"], {"progress": {"badges": "hud/badges/progress_badges.json"}}),
            "进度牌缺图层集": (["routes", 0, "hud"], {"progress": {"reveal": "holds/reveal.json"}}),
            "进度牌多出键": (["routes", 0, "hud"],
                             {"progress": {"reveal": "holds/reveal.json",
                                           "badges": "hud/badges/progress_badges.json", "top": 110}}),
            "hud 为空": (["routes", 0, "hud"], {}),
            "hud 多出键": (["routes", 0, "hud"],
                          {"progress": {"reveal": "holds/reveal.json",
                                        "badges": "hud/badges/progress_badges.json"},
                           "terms": "subs/boulder/terms.json"}),
            "进度牌路径为空串": (["routes", 0, "hud"],
                                 {"progress": {"reveal": "", "badges": "hud/badges/progress_badges.json"}}),
        }
        for name, (path, value) in defects.items():
            with self.subTest(defect=name):
                doc = copy.deepcopy(valid_list())
                set_path(doc, path, value)
                self.assertTrue(self.errors_of(doc), "写坏之后仍被放行：%s" % name)
        # 没有声明 hud.progress 的线路照旧合规：这是向后兼容的可选字段
        self.assertEqual(self.errors_of(valid_list()), [])

    def test_list_with_annotations_is_valid(self):
        """箭头 / 力量流动标注是每条线路可选的 hud.annotations：叠加图层计划与生成它的抱石标注清单的
        项目内路径，两者都要写；可以单独声明，也可以与接触进度牌并存。"""
        doc = valid_list()
        doc["routes"][0]["hud"] = {"annotations": {
            "overlay_plan": "derived/main/overlay_plan.json",
            "declaration": "draft/annotations.aligned.json"}}
        self.assertEqual(self.errors_of(doc), [])
        doc["routes"][0]["hud"]["progress"] = {
            "reveal": "holds/reveal.json", "badges": "hud/badges/progress_badges.json"}
        self.assertEqual(self.errors_of(doc), [])

    def test_annotations_need_both_products_and_nothing_else(self):
        """hud.annotations 里 overlay_plan 与 declaration 缺一不可，也不收别的键；hud 仍不能为空。"""
        both = {"overlay_plan": "derived/main/overlay_plan.json",
                "declaration": "draft/annotations.aligned.json"}
        defects = {
            "标注缺叠加图层计划": (["routes", 0, "hud"], {"annotations": {"declaration": "draft/annotations.aligned.json"}}),
            "标注缺抱石标注清单": (["routes", 0, "hud"], {"annotations": {"overlay_plan": "derived/main/overlay_plan.json"}}),
            "标注多出键": (["routes", 0, "hud"], {"annotations": dict(both, hud_offset_y=96)}),
            "叠加图层计划路径为空串": (["routes", 0, "hud"],
                                    {"annotations": dict(both, overlay_plan="")}),
            "只有标注的 hud 为空": (["routes", 0, "hud"], {"annotations": {}}),
        }
        for name, (path, value) in defects.items():
            with self.subTest(defect=name):
                doc = copy.deepcopy(valid_list())
                set_path(doc, path, value)
                self.assertTrue(self.errors_of(doc), "写坏之后仍被放行：%s" % name)

    def test_list_with_term_pills_is_valid(self):
        """术语药丸是每条线路可选的 hud.pills：术语高亮、字幕条与生物力学摘要的项目内路径，三者都要写；
        可以单独声明，也可以与进度牌、标注并存。"""
        pills = {"terms": "subs/boulder/terms.json", "cues": "subs/boulder/cues.json",
                 "biomech": "pose/boulder/biomech.json"}
        doc = valid_list()
        doc["routes"][0]["hud"] = {"pills": pills}
        self.assertEqual(self.errors_of(doc), [])
        doc["routes"][0]["hud"]["progress"] = {
            "reveal": "holds/reveal.json", "badges": "hud/badges/progress_badges.json"}
        self.assertEqual(self.errors_of(doc), [])

    def test_a_route_degradation_has_a_stable_reason_and_note(self):
        doc = valid_list()
        doc["routes"][0]["degradation"] = {"reason": "reference_review_required",
                                            "note": "唯一参考攀爬遍尚未批准"}
        self.assertEqual(self.errors_of(doc), [])
        for label, degradation in (
                ("缺原因", {"note": "x"}),
                ("原因不是稳定代码", {"reason": "尚未复核", "note": "x"}),
                ("缺说明", {"reason": "no_qualified_reveal_event"}),
                ("多出字段", {"reason": "no_qualified_reveal_event", "note": "x", "legacy": True})):
            with self.subTest(label):
                broken = valid_list()
                broken["routes"][0]["degradation"] = degradation
                self.assertTrue(self.errors_of(broken))

    def test_pills_need_all_three_products_and_nothing_else(self):
        """hud.pills 里 terms、cues、biomech 缺一不可，也不收别的键；只有药丸的 hud 不能为空。"""
        defects = {
            "药丸缺术语高亮": {"cues": "subs/boulder/cues.json", "biomech": "pose/boulder/biomech.json"},
            "药丸缺字幕条": {"terms": "subs/boulder/terms.json", "biomech": "pose/boulder/biomech.json"},
            "药丸缺生物力学摘要": {"terms": "subs/boulder/terms.json", "cues": "subs/boulder/cues.json"},
            "药丸多出键": {"terms": "subs/boulder/terms.json", "cues": "subs/boulder/cues.json",
                           "biomech": "pose/boulder/biomech.json", "font": 34},
            "术语高亮路径为空串": {"terms": "", "cues": "subs/boulder/cues.json",
                                 "biomech": "pose/boulder/biomech.json"},
        }
        for name, pills in defects.items():
            with self.subTest(defect=name):
                doc = copy.deepcopy(valid_list())
                doc["routes"][0]["hud"] = {"pills": pills}
                self.assertTrue(self.errors_of(doc), "写坏之后仍被放行：%s" % name)
        doc = copy.deepcopy(valid_list())
        doc["routes"][0]["hud"] = {"pills": {}}
        self.assertTrue(self.errors_of(doc))


if __name__ == "__main__":
    unittest.main()
