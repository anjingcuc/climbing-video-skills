"""Reveal v2 consumes reviewed climbing phases through the public CLI seams."""
from __future__ import annotations

import hashlib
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

    def test_region_and_center_geometry_round_trip_through_generate_and_check(self):
        holds, contacts = write_climb(self.tmp, spec=CLIMB, **COLOURED)
        before = contacts.read_bytes()
        holds_doc = json.loads(holds.read_text(encoding="utf-8"))
        holds_doc["holds"][0].update(outline_source="center", center_radius=9.0,
                                     center_radius_source="agent_review")
        holds_doc["holds"][1]["outline_source"] = "region"
        holds.write_text(json.dumps(holds_doc), encoding="utf-8")

        code, text, document = self.reveal(holds, contacts, phases(), "--color", "all", "--min-frames", "3")

        self.assertEqual(code, 0, text)
        self.assertEqual(contacts.read_bytes(), before)
        by_hold = {event["hold_id"]: event for event in document["events"]}
        self.assertEqual(by_hold[1]["geometry_type"], "center")
        self.assertEqual(by_hold[1]["center_radius"], 9.0)
        self.assertEqual(by_hold[1]["center_radius_source"], "agent_review")
        self.assertEqual(by_hold[2]["geometry_type"], "region")
        self.assertNotIn("center_radius", by_hold[2])
        code, text = check(["reveal", self.out, "--holds", holds, "--contacts", contacts,
                            "--phases", self.tmp / "phases.json"])
        self.assertEqual(code, 0, text)

        by_hold[1]["center_radius"] = 12.0
        self.out.write_text(json.dumps(document), encoding="utf-8")
        code, text = check(["reveal", self.out, "--holds", holds, "--contacts", contacts,
                            "--phases", self.tmp / "phases.json"])
        self.assertEqual(code, 1, text)
        self.assertIn("source/geometry", text)

    def test_filter_audit_accounts_for_phase_confirmation_and_route_exclusions(self):
        spec = list(CLIMB)
        spec[21] = {"rh": (210, 310, 0.0)}
        holds, contacts = write_climb(self.tmp, spec=spec, **COLOURED)

        code, text, document = self.reveal(holds, contacts, phases(), "--color", "red", "--min-frames", "3")

        self.assertEqual(code, 0, text)
        self.assertEqual(document["reveal_hold_ids"], [1, 4])
        self.assertEqual(document["filter_audit"], {
            "contacts_before": 26,
            "contacts_after": 6,
            "unique_hold_frames_before": 26,
            "unique_hold_frames_after": 6,
            "excluded_by_phase": [
                {"phase_id": "read", "phase_kind": "readline", "contacts": 10, "unique_hold_frames": 10},
                {"phase_id": "climb", "phase_kind": "climbing", "contacts": 6, "unique_hold_frames": 6},
                {"phase_id": "down", "phase_kind": "terminal_descent", "contacts": 4, "unique_hold_frames": 4},
            ],
            "excluded_by_reason": [
                {"reason": "phase_scope", "contacts": 14, "unique_hold_frames": 14},
                {"reason": "pending_short_contact", "contacts": 1, "unique_hold_frames": 1},
                {"reason": "other_color", "contacts": 5, "unique_hold_frames": 5},
            ],
            "excluded_holds": [
                {"hold_id": 1, "phase_id": "read", "phase_kind": "readline", "reason": "phase_scope",
                 "limbs": ["lh"], "n_contacts": 10, "n_frames": 10, "t": 0.0, "t_end": 0.9},
                {"hold_id": 2, "phase_id": "climb", "phase_kind": "climbing", "reason": "other_color",
                 "limbs": ["lf"], "n_contacts": 5, "n_frames": 5, "t": 1.0, "t_end": 1.4},
                {"hold_id": 2, "phase_id": "climb", "phase_kind": "climbing", "reason": "pending_short_contact",
                 "limbs": ["rh"], "n_contacts": 1, "n_frames": 1, "t": 2.1, "t_end": 2.1},
                {"hold_id": 2, "phase_id": "down", "phase_kind": "terminal_descent", "reason": "phase_scope",
                 "limbs": ["lf"], "n_contacts": 4, "n_frames": 4, "t": 2.2, "t_end": 2.5},
            ],
        })
        code, text = check(["reveal", self.out, "--holds", holds, "--contacts", contacts,
                            "--phases", self.tmp / "phases.json"])
        self.assertEqual(code, 0, text)
        document["filter_audit"]["excluded_holds"][0]["n_frames"] = 9
        self.out.write_text(json.dumps(document), encoding="utf-8")
        code, text = check(["reveal", self.out, "--holds", holds, "--contacts", contacts,
                            "--phases", self.tmp / "phases.json"])
        self.assertEqual(code, 1, text)
        self.assertIn("filter_audit", text)

    def test_optional_window_further_bounds_the_reviewed_phase_for_generate_and_check(self):
        holds, contacts = write_climb(self.tmp, spec=CLIMB, **COLOURED)
        code, text, document = self.reveal(holds, contacts, phases(), "--color", "all", "--min-frames", "3",
                                           "--t0", "1.5", "--t1", "2.1")

        self.assertEqual(code, 0, text)
        self.assertEqual(document["params"]["window"], [1.5, 2.1])
        self.assertEqual(document["reveal_hold_ids"], [1, 4])
        self.assertEqual([(event["hold_id"], event["t"], event["confirmed_t"])
                          for event in document["events"]], [(1, 1.5, 1.7), (4, 1.8, 2.0)])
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

    def test_same_frame_two_limbs_count_as_one_unique_video_frame(self):
        both_hands = {"lh": (110, 110, 0.0), "rh": (110, 110, 0.0)}
        holds, contacts = write_climb(self.tmp, spec=[both_hands] * 4, **COLOURED)
        phase_doc = {"schema": "climbing_climb_phases_v1", "media": media(0.4),
                     "intervals": [interval("climb", "climbing", 0.0, 0.4)]}

        code, text, document = self.reveal(holds, contacts, phase_doc, "--color", "red")

        self.assertEqual(code, 0, text)
        self.assertEqual(document["events"][0]["n_frames"], 4)
        self.assertEqual(document["events"][0]["limbs"], ["lh", "rh"])
        phase_path = self.tmp / "phases.json"
        code, text = check(["reveal", self.out, "--holds", holds, "--contacts", contacts, "--phases", phase_path])
        self.assertEqual(code, 0, text)
        document["events"][0]["n_frames"] = 8
        self.out.write_text(json.dumps(document), encoding="utf-8")
        code, text = check(["reveal", self.out, "--holds", holds, "--contacts", contacts, "--phases", phase_path])
        self.assertEqual(code, 1, text)
        self.assertIn("counts 8 frames, contacts have 4", text)

    def test_four_unique_frames_from_alternating_limbs_do_not_auto_confirm(self):
        spec = [{"lh": (110, 110, 0.0)}, {"rh": (110, 110, 0.0)}] * 2
        holds, contacts = write_climb(self.tmp, spec=spec, **COLOURED)
        phase_doc = {"schema": "climbing_climb_phases_v1", "media": media(0.4),
                     "intervals": [interval("climb", "climbing", 0.0, 0.4)]}

        code, text, document = self.reveal(holds, contacts, phase_doc, "--color", "red")

        self.assertEqual(code, 0, text)
        self.assertEqual(document["reveal_hold_ids"], [])
        self.assertEqual(document["unconfirmed_hold_ids"], [1, 4])

    def test_confirmation_time_is_distinct_and_order_uses_first_contact(self):
        a, b = {"lh": (110, 110, 0.0)}, {"lf": (210, 310, 0.0)}
        spec = [a, a, a, b,
                {"lh": (110, 110, 0.0), "lf": (210, 310, 0.0)},
                {"lh": (110, 110, 0.0), "lf": (210, 310, 0.0)},
                {"lh": (110, 110, 0.0), "lf": (210, 310, 0.0)}, a]
        holds, contacts = write_climb(self.tmp, spec=spec, **COLOURED)
        phase_doc = {"schema": "climbing_climb_phases_v1", "media": media(0.8),
                     "intervals": [interval("climb", "climbing", 0.0, 0.8)]}

        code, text, document = self.reveal(holds, contacts, phase_doc, "--color", "all")

        self.assertEqual(code, 0, text)
        self.assertEqual([(event["order"], event["hold_id"], event["t"], event["confirmed_t"])
                          for event in document["events"]],
                         [(1, 2, 0.3, 0.6), (2, 1, 0.4, 0.7)])

    def test_short_dyno_contact_becomes_an_explicit_pending_candidate(self):
        holds, contacts = write_climb(self.tmp, spec=[{"lf": (210, 310, 0.0)}] * 2, **COLOURED)
        phase_doc = {"schema": "climbing_climb_phases_v1", "media": media(0.2),
                     "intervals": [interval("climb", "climbing", 0.0, 0.2)]}

        code, text, document = self.reveal(holds, contacts, phase_doc, "--color", "black")

        self.assertEqual(code, 0, text)
        self.assertEqual(document["reveal_hold_ids"], [])
        self.assertEqual(document["contact_review_candidates"], [{
            "candidate_id": "climb:2:lf:0-1", "hold_id": 2, "phase_id": "climb", "limb": "lf",
            "frame_indices": [0, 1], "t": 0.0, "t_end": 0.1, "n_frames": 2,
            "review_status": "pending",
        }])

    def test_discrete_one_frame_contacts_neither_sum_nor_hide_their_separate_runs(self):
        on, far = {"lh": (110, 110, 0.0)}, {"lh": (20, 20, 0.0)}
        holds, contacts = write_climb(self.tmp, spec=[on, far, on, far, on, far, on], **COLOURED)
        phase_doc = {"schema": "climbing_climb_phases_v1", "media": media(0.7),
                     "intervals": [interval("climb", "climbing", 0.0, 0.7)]}

        code, text, document = self.reveal(holds, contacts, phase_doc, "--color", "red")

        self.assertEqual(code, 0, text)
        self.assertEqual(document["reveal_hold_ids"], [])
        self.assertEqual([candidate["candidate_id"] for candidate in document["contact_review_candidates"]
                          if candidate["hold_id"] == 1],
                         ["climb:1:lh:0-0", "climb:1:lh:2-2", "climb:1:lh:4-4", "climb:1:lh:6-6"])
        self.assertTrue(all(candidate["n_frames"] == 1 for candidate in document["contact_review_candidates"]))

    def test_short_run_stays_pending_and_cannot_pollute_a_hold_with_another_qualified_run(self):
        short = {"rh": (110, 110, 0.0)}
        other = {"lf": (210, 310, 0.0)}
        long = {"lf": (110, 110, 0.0)}
        spec = [short, short, other, other, other, other, long, long, long, long]
        holds, contacts = write_climb(self.tmp, spec=spec, **COLOURED)
        phase_doc = {"schema": "climbing_climb_phases_v1", "media": media(1.0),
                     "intervals": [interval("climb", "climbing", 0.0, 1.0)]}

        code, text, document = self.reveal(holds, contacts, phase_doc, "--color", "all")

        self.assertEqual(code, 0, text)
        self.assertEqual(document["reveal_hold_ids"], [1, 2])
        self.assertEqual([(event["order"], event["hold_id"], event["t"], event["t_end"],
                           event["n_frames"], event["limbs"]) for event in document["events"]], [
            (1, 2, 0.2, 0.5, 4, ["lf"]),
            (2, 1, 0.6, 0.9, 4, ["lf"]),
        ])
        self.assertEqual(document["contact_review_candidates"], [{
            "candidate_id": "climb:1:rh:0-1", "hold_id": 1, "phase_id": "climb", "limb": "rh",
            "frame_indices": [0, 1], "t": 0.0, "t_end": 0.1, "n_frames": 2,
            "review_status": "pending",
        }])
        code, text = check(["reveal", self.out, "--holds", holds, "--contacts", contacts,
                            "--phases", self.tmp / "phases.json"])
        self.assertEqual(code, 0, text)

    def test_unknown_breaks_continuity_without_becoming_on_or_a_candidate(self):
        on = {"lh": (110, 110, 0.0)}
        holds, contacts = write_climb(self.tmp, spec=[on, on, None, None, on, on], **COLOURED)
        phase_doc = {"schema": "climbing_climb_phases_v1", "media": media(0.6),
                     "intervals": [interval("climb", "climbing", 0.0, 0.6)]}

        code, text, document = self.reveal(holds, contacts, phase_doc, "--color", "red")

        self.assertEqual(code, 0, text)
        self.assertEqual(document["reveal_hold_ids"], [])
        self.assertEqual([candidate["candidate_id"] for candidate in document["contact_review_candidates"]],
                         ["climb:1:lh:0-1", "climb:1:lh:4-5"])
        frames = [json.loads(line) for line in contacts.read_text(encoding="utf-8").splitlines()[1:]]
        self.assertEqual([frames[i]["lh"]["status"] for i in (2, 3)], ["unknown", "unknown"])

    def test_agent_reviewed_short_dyno_enters_reveal_with_separate_confirmation_time(self):
        holds, contacts = write_climb(self.tmp, spec=[{"lf": (210, 310, 0.0)}] * 2, **COLOURED)
        phase_doc = {"schema": "climbing_climb_phases_v1", "media": media(0.2),
                     "intervals": [interval("climb", "climbing", 0.0, 0.2)]}
        code, text, pending = self.reveal(holds, contacts, phase_doc, "--color", "black")
        self.assertEqual(code, 0, text)
        candidate = pending["contact_review_candidates"][0]
        phase_path = self.tmp / "phases.json"
        digest = lambda path: hashlib.sha256(Path(path).read_bytes()).hexdigest()
        review_doc = {
            "schema": "climbing_contact_reviews_v1", "media": media(0.2),
            "identity": {"contacts_sha256": digest(contacts), "phases_sha256": digest(phase_path)},
            "reviews": [{
                "candidate_id": candidate["candidate_id"],
                "evidence_frames": [{"i": i, "t": i / 10.0, "path": f"work/review/short-{i}.png",
                                     "sha256": "c" * 64} for i in candidate["frame_indices"]],
                "agent_review": {"status": "approved", "reviewer": "agent:test",
                                 "reviewed_at": "2026-12-20T00:00:00Z", "note": "clear two-frame Dyno contact"},
            }],
        }
        review_path = self.write("contact_reviews.json", review_doc)
        before = contacts.read_bytes()

        code, text, document = self.reveal(holds, contacts, phase_doc, "--color", "black",
                                           "--contact-reviews", review_path)

        self.assertEqual(code, 0, text)
        self.assertEqual(document["reveal_hold_ids"], [2])
        self.assertEqual([{key: event[key] for key in
                           ("order", "hold_id", "t", "confirmed_t", "n_frames", "confirmation")}
                          for event in document["events"]], [{
            "order": 1, "hold_id": 2, "t": 0.0, "confirmed_t": 0.1, "n_frames": 2,
            "confirmation": {"method": "agent_review", "candidate_id": candidate["candidate_id"]},
        }])
        self.assertEqual(document["contact_review_candidates"][0]["review_status"], "approved")
        self.assertEqual(document["contact_review_candidates"][0]["agent_review"]["reviewer"], "agent:test")
        self.assertEqual(contacts.read_bytes(), before)
        code, text = check(["reveal", self.out, "--holds", holds, "--contacts", contacts,
                            "--phases", phase_path, "--contact-reviews", review_path])
        self.assertEqual(code, 0, text)
        code, text = check(["reveal", self.out, "--holds", holds, "--contacts", contacts,
                            "--phases", phase_path])
        self.assertEqual(code, 2, text)
        self.assertIn("--contact-reviews", text)
        document["events"][0]["confirmed_t"] = 0.0
        self.out.write_text(json.dumps(document), encoding="utf-8")
        code, text = check(["reveal", self.out, "--holds", holds, "--contacts", contacts,
                            "--phases", phase_path, "--contact-reviews", review_path])
        self.assertEqual(code, 1, text)
        self.assertIn("confirmation completes at 0.1", text)


if __name__ == "__main__":
    unittest.main()
