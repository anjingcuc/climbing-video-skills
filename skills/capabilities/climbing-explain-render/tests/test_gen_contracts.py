import json
from pathlib import Path
import unittest

import jsonschema


SKILL = Path(__file__).resolve().parents[1]
FIXTURES = SKILL / "tests" / "fixtures"


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def validate(name, schema_name):
    schema = json.loads((SKILL / "contracts" / schema_name).read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema).validate(load(name))


class GeneratedShotContractTests(unittest.TestCase):
    def test_generated_angle_shot_list_has_valid_and_invalid_fixtures(self):
        validate("shots.gen.valid.json", "shots.schema.json")
        with self.assertRaises(jsonschema.ValidationError):
            validate("shots.gen.invalid.json", "shots.schema.json")

    def test_reference_shot_list_dry_run_has_valid_and_invalid_fixtures(self):
        validate("refs.gen.valid.json", "refs.schema.json")
        with self.assertRaises(jsonschema.ValidationError):
            validate("refs.gen.invalid.json", "refs.schema.json")

    def test_generated_angle_ready_segment_binds_shots_refs_and_pip_evidence(self):
        validate("beats.gen.valid.json", "beats.schema.json")
        validate("segment.gen.valid.json", "segment.schema.json")
        bad = load("segment.gen.valid.json")
        del bad["gen"]["refs"]
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.Draft202012Validator(
                json.loads((SKILL / "contracts" / "segment.schema.json").read_text(encoding="utf-8"))
            ).validate(bad)


if __name__ == "__main__":
    unittest.main()
