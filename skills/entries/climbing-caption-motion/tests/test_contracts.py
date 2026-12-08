from __future__ import annotations

import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator


SKILL_DIR = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"


class CaptionMotionContractTest(unittest.TestCase):
    def check_contract(self, name: str) -> None:
        schema = json.loads((SKILL_DIR / "contracts" / f"{name}.schema.json").read_text(encoding="utf-8"))
        validator = Draft202012Validator(schema)
        valid = json.loads((FIXTURES / f"{name}.valid.json").read_text(encoding="utf-8"))
        invalid = json.loads((FIXTURES / f"{name}.invalid.json").read_text(encoding="utf-8"))
        self.assertEqual(list(validator.iter_errors(valid)), [])
        self.assertTrue(list(validator.iter_errors(invalid)))

    def test_captions_contract(self) -> None:
        self.check_contract("captions")

    def test_manifest_contract(self) -> None:
        self.check_contract("caption_motion")


if __name__ == "__main__":
    unittest.main()
