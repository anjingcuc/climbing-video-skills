"""subject contract: the schema accepts the good sample, rejects the bad one, and
holds for the record the CLI actually writes."""
import json
import unittest
from pathlib import Path

try:
    import jsonschema
except ImportError:  # the pose interpreter has no jsonschema
    jsonschema = None

SCHEMAS = Path(__file__).resolve().parents[1] / "contracts"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def load_schema(name):
    return json.loads((SCHEMAS / name).read_text(encoding="utf-8"))


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@unittest.skipUnless(jsonschema, "needs jsonschema (base interpreter)")
class SubjectContract(unittest.TestCase):
    def setUp(self):
        self.validator = jsonschema.Draft202012Validator(load_schema("subject.schema.json"))

    def errors(self, doc):
        return [e.message for e in self.validator.iter_errors(doc)]

    def test_good_sample_passes(self):
        self.assertEqual(self.errors(load("subject.good.json")), [])

    def test_bad_sample_is_rejected(self):
        self.assertTrue(self.errors(load("subject.bad.json")))

    def test_impossible_coverage_and_bounds_are_rejected(self):
        good = load("subject.good.json")
        for mutate in (
                lambda d: d.update(coverage=1.5),
                lambda d: d.update(reliable_bounds_s=[1.0, 2.0, 3.0]),
                lambda d: d.update(candidates=[]),
                lambda d: d["selection"].update(mode="guess"),
                lambda d: d.update(note="unknown fields are not allowed"),
        ):
            doc = json.loads(json.dumps(good))
            mutate(doc)
            self.assertTrue(self.errors(doc), doc)

    def test_written_record_honours_the_contract(self):
        import sys
        import tempfile
        skill = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(skill / "scripts"))
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import poseio
        import select_subject
        from synth import FPS, HEIGHT, WIDTH, ledger_frames, ledger_meta, person, rope_like

        with tempfile.TemporaryDirectory() as tmp:
            spec = [[(3, person(540, 900)), (14, rope_like(60.0), 0.4)] for _ in range(40)]
            frames = ledger_frames(spec)
            ledger = Path(tmp) / "pose.jsonl"
            poseio.write_jsonl(ledger, [ledger_meta(len(frames), width=WIDTH, height=HEIGHT), *frames])
            out = Path(tmp) / "subject.json"
            select_subject.main([str(ledger), "-o", str(out), "--t0", "0.5"])
            self.assertEqual(self.errors(json.loads(out.read_text(encoding="utf-8"))), [])


if __name__ == "__main__":
    unittest.main()
