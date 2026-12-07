"""techniques contract: the schema accepts the good sample, rejects the bad one, and
holds for what the CLI writes from a known move."""
import json
import tempfile
import unittest
from contextlib import redirect_stdout
import io
from pathlib import Path

try:
    import jsonschema
except ImportError:  # the pose interpreter has no jsonschema
    jsonschema = None

from contract_util import load_fixture as load, load_schema


@unittest.skipUnless(jsonschema, "needs jsonschema (base interpreter)")
class TechniquesContract(unittest.TestCase):
    def setUp(self):
        self.validator = jsonschema.Draft202012Validator(load_schema("techniques.schema.json"))

    def errors(self, doc):
        return [e.message for e in self.validator.iter_errors(doc)]

    def test_good_sample_passes(self):
        self.assertEqual(self.errors(load("techniques.good.json")), [])

    def test_bad_sample_is_rejected(self):
        self.assertTrue(self.errors(load("techniques.bad.json")))

    def test_side_codes_times_and_dyno_evidence(self):
        doc = load("techniques.good.json")
        dyno = next(e for e in doc["events"] if e["name"] == "dyno")
        for mutate in (
                lambda d: d["phases"][0].update(side="左"),
                lambda d: d["events"][0].pop("conf"),
                lambda d: next(e for e in d["events"] if e["name"] == "dyno").update(air_s=0.1),
                lambda d: next(e for e in d["events"] if e["name"] == "dyno").pop("rise"),
                lambda d: d.update(note="unknown fields are not allowed"),
        ):
            copy = json.loads(json.dumps(doc))
            mutate(copy)
            self.assertTrue(self.errors(copy), copy)
        self.assertGreaterEqual(dyno["air_s"], 0.25)          # the dyno gate is visible in its own event

    def test_written_techniques_honour_the_contract(self):
        try:
            import numpy
        except ImportError:
            self.skipTest("needs numpy + scipy")
        import poseio
        import tech_moves
        from synth import biomech_doc, flight_frames

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "biomech.json"
            poseio.write_json(src, biomech_doc(flight_frames(1.2 * 120.0 / 8.0)))
            out = Path(tmp) / "techniques.json"
            with redirect_stdout(io.StringIO()):
                tech_moves.main([str(src), "-o", str(out)])
            doc = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(self.errors(doc), [])
            self.assertEqual([e["name"] for e in doc["events"]], ["dyno"])


if __name__ == "__main__":
    unittest.main()
