"""接触进度牌与岩点色进度条：清单里声明 hud.progress 的线路 → 核对 reveal 与进度牌图层集、
保留区间按接触窗切成不短于 0.4 s 的子段、进度牌按子段单轨铺设；线路颜色取 reveal 被选中颜色簇的 hex。

只测公开接口（命令行）：reveal.json 与 progress_badges.json 由 support.py 按生产者契约的形状现写
（小的全画布透明 PNG），不调真实生产者；产出的 plan 再按 climbing-jianying-draft 的 chapter_plan_v1
契约校验（按仓库内相对路径读生产者的 schema，不调它的 CLI）。
"""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from support import (BLACK_HEX, DIFFICULTY_MEDIA, FIXTURES, GOLDEN_SINGLE, bar_mid_row, make_project,
                     normalized_plan_text, read_json, run_cli, schema, sha256_file, single_route_list,
                     validate, write_badges, write_card, write_json, write_reveal,
                     write_route_card_manifest, write_words)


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

    def build_ok(self, collection, *extra):
        """出 plan 并按 chapter_plan_v1 校验；退出码不是 0 就把 stdout/stderr 一起报出来。"""
        result = self.build(collection, *extra)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = self.plan()
        validate(plan, schema("climbing-jianying-draft", "chapter_plan_v1.schema.json"))
        return result, plan

    def badge_clips(self, plan):
        """progress-badges 轨的片段 → [(片段 id, 绑定的时间线段, 图片路径)]；没有这一轨返回 None。"""
        track = [overlay for overlay in plan.get("overlays", [])
                 if overlay["name"] == "progress-badges"]
        if not track:
            return None
        return [(clip["id"], clip["segment"], clip["image"]["path"])
                for clip in track[0]["clips"]]

    def add_white_route(self, collection):
        """加上第二条线路白 5.10c（difficulty，带图卡、没有进度牌）：加 --cards 要有两条线路，
        bar-cum 才有片段（只有一条时过不了 minItems，既有缺陷，不在本票）。"""
        write_card(self.root / "draft" / "cards" / "card_white-510c.png")
        white_reveal = self.root / "holds" / "white" / "reveal.json"
        media = read_json(self.project["identity_path"])[1]["media"]
        write_reveal(white_reveal, [(5, 4.0, 5.0)], media=media, project_root=self.root)
        write_route_card_manifest(self.root, [(5, 4.0, 5.0)], media, white_reveal,
                                  image="draft/cards/card_white-510c.png",
                                  manifest="draft/cards/route_card_white.json")
        collection["sources"].append({"id": "difficulty", "media": "assets/route-difficulty.mp4",
                                      "subs": "subs/difficulty"})
        collection["routes"].append({
            "id": "white-510c", "title": "白 5.10c", "color": "#F4F4F4",
            "card": {"image": "draft/cards/card_white-510c.png",
                     "manifest": "draft/cards/route_card_white.json"},
            "cuts": [{"source": "difficulty", "in": 3.0, "out": 20.0}]})
        return collection


