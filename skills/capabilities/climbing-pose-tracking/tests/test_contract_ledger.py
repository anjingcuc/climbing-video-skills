"""pose-ledger contract: the schema accepts the good sample line by line and
rejects every bad line. The extractor's own output is validated end to end.

Run with a Python that has jsonschema (the base interpreter):
    python -m unittest discover -s tests -p "test_contract_*.py"
"""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

try:
    import jsonschema
except ImportError:  # the pose interpreter has no jsonschema
    jsonschema = None

try:
    import numpy
except ImportError:  # needed only for the end-to-end extractor check
    numpy = None

from contract_util import FIXTURES, SKILL, fixture_lines as lines, load_schema


@unittest.skipUnless(jsonschema, "needs jsonschema (base interpreter)")
class PoseLedgerContract(unittest.TestCase):
    def setUp(self):
        self.schema = load_schema("pose-ledger.schema.json")
        self.validator = jsonschema.Draft202012Validator(self.schema)

    def errors(self, record):
        return [e.message for e in self.validator.iter_errors(record)]

    def test_good_sample_passes(self):
        for record in lines("pose-ledger.good.jsonl"):
            self.assertEqual(self.errors(record), [], record)

    def test_bad_sample_is_rejected(self):
        for record in lines("pose-ledger.bad.jsonl"):
            self.assertTrue(self.errors(record), f"should be rejected: {record}")

    def test_unknown_field_is_rejected(self):
        meta = lines("pose-ledger.good.jsonl")[0]
        meta["score"] = 0.9
        self.assertTrue(self.errors(meta))

    @unittest.skipUnless(numpy, "needs numpy")
    def test_extractor_output_honours_the_contract(self):
        import extract_pose
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from synth import fake_result, person  # runner-free helpers

        out = FIXTURES.parent / "pose-ledger.from-extract.jsonl"
        try:
            with mock.patch.object(extract_pose, "iter_tracks", return_value=iter([
                    fake_result([3, 14], [person(540, 800), person(540, 1500)]),
                    fake_result(None, [])])), \
                 mock.patch.object(extract_pose, "probe_video", return_value=(30.0, 1080, 1920)), \
                 mock.patch.object(extract_pose, "resolve_source", side_effect=str), \
                 contextlib.redirect_stdout(io.StringIO()):
                extract_pose.main(["clip.mp4", "-o", str(out), "--model", "yolo11x-pose.pt"])
            for line in out.read_text(encoding="utf-8").splitlines():
                self.assertEqual(self.errors(json.loads(line)), [], line)
        finally:
            out.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
