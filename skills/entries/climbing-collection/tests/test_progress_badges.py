"""接触进度牌与岩点色进度条：清单里声明 hud.progress 的线路 → 核对 reveal 与进度牌图层集、
保留区间按接触窗切成不短于 0.4 s 的子段、进度牌按子段单轨铺设；线路颜色取 reveal 被选中颜色簇的 hex。

只测公开接口（命令行）：reveal.json 与 progress_badges.json 由 support.py 按生产者契约的形状现写
（小的全画布透明 PNG），不调真实生产者；产出的 plan 再交给 climbing-jianying-draft 的
audit_draft.py 与 build_draft.py（按仓库内相对路径引用兄弟技能的脚本，不 import）。
"""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from support import (BLACK_HEX, FIXTURES, bar_mid_row, make_project, norm, read_json,
                     run_capability, run_cli, schema, sha256_file, single_route_list,
                     validate, write_badges, write_card, write_json, write_reveal, write_words)

# 加 hud.progress 之前，没有 hud 的清单出的 plan（LF、临时目录换成 <PROJECT>）：之后必须逐字节不变
GOLDEN_SINGLE = r"""{
 "schema": "climbing_chapter_plan_v1",
 "route_id": "mellow-new-1207",
 "sources": [
  {
   "id": "boulder",
   "kind": "source",
   "media": {
    "duration": 90.001333,
    "width": 2160,
    "height": 3840,
    "fps": 30.035024193954623,
    "path": "<PROJECT>\\assets\\route-boulder.mp4",
    "sha256": "8306c043226aa4c173e4862b974003053048c20cf0ec7859c097dc57daa59508"
   }
  }
 ],
 "segments": [
  {
   "id": "black-v3_c01",
   "src": "boulder",
   "in": 5.55,
   "out": 28.38,
   "role": "main"
  }
 ],
 "chapters": [
  {
   "id": "black-v3",
   "title": "黑 V3",
   "segment_ids": [
    "black-v3_c01"
   ],
   "short": "黑 V3"
  }
 ],
 "captions": [
  {
   "src": "boulder",
   "file": "<PROJECT>\\subs\\boulder\\cues.json"
  }
 ],
 "breaths": {
  "boulder": "<PROJECT>\\subs\\boulder\\transcript.json"
 },
 "series": "MELLOW · 新线"
}
"""

GOLDEN_FIXTURE = r"""{
 "schema": "climbing_chapter_plan_v1",
 "route_id": "mellow-new-1207",
 "sources": [
  {
   "id": "boulder",
   "kind": "source",
   "media": {
    "duration": 90.001333,
    "width": 2160,
    "height": 3840,
    "fps": 30.035024193954623,
    "path": "<PROJECT>\\assets\\route-boulder.mp4",
    "sha256": "8306c043226aa4c173e4862b974003053048c20cf0ec7859c097dc57daa59508"
   }
  },
  {
   "id": "difficulty",
   "kind": "source",
   "media": {
    "duration": 85.054167,
    "width": 2160,
    "height": 3840,
    "fps": 30.03495145631068,
    "path": "<PROJECT>\\assets\\route-difficulty.mp4",
    "sha256": "04eddd445f597550e085acc47b4ac2453ee6fef4b45c3aa94767aba23f7ae203"
   }
  }
 ],
 "segments": [
  {
   "id": "hook_01",
   "src": "boulder",
   "in": 55.0,
   "out": 58.6,
   "role": "hook"
  },
  {
   "id": "black-v3_c01",
   "src": "boulder",
   "in": 5.55,
   "out": 28.38,
   "role": "main"
  },
  {
   "id": "black-v3_c02",
   "src": "boulder",
   "in": 28.38,
   "out": 46.85,
   "role": "main"
  },
  {
   "id": "white-510c_c01",
   "src": "difficulty",
   "in": 3.0,
   "out": null,
   "role": "main"
  }
 ],
 "chapters": [
  {
   "id": "opening",
   "title": "开场",
   "segment_ids": [
    "hook_01"
   ]
  },
  {
   "id": "black-v3",
   "title": "黑 V3",
   "segment_ids": [
    "black-v3_c01",
    "black-v3_c02"
   ],
   "short": "黑 V3"
  },
  {
   "id": "white-510c",
   "title": "白 5.10c",
   "segment_ids": [
    "white-510c_c01"
   ]
  }
 ],
 "captions": [
  {
   "src": "boulder",
   "file": "<PROJECT>\\subs\\boulder\\cues.json"
  },
  {
   "src": "difficulty",
   "file": "<PROJECT>\\subs\\difficulty\\cues.json"
  }
 ],
 "breaths": {
  "boulder": "<PROJECT>\\subs\\boulder\\transcript.json",
  "difficulty": "<PROJECT>\\subs\\difficulty\\transcript.json"
 },
 "series": "MELLOW · 新线"
}
"""


