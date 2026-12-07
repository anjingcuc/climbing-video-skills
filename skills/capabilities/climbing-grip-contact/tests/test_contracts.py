"""Contract fixtures for the grip-contact products: a good sample passes its
schema, a bad one is rejected, and the schema keeps the promises the prose makes.

    python -B -m unittest discover -s skills/capabilities/climbing-grip-contact/tests
"""
from __future__ import annotations

import copy
import json
import unittest

from support import FIXTURES, SKILL  # noqa: F401  (path setup)

try:
    import jsonschema
except ImportError:  # pragma: no cover - the base interpreter has it
    jsonschema = None


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def schema(name):
    return json.loads((SKILL / "contracts" / name).read_text(encoding="utf-8"))


@unittest.skipUnless(jsonschema, "needs jsonschema (base interpreter)")
class HoldsContract(unittest.TestCase):
    def errors(self, doc):
        return [e.message for e in jsonschema.Draft202012Validator(schema("holds.schema.json")).iter_errors(doc)]

    def test_good_sample_passes(self):
        self.assertEqual(self.errors(fixture("holds.valid.json")), [])

    def test_bad_sample_is_rejected(self):
        self.assertTrue(self.errors(fixture("holds.invalid.json")))

    def test_outline_source_matches_the_outlines(self):
        doc = fixture("holds.valid.json")
        doc["holds"][0]["contours"] = []                       # "pixels" promises at least one polygon
        self.assertTrue(self.errors(doc))
        doc = fixture("holds.valid.json")
        doc["holds"][1]["contours"] = doc["holds"][0]["contours"]   # "bbox" promises none
        self.assertTrue(self.errors(doc))

    def test_unknown_fields_and_open_polygons_are_rejected(self):
        doc = fixture("holds.valid.json")
        doc["holds"][0]["route"] = True
        self.assertTrue(self.errors(doc))
        doc = fixture("holds.valid.json")
        doc["holds"][0]["contours"] = [[[1.0, 2.0], [3.0, 4.0]]]   # two points are not an outline
        self.assertTrue(self.errors(doc))
        doc = fixture("holds.valid.json")
        doc["source"]["params"]["max_dim"] = 1600                 # still a valid number: the gate, not the schema, catches it
        self.assertEqual(self.errors(doc), [])

    def test_id_and_area_are_what_they_say(self):
        doc = fixture("holds.valid.json")
        doc["holds"][0]["id"] = "2"
        self.assertTrue(self.errors(doc))
        doc = fixture("holds.valid.json")
        doc["holds"][0]["area"] = 0
        self.assertTrue(self.errors(doc))


if __name__ == "__main__":
    unittest.main()
