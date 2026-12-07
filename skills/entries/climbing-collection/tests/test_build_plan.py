"""build_plan.py：合集清单 + 身份记录 + 每条线路的字幕 → 章节计划（chapter_plan_v1）。

只测公开接口（命令行）：测试不调真实生产者，身份记录、字幕条、词级账本都是现成的样例；
产出的 plan 用 climbing-jianying-draft 的 schema 校验，按仓库内相对路径引用它。
"""
import os
import tempfile
import unittest
from pathlib import Path

from support import FIXTURES, make_project, norm, read_json, run_cli, schema, validate, write_json


def single_route_list():
    """只有一条线路、一个保留区间的最小清单。"""
    return {
        "schema": "climbing_collection_list_v1",
        "collection_id": "mellow-new-1207",
        "series": "MELLOW · 新线",
        "sources": [{"id": "boulder", "media": "assets/route-boulder.mp4",
                     "subs": "subs/boulder"}],
        "routes": [{"id": "black-v3", "title": "黑 V3", "short": "黑 V3",
                    "color": "#1F1F1F",
                    "cuts": [{"source": "boulder", "in": 5.55, "out": 28.38}]}],
    }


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


if __name__ == "__main__":
    unittest.main()