def normalized_plan_text(project) -> str:
    """plan.json 的字节：换行统一成 LF，临时目录换成 <PROJECT>——用来与加功能前的 plan 逐字节比。"""
    raw = project["plan_path"].read_bytes().decode("utf-8").replace("\r\n", "\n")
    root = json.dumps(str(project["project"]))[1:-1]
    assert root in raw
    return raw.replace(root, "<PROJECT>")


class NoHudRegressionTests(unittest.TestCase):
    """没有 hud.progress 的线路行为不变：plan 与加这个字段之前逐字节相同，坏掉的上游产物也不读。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = make_project(Path(tmp.name))
        self.root = self.project["project"]

    def build(self, collection):
        write_json(self.project["list_path"], collection)
        result = run_cli("build_plan", self.project["list_path"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def test_a_list_without_hud_writes_the_same_plan_bytes_as_before(self):
        self.build(single_route_list())
        self.assertEqual(normalized_plan_text(self.project), GOLDEN_SINGLE)
        self.build(read_json(FIXTURES / "collection_list.valid.json"))
        self.assertEqual(normalized_plan_text(self.project), GOLDEN_FIXTURE)

    def test_progress_products_are_not_read_without_hud(self):
        """项目里有坏的 reveal / progress_badges，但没有线路声明 hud：照常出 plan，一个字都不差。"""
        write_json(self.root / "holds" / "reveal.json", {"schema": "nope"})
        write_json(self.root / "hud" / "badges" / "progress_badges.json", {"schema": "nope"})
        collection = single_route_list()
        collection["routes"][0]["hud"] = {"progress": {
            "reveal": "holds/reveal.json", "badges": "hud/badges/progress_badges.json"}}
        del collection["routes"][0]["hud"]
        self.build(collection)
        self.assertEqual(normalized_plan_text(self.project), GOLDEN_SINGLE)


class ProgressProject(unittest.TestCase):
    """临时项目（黑 V3 一条线路，boulder 5.55–28.38 s）加它的 reveal 与接触进度牌图层集：
    三个事件，首次接触 8.0、9.2、15.0 s。"""

    EVENTS = [(103, 8.0, 9.0), (16, 9.2, 10.0), (23, 15.0, 16.0)]
    REVEAL = "holds/reveal.json"
    BADGES = "hud/badges/progress_badges.json"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = make_project(Path(tmp.name))
        self.root = self.project["project"]
        self.media = read_json(self.project["identity_path"])[0]["media"]
        write_words(self.root / "subs" / "boulder", [(10.0, 10.4)])
        self.reveal = write_reveal(self.root / self.REVEAL, self.EVENTS)
        self.badges = write_badges(self.root, self.EVENTS, self.media)

    def hud_list(self, **route):
        """最小清单加上黑 V3 的 hud.progress（项目内相对路径）；color 默认取 reveal 的簇颜色。"""
        collection = single_route_list()
        collection["routes"][0].update({"color": BLACK_HEX, "hud": {"progress": {
            "reveal": self.REVEAL, "badges": self.BADGES}}})
        collection["routes"][0].update(route)
        return collection

    def rewrite_badges(self):
        """把测试改过的 self.badges 写回 progress_badges.json。"""
        return write_json(self.root / self.BADGES, self.badges)

    def build(self, collection, *extra):
        write_json(self.project["list_path"], collection)
        return run_cli("build_plan", self.project["list_path"], *extra)

    def plan(self):
        return read_json(self.project["plan_path"])

    def segments(self, plan):
        return [(segment["id"], segment["src"], segment["in"], segment["out"],
                 segment["role"]) for segment in plan["segments"]]

    def badge_clips(self, plan):
        """progress-badges 轨的片段 → [(片段 id, 绑定的时间线段, 图片路径)]；没有这一轨返回 None。"""
        track = [overlay for overlay in plan.get("overlays", [])
                 if overlay["name"] == "progress-badges"]
        if not track:
            return None
        return [(clip["id"], clip["segment"], clip["image"]["path"])
                for clip in track[0]["clips"]]


class ProgressProductTests(ProgressProject):
    """声明了 hud.progress，reveal 与图层集就按生产者的契约核对；不合格退出码 2、逐条列出、不写 plan。"""

    def assert_stops(self, collection, *fragments):
        result = self.build(collection)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        for fragment in fragments:
            self.assertIn(fragment, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(self.project["plan_path"].exists())

    def test_missing_products_stop_before_writing(self):
        (self.root / self.REVEAL).unlink()
        self.assert_stops(self.hud_list(), "routes[0] (black-v3).hud.progress: reveal holds/reveal.json 不存在",
                          "climbing-grip-contact")
        write_reveal(self.root / self.REVEAL, self.EVENTS)
        (self.root / self.BADGES).unlink()
        self.assert_stops(self.hud_list(),
                          "routes[0] (black-v3).hud.progress: progress_badges hud/badges/progress_badges.json 不存在",
                          "climbing-explain-render", "progress-badges")

    def test_products_are_checked_against_their_producer_contracts(self):
        write_json(self.root / self.REVEAL, {"schema": "climbing_reveal_v1", "events": []})
        self.assert_stops(self.hud_list(),
                          "routes[0] (black-v3).hud.progress: reveal holds/reveal.json 不符合 climbing_reveal_v1",
                          "schema: $：'clusters' is a required property")
        write_reveal(self.root / self.REVEAL, self.EVENTS)
        del self.badges["events"][0]["window"]
        self.rewrite_badges()
        self.assert_stops(
            self.hud_list(),
            "routes[0] (black-v3).hud.progress: progress_badges hud/badges/progress_badges.json"
            " 不符合 climbing_progress_badges_v1",
            "schema: $.events[0]：'window' is a required property")

    def test_badges_must_match_the_reveal_event_by_event(self):
        self.badges["events"][1]["hold_id"] = 7
        self.rewrite_badges()
        self.assert_stops(self.hud_list(), "routes[0] (black-v3).hud.progress: progress_badges 与 reveal 对不上",
                          "events[1] 是 order=2 hold_id=7", "reveal 是 order=2 hold_id=16", "progress-badges")
        self.badges = write_badges(self.root, self.EVENTS, self.media)
        self.badges["events"].pop()
        self.rewrite_badges()
        self.assert_stops(self.hud_list(), "progress_badges 与 reveal 对不上", "events 有 2 个，reveal 有 3 个")

    def test_badges_media_must_match_the_route_source_size(self):
        self.badges = write_badges(self.root, self.EVENTS, dict(self.media, width=1080, height=1920))
        self.assert_stops(self.hud_list(), "routes[0] (black-v3).hud.progress: progress_badges 的 media 是 1080×1920",
                          "boulder 2160×3840")
        # 尺寸对、但 reveal 的 image_size 是别的画幅：坐标系不一致，也不收
        self.badges = write_badges(self.root, self.EVENTS, self.media)
        write_reveal(self.root / self.REVEAL, self.EVENTS, image_size=(3840, 2160))
        self.assert_stops(self.hud_list(), "reveal 的 image_size 是 3840×2160", "2160×3840")

    def test_badge_images_must_be_full_canvas_pngs_matching_their_record(self):
        recorded = self.badges["events"][0]["image"]
        Image.new("RGBA", (720, 1280), (0, 0, 0, 0)).save(recorded["path"], format="PNG")
        self.assert_stops(self.hud_list(), "events[0] (order 1) 的进度牌", "PNG 720×1280", "1080×1920")

        self.badges = write_badges(self.root, self.EVENTS, self.media)       # 记录与文件重新一致
        recorded = self.badges["events"][1]["image"]
        Image.new("RGBA", (1080, 1920), (9, 30, 44, 255)).save(recorded["path"], format="PNG")
        self.assert_stops(self.hud_list(), "events[1] (order 2) 的进度牌", "sha256 与 progress_badges 记录的不符")

        self.badges = write_badges(self.root, self.EVENTS, self.media)
        Path(self.badges["events"][2]["image"]["path"]).unlink()
        self.assert_stops(self.hud_list(), "events[2] (order 3) 的进度牌", "不存在")

    def test_every_bad_route_is_listed_at_once(self):
        """两条线路的进度牌都不合格：一次列全，不用改一个再跑一次。"""
        self.badges = write_badges(self.root, self.EVENTS, dict(self.media, width=1080, height=1920))
        collection = self.hud_list()
        collection["sources"].append({"id": "difficulty", "media": "assets/route-difficulty.mp4",
                                      "subs": "subs/difficulty"})
        collection["routes"].append({
            "id": "white-510c", "title": "白 5.10c", "color": "#F4F4F4",
            "cuts": [{"source": "difficulty", "in": 3.0, "out": 20.0}],
            "hud": {"progress": {"reveal": "holds/reveal-white.json", "badges": "hud/white/progress_badges.json"}}})
        write_reveal(self.root / "holds" / "reveal-white.json", [(5, 4.0, 5.0)])
        result = self.build(collection)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("routes[0] (black-v3).hud.progress: progress_badges 的 media 是 1080×1920", result.stdout)
        self.assertIn("routes[1] (white-510c).hud.progress: progress_badges hud/white/progress_badges.json 不存在",
                      result.stdout)
        self.assertFalse(self.project["plan_path"].exists())


if __name__ == "__main__":
    unittest.main()
