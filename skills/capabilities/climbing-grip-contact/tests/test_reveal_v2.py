"""Reveal v2 consumes reviewed climbing phases through the public CLI seams."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from support import CLIMB, COLOURED, write_climb

import grip_reveal  # noqa: E402  (support put scripts/ on sys.path)
import grip_validate  # noqa: E402


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = grip_reveal.main([str(item) for item in argv])
    return code, out.getvalue() + err.getvalue()


def check(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = grip_validate.main([str(item) for item in argv])
    return code, out.getvalue() + err.getvalue()


def media(duration):
    return {"path": "assets/route.mp4", "sha256": "a" * 64, "duration": duration,
            "width": 400, "height": 600, "fps": 10.0}


def interval(interval_id, kind, t0, t1):
    return {
        "id": interval_id, "kind": kind, "t0": t0, "t1": t1,
        "source": "reviewed-evidence-frames",
        "evidence_frames": [{"i": int(round(t0 * 10)), "t": t0,
                             "path": "work/review/%s.png" % interval_id,
                             "sha256": "b" * 64}],
        "agent_review": {"status": "approved", "reviewer": "agent:test",
                         "reviewed_at": "2026-12-20T00:00:00Z", "note": "reviewed interval"},
    }


def phases(duration=2.6):
    return {"schema": "climbing_climb_phases_v1", "media": media(duration),
            "intervals": [interval("read", "readline", 0.0, 1.0),
                          interval("climb", "climbing", 1.0, 2.2),
                          interval("down", "terminal_descent", 2.2, duration)]}


class RevealV2(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.out = self.tmp / "reveal.json"

    def write(self, name, document):
        path = self.tmp / name
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    def reveal(self, holds, contacts, phase_doc, *flags):
        phase_path = self.write("phases.json", phase_doc)
        code, text = run([holds, contacts, "-o", self.out, "--phases", phase_path, *flags])
        document = json.loads(self.out.read_text(encoding="utf-8")) if self.out.exists() else None
        return code, text, document

    def test_sustained_readline_contact_does_not_enter_reveal_or_rewrite_contacts(self):
        far = {"rh": (300, 50, 0.0)}
        holds, contacts = write_climb(self.tmp, spec=[{"lh": (110, 110, 0.0)}] * 10 + [far] * 16,
                                      **COLOURED)
        before = contacts.read_bytes()

        code, text, document = self.reveal(holds, contacts, phases(), "--color", "red")

        self.assertEqual(code, 0, text)
        self.assertEqual(document["schema"], "climbing_reveal_v2")
        self.assertEqual(document["reveal_hold_ids"], [])
        self.assertEqual(document["events"], [])
        self.assertEqual(contacts.read_bytes(), before)

    def test_terminal_descent_contact_is_excluded_by_generate_and_check(self):
        far = {"rh": (300, 50, 0.0)}
        on_descent = {"lf": (210, 310, 0.0)}
        holds, contacts = write_climb(self.tmp, spec=[far] * 22 + [on_descent] * 4, **COLOURED)
        code, text, document = self.reveal(holds, contacts, phases(), "--color", "black")

        self.assertEqual(code, 0, text)
        self.assertEqual(document["reveal_hold_ids"], [])
        code, text = check(["reveal", self.out, "--holds", holds, "--contacts", contacts,
                            "--phases", self.tmp / "phases.json"])
        self.assertEqual(code, 0, text)

    def test_mixed_readline_and_real_contacts_are_recomputed_from_qualified_evidence(self):
        holds, contacts = write_climb(self.tmp, spec=CLIMB, **COLOURED)
        code, text, document = self.reveal(holds, contacts, phases(), "--color", "all", "--min-frames", "3")

        self.assertEqual(code, 0, text)
        self.assertEqual(document["counts"], {"candidates": 4, "contacted": 3, "reveal": 3})
        self.assertEqual(document["reveal_hold_ids"], [1, 2, 4])
        self.assertEqual(document["unconfirmed_hold_ids"], [3])
        self.assertEqual([{key: event[key] for key in
                           ("order", "hold_id", "phase_id", "t", "t_end", "n_frames", "limbs")}
                          for event in document["events"]], [
            {"order": 1, "hold_id": 2, "phase_id": "climb", "t": 1.0, "t_end": 1.4,
             "n_frames": 5, "limbs": ["lf"]},
            {"order": 2, "hold_id": 1, "phase_id": "climb", "t": 1.5, "t_end": 1.7,
             "n_frames": 3, "limbs": ["rh"]},
            {"order": 3, "hold_id": 4, "phase_id": "climb", "t": 1.8, "t_end": 2.0,
             "n_frames": 3, "limbs": ["rf"]},
        ])
        self.assertEqual(document["contacted_other_color"], [])

        code, text = check(["reveal", self.out, "--phases", self.tmp / "phases.json"])
        self.assertEqual(code, 2, text)
        self.assertIn("--holds", text)
        self.assertIn("--contacts", text)
        code, text = check(["reveal", self.out, "--holds", holds, "--contacts", contacts,
                            "--phases", self.tmp / "phases.json"])
        self.assertEqual(code, 0, text)

    def test_phase_scope_must_match_media_and_have_positive_duration(self):
        holds, contacts = write_climb(self.tmp, spec=CLIMB, **COLOURED)
        document = phases()
        document["intervals"][1].update(t0=2.2, t1=1.0)
        code, text, produced = self.reveal(holds, contacts, document, "--color", "all")
        self.assertEqual(code, 2, text)
        self.assertIn("t1", text)
        self.assertIsNone(produced)

        document = phases()
        document["media"]["width"] = 401
        code, text, produced = self.reveal(holds, contacts, document, "--color", "all")
        self.assertEqual(code, 2, text)
        self.assertIn("media", text)
        self.assertIn("400x600", text)
        self.assertIsNone(produced)


if __name__ == "__main__":
    unittest.main()
