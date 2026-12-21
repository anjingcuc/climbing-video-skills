"""Phase candidates and reference-pass selection through the public CLI."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from support import COLOURED, write_climb

import run as grip_cli  # noqa: E402  (support put the public launcher on sys.path)


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = grip_cli.main([str(item) for item in argv])
    return code, out.getvalue() + err.getvalue()


def media(duration=4.0):
    return {"path": "assets/route.mp4", "sha256": "a" * 64, "duration": duration,
            "width": 400, "height": 600, "fps": 10.0}


def evidence_frame(t, *cues):
    label = "-".join(cues) or "climb"
    return {"i": int(round(t * 10)), "t": t, "path": f"work/review/{label}-{t:.1f}.png",
            "sha256": "b" * 64, "cues": list(cues)}


def review(status="approved", note="reviewed against the cited evidence"):
    return {"status": status, "reviewer": "agent:test",
            "reviewed_at": "2026-12-20T00:00:00Z", "note": note}


class PhaseCandidates(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.out = self.tmp / "phases.json"

    def write(self, name, document):
        path = self.tmp / name
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    def evidence(self, frames, duration=4.0):
        return self.write("evidence.json", {"schema": "climbing_phase_evidence_v1",
                                            "media": media(duration), "frames": frames})

    def reviews(self, candidates, selected="climb_002"):
        return self.write("reviews.json", {
            "intervals": {item["id"]: review() for item in candidates["intervals"]},
            "reference": {"interval_id": selected, "agent_review": review("approved", "唯一参考攀爬遍")},
        })

    def phases(self, biomech, contacts, evidence, reviews=None, out=None):
        out = out or self.out
        argv = ["phases", biomech, contacts, "-o", out, "--evidence", evidence]
        if reviews is not None:
            argv += ["--reviews", reviews]
        code, text = run_cli(argv)
        document = json.loads(out.read_text(encoding="utf-8")) if out.exists() else None
        return code, text, document

    def test_multiple_attempts_select_one_reviewed_reference_and_replay(self):
        loaded_a = {"lh": (110, 110, 0.0, 1)}
        loaded_b = {"lf": (210, 310, 0.0, 1)}
        spec = [None] * 10 + [(loaded_a, True)] * 6 + [None] * 9 + \
               [(loaded_a, True)] * 4 + [(loaded_a | loaded_b, True)] * 4 + [None] * 7
        holds, contacts = write_climb(self.tmp, spec=spec, **COLOURED)
        biomech = self.tmp / "biomech.json"
        bio = json.loads(biomech.read_text(encoding="utf-8"))
        for frame in bio["frames"]:
            frame["com"] = [200.0, 300.0 - frame["i"]]
        biomech.write_text(json.dumps(bio), encoding="utf-8")
        evidence = self.evidence([
            evidence_frame(0.0, "readline"), evidence_frame(1.0), evidence_frame(2.0, "off_wall"),
            evidence_frame(2.5), evidence_frame(3.3, "terminal_descent"),
        ])

        code, text, candidates = self.phases(biomech, contacts, evidence)
        self.assertEqual(code, 0, text)
        self.assertEqual([item["id"] for item in candidates["intervals"] if item["kind"] == "climbing"],
                         ["climb_001", "climb_002"])
        self.assertNotIn("reference", candidates)

        reviews = self.reviews(candidates)
        code, text, document = self.phases(biomech, contacts, evidence, reviews)
        self.assertEqual(code, 0, text)
        self.assertEqual(document["reference"]["interval_id"], "climb_002")
        self.assertEqual(document["reference"]["agent_review"]["status"], "approved")
        self.assertIn("valid_hold_count=2>1", document["reference"]["reason"])
        ranking = {item["interval_id"]: item for item in document["reference"]["ranking"]}
        self.assertEqual(ranking["climb_001"]["valid_hold_count"], 1)
        self.assertEqual(ranking["climb_002"]["valid_hold_count"], 2)
        self.assertEqual([item["outcome_score"] for item in document["reference"]["ranking"]], [0, 0])
        self.assertEqual(len([item for item in document["intervals"]
                              if item["kind"] == "climbing" and item["agent_review"]["status"] == "approved"]), 2)

        replay = self.tmp / "replay.json"
        code, text, repeated = self.phases(biomech, contacts, evidence, reviews, replay)
        self.assertEqual(code, 0, text)
        self.assertEqual(repeated, document)

    def test_reveal_and_check_consume_only_the_reference_pass(self):
        first = {"lh": (110, 110, 0.0, 1)}
        second = {"lf": (210, 310, 0.0, 1)}
        spec = [None] * 10 + [(first, True)] * 6 + [None] * 9 + \
               [(second, True)] * 7 + [None] * 8
        holds, contacts = write_climb(self.tmp, spec=spec, **COLOURED)
        biomech = self.tmp / "biomech.json"
        bio = json.loads(biomech.read_text(encoding="utf-8"))
        for frame in bio["frames"]:
            frame["com"] = [200.0, 300.0 - (frame["i"] if frame["i"] < 20 else 2 * frame["i"])]
        biomech.write_text(json.dumps(bio), encoding="utf-8")
        evidence = self.evidence([
            evidence_frame(0.0, "readline"), evidence_frame(1.0), evidence_frame(2.0, "off_wall"),
            evidence_frame(2.5), evidence_frame(3.1, "top"), evidence_frame(3.3, "terminal_descent"),
            evidence_frame(3.5, "landing"),
        ])
        code, text, candidates = self.phases(biomech, contacts, evidence)
        self.assertEqual(code, 0, text)
        code, text, phase_doc = self.phases(biomech, contacts, evidence, self.reviews(candidates))
        self.assertEqual(code, 0, text)

        reveal = self.tmp / "reveal.json"
        code, text = run_cli(["reveal", holds, contacts, "-o", reveal, "--color", "all",
                              "--phases", self.out])
        self.assertEqual(code, 0, text)
        document = json.loads(reveal.read_text(encoding="utf-8"))
        self.assertEqual(document["reveal_hold_ids"], [2])
        self.assertEqual([event["phase_id"] for event in document["events"]], ["climb_002"])
        self.assertEqual(document["phase_scope"]["interval_ids"], ["climb_002"])
        self.assertEqual(document["reference"], phase_doc["reference"])
        code, text = run_cli(["check", "reveal", reveal, "--holds", holds, "--contacts", contacts,
                              "--phases", self.out])
        self.assertEqual(code, 0, text)

    def test_reference_ranking_excludes_discrete_and_bridge_records(self):
        discrete = {"lh": (110, 110, 0.0, 1)}
        bridged = {"lf": (210, 310, 0.0, 1)}
        sustained = {"rf": (200, 560, 0.0, 1)}
        spec = [None] * 40
        for index in (10, 12, 14, 16):
            spec[index] = (discrete, True)
        for index in (11, 13, 15, 17):
            spec[index] = (bridged, True)
        for index in (25, 26, 27, 28):
            spec[index] = (sustained, True)
        holds, contacts = write_climb(self.tmp, spec=spec, **COLOURED)
        lines = contacts.read_text(encoding="utf-8").splitlines()
        for index in (11, 13, 15, 17):
            frame = json.loads(lines[index + 1])
            frame["lf"]["reason"] = "bridge"
            lines[index + 1] = json.dumps(frame)
        contacts.write_text("\n".join(lines) + "\n", encoding="utf-8")
        biomech = self.tmp / "biomech.json"
        bio = json.loads(biomech.read_text(encoding="utf-8"))
        for frame in bio["frames"]:
            local_i = frame["i"] if frame["i"] < 20 else frame["i"] - 15
            frame["com"] = [200.0, 300.0 - local_i]
        biomech.write_text(json.dumps(bio), encoding="utf-8")
        evidence = self.evidence([
            evidence_frame(0.0, "readline"), evidence_frame(1.0), evidence_frame(2.0, "off_wall"),
            evidence_frame(2.5), evidence_frame(3.3, "terminal_descent"),
        ])
        code, text, candidates = self.phases(biomech, contacts, evidence)
        self.assertEqual(code, 0, text)

        code, text, document = self.phases(biomech, contacts, evidence, self.reviews(candidates))

        self.assertEqual(code, 0, text)
        self.assertEqual(document["reference"]["interval_id"], "climb_002")
        ranking = {item["interval_id"]: item for item in document["reference"]["ranking"]}
        self.assertEqual(ranking["climb_001"]["valid_hold_count"], 0)
        self.assertEqual(ranking["climb_002"]["valid_hold_count"], 1)
        self.assertIn("no_valid_integer_hold", ranking["climb_001"]["reasons"])

    def test_terminal_descent_is_excluded_even_when_contacts_and_climbing_flag_continue(self):
        start = {"lh": (110, 110, 0.0, 1)}
        descent = {"rh": (210, 310, 0.0, 1)}
        spec = [None] * 10 + [(start, True)] * 6 + [(descent, True)] * 6 + [None] * 18
        holds, contacts = write_climb(self.tmp, spec=spec, **COLOURED)
        biomech = self.tmp / "biomech.json"
        bio = json.loads(biomech.read_text(encoding="utf-8"))
        for frame in bio["frames"]:
            frame["com"] = [200.0, 200.0 + max(0, frame["i"] - 15) * 20]
        biomech.write_text(json.dumps(bio), encoding="utf-8")
        evidence = self.evidence([
            evidence_frame(0.0, "readline"), evidence_frame(1.0), evidence_frame(1.5, "top"),
            evidence_frame(1.6, "terminal_descent"), evidence_frame(2.2, "landing"),
        ])

        code, text, candidates = self.phases(biomech, contacts, evidence)
        self.assertEqual(code, 0, text)
        climbing = [item for item in candidates["intervals"] if item["kind"] == "climbing"]
        self.assertEqual([(item["id"], item["t0"], item["t1"]) for item in climbing], [("climb_001", 1.0, 1.6)])
        terminal = [item for item in candidates["intervals"] if item["kind"] == "terminal_descent"]
        self.assertEqual([(item["t0"], item["t1"]) for item in terminal], [(1.6, 2.2)])

    def test_supported_start_is_kept_while_the_other_foot_is_on_the_mat(self):
        start = {"lh": (110, 110, 0.0, 1), "lf": (350.0, 590.0, 0.0, 1)}
        spec = [None] + [(start, False)] * 5 + [(start, True)] * 4 + [None] * 30
        holds, contacts = write_climb(self.tmp, spec=spec, **COLOURED)
        biomech = self.tmp / "biomech.json"
        bio = json.loads(biomech.read_text(encoding="utf-8"))
        for frame in bio["frames"]:
            frame["com"] = [200.0, 300.0 - frame["i"]]
        biomech.write_text(json.dumps(bio), encoding="utf-8")
        evidence = self.evidence([
            evidence_frame(0.0, "readline"), evidence_frame(0.1, "weight_start"),
            evidence_frame(1.0, "terminal_descent"), evidence_frame(1.2, "landing"),
        ])
        code, text, candidates = self.phases(biomech, contacts, evidence)
        self.assertEqual(code, 0, text)
        climb = next(item for item in candidates["intervals"] if item["kind"] == "climbing")
        self.assertEqual((climb["t0"], climb["t1"]), (0.1, 1.0))
        code, text, document = self.phases(biomech, contacts, evidence,
                                           self.reviews(candidates, selected="climb_001"))
        self.assertEqual(code, 0, text)
        self.assertEqual(document["reference"]["interval_id"], "climb_001")
        self.assertEqual(document["reference"]["ranking"][0]["valid_hold_count"], 1)

        reveal = self.tmp / "reveal.json"
        code, text = run_cli(["reveal", holds, contacts, "-o", reveal, "--color", "red", "--phases", self.out])
        self.assertEqual(code, 0, text)
        revealed = json.loads(reveal.read_text(encoding="utf-8"))
        self.assertEqual(revealed["reveal_hold_ids"], [1])
        self.assertEqual(revealed["events"][0]["t"], 0.1)

    def test_internal_descent_traverse_and_dyno_do_not_split_or_become_terminal(self):
        start = {"lh": (110, 110, 0.0, 1)}
        finish = {"lf": (210, 310, 0.0, 1)}
        spec = [None] + [(start, True)] * 4 + [({}, False)] * 6 + \
               [(finish, True)] * 4 + [None] * 25
        holds, contacts = write_climb(self.tmp, spec=spec, **COLOURED)
        biomech = self.tmp / "biomech.json"
        bio = json.loads(biomech.read_text(encoding="utf-8"))
        for frame in bio["frames"]:
            # Downwards and sideways inside the attempt, then upwards after the flight.
            frame["com"] = [200.0 + frame["i"] * 3, 220.0 + min(frame["i"], 5) * 10 - max(0, frame["i"] - 10) * 10]
            if 5 <= frame["i"] <= 10:
                frame["n_support"] = 0
                frame["state"] = "no_support"
        biomech.write_text(json.dumps(bio), encoding="utf-8")
        evidence = self.evidence([
            evidence_frame(0.0, "readline"), evidence_frame(0.1), evidence_frame(0.5, "dyno"),
            evidence_frame(1.1), evidence_frame(1.5, "terminal_descent"), evidence_frame(1.7, "landing"),
        ])

        code, text, candidates = self.phases(biomech, contacts, evidence)
        self.assertEqual(code, 0, text)
        climbing = [item for item in candidates["intervals"] if item["kind"] == "climbing"]
        self.assertEqual([(item["t0"], item["t1"]) for item in climbing], [(0.1, 1.5)])
        self.assertFalse(any(item["kind"] == "terminal_descent" and item["t0"] < 1.5
                             for item in candidates["intervals"]))
        self.assertIn("dyno", climbing[0]["evidence_frames"][1]["cues"])

    def test_flag_gap_without_observed_departure_does_not_create_another_attempt(self):
        loaded = {"lh": (110, 110, 0.0, 1)}
        spec = [None] * 5 + [(loaded, True)] * 5 + [(loaded, False)] * 15 + \
               [(loaded, True)] * 5 + [None] * 10
        holds, contacts = write_climb(self.tmp, spec=spec, **COLOURED)
        biomech = self.tmp / "biomech.json"
        bio = json.loads(biomech.read_text(encoding="utf-8"))
        for frame in bio["frames"]:
            frame["com"] = [200.0, 300.0 - frame["i"]]
        biomech.write_text(json.dumps(bio), encoding="utf-8")
        evidence = self.evidence([
            evidence_frame(0.0, "readline"), evidence_frame(0.6), evidence_frame(1.8),
            evidence_frame(3.0), evidence_frame(3.5, "terminal_descent"),
            evidence_frame(3.7, "landing"),
        ])

        code, text, candidates = self.phases(biomech, contacts, evidence)
        self.assertEqual(code, 0, text)
        climbing = [item for item in candidates["intervals"] if item["kind"] == "climbing"]
        self.assertEqual([(item["id"], item["t0"], item["t1"]) for item in climbing],
                         [("climb_001", 0.5, 3.0)])

    def test_unknown_or_missing_evidence_degrades_without_fabricating_a_reference(self):
        holds, contacts = write_climb(self.tmp, spec=[None] * 40, **COLOURED)
        biomech = self.tmp / "biomech.json"
        evidence = self.evidence([evidence_frame(0.5, "unknown")])
        code, text, document = self.phases(biomech, contacts, evidence)
        self.assertEqual(code, 0, text)
        self.assertEqual([item["kind"] for item in document["intervals"]], ["unknown"])
        self.assertNotIn("reference", document)
        self.assertEqual(document["degradation"]["reason"], "agent_review_required")
        code, text, reviewed = self.phases(biomech, contacts, evidence,
                                           self.reviews(document, selected="climb_001"))
        self.assertEqual(code, 0, text)
        self.assertNotIn("reference", reviewed)
        self.assertEqual(reviewed["degradation"]["reason"], "no_eligible_reference_pass")
        code, text = run_cli(["reveal", holds, contacts, "-o", self.tmp / "reveal.json",
                              "--color", "all", "--phases", self.out])
        self.assertEqual(code, 2, text)

        loaded = {"lh": (110, 110, 0.0, 1)}
        holds, contacts = write_climb(self.tmp, spec=[None] * 10 + [(loaded, True)] * 6 + [None] * 24,
                                      **COLOURED)
        no_evidence = self.evidence([])
        code, text, missing = self.phases(biomech, contacts, no_evidence)
        self.assertEqual(code, 0, text)
        self.assertEqual(missing["intervals"], [])
        self.assertNotIn("reference", missing)
        self.assertEqual(missing["degradation"]["reason"], "missing_climbing_evidence")
        self.assertEqual(missing["candidate_audit"]["missing_evidence_spans"], [[1.0, 1.6]])

    def test_exact_tie_takes_earlier_pass_and_rejects_rule_bypass(self):
        loaded = {"lh": (110, 110, 0.0, 1)}
        spec = [None] * 10 + [(loaded, True)] * 6 + [None] * 9 + \
               [(loaded, True)] * 6 + [None] * 9
        holds, contacts = write_climb(self.tmp, spec=spec, **COLOURED)
        biomech = self.tmp / "biomech.json"
        bio = json.loads(biomech.read_text(encoding="utf-8"))
        for frame in bio["frames"]:
            local_i = frame["i"] if frame["i"] < 20 else frame["i"] - 15
            frame["com"] = [200.0, 300.0 - local_i]
        biomech.write_text(json.dumps(bio), encoding="utf-8")
        evidence = self.evidence([
            evidence_frame(0.0, "readline"), evidence_frame(1.0), evidence_frame(2.0, "off_wall"),
            evidence_frame(2.5), evidence_frame(3.1, "terminal_descent"),
        ])
        code, text, candidates = self.phases(biomech, contacts, evidence)
        self.assertEqual(code, 0, text)
        code, text, document = self.phases(biomech, contacts, evidence,
                                           self.reviews(candidates, selected="climb_001"))
        self.assertEqual(code, 0, text)
        first, second = document["reference"]["ranking"]
        self.assertEqual(first["valid_hold_count"], second["valid_hold_count"])
        self.assertEqual(first["upward_coverage"], second["upward_coverage"])
        self.assertEqual(first["outcome_score"], second["outcome_score"])
        self.assertEqual(document["reference"]["interval_id"], "climb_001")
        self.assertEqual(document["reference"]["rule_order"],
                         ["valid_hold_count", "upward_coverage", "top_then_landing", "earlier_t0"])
        self.assertIn("earlier_t0", document["reference"]["reason"])

        bypass = self.write("bypass.json", {
            "intervals": {item["id"]: review() for item in candidates["intervals"]},
            "reference": {"interval_id": "climb_002", "agent_review": review()},
        })
        wrong_out = self.tmp / "bypass-phases.json"
        code, text, produced = self.phases(biomech, contacts, evidence, bypass, wrong_out)
        self.assertEqual(code, 2, text)
        self.assertIn("expected climb_001", text)
        self.assertIsNone(produced)

    def test_readline_support_is_not_a_climb_and_candidate_intervals_do_not_overlap(self):
        pointing = {"lh": (110, 110, 0.0, 1)}
        spec = [None] + [(pointing, False)] * 5 + [None] * 14 + \
               [(pointing, True)] * 6 + [None] * 14
        holds, contacts = write_climb(self.tmp, spec=spec, **COLOURED)
        biomech = self.tmp / "biomech.json"
        bio = json.loads(biomech.read_text(encoding="utf-8"))
        for frame in bio["frames"]:
            frame["com"] = [200.0, 300.0 - frame["i"]]
        biomech.write_text(json.dumps(bio), encoding="utf-8")
        evidence = self.evidence([
            evidence_frame(0.2, "readline"), evidence_frame(2.0),
            evidence_frame(2.6, "terminal_descent"), evidence_frame(2.8, "landing"),
        ])

        code, text, document = self.phases(biomech, contacts, evidence)
        self.assertEqual(code, 0, text)
        climbing = [item for item in document["intervals"] if item["kind"] == "climbing"]
        self.assertEqual([(item["t0"], item["t1"]) for item in climbing], [(2.0, 2.6)])
        self.assertEqual([item["kind"] for item in document["intervals"] if item["t0"] < 2.0], ["readline"])
        ordered = sorted(document["intervals"], key=lambda item: (item["t0"], item["t1"], item["id"]))
        for previous, current in zip(ordered, ordered[1:]):
            self.assertGreaterEqual(current["t0"], previous["t1"],
                                    f"overlap: {previous['id']} / {current['id']}")

    def test_upward_coverage_precedes_top_and_landing_evidence(self):
        loaded = {"lh": (110, 110, 0.0, 1)}
        spec = [None] * 10 + [(loaded, True)] * 6 + [None] * 9 + \
               [(loaded, True)] * 6 + [None] * 9
        holds, contacts = write_climb(self.tmp, spec=spec, **COLOURED)
        biomech = self.tmp / "biomech.json"
        bio = json.loads(biomech.read_text(encoding="utf-8"))
        for frame in bio["frames"]:
            # Both passes touch one hold; the first has outcome evidence, the second climbs higher.
            local_i = frame["i"] if frame["i"] < 20 else 2 * (frame["i"] - 15)
            frame["com"] = [200.0, 300.0 - local_i]
        biomech.write_text(json.dumps(bio), encoding="utf-8")
        evidence = self.evidence([
            evidence_frame(0.0, "readline"), evidence_frame(1.0), evidence_frame(1.5, "top"),
            evidence_frame(1.8, "landing"), evidence_frame(2.0, "off_wall"), evidence_frame(2.5),
            evidence_frame(3.1, "terminal_descent"),
        ])
        code, text, candidates = self.phases(biomech, contacts, evidence)
        self.assertEqual(code, 0, text)
        code, text, document = self.phases(biomech, contacts, evidence, self.reviews(candidates))
        self.assertEqual(code, 0, text)
        first, second = document["reference"]["ranking"]
        self.assertEqual(first["valid_hold_count"], second["valid_hold_count"])
        self.assertGreater(second["upward_coverage"], first["upward_coverage"])
        self.assertEqual((first["outcome_score"], second["outcome_score"]), (3, 0))
        self.assertEqual(document["reference"]["interval_id"], "climb_002")

    def test_top_cue_without_descent_observation_does_not_fabricate_terminal_phase(self):
        loaded = {"lh": (110, 110, 0.0, 1)}
        spec = [None] * 10 + [(loaded, True)] * 6 + [None] * 24
        holds, contacts = write_climb(self.tmp, spec=spec, **COLOURED)
        biomech = self.tmp / "biomech.json"
        bio = json.loads(biomech.read_text(encoding="utf-8"))
        for frame in bio["frames"]:
            frame["com"] = [200.0, 200.0]
        biomech.write_text(json.dumps(bio), encoding="utf-8")
        evidence = self.evidence([
            evidence_frame(0.0, "readline"), evidence_frame(1.0),
            evidence_frame(1.7, "top"), evidence_frame(2.0, "landing"),
        ])
        code, text, document = self.phases(biomech, contacts, evidence)
        self.assertEqual(code, 0, text)
        self.assertFalse(any(item["kind"] == "terminal_descent" for item in document["intervals"]))
        self.assertTrue(any(item["kind"] == "off_wall" for item in document["intervals"]))


if __name__ == "__main__":
    unittest.main()
