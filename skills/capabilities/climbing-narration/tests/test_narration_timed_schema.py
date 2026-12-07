"""口播时间轴契约（narration_timed）的接缝：合规夹具必须通过，反例必须被拒绝。

校验用生产者自己的 schema（contracts/narration_timed.schema.json）；消费方（讲解段渲染、
难点精讲、入口技能）的测试也这么测——按仓库内的相对路径拿这份 schema 校验自己的夹具。
"""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

import jsonschema

from audio_fixtures import FIXTURES, TIMED_SCHEMA, load_scripts

CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"

load_scripts()


def errors_for(document: dict) -> list[str]:
    schema = json.loads((CONTRACTS / TIMED_SCHEMA).read_text(encoding="utf-8"))
    validator = jsonschema.validators.validator_for(schema)(schema)
    return [error.message for error in validator.iter_errors(document)]


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def valid_timed(**changes) -> dict:
    document = copy.deepcopy(fixture("narration_timed.valid.json"))
    document.update(changes)
    return document


class NarrationTimedSchemaTest(unittest.TestCase):
    def test_valid_fixture_passes_and_counter_example_is_rejected(self) -> None:
        self.assertEqual(errors_for(fixture("narration_timed.valid.json")), [])
        self.assertTrue(errors_for(fixture("narration_timed.invalid.json")))

    def test_principle_kind_keeps_the_fixed_roles_and_its_origin(self) -> None:
        """书源原理口播的时间轴能对回它的口播稿：原理 id 与来源串都在，角色仍是那套固定词表。"""
        for field in ("principle_id", "citation"):
            with self.subTest(missing=field):
                document = valid_timed()
                document.pop(field)
                self.assertTrue(errors_for(document))
        for role in ("intro", "r0", "g1"):
            with self.subTest(role=role):
                document = valid_timed()
                document["cues"][0]["role"] = role
                self.assertTrue(errors_for(document))
        for change in ({"citation": "  "}, {"citation": "《示例书》\np.12"}, {"principle_id": "Drop Knee"}):
            with self.subTest(change=change):
                self.assertTrue(errors_for(valid_timed(**change)))

    def test_review_kind_uses_role_coded_lines_and_no_book_origin(self) -> None:
        """教练点评口播走同一份契约：角色自己一套（r0 开场、gN 做得好、fN 可改进、r9 练习），不带书页。"""
        self.assertEqual(errors_for(fixture("narration_timed.review.valid.json")), [])
        review = fixture("narration_timed.review.valid.json")
        for origin in ({"principle_id": "drop_knee"}, {"citation": "《示例书》p.12"}):
            with self.subTest(origin=origin):
                document = copy.deepcopy(review)
                document.update(origin)
                self.assertTrue(errors_for(document))
        for role in ("hook", "principle", "p1", "g0", "f0", "r1", "g"):
            with self.subTest(role=role):
                document = copy.deepcopy(review)
                document["cues"][1]["role"] = role
                self.assertTrue(errors_for(document))
        document = copy.deepcopy(review)
        document["cues"][1]["role"] = "f12"
        self.assertEqual(errors_for(document), [])

    def test_camera_metadata_belongs_to_step_cues_only(self) -> None:
        """镜头元数据从口播稿原样带来，规矩也跟口播稿一样：只在 step 句上，带倍率或时刻就得有对准部位。"""
        for index, field, value in ((0, "focus", "hips"), (1, "zoom", 3), (2, "focus_at", "peak"), (2, "zoom", 1.5)):
            with self.subTest(cue=index, field=field):
                document = valid_timed()
                document["cues"][index][field] = value
                self.assertTrue(errors_for(document))
        document = copy.deepcopy(fixture("narration_timed.review.valid.json"))
        document["cues"][1]["zoom"] = 1.5
        self.assertTrue(errors_for(document))
        document = valid_timed()
        document["cues"][0].pop("zoom", None)
        document["cues"][0].pop("focus", None)
        step3 = {"role": "step3", "text": "重心落回脚点上方", "wav": "wav/cue_step3.wav",
                 "dur": 1.0, "start": 5.6, "end": 6.6, "focus": "com", "focus_at": "peak"}
        document["cues"].insert(2, step3)
        self.assertEqual(errors_for(document), [])

    def test_timing_is_positive_and_the_wav_is_a_relative_path(self) -> None:
        """时长都是正数实测值；WAV 写相对路径，项目目录搬走也找得到，也不把个人机器路径带进产物。"""
        for field, value in (("dur", 0), ("dur", -1.5), ("start", -0.1), ("end", 0), ("text", "  ")):
            with self.subTest(field=field, value=value):
                document = valid_timed()
                document["cues"][0][field] = value
                self.assertTrue(errors_for(document))
        for wav in ("D:/project/wav/cue_hook.wav", "/wav/cue_hook.wav", "wav\\cue_hook.wav", "wav/cue_hook.mp3"):
            with self.subTest(wav=wav):
                document = valid_timed()
                document["cues"][0]["wav"] = wav
                self.assertTrue(errors_for(document))
        for change in ({"total": 0}, {"speed": 3}, {"speed": 0.4}, {"kind": "drill"}, {"cues": [{"role": "hook"}]}):
            with self.subTest(change=change):
                self.assertTrue(errors_for(valid_timed(**change)))

    def test_unknown_fields_are_rejected_at_every_level(self) -> None:
        """旧 enriched 清单里的 raw 路径、引擎设备等都不进契约：字段只在这份 schema 里定义。"""
        self.assertTrue(errors_for(valid_timed(device="cuda:0")))
        self.assertTrue(errors_for(valid_timed(schema="climbing_narration_timed_v0")))
        for field, value in (("raw_wav", "wav/cue_hook.raw.wav"), ("speed", 1.15), ("estimated", True)):
            with self.subTest(cue_field=field):
                document = valid_timed()
                document["cues"][0][field] = value
                self.assertTrue(errors_for(document))


if __name__ == "__main__":
    unittest.main()
