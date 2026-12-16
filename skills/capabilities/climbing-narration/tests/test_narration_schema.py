"""两份契约的接缝：合规夹具必须通过，反例必须被拒绝。

校验一律用生产者自己的 schema（contracts/）。消费方的测试也这么测——用仓库内的相对路径
拿这两份 schema 校验自己的夹具，不调本技能的脚本。夹具里的引文与页码全是编的，不含书页内容。
"""
from __future__ import annotations

import copy
import json
import re
import unittest
from pathlib import Path

import jsonschema

SKILL = Path(__file__).resolve().parents[1]
CONTRACTS = SKILL / "contracts"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
PRINCIPLE = "principle.schema.json"
SCRIPT = "script.schema.json"


def errors_for(contract: str, document: dict) -> list[str]:
    schema = json.loads((CONTRACTS / contract).read_text(encoding="utf-8"))
    validator = jsonschema.validators.validator_for(schema)(schema)
    return [error.message for error in validator.iter_errors(document)]


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def valid_principle(**changes) -> dict:
    document = copy.deepcopy(fixture("principle.valid.json"))
    document.update(changes)
    return document


def general_principle(**changes) -> dict:
    """合法的通用生物力学兜底样例，再按 changes 改坏。"""
    document = valid_principle(basis="general_biomechanics", citations=[], citation="通用生物力学")
    document.update(changes)
    return document


def valid_script() -> dict:
    return copy.deepcopy(fixture("script.valid.json"))


def writing_example(heading: str) -> dict:
    text = (SKILL / "references" / "knowledge-schema.md").read_text(encoding="utf-8")
    match = re.search(
        rf"^### {re.escape(heading)}\s*$\s*```json\s*\n(.*?)\n```",
        text,
        flags=re.MULTILINE | re.DOTALL,
    )
    if not match:
        raise AssertionError(f"knowledge-schema.md 缺少写作示例：{heading}")
    return json.loads(match.group(1))


class PrincipleSchemaTest(unittest.TestCase):
    def test_valid_fixture_passes_and_counter_example_is_rejected(self) -> None:
        self.assertEqual(errors_for(PRINCIPLE, fixture("principle.valid.json")), [])
        self.assertTrue(errors_for(PRINCIPLE, fixture("principle.invalid.json")))

    def test_zoom_is_optional_on_steps_and_bounded(self) -> None:
        """旧契约「每条 step 必填 zoom」作废：zoom 可选；写了就必须是 1.0–2.25 的倍率。"""
        document = valid_principle()
        for step in document["steps"]:
            step.pop("zoom", None)
        self.assertEqual(errors_for(PRINCIPLE, document), [])
        for value in (0.8, 2.5, "1.8", None):
            with self.subTest(zoom=value):
                document = valid_principle()
                document["steps"][0]["zoom"] = value
                self.assertTrue(errors_for(PRINCIPLE, document))
        document = valid_principle()
        document["steps"][0]["zoom"] = 2.25
        self.assertEqual(errors_for(PRINCIPLE, document), [])

    def test_camera_fields_need_a_focus(self) -> None:
        for field in ("zoom", "focus_at"):
            with self.subTest(field=field):
                document = valid_principle()
                document["steps"][0].pop("focus")
                document["steps"][0][field] = 1.5 if field == "zoom" else "peak"
                self.assertTrue(errors_for(PRINCIPLE, document))
        document = valid_principle()
        document["steps"][0] = {"t": "踩高脚点", "d": "脚尖踩上高处的脚点"}
        self.assertEqual(errors_for(PRINCIPLE, document), [])

    def test_at_most_three_steps_with_known_focus_parts(self) -> None:
        document = valid_principle()
        document["steps"] = document["steps"] + [dict(document["steps"][2])]
        self.assertTrue(errors_for(PRINCIPLE, document))
        for bad in (["elbow"], "torso", [], ["com", "com"], ["hips", "com", "lf", "rf", "lh"]):
            with self.subTest(focus=bad):
                document = valid_principle()
                document["steps"][2]["focus"] = bad
                self.assertTrue(errors_for(PRINCIPLE, document))
        document = valid_principle()
        document["steps"][2]["focus"] = "com"
        self.assertEqual(errors_for(PRINCIPLE, document), [])

    def test_book_basis_needs_a_traceable_citation(self) -> None:
        """书源层至少一条引用：书 id、页码、原文；HUD 用的 citation 必须带页码。"""
        document = valid_principle()
        document["citations"] = []
        self.assertTrue(errors_for(PRINCIPLE, document))
        document = valid_principle()
        document["citation"] = "《示例书》"
        self.assertTrue(errors_for(PRINCIPLE, document))
        for change in ({"quote": ""}, {"page": 0}, {"book": "Not A Book Id"}):
            with self.subTest(change=change):
                document = valid_principle()
                document["citations"][0].update(change)
                self.assertTrue(errors_for(PRINCIPLE, document))
        document = valid_principle()
        document["citations"][0]["page_to"] = 13
        self.assertEqual(errors_for(PRINCIPLE, document), [])

    def test_general_biomechanics_basis_carries_no_book_citation(self) -> None:
        """兜底不是引用：没有合法书源时不许带书页，citation 固定写通用生物力学。"""
        document = general_principle()
        self.assertEqual(errors_for(PRINCIPLE, document), [])
        for changes in ({"citation": "《示例书》p.12"},
                        {"citations": valid_principle()["citations"]},
                        {"basis": "book"}):
            with self.subTest(changes=changes):
                self.assertTrue(errors_for(PRINCIPLE, general_principle(**changes)))

    def test_coach_is_optional_but_never_null_or_blank(self) -> None:
        """旧契约允许 coach.cue 为 null；现在要么不写，要么是一句非空的话。"""
        document = valid_principle()
        document.pop("coach")
        self.assertEqual(errors_for(PRINCIPLE, document), [])
        for coach in ({"cue": None}, {"cue": "   "}, {"cue": "口令", "tip": "多余字段"}):
            with self.subTest(coach=coach):
                self.assertTrue(errors_for(PRINCIPLE, valid_principle(coach=coach)))

    def test_text_fields_are_single_non_blank_lines_of_bounded_length(self) -> None:
        for change in ({"hook": ""}, {"hook": "  \n "}, {"hook": "为" * 41}, {"principle": "原" * 151},
                       {"principle_short": "短" * 31}, {"name_zh": ""}, {"id": "Drop Knee"}):
            with self.subTest(change=change):
                self.assertTrue(errors_for(PRINCIPLE, valid_principle(**change)))
        document = valid_principle()
        document["steps"][0]["d"] = "第一句\n第二句"
        document["steps"][0]["t"] = "标" * 17
        self.assertEqual(len(errors_for(PRINCIPLE, document)), 2)

    def test_unknown_fields_such_as_timing_are_rejected(self) -> None:
        self.assertTrue(errors_for(PRINCIPLE, valid_principle(dur=2.0)))
        self.assertTrue(errors_for(PRINCIPLE, valid_principle(evidence={"stretch": 1.2})))
        self.assertTrue(errors_for(PRINCIPLE, valid_principle(schema="climbing_principle_v0")))
        document = valid_principle()
        document["steps"][0]["start"] = 0.0
        self.assertTrue(errors_for(PRINCIPLE, document))
        document = valid_principle()
        document["citations"][0]["pdf"] = "example.pdf"
        self.assertTrue(errors_for(PRINCIPLE, document))


