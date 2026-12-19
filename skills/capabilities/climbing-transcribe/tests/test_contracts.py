"""契约：contracts/ 下的三份 schema——合规夹具必过、反例必拒，且拒在预期的那条上。

前两份描述的是外部引擎 whisperx-subtitles 的产物形状（账本、字幕条），本技能只是把它
写下来；terms 是本技能自己的产物。校验一律用生产者的 schema（约定见
skills/capabilities/README.md）。需要 jsonschema（base Python 已带）。

用法：python -B -m unittest discover -s skills/capabilities/climbing-transcribe/tests
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

import jsonschema
from jsonschema import Draft202012Validator

from support import CONTRACTS, FIXTURES, load_script

highlight = load_script("highlight")
GLOSSARY = "贴墙、蹬墙、高脚、上高脚\n"

CONTRACTS_UNDER_TEST = {
    # 契约名: (反例里预期的失败原因, 反例为什么错)
    "transcript": ("'number'", "账本词的 end 不是数字（时间缺失）"),
    "cues": ("'array'", "字幕条顶层不是数组而是对象"),
    "terms": ("minimum", "cue 写成 0，而字幕条 id 从 1 起"),
}


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


class SchemaFiles(unittest.TestCase):
    def test_each_schema_is_valid_draft_2020_12(self):
        for name in CONTRACTS_UNDER_TEST:
            with self.subTest(name):
                Draft202012Validator.check_schema(load(CONTRACTS / f"{name}.schema.json"))

    def test_skill_dir_holds_exactly_the_three_contracts(self):
        """契约文件名就是契约名：一份契约一份 schema，不多不少。"""
        self.assertEqual(sorted(path.name for path in CONTRACTS.glob("*.schema.json")),
                         [f"{name}.schema.json" for name in sorted(CONTRACTS_UNDER_TEST)])


class ContractFixtures(unittest.TestCase):
    def validator(self, name: str) -> Draft202012Validator:
        return Draft202012Validator(load(CONTRACTS / f"{name}.schema.json"))

    def test_valid_fixture_passes(self):
        for name in CONTRACTS_UNDER_TEST:
            with self.subTest(name):
                errors = list(self.validator(name).iter_errors(load(FIXTURES / f"{name}.valid.json")))
                self.assertEqual(errors, [])

    def test_invalid_fixture_fails_for_the_intended_reason(self):
        for name, (expected, why) in CONTRACTS_UNDER_TEST.items():
            with self.subTest(name):
                errors = list(self.validator(name).iter_errors(load(FIXTURES / f"{name}.invalid.json")))
                self.assertTrue(errors, why)
                self.assertTrue(any(expected in error.message for error in errors),
                                [error.message for error in errors])


class WorkedExample(unittest.TestCase):
    """三份合规夹具是同一个例子：账本 × 字幕条 × glossary 求高亮，应恰好得到 terms 夹具。"""

    def test_find_hits_on_the_valid_ledger_reproduces_the_terms_fixture(self):
        ledger = load(FIXTURES / "transcript.valid.json")
        cues = load(FIXTURES / "cues.valid.json")
        doc = highlight.find_hits(ledger, cues, GLOSSARY)
        self.assertEqual(doc, load(FIXTURES / "terms.valid.json"))
        Draft202012Validator(load(CONTRACTS / "terms.schema.json")).validate(doc)

    def test_hit_spanning_two_words_is_a_valid_terms_document(self):
        """跨词的命中（gid_end 在后一个词上）也在契约内。"""
        spanning = {"n_glossary": 1, "n_kept": 2, "terms": [
            {"term": "交叉脚", "gid": 1, "gid_end": 2, "start": 0.2, "end": 0.6, "cue": 1}]}
        Draft202012Validator(load(CONTRACTS / "terms.schema.json")).validate(spanning)

    def test_a_hit_may_record_which_dictionary_section_it_came_from(self):
        """section 可选，只有术语 / 专名 / 项目三个值（lexicon 的分节名）；别的值不收。
        合集的术语药丸按它只取「术语」；没有 section 的旧 terms.json 照旧合规，只是不出药丸。"""
        validator = Draft202012Validator(load(CONTRACTS / "terms.schema.json"))
        for section in ("术语", "专名", "项目"):
            hit = {"term": "挂脚", "gid": 2, "gid_end": 2, "start": 1.252, "end": 1.6, "cue": 1,
                   "section": section}
            validator.validate({"n_glossary": 1, "n_kept": 3, "terms": [hit]})
        stray = {"term": "挂脚", "gid": 2, "gid_end": 2, "start": 1.252, "end": 1.6, "cue": 1,
                 "section": "热词"}
        with self.assertRaises(jsonschema.ValidationError) as caught:
            validator.validate({"n_glossary": 1, "n_kept": 3, "terms": [stray]})
        self.assertIn("'section'", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