class ProgressProductTests(ProgressProject):
    """声明了 hud.progress，reveal 与图层集就按生产者的契约核对：读不了退出码 2；对不上退出码 1
    （清单不合规，与标注、药丸同一口径）；都逐条列出、不写 plan。"""

    def assert_stops(self, collection, *fragments):
        """上游产物读不了：退出码 2。"""
        result = self.build(collection)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        for fragment in fragments:
            self.assertIn(fragment, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn("合集清单不合规", result.stdout)
        self.assertFalse(self.project["plan_path"].exists())

    def assert_refused(self, *fragments):
        """产物对不上（契约形状、reveal、源片尺寸、图）：清单不合规，退出码 1。"""
        result = self.build(self.hud_list())
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        for fragment in fragments:
            self.assertIn(fragment, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn("合集清单不合规，未写计划", result.stdout)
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
        write_json(self.root / self.REVEAL, {"schema": "climbing_reveal_v2", "events": []})
        self.assert_refused(
            "routes[0] (black-v3).hud.progress: reveal holds/reveal.json 不符合 climbing_reveal_v2",
            "schema: $：'clusters' is a required property")
        write_reveal(self.root / self.REVEAL, self.EVENTS)
        del self.badges["events"][0]["window"]
        self.rewrite_badges()
        self.assert_refused(
            "routes[0] (black-v3).hud.progress: progress_badges hud/badges/progress_badges.json"
            " 不符合 climbing_progress_badges_v1",
            "schema: $.events[0]：'window' is a required property")

    def test_legacy_reveal_cannot_supply_new_progress_badges(self):
        self.reveal["schema"] = "climbing_reveal_v1"
        self.reveal["source"].pop("phases")
        for key in ("media", "identity", "phase_scope", "filter_audit"):
            self.reveal.pop(key)
        for event in self.reveal["events"]:
            event.pop("phase_id")
        write_json(self.root / self.REVEAL, self.reveal)
        self.assert_refused("legacy climbing_reveal_v1", "climbing_reveal_v2")

    def test_badges_must_match_the_reveal_event_by_event(self):
        self.badges["events"][1]["hold_id"] = 7
        self.rewrite_badges()
        self.assert_refused("routes[0] (black-v3).hud.progress: progress_badges 与 reveal 对不上",
                            "events[1] 是 order=2 hold_id=7", "reveal 是 order=2 hold_id=16", "progress-badges")
        self.badges = write_badges(self.root, self.EVENTS, self.media)
        self.badges["events"].pop()
        self.rewrite_badges()
        self.assert_refused("progress_badges 与 reveal 对不上", "events 有 2 个，reveal 有 3 个")

    def test_card_manifest_shares_the_reveal_identity_and_sequence_or_is_stale(self):
        image = "draft/cards/card_black-v3.png"
        manifest = "draft/cards/route_card.json"
        self.card = write_route_card_manifest(self.root, self.EVENTS, self.media, self.root / self.REVEAL)
        collection = self.hud_list(card={"image": image, "manifest": manifest})
        self.build_ok(collection)

        self.card["reveal"]["sha256"] = "0" * 64
        write_json(self.root / manifest, self.card)
        result = self.build(collection)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("图卡", result.stdout)
        self.assertIn("reveal", result.stdout)
        self.assertIn("失效", result.stdout)

        self.card = write_route_card_manifest(self.root, self.EVENTS, self.media, self.root / self.REVEAL)
        self.card["events"][0]["order"] = 9
        write_json(self.root / manifest, self.card)
        result = self.build(collection)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("图卡", result.stdout)
        self.assertIn("顺序", result.stdout)

    def test_card_and_badges_must_mirror_supplement_source_and_geometry(self):
        image, manifest = "draft/cards/card_black-v3.png", "draft/cards/route_card.json"
        card = write_route_card_manifest(self.root, self.EVENTS, self.media, self.root / self.REVEAL)
        collection = self.hud_list(card={"image": image, "manifest": manifest})
        self.build_ok(collection)

        card["events"][0]["contact_source"] = "agent_review"
        write_json(self.root / manifest, card)
        result = self.build(collection)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("来源", result.stdout)

        write_route_card_manifest(self.root, self.EVENTS, self.media, self.root / self.REVEAL)
        self.badges["events"][0]["hold_source"] = "grip_edit_add"
        self.rewrite_badges()
        result = self.build(collection)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("progress_badges 与 reveal 对不上", result.stdout)

    def test_card_and_badges_canvas_geometry_cannot_be_tampered_independently(self):
        """不只 center：普通画布 bbox 与牌位置也必须从同一 reveal 几何推出。"""
        image, manifest = "draft/cards/card_black-v3.png", "draft/cards/route_card.json"
        card = write_route_card_manifest(self.root, self.EVENTS, self.media, self.root / self.REVEAL)
        collection = self.hud_list(card={"image": image, "manifest": manifest})
        self.build_ok(collection)

        card["events"][0]["bbox"][0] += 1
        write_json(self.root / manifest, card)
        result = self.build(collection)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("画布几何", result.stdout)

        card = write_route_card_manifest(self.root, self.EVENTS, self.media, self.root / self.REVEAL)
        self.badges["events"][0]["badge"][0] += 1
        self.rewrite_badges()
        result = self.build(collection)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("画布几何", result.stdout)

    def test_center_geometry_and_radius_must_match_across_reveal_card_and_badges(self):
        image, manifest = "draft/cards/card_black-v3.png", "draft/cards/route_card.json"
        for document in (self.reveal, self.badges):
            event = document["events"][0]
            event.update(geometry_type="center", center_radius_source="agent_review")
        self.reveal["events"][0]["center_radius"] = 2.0
        self.badges["events"][0].update(center=[50, 100], center_radius=1.0)
        write_json(self.root / self.REVEAL, self.reveal)
        self.badges["reveal"]["sha256"] = sha256_file(self.root / self.REVEAL)
        self.rewrite_badges()
        card = write_route_card_manifest(self.root, self.EVENTS, self.media, self.root / self.REVEAL)
        card["events"][0].update(geometry_type="center", center=[50, 100], center_radius=1.0,
                                 center_radius_source="agent_review")
        write_json(self.root / manifest, card)
        collection = self.hud_list(card={"image": image, "manifest": manifest})
        self.build_ok(collection)
        before = self.project["plan_path"].read_bytes()

        card["events"][0]["center_radius"] = 2.0
        write_json(self.root / manifest, card)
        result = self.build(collection)

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("center", result.stdout)
        self.assertIn("不一致", result.stdout)
        self.assertEqual(self.project["plan_path"].read_bytes(), before, "失败不得改写上一份计划")

    def test_changing_the_reveal_set_invalidates_old_badges_then_the_old_card(self):
        image = "draft/cards/card_black-v3.png"
        manifest = "draft/cards/route_card.json"
        write_route_card_manifest(self.root, self.EVENTS, self.media, self.root / self.REVEAL)
        collection = self.hud_list(card={"image": image, "manifest": manifest})
        self.build_ok(collection)

        write_reveal(self.root / self.REVEAL, self.EVENTS[:2])
        result = self.build(collection)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("旧进度牌已失效", result.stdout)

        self.badges = write_badges(self.root, self.EVENTS[:2], self.media)
        result = self.build(collection)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("图卡", result.stdout)
        self.assertIn("失效", result.stdout)

    def test_a_current_phase_change_invalidates_the_old_reveal_and_still_products(self):
        """reveal、图卡与进度牌彼此一致也不够：当前 phases 变了就必须重算整条证据链。"""
        image, manifest = "draft/cards/card_black-v3.png", "draft/cards/route_card.json"
        write_route_card_manifest(self.root, self.EVENTS, self.media, self.root / self.REVEAL)
        collection = self.hud_list(card={"image": image, "manifest": manifest})
        self.build_ok(collection)
        before = self.project["plan_path"].read_bytes()
        phases_path = self.root / "holds" / "phases.json"
        phases = read_json(phases_path)
        phases["intervals"][0]["agent_review"]["note"] = "阶段复核已变化"
        write_json(phases_path, phases)

        result = self.build(collection)

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("phases", result.stdout)
        self.assertIn("当前", result.stdout)
        self.assertIn("旧 reveal 已失效", result.stdout)
        self.assertEqual(self.project["plan_path"].read_bytes(), before)

    def test_every_declared_reveal_input_hash_is_checked(self):
        """holds、contacts、phases 与两种可选复核任一当前字节变化，旧同批产物都失效。"""
        reviews = write_json(self.root / "holds" / "contact_reviews.json", {"review": "initial"})
        supplements = write_json(self.root / "holds" / "supplement_apply.json", {"report": "initial"})
        self.reveal["source"].update(contact_reviews=str(reviews), supplements=str(supplements))
        self.reveal["identity"].update(contact_reviews_sha256=sha256_file(reviews),
                                       supplements_sha256=sha256_file(supplements))
        write_json(self.root / self.REVEAL, self.reveal)
        paths = {key: self.root / "holds" / name for key, name in (
            ("holds", "holds.json"), ("contacts", "contacts.jsonl"), ("phases", "phases.json"),
            ("contact_reviews", "contact_reviews.json"), ("supplements", "supplement_apply.json"))}
        original = {key: path.read_bytes() for key, path in paths.items()}
        for key, path in paths.items():
            with self.subTest(input=key):
                path.write_bytes(original[key] + b"\nchanged")
                result = self.build(self.hud_list())
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("identity.%s_sha256" % key, result.stdout)
                self.assertIn("旧 reveal 已失效", result.stdout)
                self.assertFalse(self.project["plan_path"].exists())
                path.write_bytes(original[key])

    def test_the_plan_carries_every_current_reveal_and_still_input_identity(self):
        """合集把已核对的身份交给后续草稿审计，不让旧 plan 在 build_plan 之后失去证据链。"""
        reviews = write_json(self.root / "holds" / "contact_reviews.json", {"review": "approved"})
        supplements = write_json(self.root / "holds" / "supplement_apply.json", {"report": "approved"})
        self.reveal["source"].update(contact_reviews=str(reviews), supplements=str(supplements))
        self.reveal["identity"].update(contact_reviews_sha256=sha256_file(reviews),
                                       supplements_sha256=sha256_file(supplements))
        write_json(self.root / self.REVEAL, self.reveal)
        self.badges = write_badges(self.root, self.EVENTS, self.media)
        manifest = "draft/cards/route_card.json"
        write_route_card_manifest(self.root, self.EVENTS, self.media, self.root / self.REVEAL)

        _, plan = self.build_ok(self.hud_list(card={
            "image": "draft/cards/card_black-v3.png", "manifest": manifest}))

        evidence = {(item["route"], item["kind"]): item for item in plan["evidence"]}
        kinds = {kind for route, kind in evidence if route == "black-v3"}
        self.assertEqual(kinds, {"reveal", "holds", "contacts", "phases", "contact_reviews", "supplements",
                                 "route_card", "progress_badges", "source_frame"})
        for item in evidence.values():
            with self.subTest(kind=item["kind"]):
                self.assertTrue(Path(item["path"]).is_absolute())
                self.assertEqual(sha256_file(item["path"]), item["sha256"])

    def test_the_current_empty_wall_frame_must_match_holds_and_both_still_manifests(self):
        """空墙帧当前字节改变时，不能只凭图卡与进度牌仍彼此一致就继续出计划。"""
        image, manifest = "draft/cards/card_black-v3.png", "draft/cards/route_card.json"
        write_route_card_manifest(self.root, self.EVENTS, self.media, self.root / self.REVEAL)
        collection = self.hud_list(card={"image": image, "manifest": manifest})
        self.build_ok(collection)
        frame_path = self.root / "work" / "frames" / "frame.png"
        frame_path.write_bytes(frame_path.read_bytes() + b"changed")

        result = self.build(collection)

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("空墙帧", result.stdout)
        self.assertIn("旧图卡或进度牌已失效", result.stdout)

    def test_the_current_numbering_file_and_both_manifest_records_must_match(self):
        """使用沿线编号时，numbering.json 也是同批证据，不能在静帧出完后原地换掉。"""
        image, manifest = "draft/cards/card_black-v3.png", "draft/cards/route_card.json"
        card = write_route_card_manifest(self.root, self.EVENTS, self.media, self.root / self.REVEAL)
        numbering_path = write_json(self.root / "holds" / "numbering.json", {"version": 1})
        numbering = {"path": str(numbering_path), "sha256": sha256_file(numbering_path), "label": "contact"}
        card["numbering"] = dict(numbering)
        write_json(self.root / manifest, card)
        self.badges["numbering"] = dict(numbering)
        self.rewrite_badges()
        collection = self.hud_list(card={"image": image, "manifest": manifest})
        _, plan = self.build_ok(collection)
        self.assertIn("numbering", {item["kind"] for item in plan["evidence"]})

        write_json(numbering_path, {"version": 2})
        result = self.build(collection)

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("numbering", result.stdout)
        self.assertIn("旧图卡或进度牌已失效", result.stdout)

    def test_badges_media_must_match_the_route_source_size(self):
        self.badges = write_badges(self.root, self.EVENTS, dict(self.media, width=1080, height=1920))
        self.assert_refused("routes[0] (black-v3).hud.progress: progress_badges 的 media 是 1080×1920",
                            "boulder 2160×3840")
        # 尺寸对、但 reveal 的 image_size 是别的画幅：坐标系不一致，也不收
        self.badges = write_badges(self.root, self.EVENTS, self.media)
        write_reveal(self.root / self.REVEAL, self.EVENTS, image_size=(3840, 2160))
        self.badges["reveal"]["sha256"] = sha256_file(self.root / self.REVEAL)
        self.rewrite_badges()
        self.assert_refused("reveal 的 image_size 是 3840×2160", "2160×3840")

    def test_the_only_same_size_source_must_still_match_the_media_sha256(self):
        """只有一份同尺寸源也不能绕过媒体身份：旧 reveal/进度牌不得继续出 plan。"""
        stale = dict(self.media, sha256="f" * 64)
        self.reveal["media"] = stale
        self.reveal["identity"]["media_sha256"] = stale["sha256"]
        write_json(self.root / self.REVEAL, self.reveal)
        self.badges = write_badges(self.root, self.EVENTS, stale)

        result = self.build(self.hud_list())

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("唯一", result.stdout)
        self.assertIn("sha256", result.stdout)
        self.assertIn("boulder", result.stdout)
        self.assertFalse(self.project["plan_path"].exists())

    def test_badge_images_must_be_full_canvas_pngs_matching_their_record(self):
        recorded = self.badges["events"][0]["image"]
        Image.new("RGBA", (720, 1280), (0, 0, 0, 0)).save(recorded["path"], format="PNG")
        self.assert_refused("events[0] (order 1) 的进度牌", "PNG 720×1280", "1080×1920")

        self.badges = write_badges(self.root, self.EVENTS, self.media)       # 记录与文件重新一致
        recorded = self.badges["events"][1]["image"]
        Image.new("RGBA", (1080, 1920), (9, 30, 44, 255)).save(recorded["path"], format="PNG")
        self.assert_refused("events[1] (order 2) 的进度牌", "sha256 与 progress_badges 记录的不符")

        self.badges = write_badges(self.root, self.EVENTS, self.media)
        Path(self.badges["events"][2]["image"]["path"]).unlink()
        self.assert_stops(self.hud_list(), "events[2] (order 3) 的进度牌", "不存在")

    def test_every_bad_route_is_listed_at_once(self):
        """两条线路的进度牌都不合格：一次列全，不用改一个再跑一次；读不了的（退出码 2）压过对不上的（1）。"""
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
        self.assertNotIn("合集清单不合规", result.stdout)
        self.assertFalse(self.project["plan_path"].exists())
        # 白 5.10c 的图层集补齐后只剩对不上的：清单不合规，退出码 1
        write_badges(self.root, [(5, 4.0, 5.0)],
                     dict(DIFFICULTY_MEDIA, path=str(self.root / "assets" / "route-difficulty.mp4"),
                          sha256="b" * 64, width=1080, height=1920), folder="hud/white",
                     reveal_path=self.root / "holds" / "reveal-white.json")
        result = self.build(collection)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("routes[0] (black-v3).hud.progress: progress_badges 的 media 是 1080×1920", result.stdout)
        self.assertIn("routes[1] (white-510c).hud.progress: progress_badges 的 media 是 1080×1920", result.stdout)
        self.assertIn("合集清单不合规，未写计划", result.stdout)

    def test_producer_contracts_come_from_the_repo_before_the_env_root(self):
        """生产者的契约按技能名找：仓库里的兄弟技能优先，环境变量 CLIMBING_SKILLS_ROOT 只作兜底——
        指到一个没有契约的目录也不影响。"""
        write_json(self.project["list_path"], self.hud_list())
        empty = self.root / "elsewhere"
        empty.mkdir()
        result = run_cli("build_plan", self.project["list_path"],
                         env={"CLIMBING_SKILLS_ROOT": str(empty)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class ProgressSegmentTests(ProgressProject):

    def test_one_route_degrades_with_a_reason_while_the_other_route_still_assembles(self):
        """证据不足只显式降级本条；健康线路的图卡、进度牌、字幕与章节进度条继续进可审阅草稿计划。"""
        collection = self.add_white_route(self.hud_list())
        white = collection["routes"][1]
        white.pop("card")
        white["degradation"] = {"reason": "reference_review_required",
                                "note": "唯一参考攀爬遍尚未批准；不使用全片 contacts 或旧 reveal"}

        result, plan = self.build_ok(collection, "--cards")

        self.assertEqual([chapter["id"] for chapter in plan["chapters"]], ["black-v3", "white-510c"])
        self.assertIsNotNone(self.badge_clips(plan))
        self.assertEqual(self.segments(plan)[-1],
                         ("white-510c_c01", "difficulty", 3.0, 20.0, "main"))
        self.assertEqual(plan["notes"]["degradations"], {"white-510c": white["degradation"]})
        self.assertIn("degraded: routes[1] (white-510c) reference_review_required", result.stdout)
        self.assertIn("不使用全片 contacts 或旧 reveal", result.stdout)
        self.assertEqual([caption["src"] for caption in plan["captions"]], ["boulder", "difficulty"])
        names = [overlay["name"] for overlay in plan["overlays"]]
        self.assertEqual(names, ["progress-badges", "bar-base", "bar-cum", "bar-fill", "bar-chip"])

    """声明了 hud.progress 的线路：保留区间按进度牌的显示窗切成不短于 0.4 s 的子段，每枚牌铺在自己的子段上。"""

    def test_the_cut_is_split_at_the_badge_windows_and_each_badge_binds_its_sub_segment(self):
        """黑 V3 的保留区间 5.55–28.38 s 按三枚牌的首次接触时刻（8.0、9.2、15.0 s）切成四段：
        入点到第一枚牌没有牌，之后每枚牌一段。牌铺在一轨 progress-badges 上，片段按时间线段铺设，
        线路章仍是章（进度条照旧按线路章铺）。"""
        result, plan = self.build_ok(self.hud_list())
        self.assertEqual(self.segments(plan), [
            ("black-v3_c01_w01", "boulder", 5.55, 8.0, "main"),
            ("black-v3_c01_w02", "boulder", 8.0, 9.2, "main"),
            ("black-v3_c01_w03", "boulder", 9.2, 15.0, "main"),
            ("black-v3_c01_w04", "boulder", 15.0, 28.38, "main")])
        self.assertEqual(plan["chapters"], [
            {"id": "black-v3", "title": "黑 V3", "short": "黑 V3", "segment_ids": [
                "black-v3_c01_w01", "black-v3_c01_w02", "black-v3_c01_w03", "black-v3_c01_w04"]}])
        self.assertEqual([overlay["name"] for overlay in plan["overlays"]], ["progress-badges"])
        self.assertEqual(self.badge_clips(plan), [
            ("badge_black-v3_c01_w02", "black-v3_c01_w02", self.badges["events"][0]["image"]["path"]),
            ("badge_black-v3_c01_w03", "black-v3_c01_w03", self.badges["events"][1]["image"]["path"]),
            ("badge_black-v3_c01_w04", "black-v3_c01_w04", self.badges["events"][2]["image"]["path"])])
        # 图片描述原样抄图层集：路径、sha256、尺寸
        for clip, event in zip(plan["overlays"][0]["clips"], self.badges["events"]):
            self.assertEqual(clip["image"], event["image"])
        # id 空间：时间线段与叠加片段各不重名、彼此也不重名
        ids = [segment["id"] for segment in plan["segments"]] + [
            clip["id"] for overlay in plan["overlays"] for clip in overlay["clips"]]
        self.assertEqual(len(ids), len(set(ids)), ids)

    def test_a_window_straddling_a_cut_edge_extends_to_the_cut(self):
        """窗口从保留区间之前就开始（3.0 s 首次接触，窗口到 10.0 s）：这枚牌从区间入点铺到 10.0 s；
        最后一枚牌 27.9 s 才到、到出点 28.38 s 还剩 0.48 s，够一段，照常成段。"""
        events = [(103, 3.0, 4.0), (16, 10.0, 11.0), (23, 27.9, 28.0)]
        self.reveal = write_reveal(self.root / self.REVEAL, events)
        self.badges = write_badges(self.root, events, self.media)
        _, plan = self.build_ok(self.hud_list())
        self.assertEqual(self.segments(plan), [
            ("black-v3_c01_w01", "boulder", 5.55, 10.0, "main"),
            ("black-v3_c01_w02", "boulder", 10.0, 27.9, "main"),
            ("black-v3_c01_w03", "boulder", 27.9, 28.38, "main")])
        self.assertEqual([clip[1] for clip in self.badge_clips(plan)],
                         ["black-v3_c01_w01", "black-v3_c01_w02", "black-v3_c01_w03"])

    def test_windows_outside_the_kept_cuts_are_ignored(self):
        """事件全在保留区间之外：区间不切、没有片段，也就没有这一轨；子段仍按 _w01 命名。"""
        events = [(103, 30.0, 31.0), (16, 40.0, 41.0)]
        self.reveal = write_reveal(self.root / self.REVEAL, events)
        self.badges = write_badges(self.root, events, self.media)
        _, plan = self.build_ok(self.hud_list())
        self.assertEqual(self.segments(plan), [("black-v3_c01_w01", "boulder", 5.55, 28.38, "main")])
        self.assertNotIn("overlays", plan)

    def test_each_cut_is_split_on_its_own_and_a_cut_to_the_source_end_keeps_null(self):
        """两刀各自切子段、各自从 _w01 数起；用到源尾的那一刀，末个子段的 out 仍是 null。"""
        events = [(103, 8.0, 9.0), (16, 12.2, 13.0), (23, 20.0, 21.0)]
        self.reveal = write_reveal(self.root / self.REVEAL, events)
        self.badges = write_badges(self.root, events, self.media)
        _, plan = self.build_ok(self.hud_list(cuts=[
            {"source": "boulder", "in": 5.0, "out": 12.0},
            {"source": "boulder", "in": 12.5, "out": None}]))
        self.assertEqual(self.segments(plan), [
            ("black-v3_c01_w01", "boulder", 5.0, 8.0, "main"),
            ("black-v3_c01_w02", "boulder", 8.0, 12.0, "main"),
            # 第二刀从 12.5 s 起：第二枚牌的窗口 12.2–20.0 s 盖住了入点，它从入点铺起
            ("black-v3_c02_w01", "boulder", 12.5, 20.0, "main"),
            ("black-v3_c02_w02", "boulder", 20.0, None, "main")])
        self.assertEqual([(clip[0], clip[1]) for clip in self.badge_clips(plan)], [
            ("badge_black-v3_c01_w02", "black-v3_c01_w02"),
            ("badge_black-v3_c02_w01", "black-v3_c02_w01"),
            ("badge_black-v3_c02_w02", "black-v3_c02_w02")])

    def test_a_short_window_between_two_badges_is_dropped_and_the_previous_badge_extends(self):
        """两个新岩点 0.3 s 内先后首次接触：中间那枚牌的显示窗不足 0.4 s，不显示它，
        前一张牌延到下一个显示的事件（15.0 s）；stdout 记下丢的是哪一枚。"""
        events = [(103, 8.0, 9.0), (16, 12.0, 12.1), (23, 12.3, 13.0), (31, 15.0, 16.0)]
        self.reveal = write_reveal(self.root / self.REVEAL, events)
        self.badges = write_badges(self.root, events, self.media)
        result, plan = self.build_ok(self.hud_list())
        self.assertEqual(self.segments(plan), [
            ("black-v3_c01_w01", "boulder", 5.55, 8.0, "main"),
            ("black-v3_c01_w02", "boulder", 8.0, 12.3, "main"),
            ("black-v3_c01_w03", "boulder", 12.3, 15.0, "main"),
            ("black-v3_c01_w04", "boulder", 15.0, 28.38, "main")])
        self.assertEqual([clip[1] for clip in self.badge_clips(plan)],
                         ["black-v3_c01_w02", "black-v3_c01_w03", "black-v3_c01_w04"])
        self.assertEqual([clip[2] for clip in self.badge_clips(plan)],
                         [self.badges["events"][index]["image"]["path"] for index in (0, 2, 3)])
        self.assertIn("progress: routes[0] (black-v3).hud.progress order 2 的显示窗 12.00–12.30 s"
                      " 不足 0.4 s，不显示它，它的窗并入前一段（前一张牌延到下一个事件）", result.stdout)

    def test_consecutive_short_windows_at_the_start_are_all_dropped(self):
        """开头几枚牌一个接一个不到 0.4 s：全部不显示，入点到第一枚够长的牌（8.6 s）都没有牌。"""
        events = [(103, 8.0, 9.0), (16, 8.2, 9.0), (23, 8.4, 9.0), (31, 8.6, 9.0), (40, 15.0, 16.0)]
        self.reveal = write_reveal(self.root / self.REVEAL, events)
        self.badges = write_badges(self.root, events, self.media)
        result, plan = self.build_ok(self.hud_list())
        self.assertEqual(self.segments(plan), [
            ("black-v3_c01_w01", "boulder", 5.55, 8.6, "main"),
            ("black-v3_c01_w02", "boulder", 8.6, 15.0, "main"),
            ("black-v3_c01_w03", "boulder", 15.0, 28.38, "main")])
        self.assertEqual([clip[1] for clip in self.badge_clips(plan)],
                         ["black-v3_c01_w02", "black-v3_c01_w03"])
        for order in (1, 2, 3):
            self.assertIn("order %d 的显示窗" % order, result.stdout)
        self.assertNotIn("order 4 的显示窗", result.stdout)

    def test_a_badge_left_with_too_little_at_the_cut_edge_is_not_shown_in_that_cut(self):
        """最后一枚牌 28.1 s 才首次接触、到出点 28.38 s 只剩 0.28 s：不切出不足 0.4 s 的子段，
        这一刀不显示它，前一张牌铺到出点。"""
        events = [(103, 8.0, 9.0), (16, 10.0, 11.0), (23, 28.1, 28.2)]
        self.reveal = write_reveal(self.root / self.REVEAL, events)
        self.badges = write_badges(self.root, events, self.media)
        result, plan = self.build_ok(self.hud_list())
        self.assertEqual(self.segments(plan), [
            ("black-v3_c01_w01", "boulder", 5.55, 8.0, "main"),
            ("black-v3_c01_w02", "boulder", 8.0, 10.0, "main"),
            ("black-v3_c01_w03", "boulder", 10.0, 28.38, "main")])
        self.assertEqual([clip[1] for clip in self.badge_clips(plan)],
                         ["black-v3_c01_w02", "black-v3_c01_w03"])
        self.assertIn("progress: routes[0] (black-v3).hud.progress cuts[0] 里 order 3 只剩 0.28 s，"
                      "不足 0.4 s，这一刀不显示它，前一张牌铺到 28.38", result.stdout)

    def test_a_badge_reaching_the_cut_start_with_too_little_lets_the_next_one_start_at_the_cut(self):
        """区间从 9.9 s 开始、第二枚牌 10.0 s 就到：入点到 10.0 s 只有 0.10 s，不够一段——
        第二枚牌从入点铺起（最多早显示不到 0.4 s），不切出不足 0.4 s 的子段。"""
        events = [(103, 3.0, 4.0), (16, 10.0, 11.0), (23, 20.0, 21.0)]
        self.reveal = write_reveal(self.root / self.REVEAL, events)
        self.badges = write_badges(self.root, events, self.media)
        result, plan = self.build_ok(self.hud_list(cuts=[{"source": "boulder", "in": 9.9, "out": 28.38}]))
        self.assertEqual(self.segments(plan), [
            ("black-v3_c01_w01", "boulder", 9.9, 20.0, "main"),
            ("black-v3_c01_w02", "boulder", 20.0, 28.38, "main")])
        self.assertEqual([clip[1] for clip in self.badge_clips(plan)],
                         ["black-v3_c01_w01", "black-v3_c01_w02"])
        self.assertIn("progress: routes[0] (black-v3).hud.progress cuts[0] 入点到 order 2 只有 0.10 s，"
                      "不足 0.4 s，order 2 从入点 9.90 铺起", result.stdout)

    def test_every_sub_segment_is_at_least_0_4s_long(self):
        """子段边界来自帧时刻（非整秒）：切出来的每一段都不短于 0.4 s。"""
        events = [(103, 7.966, 9.0), (16, 9.2, 10.0), (23, 9.6, 10.0), (31, 28.0, 28.1)]
        self.reveal = write_reveal(self.root / self.REVEAL, events)
        self.badges = write_badges(self.root, events, self.media)
        _, plan = self.build_ok(self.hud_list())
        starts = [(segment["in"], segment["out"]) for segment in plan["segments"]]
        self.assertEqual(starts[0], (5.55, 7.966))
        for start, end in starts:
            self.assertGreaterEqual(end - start, 0.4 - 1e-9, (start, end))

    def test_the_card_stays_first_in_the_route_chapter_and_the_bar_still_lays_by_route(self):
        """--cards：图卡仍是章首一段，子段跟在后面；进度条四层照旧按线路章铺设、分宽与没有子段时
        一字不差（子段不改变分宽口径），进度牌一轨排在最底下。"""
        write_card(self.root / "draft" / "cards" / "card_black-v3.png")
        write_route_card_manifest(self.root, self.EVENTS, self.media, self.root / self.REVEAL)
        with_hud = self.add_white_route(self.hud_list(card={
            "image": "draft/cards/card_black-v3.png", "manifest": "draft/cards/route_card.json"}))
        without = copy.deepcopy(with_hud)
        del without["routes"][0]["hud"]
        _, plain = self.build_ok(without, "--cards")
        _, plan = self.build_ok(with_hud, "--cards")
        self.assertEqual([(segment["id"], segment["role"]) for segment in plan["segments"]], [
            ("card_black-v3", "card"), ("black-v3_c01_w01", "main"), ("black-v3_c01_w02", "main"),
            ("black-v3_c01_w03", "main"), ("black-v3_c01_w04", "main"),
            ("card_white-510c", "card"), ("white-510c_c01", "main")])
        self.assertEqual(plan["chapters"][0]["segment_ids"],
                         [segment["id"] for segment in plan["segments"][:5]])
        self.assertEqual([overlay["name"] for overlay in plan["overlays"]],
                         ["progress-badges", "bar-base", "bar-cum", "bar-fill", "bar-chip"])

        def bar(the_plan):
            return [(overlay["name"], [(clip["id"], clip.get("chapter"), clip.get("sweep_left"))
                                       for clip in overlay["clips"]])
                    for overlay in the_plan["overlays"] if overlay["name"] != "progress-badges"]
        self.assertEqual(bar(plan), bar(plain))

    def test_hooks_and_routes_without_hud_are_left_unsplit(self):
        """钩子段不切、不铺牌；没有声明 hud 的线路照旧每刀一段、名字不带 _w。"""
        collection = read_json(FIXTURES / "collection_list.valid.json")
        collection["routes"][0]["color"] = BLACK_HEX
        collection["routes"][0]["hud"] = {"progress": {"reveal": self.REVEAL, "badges": self.BADGES}}
        _, plan = self.build_ok(collection)
        self.assertEqual(self.segments(plan), [
            ("hook_01", "boulder", 55.0, 58.6, "hook"),
            ("black-v3_c01_w01", "boulder", 5.55, 8.0, "main"),
            ("black-v3_c01_w02", "boulder", 8.0, 9.2, "main"),
            ("black-v3_c01_w03", "boulder", 9.2, 15.0, "main"),
            ("black-v3_c01_w04", "boulder", 15.0, 28.38, "main"),
            # 第二刀 28.38–46.85 s：第三枚牌的窗口（15.0 s 到源尾）盖住了整刀，整刀一段、铺第三枚牌
            ("black-v3_c02_w01", "boulder", 28.38, 46.85, "main"),
            ("white-510c_c01", "difficulty", 3.0, None, "main")])
        clips = self.badge_clips(plan)
        self.assertEqual([clip[1] for clip in clips],
                         ["black-v3_c01_w02", "black-v3_c01_w03", "black-v3_c01_w04",
                          "black-v3_c02_w01"])
        self.assertEqual(clips[-1][2], self.badges["events"][2]["image"]["path"])
        self.assertEqual(plan["chapters"][1]["segment_ids"], [
            "black-v3_c01_w01", "black-v3_c01_w02", "black-v3_c01_w03", "black-v3_c01_w04",
            "black-v3_c02_w01"])

    def test_a_route_may_not_take_the_name_of_a_badge_clip(self):
        """进度牌片段叫 badge_<时间线段 id>：线路不能叫 badge_<另一条有进度牌的线路 id>，否则重名。"""
        collection = self.hud_list()
        collection["sources"].append({"id": "difficulty", "media": "assets/route-difficulty.mp4",
                                      "subs": "subs/difficulty"})
        collection["routes"].append({
            "id": "badge_black-v3", "title": "粉 V2", "color": "#F0A0C0",
            "cuts": [{"source": "difficulty", "in": 3.0, "out": 20.0}]})
        result = self.build(collection)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("routes[1] (badge_black-v3): id 留给 black-v3 的接触进度牌片段，换一个", result.stdout)
        self.assertIn("合集清单不合规，未写计划", result.stdout)
        self.assertFalse(self.project["plan_path"].exists())


class RouteColorTests(ProgressProject):
    """线路颜色取 reveal 被选中颜色簇的 hex：清单的 color 与它不一致就拒绝（退出码 1）。"""

    def products(self, events, clusters=None):
        self.reveal = write_reveal(self.root / self.REVEAL, events, clusters=clusters)
        self.badges = write_badges(self.root, events, self.media)

    def test_the_list_colour_matches_the_reveal_cluster_ignoring_case_and_is_noted(self):
        """清单写大写、reveal 写小写也算一致；plan 的 notes 记下推导出的 hex、簇名与两份产物的路径和哈希。"""
        _, plan = self.build_ok(self.hud_list(color="#2E2E34"))
        self.assertEqual(plan["notes"], {"progress": {"black-v3": {
            "color_hex": "#2e2e34", "cluster": "黑 black", "clusters": ["黑 black"],
            "source": "boulder",
            "reveal": str(self.root / self.REVEAL),
            "reveal_sha256": sha256_file(self.root / self.REVEAL),
            "badges": str(self.root / self.BADGES),
            "badges_sha256": sha256_file(self.root / self.BADGES)}}})
        self.assertNotIn("progress:", self.build(self.hud_list(color=BLACK_HEX)).stdout)

    def test_a_colour_that_does_not_match_the_reveal_cluster_is_refused(self):
        """清单的 color 还是口播报的近似色：拒绝，两个值都说出来，照着改即可；不写 plan。"""
        result = self.build(self.hud_list(color="#1F1F1F"))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("routes[0] (black-v3).color: #1F1F1F 与 reveal 被选中颜色簇的 #2e2e34 不一致"
                      "——把清单的 color 改成 #2e2e34", result.stdout)
        self.assertIn("合集清单不合规，未写计划", result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(self.project["plan_path"].exists())

    def test_a_route_without_hud_keeps_its_free_colour(self):
        """没有 hud.progress 的线路，color 仍以口播为准，这里不管。"""
        _, plan = self.build_ok(single_route_list())
        self.assertNotIn("notes", plan)

    def test_several_clusters_in_one_reveal_take_the_one_with_most_events_and_say_so(self):
        """reveal 被选中的簇不止一个（红 ①、红 ② 之类）：进度条取事件最多的那个 hex，并列取先触碰的；
        stdout 提示所有的颜色与簇名，notes 里簇名记不出（reveal 只带 hex，不带哪个名字对应哪个 hex）。"""
        self.products([(103, 8.0, 9.0), (16, 9.2, 10.0, "#c8102e"), (23, 15.0, 16.0),
                       (31, 20.0, 21.0), (40, 25.0, 26.0, "#c8102e")],
                      clusters=[{"id": 2, "name": "黑 black", "n_holds": 3},
                                {"id": 5, "name": "红 red ①", "n_holds": 2}])
        result, plan = self.build_ok(self.hud_list(color=BLACK_HEX))
        self.assertIn("progress: routes[0] (black-v3).hud.progress reveal 的事件跨 2 个颜色簇"
                      "（reveal 选中的簇：黑 black、红 red ①）：#2e2e34 ×3、#c8102e ×2；"
                      "进度条取事件最多的 #2e2e34", result.stdout)
        noted = plan["notes"]["progress"]["black-v3"]
        self.assertEqual((noted["color_hex"], noted["cluster"], noted["clusters"]),
                         (BLACK_HEX, None, ["黑 black", "红 red ①"]))

    def test_gen_cards_paints_the_bar_with_the_reveal_cluster_colour(self):
        """gen_cards.py 照旧只读清单的 color（它必须等于簇颜色）：填充条这一段的像素就是 reveal 的 hex。"""
        collection = self.add_white_route(self.hud_list())
        _, plan = self.build_ok(collection, "--cards")
        clips = {overlay["name"]: overlay["clips"] for overlay in plan["overlays"]}
        with Image.open(clips["bar-fill"][0]["image"]["path"]) as fill:
            self.assertEqual(fill.getpixel((100, bar_mid_row())), (46, 46, 52, 242))     # #2e2e34
        with Image.open(clips["bar-base"][0]["image"]["path"]) as base:
            self.assertEqual(base.getpixel((100, bar_mid_row())), (46, 46, 52, 92))


if __name__ == "__main__":
    unittest.main()
