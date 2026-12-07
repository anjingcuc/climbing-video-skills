"""`run.py check`: the quality gates reject products that break a promise a
schema cannot express and pass the ones the engine writes."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from support import FIXTURES, SKILL  # noqa: F401  (path setup)

import grip_validate  # noqa: E402  (support put scripts/ on sys.path)


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = grip_validate.main([str(a) for a in argv])
    return code, out.getvalue() + err.getvalue()


def write(tmp, doc, name="holds.json"):
    path = Path(tmp) / name
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


class CheckHolds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.good = json.loads((FIXTURES / "holds.valid.json").read_text(encoding="utf-8"))

    def broken(self, mutate, *flags):
        doc = json.loads(json.dumps(self.good))
        mutate(doc)
        return run(["holds", write(self.tmp, doc), "--min-holds", "1", *flags])

    def test_good_product_passes(self):
        code, text = run(["holds", write(self.tmp, self.good), "--min-holds", "1"])
        self.assertEqual(code, 0, text)
        self.assertIn("OK holds: 2 holds, 1 usable, 2 clusters", text)

    def test_a_wall_with_too_few_usable_holds_fails_the_bar(self):
        code, text = run(["holds", write(self.tmp, self.good)])           # 1 usable, bar is 10
        self.assertEqual(code, 1)
        self.assertIn("only 1 usable holds < 10", text)

    def test_totals_and_references_must_agree(self):
        code, text = self.broken(lambda d: d.update(n_holds=5))
        self.assertEqual((code, "n_holds 5 != 2 entries" in text), (1, True))
        code, text = self.broken(lambda d: d["holds"][0].update(cluster=9))
        self.assertEqual((code, "cluster 9, which is not listed" in text), (1, True))
        code, text = self.broken(lambda d: d["clusters"][1].update(n_holds=3))
        self.assertEqual((code, "lists 3 holds, 1 are in the list" in text), (1, True))
        code, text = self.broken(lambda d: d["holds"][1].update(color_hex="#ffffff"))
        self.assertEqual((code, "!= its cluster's" in text), (1, True))

    def test_geometry_must_sit_in_the_frame_and_usable_follows_the_area(self):
        code, text = self.broken(lambda d: d["holds"][0].update(bbox=[40.0, 60.0, 640.0, 68.0]))
        self.assertEqual((code, "lies outside the 400x600 frame" in text), (1, True))
        code, text = self.broken(lambda d: d["holds"][1].update(usable=True))
        self.assertEqual((code, "usable=True does not follow from area 16.0 and min_area 20.0" in text), (1, True))
        code, text = self.broken(lambda d: d["source"].update(size={"full": [400, 601], "analysis": [240, 400]}))
        self.assertEqual((code, "source.size.full [400, 601] != frame 400x600" in text), (1, True))
        code, text = self.broken(lambda d: d["source"].update(size={"full": [400, 600], "analysis": [240, 4000]}))
        self.assertEqual((code, "analysis size [240, 4000] exceeds max_dim 3200" in text), (1, True))

    def test_schema_breach_is_reported_by_the_gate(self):
        code, text = self.broken(lambda d: d["holds"][0].update(usable="yes"))
        self.assertEqual(code, 1)
        self.assertIn("usable", text)

    def test_missing_file_is_an_input_error(self):
        code, text = run(["holds", Path(self.tmp) / "nope.json"])
        self.assertEqual(code, 2)
        self.assertIn("nope.json", text)


if __name__ == "__main__":
    unittest.main()
