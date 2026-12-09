"""`run.py check`: the quality gates reject products that break a promise a
schema cannot express and pass the ones the engine writes."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from support import COLOURED, FIXTURES, SKILL, biomech, holds_doc, write_climb, write_ledger  # noqa: F401

import grip_common  # noqa: E402  (support put scripts/ on sys.path)
import grip_contacts  # noqa: E402
import grip_reveal  # noqa: E402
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


FAR = (20, 20, 0.0)              # 113 px from hold A: off every hold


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


class CheckContacts(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def product(self, spec, holds=None):
        """A contacts.jsonl written by the engine from a hand-made clip; (path, holds path)."""
        holds_path = write(self.tmp, holds or holds_doc())
        bio = biomech(spec)
        biomech_path = write(self.tmp, bio, "biomech.json")
        ledger = write_ledger(self.tmp, bio)
        out = self.tmp / "contacts.jsonl"
        buf_out, buf_err = io.StringIO(), io.StringIO()
        with redirect_stdout(buf_out), redirect_stderr(buf_err):
            code = grip_contacts.main([str(holds_path), str(biomech_path), "-o", str(out), "--ledger", str(ledger)])
        self.assertEqual(code, 0, buf_out.getvalue() + buf_err.getvalue())
        return out, holds_path

    def rewrite(self, out, mutate):
        lines = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
        mutate(lines)
        out.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")

    def gate(self, out, holds, *flags):
        return run(["contacts", out, "--holds", holds, *flags])

    def test_good_product_passes(self):
        out, holds = self.product([{"lh": (110, 110, 0.0)}] * 12)
        code, text = self.gate(out, holds)
        self.assertEqual(code, 0, text)
        self.assertIn("OK contacts: 12 frames, 12 with pose", text)

    def test_lines_out_of_order_fail(self):
        out, holds = self.product([{"lh": (110, 110, 0.0)}, {"lh": (20, 20, 0.0)}, {"rh": FAR}])
        self.rewrite(out, lambda lines: lines.__setitem__(slice(2, 4), [lines[3], lines[2]]))
        code, text = self.gate(out, holds, "--min-pose", "0")
        self.assertEqual(code, 1)
        self.assertIn("line 3 is not frame 1 (kind 'frame', i 2)", text)

    def test_a_contact_on_a_hold_nobody_detected_fails(self):
        out, holds = self.product([{"lh": (110, 110, 0.0)}] * 4)
        self.rewrite(out, lambda lines: lines[1]["lh"].update(hold_id=99, nearest_hold_id=99))
        code, text = self.gate(out, holds)
        self.assertEqual(code, 1)
        self.assertIn("frame 0: lh is on hold 99, which is not a usable hold of holds.json", text)

    def test_an_anchor_nobody_listed_fails(self):
        out, holds = self.product([{"lh": (110, 110, 0.0)}] * 4)
        self.rewrite(out, lambda lines: lines[1]["rf"].update(status="on", reason="dwell", hold_id="inf_rf_0"))
        code, text = self.gate(out, holds)
        self.assertEqual(code, 1)
        self.assertIn("frame 0: rf is on anchor inf_rf_0, which the meta record does not list", text)

    def test_stats_that_do_not_tally_fail(self):
        out, holds = self.product([{"lh": (110, 110, 0.0)}] * 4)
        self.rewrite(out, lambda lines: lines[0]["stats"]["limbs"]["lh"].update(on=3, off=1))
        code, text = self.gate(out, holds)
        self.assertEqual(code, 1)
        self.assertIn("stats.limbs.lh {'on': 3, 'off': 1, 'unknown': 0} != counted {'on': 4, 'off': 0, 'unknown': 0}", text)

    def test_a_clip_mostly_without_pose_fails_the_bar(self):
        out, holds = self.product([None] * 6 + [{"lh": (110, 110, 0.0)}] * 4)       # 4 of 10 frames have a pose
        code, text = self.gate(out, holds)
        self.assertEqual(code, 1)
        self.assertIn("only 40% of the frames have a pose < 50%", text)
        code, text = self.gate(out, holds, "--min-pose", "0.3")
        self.assertEqual(code, 0, text)

    def test_schema_breach_fails(self):
        out, holds = self.product([{"lh": (110, 110, 0.0)}] * 4)
        self.rewrite(out, lambda lines: lines[1]["lh"].update(status="off", reason="no_pose"))
        code, text = self.gate(out, holds)
        self.assertEqual(code, 1)
        self.assertIn("line 2", text)

    def test_missing_file_is_an_input_error(self):
        code, text = run(["contacts", Path(self.tmp) / "nope.jsonl"])
        self.assertEqual(code, 2)
        self.assertIn("nope.jsonl", text)


class CheckReveal(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.holds, self.contacts = write_climb(self.tmp, **COLOURED)
        self.out = self.tmp / "reveal.json"
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = grip_reveal.main([str(self.holds), str(self.contacts), "-o", str(self.out), "--color", "black"])
        self.assertEqual(code, 0, buf.getvalue())
        self.pristine = self.out.read_text(encoding="utf-8")

    def gate(self, *flags):
        return run(["reveal", self.out, *flags])

    def rewrite(self, mutate):
        """Apply `mutate` to the pristine product and write it back (mutations never pile up)."""
        doc = json.loads(self.pristine)
        mutate(doc)
        self.out.write_text(json.dumps(doc), encoding="utf-8")

    def test_good_product_passes_on_its_own_and_against_its_inputs(self):
        code, text = self.gate()
        self.assertEqual(code, 0, text)
        self.assertIn("OK reveal: 1 of 2 colour candidates revealed", text)
        code, text = self.gate("--holds", self.holds, "--contacts", self.contacts)
        self.assertEqual(code, 0, text)

    def test_a_hold_of_another_colour_cannot_be_revealed(self):
        self.rewrite(lambda d: d["reveal_hold_ids"].append(1))
        code, text = self.gate("--holds", self.holds)
        self.assertEqual(code, 1)
        self.assertIn("hold 1 is revealed but is not a colour candidate", text)

    def test_the_events_and_the_set_must_name_the_same_holds(self):
        self.rewrite(lambda d: d["reveal_hold_ids"].clear())
        code, text = self.gate()
        self.assertEqual(code, 1)
        self.assertIn("event 1 names hold 2, which reveal_hold_ids does not list", text)
        self.rewrite(lambda d: d["events"].clear())
        code, text = self.gate()
        self.assertEqual(code, 1)
        self.assertIn("hold 2 is in reveal_hold_ids but has no event", text)

    def test_a_moved_event_time_is_caught_from_the_contacts(self):
        self.rewrite(lambda d: d["events"][0].update(t=9.9))
        code, text = self.gate("--contacts", self.contacts)
        self.assertEqual(code, 1)
        self.assertIn("event for hold 2 starts at 9.9, but its first contact is at 1.0", text)

    def test_events_must_run_in_order(self):
        self.rewrite(lambda d: d["events"][0].update(order=2))
        code, text = self.gate()
        self.assertEqual(code, 1)
        self.assertIn("event 1 has order 2", text)

    def test_counts_must_match_the_lists(self):
        self.rewrite(lambda d: d["counts"].update(reveal=5))
        code, text = self.gate()
        self.assertEqual(code, 1)
        self.assertIn("counts.reveal 5 != 1 holds revealed", text)

    def test_schema_breach_fails(self):
        self.rewrite(lambda d: d["events"][0].pop("t_end"))
        code, text = self.gate()
        self.assertEqual(code, 1)
        self.assertIn("t_end", text)

    def test_missing_file_is_an_input_error(self):
        code, text = run(["reveal", Path(self.tmp) / "nope.json"])
        self.assertEqual(code, 2)
        self.assertIn("nope.json", text)


if __name__ == "__main__":
    unittest.main()
