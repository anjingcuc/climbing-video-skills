import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


class ContractFixtureTest(unittest.TestCase):
    def test_valid_and_invalid_fixtures_bound_both_contracts(self):
        for contract in ("crux_manifest", "direction"):
            with self.subTest(contract=contract):
                schema = json.loads((ROOT / "contracts" / f"{contract}.schema.json").read_text(encoding="utf-8"))
                validator = Draft202012Validator(schema)
                valid = json.loads((FIXTURES / f"{contract}.valid.json").read_text(encoding="utf-8"))
                invalid = json.loads((FIXTURES / f"{contract}.invalid.json").read_text(encoding="utf-8"))
                self.assertTrue(validator.is_valid(valid), list(validator.iter_errors(valid)))
                self.assertFalse(validator.is_valid(invalid))


if __name__ == "__main__":
    unittest.main()
