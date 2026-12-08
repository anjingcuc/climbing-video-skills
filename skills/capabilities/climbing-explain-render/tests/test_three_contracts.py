import copy
import json
from pathlib import Path
import unittest

import jsonschema


SKILL = Path(__file__).resolve().parents[1]
FIXTURES = SKILL / "tests" / "fixtures"


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def validate(value, schema_name):
    schema = load(SKILL / "contracts" / schema_name)
    jsonschema.Draft202012Validator(schema).validate(value)


class ThreeSegmentContractTests(unittest.TestCase):
    def test_three_beats_and_ready_segment_pass(self):
        validate(load(FIXTURES / "beats.three.valid.json"), "beats.schema.json")
        validate(load(FIXTURES / "segment.three.valid.json"), "segment.schema.json")

    def test_three_ready_segment_requires_real_browser_and_glb_evidence(self):
        original = load(FIXTURES / "segment.three.valid.json")
        for key in ("scene", "glb_manifest", "verification", "prebuilt_glb"):
            value = copy.deepcopy(original)
            del value["three"][key]
            with self.subTest(missing=key), self.assertRaises(jsonschema.ValidationError):
                validate(value, "segment.schema.json")
        value = copy.deepcopy(original)
        value["three"]["prebuilt_glb"] = False
        with self.assertRaises(jsonschema.ValidationError):
            validate(value, "segment.schema.json")

    def test_real_and_analysis_segments_cannot_carry_three_extension(self):
        for name in ("segment.valid.json", "segment.analysis.valid.json"):
            value = load(FIXTURES / name)
            value["three"] = load(FIXTURES / "segment.three.valid.json")["three"]
            with self.subTest(name=name), self.assertRaises(jsonschema.ValidationError):
                validate(value, "segment.schema.json")


class ThreeAssetContractTests(unittest.TestCase):
    def test_scene_and_glb_manifest_fixtures(self):
        for name in ("scene", "glb_manifest"):
            with self.subTest(contract=name, valid=True):
                validate(load(FIXTURES / f"{name}.valid.json"), f"{name}.schema.json")
            with self.subTest(contract=name, valid=False), self.assertRaises(jsonschema.ValidationError):
                validate(load(FIXTURES / f"{name}.invalid.json"), f"{name}.schema.json")


if __name__ == "__main__":
    unittest.main()
