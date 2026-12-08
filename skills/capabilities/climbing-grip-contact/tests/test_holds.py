"""holds: one frame -> holds.json (GRIP holds and colour candidates in display pixels).

The seam is `grip_analyze.main` (what `run.py holds` calls). GRIP is replaced by
the stub executable from support.py; nothing here runs the real engine.
"""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from support import calls, grip_state, grip_stdout, make_stub_grip, set_stub, SKILL  # noqa: F401  (path setup)

try:
    import jsonschema
except ImportError:  # pragma: no cover - the base interpreter has it
    jsonschema = None

import grip_analyze  # noqa: E402  (support put scripts/ on sys.path)

SCHEMA = SKILL / "contracts" / "holds.schema.json"


def run(argv):
    """Exit code plus everything the command printed (stdout, then stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = grip_analyze.main([str(a) for a in argv])
    return code, out.getvalue() + err.getvalue()


class HoldsFromFrame(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.image = self.tmp / "frame_000_1.000s.png"
        self.image.write_bytes(b"\x89PNG fake frame bytes")
        self.session = self.tmp / "work" / "grip_session"
        self.out = self.tmp / "holds" / "holds.json"
        state = grip_state(self.image)
        stdout = grip_stdout(self.image, self.session)
        self.grip = make_stub_grip(self.tmp / "stub", state, stdout)
        self.holds = json.loads(self.out.read_text(encoding="utf-8")) if self.out.exists() else None

    def analyse(self, *extra):
        code, text = run([self.image, "-o", self.out, "--grip-cli", self.grip,
                          "--session", self.session, "--min-area", "50", *extra])
        self.assertEqual(code, 0, text)
        return json.loads(self.out.read_text(encoding="utf-8"))

    def test_frame_becomes_holds_in_display_pixels(self):
        doc = self.analyse()

        self.assertEqual((doc["schema"], doc["width"], doc["height"], doc["n_holds"]),
                         ("climbing_holds_v1", 80, 120, 3))          # hold 5 was excluded
        by_id = {h["id"]: h for h in doc["holds"]}
        self.assertEqual(sorted(by_id), [2, 7, 9])
        block, blobs, sliver = by_id[7], by_id[2], by_id[9]

        self.assertEqual(block["bbox"], [8.0, 20.0, 20.0, 30.0])    # analysis box x2
        self.assertAlmostEqual(block["x"], 14.0, places=3)         # pixel-centre centroid x2
        self.assertAlmostEqual(block["y"], 25.0, places=3)
        self.assertEqual(block["area"], 120.0)                      # 30 analysis px x4
        self.assertEqual(block["usable"], True)
        self.assertEqual(block["color_hex"], "#e08387")             # its cluster's mean colour
        self.assertEqual({tuple(p) for p in block["contours"][0]},
                         {(9.0, 21.0), (19.0, 21.0), (19.0, 29.0), (9.0, 29.0)})
        self.assertEqual(block["outline_source"], "pixels")

        self.assertAlmostEqual(blobs["x"], 47.6, places=3)         # mean of both blobs
        self.assertAlmostEqual(blobs["y"], 63.6, places=3)
        self.assertEqual(blobs["bbox"], [40.0, 60.0, 64.0, 68.0])
        self.assertEqual(blobs["area"], 80.0)
        self.assertEqual(len(blobs["contours"]), 2)                 # largest outline first
        self.assertEqual({tuple(p) for p in blobs["contours"][0]},
                         {(41.0, 61.0), (47.0, 61.0), (47.0, 67.0), (41.0, 67.0)})
        self.assertEqual(blobs["color_hex"], "#2e2e34")

        self.assertEqual((sliver["usable"], sliver["contours"], sliver["outline_source"]),
                         (False, [], "bbox"))                      # 8 px2 < 50: not a contact target
        self.assertAlmostEqual(sliver["area"], 8.0, places=3)

    def test_clusters_carry_the_colour_candidates(self):
        doc = self.analyse()
        self.assertEqual(doc["clusters"], [
            {"id": 0, "name": "红 red", "kind": "Colored", "rgb": [224, 131, 135],
             "color_hex": "#e08387", "n_holds": 1, "area_frac": 60.0},
            {"id": 1, "name": "黑 black", "kind": "Black", "rgb": [46, 46, 52],
             "color_hex": "#2e2e34", "n_holds": 2, "area_frac": 40.0},  # hold 5 excluded
        ])

    def test_source_records_how_the_frame_was_analysed(self):
        import hashlib
        doc = self.analyse()
        src = doc["source"]
        self.assertEqual(src["image"], str(self.image))
        self.assertEqual(src["image_sha256"], hashlib.sha256(self.image.read_bytes()).hexdigest())
        self.assertEqual(src["session"], str(self.session))
        self.assertEqual(src["size"], {"full": [80, 120], "analysis": [40, 60]})
        self.assertEqual(src["params"], {"max_dim": 3200, "min_area": 50.0})
        self.assertEqual(src["grip_params"]["analysis_max_dim"], 3200)
        self.assertEqual((src["selected_cluster"], src["n_excluded"]), (None, 1))

    def test_grip_is_called_with_the_fixed_parameters(self):
        self.analyse()
        self.assertEqual(calls(self.session), [["analyze", str(self.image), "--session",
                                                str(self.session), "--max-dim", "3200"]])

    def test_existing_session_is_reused_and_manual_edits_show_up(self):
        self.analyse()
        set_stub(self.tmp / "stub", state=grip_state(self.image, excluded=(5, 9), selected=1),
                 stdout=grip_stdout(self.image, self.session, excluded=(5, 9), selected=1,
                                    actions=["select=1(黑 black)", "remove=9"]))
        doc = self.analyse()

        self.assertEqual(calls(self.session)[1:], [["edit", "--session", str(self.session)]])  # no re-analysis
        self.assertEqual(sorted(h["id"] for h in doc["holds"]), [2, 7])       # hold 9 removed by hand
        self.assertEqual(doc["source"]["selected_cluster"], 1)
        self.assertEqual(doc["source"]["n_excluded"], 2)
        self.assertEqual(doc["clusters"][1]["n_holds"], 1)

    def test_reanalyse_runs_grip_again(self):
        self.analyse()
        self.analyse("--reanalyse")
        self.assertEqual([c[0] for c in calls(self.session)], ["analyze", "analyze"])

    def test_changed_frame_is_analysed_again(self):
        self.analyse()
        self.image.write_bytes(b"\x89PNG other frame bytes")
        self.analyse()
        self.assertEqual([c[0] for c in calls(self.session)], ["analyze", "analyze"])

    def test_written_product_passes_the_contract(self):
        if jsonschema is None:
            self.skipTest("needs jsonschema (base interpreter)")
        self.assertEqual(self.errors(self.analyse()), [])

    def test_written_product_passes_the_check_gate(self):
        self.analyse()
        import grip_validate
        self.assertEqual(grip_validate.validate_holds(json.loads(self.out.read_text(encoding="utf-8"))), [])

    @unittest.skipUnless(jsonschema, "needs jsonschema (base interpreter)")
    def errors(self, doc):
        return [e.message for e in jsonschema.Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8"))).iter_errors(doc)]


class HoldsFailures(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.image = self.tmp / "frame.png"
        self.image.write_bytes(b"frame")
        self.session = self.tmp / "session"
        self.out = self.tmp / "holds.json"

    def test_grip_cli_comes_from_the_environment(self):
        state, stdout = grip_state(self.image), grip_stdout(self.image, self.session)
        grip = make_stub_grip(self.tmp / "stub", state, stdout)
        old = os.environ.pop("CLIMBING_GRIP_CLI", None)
        try:
            os.environ["CLIMBING_GRIP_CLI"] = str(grip)
            code, text = run([self.image, "-o", self.out, "--session", self.session])
        finally:
            if old is None:
                os.environ.pop("CLIMBING_GRIP_CLI", None)
            else:
                os.environ["CLIMBING_GRIP_CLI"] = old
        self.assertEqual(code, 0, text)
        self.assertEqual(calls(self.session)[0][0], "analyze")

    def test_missing_grip_cli_is_an_input_error(self):
        old = os.environ.pop("CLIMBING_GRIP_CLI", None)
        try:
            code, text = run([self.image, "-o", self.out, "--session", self.session, "--grip-cli", ""])
        finally:
            if old is not None:
                os.environ["CLIMBING_GRIP_CLI"] = old
        self.assertEqual(code, 2)
        self.assertIn("CLIMBING_GRIP_CLI", text)

    def test_missing_frame_is_an_input_error(self):
        code, text = run([self.tmp / "nope.png", "-o", self.out, "--session", self.session,
                          "--grip-cli", "whatever.exe"])
        self.assertEqual(code, 2)
        self.assertIn("nope.png", text)
        self.assertFalse(self.out.exists())

    def test_grip_failure_is_a_tool_error_with_its_stderr(self):
        grip = make_stub_grip(self.tmp / "stub", grip_state(self.image), grip_stdout(self.image, self.session))
        old = dict(os.environ)
        os.environ["STUB_GRIP_FAIL"] = "1"
        os.environ["STUB_GRIP_STDERR"] = "model weights not found"
        try:
            code, text = run([self.image, "-o", self.out, "--grip-cli", grip, "--session", self.session])
        finally:
            os.environ.clear()
            os.environ.update(old)
        self.assertEqual(code, 3)
        self.assertIn("model weights not found", text)
        self.assertFalse(self.out.exists())

    def test_session_analysed_at_another_max_dim_is_rejected(self):
        state = grip_state(self.image, max_dim=1600)
        grip = make_stub_grip(self.tmp / "stub", state, grip_stdout(self.image, self.session))
        code, text = run([self.image, "-o", self.out, "--grip-cli", grip, "--session", self.session])
        self.assertEqual(code, 3)
        self.assertIn("1600", text)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
