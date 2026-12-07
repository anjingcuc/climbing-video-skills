"""biomech contract: the schema accepts the good sample, rejects the bad one, and
holds for what the CLI writes from the synthetic ledger."""
import json
import tempfile
import unittest
from pathlib import Path

try:
    import jsonschema
except ImportError:  # the pose interpreter has no jsonschema
    jsonschema = None

from contract_util import load_fixture as load, load_schema

LIMBS = ("lh", "rh", "lf", "rf")
STATES = ("four_point", "three_point", "two_point", "one_point", "no_support", "idle")


@unittest.skipUnless(jsonschema, "needs jsonschema (base interpreter)")
class BiomechContract(unittest.TestCase):
    def setUp(self):
        self.validator = jsonschema.Draft202012Validator(load_schema("biomech.schema.json"))

    def errors(self, doc):
        return [e.message for e in self.validator.iter_errors(doc)]

    def test_good_sample_passes(self):
        doc = load("biomech.good.json")
        self.assertEqual(self.errors(doc), [])
        self.assertTrue(doc["events"])                          # a transfer event is part of the sample

    def test_bad_sample_is_rejected(self):
        self.assertTrue(self.errors(load("biomech.bad.json")))

    def test_old_state_names_and_broken_frames_are_rejected(self):
        doc = load("biomech.good.json")
        climbing = next(f for f in doc["frames"] if f["climbing"])

        def with_frame(**changes):
            copy = json.loads(json.dumps(doc))
            frame = next(f for f in copy["frames"] if f["i"] == climbing["i"])
            frame.update(changes)
            return copy

        self.assertTrue(self.errors(with_frame(state="3pt")))            # pre-contract name
        self.assertTrue(self.errors(with_frame(state=None, com=[1.0, 2.0])))  # a pose without a state
        self.assertTrue(self.errors(with_frame(kpts=[[1.0, 2.0]] * 16)))  # one joint short
        self.assertTrue(self.errors(with_frame(n_support=5)))
        self.assertTrue(self.errors(with_frame(legs={"l": 1.0})))        # unknown field
        event = json.loads(json.dumps(doc))
        event["events"][0]["moved"] = []                                # a transfer moves at least one limb
        self.assertTrue(self.errors(event))
        event = json.loads(json.dumps(doc))
        event["events"][0]["kind"] = "jump"
        self.assertTrue(self.errors(event))

    def test_state_is_never_a_lie_about_the_support_count(self):
        """Cross-field promises the schema cannot express: state follows from
        n_support and climbing, and no pose means no state."""
        for f in load("biomech.good.json")["frames"]:
            if f["state"] is None:
                self.assertIsNone(f["com"]) 
            elif f["climbing"]:
                self.assertEqual(f["state"], {4: "four_point", 3: "three_point", 2: "two_point",
                                               1: "one_point"}.get(f["n_support"], "no_support"))
            else:
                self.assertEqual(f["state"], "idle")

    def test_written_summary_honours_the_contract(self):
        try:
            import numpy
        except ImportError:
            self.skipTest("needs numpy + scipy")
        import io
        from contextlib import redirect_stdout
        import biomech
        from synth import synth_spec, write_ledger, write_subject

        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            ledger = write_ledger(tmp / "pose.jsonl", synth_spec())
            subject = write_subject(tmp / "subject.json", 1, None, 150)
            out = tmp / "biomech.json"
            with redirect_stdout(io.StringIO()):
                biomech.analyze(str(ledger), str(subject), str(out))
            self.assertEqual(self.errors(json.loads(out.read_text(encoding="utf-8"))), [])


if __name__ == "__main__":
    unittest.main()