class ScriptSchemaTest(unittest.TestCase):
    def test_valid_fixture_passes_and_counter_example_is_rejected(self) -> None:
        self.assertEqual(errors_for(SCRIPT, fixture("script.valid.json")), [])
        self.assertTrue(errors_for(SCRIPT, fixture("script.invalid.json")))

    def test_camera_metadata_belongs_to_step_cues_only(self) -> None:
        for index, field, value in ((0, "focus", "hips"), (3, "zoom", 1.5), (5, "focus_at", "peak")):
            with self.subTest(cue=index, field=field):
                document = valid_script()
                document["cues"][index][field] = value
                self.assertTrue(errors_for(SCRIPT, document))
        document = valid_script()
        document["cues"][1].pop("zoom")
        self.assertEqual(errors_for(SCRIPT, document), [])
        document["cues"][1]["zoom"] = 3
        self.assertTrue(errors_for(SCRIPT, document))

    def test_roles_come_from_the_fixed_vocabulary(self) -> None:
        document = valid_script()
        document["cues"][0]["role"] = "intro"
        self.assertTrue(errors_for(SCRIPT, document))
        document = valid_script()
        document["cues"][0]["text"] = "  "
        self.assertTrue(errors_for(SCRIPT, document))
        document = valid_script()
        document["cues"] = [{"role": "hook", "text": "只有一句"}]
        self.assertTrue(errors_for(SCRIPT, document))

    def test_timing_is_never_part_of_a_script(self) -> None:
        """口播稿只有文本与镜头元数据；时长一律来自合成后的实测，这里不许出现任何估时。"""
        for field in ("start", "end", "dur", "duration", "estimated_duration", "wav"):
            with self.subTest(field=field):
                document = valid_script()
                document["cues"][1][field] = 1
                self.assertTrue(errors_for(SCRIPT, document))
        document = valid_script()
        document["total"] = 12.0
        self.assertTrue(errors_for(SCRIPT, document))


class CoreThemeWritingExamplesTest(unittest.TestCase):
    def test_examples_keep_the_contract_and_leave_semantics_to_review(self) -> None:
        positive = writing_example("正例：同一核心机制的必要支撑")
        counterexample = writing_example("反例：把下一动作扩成第二教学主题")

        for document in (positive, counterexample):
            self.assertEqual(errors_for(SCRIPT, document), [])
            self.assertTrue(2 <= len(document["cues"]) <= 6)
        self.assertEqual([cue["role"] for cue in positive["cues"]],
                         ["hook", "step1", "step2", "zoom", "principle"])
        self.assertEqual([cue["role"] for cue in counterexample["cues"]],
                         ["hook", "step1", "step2", "zoom", "step3", "principle"])

        guidance = (SKILL / "references" / "knowledge-schema.md").read_text(encoding="utf-8")
        self.assertIn("不判断动作语义", guidance)
        self.assertIn("抽帧", guidance)


if __name__ == "__main__":
    unittest.main()
