"""reveal: colour candidates ∩ contacts -> reveal.json, the line for the read-the-route segment.

The seam is `grip_reveal.main` (what `run.py reveal` calls). The wall is the one
in support.py (red line = holds 1 and 4, black line = hold 2 plus a sliver id 3
too small to be a contact target) and the climb is CLIMB: a hand parked on A,
a foot on B twice, a brief 3-frame touch of the low red hold, and a sweep.
"""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from support import (CLIMB, COLOURED, FIXTURES, SKILL,  # noqa: F401  (some names document the arithmetic)
                     holds_doc, write_climb)

try:
    import jsonschema
except ImportError:  # pragma: no cover - the base interpreter has it
    jsonschema = None

import grip_common  # noqa: E402  (support put scripts/ on sys.path)
import grip_reveal  # noqa: E402


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = grip_reveal.main([str(a) for a in argv])
    return code, out.getvalue() + err.getvalue()


ROUTE = ("clusters", "reveal_hold_ids", "events", "unconfirmed_hold_ids", "contacted_other_color", "counts")


def route(doc):
    """The parts of a reveal that define the line (how it was asked for is not part of them)."""
    return {key: doc[key] for key in ROUTE}


class Reveal(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.out = self.tmp / "reveal.json"

    def write(self, name, doc):
        (self.tmp / name).write_text(json.dumps(doc), encoding="utf-8")
        return self.tmp / name

    def products(self, spec=CLIMB, **holds_kwargs):
        """(holds path, contacts path) of a hand-made climb; contacts.jsonl comes from the contacts engine."""
        return write_climb(self.tmp, spec, **holds_kwargs)

    def reveal(self, holds, contacts, *flags):
        code, text = run([holds, contacts, "-o", self.out, *flags])
        return code, text, (json.loads(self.out.read_text(encoding="utf-8")) if self.out.exists() else None)

    def test_the_route_is_the_colour_the_climber_touched(self):
        holds, contacts = self.products(**COLOURED)
        code, text, doc = self.reveal(holds, contacts, "--color", "黑")
        self.assertEqual(code, 0, text)
        self.assertEqual(doc["schema"], "climbing_reveal_v1")
        self.assertEqual(doc["selection"], {"by": "color", "value": "黑"})
        self.assertEqual(doc["clusters"], [{"id": 1, "name": "黑 black", "n_holds": 2}])
        self.assertEqual(doc["counts"], {"candidates": 2, "contacted": 2, "reveal": 1})
        self.assertEqual(doc["reveal_hold_ids"], [2])                        # the sliver was never touched
        self.assertEqual(doc["unconfirmed_hold_ids"], [3])
        self.assertEqual(doc["events"], [{
            "order": 1, "hold_id": 2, "t": 1.0, "t_end": 2.5, "limbs": ["lf"], "n_frames": 9,
            "x": 210.0, "y": 310.0, "bbox": [200.0, 300.0, 220.0, 320.0], "color_hex": "#2e2e34"}])
        self.assertEqual(doc["contacted_other_color"], [{"hold_id": 1, "cluster": 0, "limbs": ["lh", "rh"], "n_frames": 13}])
        self.assertEqual(doc["image_size"], [400, 600])
        self.assertEqual(doc["params"], {"min_frames": 4, "window": None})   # the whole clip: the window is written, null

    def test_the_other_colour_is_the_other_line(self):
        holds, contacts = self.products(**COLOURED)
        code, text, doc = self.reveal(holds, contacts, "--color", "red")
        self.assertEqual(code, 0, text)
        self.assertEqual(doc["clusters"], [{"id": 0, "name": "红 red", "n_holds": 2}])
        self.assertEqual(doc["reveal_hold_ids"], [1])                        # the 3-frame touch of hold 4 is too brief
        self.assertEqual(doc["unconfirmed_hold_ids"], [4])
        self.assertEqual(doc["events"], [{
            "order": 1, "hold_id": 1, "t": 0.0, "t_end": 1.7, "limbs": ["lh", "rh"], "n_frames": 13,
            "x": 110.0, "y": 110.0, "bbox": [100.0, 100.0, 120.0, 120.0], "color_hex": "#e08387"}])
        self.assertEqual(doc["contacted_other_color"], [{"hold_id": 2, "cluster": 1, "limbs": ["lf"], "n_frames": 9}])

    def test_a_briefer_touch_confirms_when_the_bar_is_lowered(self):
        holds, contacts = self.products(**COLOURED)
        code, text, doc = self.reveal(holds, contacts, "--color", "red", "--min-frames", "3")
        self.assertEqual(code, 0, text)
        self.assertEqual(doc["reveal_hold_ids"], [1, 4])
        self.assertEqual([(e["order"], e["hold_id"], e["t"], e["t_end"], e["limbs"]) for e in doc["events"]],
                         [(1, 1, 0.0, 1.7, ["lh", "rh"]), (2, 4, 1.8, 2.0, ["rf"])])
        self.assertEqual(doc["unconfirmed_hold_ids"], [])

    def test_english_name_and_cluster_id_select_the_same_line(self):
        holds, contacts = self.products(**COLOURED)
        reference = route(self.reveal(holds, contacts, "--color", "黑")[2])
        for flags in (("--color", "black"), ("--color", " Black "), ("--cluster", "1")):
            self.assertEqual(route(self.reveal(holds, contacts, *flags)[2]), reference, flags)

    def test_all_colours_on_a_spray_wall_leaves_the_decision_to_contact(self):
        holds, contacts = self.products(**COLOURED)
        code, text, doc = self.reveal(holds, contacts, "--color", "all")
        self.assertEqual(code, 0, text)
        self.assertEqual(doc["selection"], {"by": "all", "value": None})
        self.assertEqual(doc["reveal_hold_ids"], [1, 2])
        self.assertEqual([(e["order"], e["hold_id"], e["t"]) for e in doc["events"]], [(1, 1, 0.0), (2, 2, 1.0)])
        self.assertEqual(doc["unconfirmed_hold_ids"], [3, 4])
        self.assertEqual(doc["contacted_other_color"], [])

    def test_a_sweep_over_a_hold_is_not_a_contact(self):
        holds, contacts = self.products(**COLOURED)
        event = self.reveal(holds, contacts, "--color", "black")[2]["events"][0]
        self.assertEqual((event["n_frames"], event["limbs"]), (9, ["lf"]))    # the right hand's 1-frame sweep at 2.1 s

    def test_the_grip_selection_in_the_holds_file_is_the_fallback(self):
        _, contacts = self.products(**COLOURED)
        doc = holds_doc(**COLOURED)
        doc["source"]["selected_cluster"] = 1
        holds = self.write("holds.json", doc)                               # the line was selected in the GRIP session
        _, _, implicit = self.reveal(holds, contacts)
        self.assertEqual(implicit["selection"], {"by": "session", "value": 1})
        self.assertEqual(implicit["reveal_hold_ids"], [2])
        _, _, explicit = self.reveal(holds, contacts, "--color", "red")       # an explicit colour wins
        self.assertEqual((explicit["selection"], explicit["reveal_hold_ids"]),
                         ({"by": "color", "value": "red"}, [1]))

    def test_one_colour_split_into_two_clusters_takes_both(self):
        split = dict(clusters=[(0, "红 red ①", [224, 131, 135]), (1, "黑 black", [46, 46, 52]),
                               (7, "红 red ②", [208, 139, 144])],
                     of={1: 0, 2: 1, 3: 1, 4: 7})
        holds, contacts = self.products(**split)
        code, text, doc = self.reveal(holds, contacts, "--color", "red")
        self.assertEqual(code, 0, text)
        self.assertEqual([(c["id"], c["name"]) for c in doc["clusters"]], [(0, "红 red ①"), (7, "红 red ②")])
        self.assertEqual(doc["counts"], {"candidates": 2, "contacted": 2, "reveal": 1})
        self.assertEqual(doc["reveal_hold_ids"], [1])
        self.assertEqual(doc["unconfirmed_hold_ids"], [4])

    def test_a_colour_nobody_named_is_an_input_error(self):
        holds, contacts = self.products(**COLOURED)
        code, text, doc = self.reveal(holds, contacts, "--color", "pink")
        self.assertEqual(code, 2)
        self.assertIn("黑 black (2)", text)
        self.assertIn("红 red (2)", text)
        self.assertIsNone(doc)

    def test_a_part_of_an_english_word_is_not_a_colour(self):
        holds, contacts = self.products(**COLOURED)
        self.assertEqual(self.reveal(holds, contacts, "--color", "lack")[0], 2)

    def test_no_selection_at_all_is_an_input_error(self):
        holds, contacts = self.products(**COLOURED)
        code, text, doc = self.reveal(holds, contacts)
        self.assertEqual(code, 2)
        self.assertIn("--color", text)
        self.assertIsNone(doc)

    def test_an_empty_reveal_set_is_still_a_product(self):
        holds, contacts = self.products(spec=[{"rh": (300, 50, 0.0)}] * 5, **COLOURED)   # never near a hold
        code, text, doc = self.reveal(holds, contacts, "--color", "black")
        self.assertEqual(code, 0, text)
        self.assertEqual((doc["reveal_hold_ids"], doc["events"]), ([], []))
        self.assertIn("no hold of the line was touched", text)               # said out loud, not hidden

    def test_mismatched_products_are_an_input_error(self):
        holds, contacts = self.products(**COLOURED)
        other = self.write("other.json", holds_doc([(1, [100, 100, 120, 120])], 1080, 1920,
                                                    clusters=[(0, "黑 black", [46, 46, 52])]))
        code, text, doc = self.reveal(other, contacts, "--color", "black")
        self.assertEqual(code, 2)
        self.assertIn("1080x1920", text)
        self.assertIsNone(doc)

    def test_written_product_passes_the_contract(self):
        if jsonschema is None:
            self.skipTest("needs jsonschema (base interpreter)")
        holds, contacts = self.products(**COLOURED)
        _, _, doc = self.reveal(holds, contacts, "--color", "all")
        schema = json.loads((SKILL / "contracts" / "reveal.schema.json").read_text(encoding="utf-8"))
        self.assertEqual([e.message for e in jsonschema.Draft202012Validator(schema).iter_errors(doc)], [])

    def test_written_product_passes_the_check_gate(self):
        import grip_validate
        holds, contacts = self.products(**COLOURED)
        self.reveal(holds, contacts, "--color", "black")
        doc = json.loads(self.out.read_text(encoding="utf-8"))
        meta, *frames = grip_common.read_jsonl(contacts)
        self.assertEqual(grip_validate.validate_reveal(doc, json.loads(holds.read_text(encoding="utf-8")), meta, frames), [])

    def test_a_window_keeps_only_the_contacts_inside_it(self):
        """Two touches of the line, around 1 s and around 5 s (one colour, so
        both are the line). The window 3-10 s keeps the second; event times stay
        absolute source seconds; without a window both count and window is null."""
        away, on_a, on_b = {"lh": (20, 20, 0.0)}, {"lh": (110, 110, 0.0)}, {"lh": (210, 310, 0.0)}
        holds, contacts = self.products(spec=[away] * 8 + [on_a] * 5 + [away] * 35 + [on_b] * 5)   # A 0.8-1.2 s, B 4.8-5.2 s
        code, text, doc = self.reveal(holds, contacts, "--cluster", "0")
        self.assertEqual(code, 0, text)
        self.assertEqual(doc["params"], {"min_frames": 4, "window": None})
        self.assertEqual(doc["reveal_hold_ids"], [1, 2])
        code, text, doc = self.reveal(holds, contacts, "--cluster", "0", "--t0", "3", "--t1", "10")
        self.assertEqual(code, 0, text)
        self.assertEqual(doc["params"], {"min_frames": 4, "window": [3.0, 10.0]})
        self.assertEqual(doc["reveal_hold_ids"], [2])                       # A was touched at 0.8-1.2 s: outside the window
        self.assertEqual(doc["unconfirmed_hold_ids"], [1, 3, 4])
        self.assertEqual(doc["contacted_other_color"], [])
        self.assertEqual([(e["t"], e["t_end"], e["n_frames"]) for e in doc["events"]], [(4.8, 5.2, 5)])   # source seconds
        self.assertIn("window 3-10 s", text)
        import grip_validate
        meta, *frames = grip_common.read_jsonl(contacts)
        self.assertEqual(grip_validate.validate_reveal(doc, json.loads(holds.read_text(encoding="utf-8")), meta, frames), [])
        code, text, doc = self.reveal(holds, contacts, "--cluster", "0", "--t0", "20", "--t1", "30")   # nothing happened there
        self.assertEqual(code, 0, text)
        self.assertEqual((doc["reveal_hold_ids"], doc["unconfirmed_hold_ids"]), ([], [1, 2, 3, 4]))
        self.assertIn("no hold of the line was touched", text)

    def test_a_window_that_is_not_0_le_t0_lt_t1_is_an_input_error(self):
        holds, contacts = self.products()
        for flags in (("--t0", "5", "--t1", "5"), ("--t0", "6", "--t1", "5"), ("--t0", "-1", "--t1", "5")):
            code, text, doc = self.reveal(holds, contacts, "--cluster", "0", *flags)
            self.assertEqual((code, doc), (2, None), (flags, text))
            self.assertIn("0 <= t0 < t1", text)
        for flags in (("--t0", "3"), ("--t1", "10")):                      # one bound alone is not a window
            code, text, doc = self.reveal(holds, contacts, "--cluster", "0", *flags)
            self.assertEqual((code, doc), (2, None), (flags, text))
            self.assertIn("--t0 and --t1 go together", text)


if __name__ == "__main__":
    unittest.main()
