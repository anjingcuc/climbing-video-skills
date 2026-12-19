"""契约接缝：封面清单 cover_manifest.schema.json 对契约夹具——合规样例必过、反例必败。

接缝（先定后测，票文给定；不调 libtv）：
  1. 契约接缝（本文件）：contracts/cover_manifest.schema.json 对契约夹具。
  2. 清单校验接缝（test_manifest.py）：python scripts/cover_manifest.py check|render 的进程边界。
  3. 排版接缝（test_compose.py）：python scripts/compose.py 出图与排版报告。
  4. 取源接缝（test_crop.py）：python scripts/crop.py 把帧或照片预裁成 3:4。
  5. 套件合规接缝（test_skill.py）：仓库的 check_skills 对本技能目录无违规。

夹具是契约夹具（符合新 schema 的样例 + 必须被拒绝的反例），不是旧项目产物；
路径都写成相对项目目录的样例值，不指向任何真实文件。
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

SKILL = Path(__file__).resolve().parents[1]
CONTRACTS = SKILL / "contracts"
FIXTURES = Path(__file__).parent / "fixtures"

TOP_LEVEL = {"schema", "route", "source", "plate", "cover", "text", "copy", "claims"}
PLATFORMS = {"xiaohongshu", "douyin", "weixin_channels"}


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def schema() -> dict:
    return load(CONTRACTS / "cover_manifest.schema.json")


def errors(instance) -> list[str]:
    return [error.message for error in Draft202012Validator(schema()).iter_errors(instance)]


def valid() -> dict:
    return load(FIXTURES / "cover_manifest.valid.json")


class SchemaTest(unittest.TestCase):
    def test_schema_is_well_formed(self) -> None:
        Draft202012Validator.check_schema(schema())

    def test_lists_every_top_level_field_as_required(self) -> None:
        self.assertEqual(set(schema()["properties"]), TOP_LEVEL)
        self.assertEqual(set(schema()["required"]), TOP_LEVEL)
        self.assertFalse(schema().get("additionalProperties", True))

    def test_rejects_wrong_or_missing_schema_name(self) -> None:
        for value in ("climbing_cover_manifest", "climbing_cover_manifest_v2", None):
            self.assertTrue(errors(dict(valid(), schema=value)), value)


class FixtureTest(unittest.TestCase):
    def test_valid_fixture_passes(self) -> None:
        self.assertEqual(errors(valid()), [])

    def test_invalid_fixture_fails(self) -> None:
        """反例：照片来源却还带着取帧时间 t——从取帧改成照片时没清干净的典型错误。"""
        self.assertTrue(errors(load(FIXTURES / "cover_manifest.invalid.json")))

    def test_rejects_missing_top_level_field(self) -> None:
        for field in sorted(TOP_LEVEL):
            manifest = valid()
            del manifest[field]
            self.assertTrue(errors(manifest), field)


class SourceTest(unittest.TestCase):
    def test_frame_source_needs_video_and_time(self) -> None:
        for field in ("video", "t"):
            source = dict(valid()["source"])
            del source[field]
            self.assertTrue(errors(dict(valid(), source=source)), field)

    def test_frame_time_cannot_be_negative(self) -> None:
        source = dict(valid()["source"], t=-0.5)
        self.assertTrue(errors(dict(valid(), source=source)))

    def test_crop_box_is_four_positive_integers(self) -> None:
        for box in ({"x": 0, "y": 0, "w": 0, "h": 10}, {"x": 0, "y": 0, "w": 10.5, "h": 10}, {"x": 0, "y": 0, "w": 10}):
            source = dict(valid()["source"], crop=box)
            self.assertTrue(errors(dict(valid(), source=source)), box)

    def test_photo_source_rejects_video_fields(self) -> None:
        source = {"kind": "photo", "file": "assets/photo.jpg", "t": 3.0}
        self.assertTrue(errors(dict(valid(), source=source)))

    def test_source_kind_is_frame_or_photo(self) -> None:
        source = dict(valid()["source"], kind="screen")
        self.assertTrue(errors(dict(valid(), source=source)))


class PlateAndCoverTest(unittest.TestCase):
    def test_plate_origin_must_be_known(self) -> None:
        for origin in ("generated", "LibTV", None):
            plate = dict(valid()["plate"], origin=origin)
            self.assertTrue(errors(dict(valid(), plate=plate)), origin)

    def test_libtv_plate_needs_canvas_url_and_prompt(self) -> None:
        plate = dict(valid()["plate"])
        self.assertEqual(plate["origin"], "libtv")
        for field in ("canvas_url", "prompt"):
            without = dict(plate)
            del without[field]
            self.assertTrue(errors(dict(valid(), plate=without)), field)

    def test_reused_plate_keeps_actual_canvas_and_prompt(self) -> None:
        plate = {"file": "work/cover/plate.png", "origin": "reused", "width": 100, "height": 133}
        self.assertTrue(errors(dict(valid(), plate=plate)))
        plate.update(canvas_url=valid()["plate"]["canvas_url"], prompt=valid()["plate"]["prompt"])
        self.assertEqual(errors(dict(valid(), plate=plate)), [])

    def test_explicit_photo_plate_needs_no_canvas(self) -> None:
        plate = {"file": "work/cover/plate.png", "origin": "photo", "width": 100, "height": 133}
        self.assertEqual(errors(dict(valid(), plate=plate)), [])

    def test_dimensions_are_positive_integers(self) -> None:
        for section in ("plate", "cover"):
            for field in ("width", "height"):
                for value in (0, -1, 12.5):
                    part = dict(valid()[section], **{field: value})
                    self.assertTrue(errors(dict(valid(), **{section: part})), (section, field, value))


class TextTest(unittest.TestCase):
    def test_route_color_is_required_and_the_rest_optional(self) -> None:
        route = dict(valid()["route"])
        del route["color"]
        self.assertTrue(errors(dict(valid(), route=route)))
        self.assertEqual(errors(dict(valid(), route={"color": "黑色"})), [])

    def test_focus_is_required_and_at_most_eight_characters(self) -> None:
        without = {key: value for key, value in valid()["text"].items() if key != "focus"}
        self.assertTrue(errors(dict(valid(), text=without)))
        self.assertEqual(errors(dict(valid(), text=dict(valid()["text"], focus="连续动态"))), [])
        self.assertTrue(errors(dict(valid(), text=dict(valid()["text"], focus="一二三四五六七八九"))))

    def test_cover_text_cannot_be_blank(self) -> None:
        for field in ("lead", "subtitle", "series"):
            self.assertTrue(errors(dict(valid(), text=dict(valid()["text"], **{field: "  "}))), field)


class CopyTest(unittest.TestCase):
    def test_copy_has_exactly_the_three_platforms(self) -> None:
        copy = valid()["copy"]
        self.assertEqual(set(copy), PLATFORMS)
        self.assertTrue(errors(dict(valid(), copy={key: value for key, value in copy.items() if key != "douyin"})))
        self.assertTrue(errors(dict(valid(), copy=dict(copy, bilibili=copy["douyin"]))))

    def test_xiaohongshu_title_is_at_most_twenty_characters(self) -> None:
        """小红书标题上限 20 字；另外两个平台的标题不受这条限制。"""
        copy = valid()["copy"]
        long_title = "一二三四五六七八九十" * 2 + "多"  # 21 字
        self.assertEqual(len(long_title), 21)
        for platform in PLATFORMS - {"xiaohongshu"}:
            self.assertEqual(errors(dict(valid(), copy=dict(copy, **{platform: dict(copy[platform], title=long_title)}))), [], platform)
        self.assertTrue(errors(dict(valid(), copy=dict(copy, xiaohongshu=dict(copy["xiaohongshu"], title=long_title)))))

    def test_body_is_required_and_not_blank(self) -> None:
        copy = valid()["copy"]
        for platform in sorted(PLATFORMS):
            platform_copy = dict(copy[platform])
            del platform_copy["body"]
            self.assertTrue(errors(dict(valid(), copy=dict(copy, **{platform: platform_copy}))), platform)
            self.assertTrue(errors(dict(valid(), copy=dict(copy, **{platform: dict(copy[platform], body="")}))), platform)

    def test_body_may_be_split_into_paragraphs(self) -> None:
        """三平台正文本来就是分段的（要点各占一行、段间空行）：换行必须允许。"""
        copy = valid()["copy"]
        paragraphs = "这条黑色V3没有大动态。\n\n它教我的不是「猛」，而是「连」：\n🔸起步：挂得高一点\n\n你最卡的是哪一步？"
        for platform in sorted(PLATFORMS):
            self.assertEqual(errors(dict(valid(), copy=dict(copy, **{platform: dict(copy[platform], body=paragraphs)}))), [], platform)
        self.assertTrue(errors(dict(valid(), copy=dict(copy, douyin=dict(copy["douyin"], body="第一行\r\n第二行")))))  # 只认 \n，不认 Windows 回车

    def test_hashtags_are_strings(self) -> None:
        copy = valid()["copy"]
        bad = dict(copy["douyin"], hashtags=["攀岩", 7])
        self.assertTrue(errors(dict(valid(), copy=dict(copy, douyin=bad))))

    def test_claims_need_an_action_and_a_source(self) -> None:
        self.assertTrue(errors(dict(valid(), claims=[])))
        for claim in ({}, {"action": "挂脚要高"}, {"source": "口播 00:13"}):
            self.assertTrue(errors(dict(valid(), claims=[claim])), claim)


if __name__ == "__main__":
    unittest.main()
