"""契约接缝：两份契约 schema 对契约夹具——合规样例必过、反例必败。

接缝（先定后测）：
  1. 契约接缝（本文件）：contracts/<契约名>.schema.json 对契约夹具。
  2. CLI 接缝（test_cli.py）：python scripts/run.py probe|copy|frames 的进程边界。
  3. 套件合规接缝（test_skill.py）：仓库的 check_skills 对本技能目录无违规。

夹具是契约夹具（符合新 schema 的样例 + 必须被拒绝的反例），不是旧项目产物。
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

SKILL = Path(__file__).resolve().parents[1]
CONTRACTS = SKILL / "contracts"
FIXTURES = Path(__file__).parent / "fixtures"

MEDIA_FIELDS = {"path", "sha256", "duration", "width", "height", "fps"}
IDENTITY_FIELDS = {
    "source", "local_copy", "bytes", "source_sha256", "local_sha256", "match",
    "copy_tool", "verified_at", "source_mtime", "media",
}
DIGEST = "060cea2c5a86dc033e7d978f70701118c8d53168d19ca3a1df2170b1338d0fc9"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def schema(name: str) -> dict:
    return load(CONTRACTS / f"{name}.schema.json")


def errors(name: str, instance) -> list[str]:
    validator = Draft202012Validator(schema(name))
    return [error.message for error in validator.iter_errors(instance)]


def valid_media() -> dict:
    return load(FIXTURES / "media_description.valid.json")


def valid_identity() -> dict:
    return load(FIXTURES / "identity.valid.json")


class SchemaTest(unittest.TestCase):
    def test_schemas_are_well_formed(self) -> None:
        for name in ("media_description", "identity"):
            Draft202012Validator.check_schema(schema(name))

    def test_media_description_schema_is_the_fixed_six_fields(self) -> None:
        properties = schema("media_description")["properties"]
        self.assertEqual(set(properties), MEDIA_FIELDS)
        self.assertEqual(set(schema("media_description")["required"]), MEDIA_FIELDS)
        self.assertFalse(schema("media_description").get("additionalProperties", True))

    def test_identity_schema_lists_every_field_as_required(self) -> None:
        properties = schema("identity")["properties"]
        self.assertEqual(set(properties), IDENTITY_FIELDS)
        self.assertEqual(set(schema("identity")["required"]), IDENTITY_FIELDS)
        self.assertFalse(schema("identity").get("additionalProperties", True))


class MediaDescriptionTest(unittest.TestCase):
    def test_valid_fixture_passes(self) -> None:
        self.assertEqual(errors("media_description", valid_media()), [])

    def test_invalid_fixture_fails(self) -> None:
        self.assertTrue(errors("media_description", load(FIXTURES / "media_description.invalid.json")))

    def test_rejects_extra_field(self) -> None:
        media = dict(valid_media(), rotation=-90)
        self.assertTrue(errors("media_description", media))

    def test_rejects_missing_field(self) -> None:
        for field in sorted(MEDIA_FIELDS):
            media = valid_media()
            del media[field]
            self.assertTrue(errors("media_description", media), field)

    def test_rejects_uppercase_or_short_digest(self) -> None:
        for digest in (DIGEST.upper(), DIGEST[:32], "sha256:" + DIGEST):
            self.assertTrue(errors("media_description", dict(valid_media(), sha256=digest)), digest)

    def test_rejects_non_positive_numbers(self) -> None:
        for field in ("duration", "fps"):
            self.assertTrue(errors("media_description", dict(valid_media(), **{field: 0})), field)
        for field in ("width", "height"):
            self.assertTrue(errors("media_description", dict(valid_media(), **{field: 0})), field)
        self.assertTrue(errors("media_description", dict(valid_media(), width=2160.5)))


class IdentityTest(unittest.TestCase):
    def test_valid_fixture_passes(self) -> None:
        self.assertEqual(errors("identity", valid_identity()), [])

    def test_invalid_fixture_fails(self) -> None:
        self.assertTrue(errors("identity", load(FIXTURES / "identity.invalid.json")))

    def test_media_of_identity_is_a_media_description(self) -> None:
        """身份记录内嵌的 media 必须直接可用作媒体描述（草稿 plan 会内嵌它）。"""
        self.assertEqual(errors("media_description", valid_identity()["media"]), [])

    def test_embedded_media_subschema_gives_same_verdicts_as_media_schema(self) -> None:
        """identity.schema.json 里内嵌的 media 结构是 media_description.schema.json 的同一份：
        消费者只加载 identity 一份 schema 也能得到同样的判定，两份不许漂移。"""
        embedded = Draft202012Validator(schema("identity")["properties"]["media"])
        standalone = Draft202012Validator(schema("media_description"))
        cases = [
            valid_media(),
            load(FIXTURES / "media_description.invalid.json"),
            dict(valid_media(), rotation=-90),
            dict(valid_media(), sha256=DIGEST.upper()),
            dict(valid_media(), duration=0),
            dict(valid_media(), width=2160.5),
        ]
        for case in list(cases):
            if "fps" in case:
                cases.append(dict(case, fps=0))
        for case in cases:
            self.assertEqual(
                sorted(error.message for error in embedded.iter_errors(case)),
                sorted(error.message for error in standalone.iter_errors(case)),
                case,
            )

    def test_rejects_missing_field(self) -> None:
        for field in sorted(IDENTITY_FIELDS):
            record = valid_identity()
            del record[field]
            self.assertTrue(errors("identity", record), field)

    def test_rejects_failed_verification(self) -> None:
        """身份记录存在即代表核对通过：match=false 的记录不是身份记录。"""
        self.assertTrue(errors("identity", dict(valid_identity(), match=False)))

    def test_rejects_unknown_copy_tool_and_naive_timestamp(self) -> None:
        self.assertTrue(errors("identity", dict(valid_identity(), copy_tool="xcopy")))
        self.assertTrue(errors("identity", dict(valid_identity(), verified_at="2026-12-07T21:00:00")))
        self.assertTrue(errors("identity", dict(valid_identity(), bytes=0)))
        media = dict(valid_media())
        del media["fps"]
        self.assertTrue(errors("identity", dict(valid_identity(), media=media)))


if __name__ == "__main__":
    unittest.main()
