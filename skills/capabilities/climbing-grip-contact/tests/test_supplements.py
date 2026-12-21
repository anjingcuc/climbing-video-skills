"""GRIP supplement candidates and reviews through the public run.py CLI."""
from __future__ import annotations

import json
import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import (B_FPS, B_HEIGHT, B_WIDTH, COLOURED, SKILL, biomech, calls, holds_doc, make_stub_grip,
                     motion_doc, shift_x, write_ledger, write_motion)


RUN = SKILL / "scripts" / "run.py"


def cli(*args):
    proc = subprocess.run([sys.executable, "-B", str(RUN), *(str(a) for a in args)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    return proc.returncode, proc.stdout + proc.stderr


def media(duration):
    return {"path": "assets/route.mp4", "sha256": "a" * 64, "duration": duration,
            "width": B_WIDTH, "height": B_HEIGHT, "fps": B_FPS}


def climbing_phases(duration):
    return {"schema": "climbing_climb_phases_v1", "media": media(duration),
            "intervals": [{
                "id": "climb", "kind": "climbing", "t0": 0.0, "t1": duration,
                "source": "reviewed-evidence-frames",
                "evidence_frames": [{"i": 0, "t": 0.0, "path": "work/review/climb.png", "sha256": "b" * 64}],
                "agent_review": {"status": "approved", "reviewer": "agent:test",
                                 "reviewed_at": "2026-12-20T00:00:00Z", "note": "reviewed reference climb"},
            }]}


def interval(interval_id, kind, t0, t1):
    return {"id": interval_id, "kind": kind, "t0": t0, "t1": t1,
            "source": "reviewed-evidence-frames",
            "evidence_frames": [{"i": int(round(t0 * B_FPS)), "t": t0,
                                 "path": f"work/review/{interval_id}.png", "sha256": "b" * 64}],
            "agent_review": {"status": "approved", "reviewer": "agent:test",
                             "reviewed_at": "2026-12-20T00:00:00Z", "note": "reviewed interval"}}


def session_payload(holds, image, session):
    """GRIP-shaped state/stdout for the public editor seam; no real detector runs."""
    state_holds = []
    for hold in holds["holds"]:
        x0, y0, x1, y1 = [int(v) for v in hold["bbox"]]
        own = [y * B_WIDTH + x for y in range(y0, y1) for x in range(x0, x1)] if hold["id"] == 5 else []
        state_holds.append({"id": hold["id"], "label": hold["id"], "own_pixels": own,
                            "area": int(hold["area"]), "bbox": [x0, y0, x1, y1],
                            "centroid": [hold["x"] - 0.5, hold["y"] - 0.5],
                            "hue": 20.0, "ab": [36.5, 13.3], "sat": 0.5, "val": 0.8, "purity": 1.0,
                            "kind": hold["kind"], "cluster": hold["cluster"], "lasso": False})
    state = {"image": str(image), "fw": B_WIDTH, "fh": B_HEIGHT, "aw": B_WIDTH, "ah": B_HEIGHT,
             "wall_v": 0.5, "wall_s": 0.05, "timing_ms": 1.0,
             "params": {"analysis_max_dim": 3200, "wall_k": 5.5}, "selected": None, "excluded": [],
             "holds": state_holds,
             "clusters": [{"id": c["id"], "kind": c["kind"]} for c in holds["clusters"]]}
    summary = {"clusters": [{"id": c["id"], "name": c["name"], "rgb": c["rgb"], "area_frac": c["area_frac"]}
                            for c in holds["clusters"]],
               "excluded": [], "holds": [], "image": str(image), "selected": None, "session": str(session),
               "size": {"analysis": [B_WIDTH, B_HEIGHT], "full": [B_WIDTH, B_HEIGHT]}, "timing_ms": 1.0}
    return state, summary


class SupplementCandidates(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.holds = self.write("holds.json", holds_doc(**COLOURED))

    def write(self, name, document):
        path = self.tmp / name
        path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        return path

    def inputs(self, spec, phase_doc=None, low_confidence=()):
        bio = biomech(spec)
        biomech_path = self.write("biomech.json", bio)
        ledger = write_ledger(self.tmp, bio)
        if low_confidence:
            keypoint = {"lh": 9, "rh": 10, "lf": 15, "rf": 16}
            records = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines()]
            for i, limb in low_confidence:
                records[i + 1]["people"][0]["kpts"][keypoint[limb]][2] = 0.1
            ledger.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
        contacts = self.tmp / "contacts.jsonl"
        code, text = cli("contacts", self.holds, biomech_path, "-o", contacts, "--ledger", ledger)
        self.assertEqual(code, 0, text)
        phases = self.write("phases.json", phase_doc or climbing_phases(len(spec) / B_FPS))
        evidence = self.write("evidence.json", {
            "schema": "climbing_phase_evidence_v1", "media": media(len(spec) / B_FPS),
            "frames": [{"i": i, "t": i / B_FPS, "path": f"work/review/frame-{i}.png",
                        "sha256": f"{i:064x}", "cues": []} for i in range(len(spec))],
        })
        return biomech_path, contacts, phases, evidence

    def test_stable_unmatched_hand_becomes_an_evidenced_candidate_without_changing_contacts(self):
        # The left wrist is visible and motionless at (300, 200), far from every GRIP hold.
        bio, contacts, phases, evidence = self.inputs([{"lh": (300, 200, 0.0)}] * 4)
        before = contacts.read_bytes()
        out = self.tmp / "supplement_candidates.json"

        code, text = cli("supplements", "candidates", self.holds, bio, contacts,
                         "--phases", phases, "--evidence", evidence, "-o", out)

        self.assertEqual(code, 0, text)
        document = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(document["schema"], "climbing_supplement_candidates_v1")
        candidate = next(c for c in document["candidates"]
                         if c["kind"] == "missing_hold" and c["limb"] == "lh")
        self.assertEqual(candidate["phase_id"], "climb")
        self.assertEqual(candidate["frame_indices"], [0, 1, 2, 3])
        self.assertEqual(candidate["observed_tip"], [300.0, 200.0])
        self.assertIsNone(candidate["confirmed_center"])
        self.assertEqual(candidate["review_status"], "pending")
        self.assertEqual([f["i"] for f in candidate["evidence_frames"]], [0, 1, 2, 3])
        self.assertTrue(all(row["contact"]["status"] == "off" for row in candidate["evidence"]))
        self.assertEqual(contacts.read_bytes(), before)

    def test_motion_compensated_contacts_emit_reference_frame_tip_evidence(self):
        _, contacts, phases, evidence = self.inputs([{"lh": (280, 200, 0.0)}] * 4)
        motion = write_motion(self.tmp, motion_doc([(i, shift_x(20)) for i in range(4)], 4))
        code, text = cli("contacts", self.holds, self.tmp / "biomech.json", "-o", contacts,
                         "--ledger", self.tmp / "pose.jsonl", "--motion", motion)
        self.assertEqual(code, 0, text)
        out = self.tmp / "supplement_candidates.json"

        code, text = cli("supplements", "candidates", self.holds, self.tmp / "biomech.json", contacts,
                         "--phases", phases, "--evidence", evidence, "-o", out)

        self.assertEqual(code, 0, text)
        candidate = next(c for c in json.loads(out.read_text(encoding="utf-8"))["candidates"]
                         if c["kind"] == "missing_hold")
        self.assertEqual(candidate["observed_tip"], [300.0, 200.0])
        self.assertTrue(all(row["xy"] == [300.0, 200.0] for row in candidate["evidence"]))

    def test_stable_unmatched_foot_is_a_candidate_only_inside_the_reference_climb(self):
        spec = [{"lf": (300, 200, 0.0)}] * 10
        phase_doc = {"schema": "climbing_climb_phases_v1", "media": media(1.0),
                     "intervals": [interval("climb", "climbing", 0.0, 0.5),
                                   interval("down", "terminal_descent", 0.5, 1.0)]}
        _, contacts, phases, evidence = self.inputs(spec, phase_doc)
        out = self.tmp / "supplement_candidates.json"

        code, text = cli("supplements", "candidates", self.holds, self.tmp / "biomech.json", contacts,
                         "--phases", phases, "--evidence", evidence, "-o", out)

        self.assertEqual(code, 0, text)
        document = json.loads(out.read_text(encoding="utf-8"))
        candidate = next(c for c in document["candidates"] if c["limb"] == "lf")
        self.assertEqual(candidate["kind"], "missing_hold")
        self.assertEqual(candidate["frame_indices"], [0, 1, 2, 3, 4])
        self.assertTrue(all(row["contact"]["reason"] == "dwell" for row in candidate["evidence"]))
        contact_frames = [json.loads(line) for line in contacts.read_text(encoding="utf-8").splitlines()[1:]]
        self.assertEqual([f["lf"]["reason"] for f in contact_frames], ["dwell"] * 10)

    def test_contact_seen_only_during_terminal_descent_has_no_supplement_candidate(self):
        spec = [{"lh": (110, 110, 0.0)}] * 4 + [{"lh": (300, 200, 0.0)}] * 4
        phase_doc = {"schema": "climbing_climb_phases_v1", "media": media(0.8),
                     "intervals": [interval("climb", "climbing", 0.0, 0.4),
                                   interval("down", "terminal_descent", 0.4, 0.8)]}
        _, contacts, phases, evidence = self.inputs(spec, phase_doc)
        out = self.tmp / "supplement_candidates.json"

        code, text = cli("supplements", "candidates", self.holds, self.tmp / "biomech.json", contacts,
                         "--phases", phases, "--evidence", evidence, "-o", out)

        self.assertEqual(code, 0, text)
        candidates = json.loads(out.read_text(encoding="utf-8"))["candidates"]
        self.assertEqual([(c["kind"], c["matched_hold_id"], c["frame_indices"]) for c in candidates],
                         [("route_contact", 1, [0, 1, 2, 3])])
        self.assertFalse(any(i >= 4 for c in candidates for i in c["frame_indices"]))

    def test_keypoint_unknown_is_not_promoted_to_a_candidate_or_on(self):
        _, contacts, phases, evidence = self.inputs([{"lh": (300, 200, 0.0)}] * 4,
                                                    low_confidence=[(i, "lh") for i in range(4)])
        out = self.tmp / "supplement_candidates.json"
        code, text = cli("supplements", "candidates", self.holds, self.tmp / "biomech.json", contacts,
                         "--phases", phases, "--evidence", evidence, "-o", out)

        self.assertEqual(code, 0, text)
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["candidates"], [])
        contact_frames = [json.loads(line) for line in contacts.read_text(encoding="utf-8").splitlines()[1:]]
        self.assertEqual([f["lh"]["status"] for f in contact_frames], ["unknown"] * 4)

    def test_contour_gap_is_a_suspicious_candidate_but_stays_unknown(self):
        holds = holds_doc([(1, [100, 100, 150, 150])], **COLOURED)
        holds["holds"][0].update(contours=[[[100, 100], [102, 100], [102, 102], [100, 102]]],
                                 outline_source="pixels")
        self.holds = self.write("holds.json", holds)
        _, contacts, phases, evidence = self.inputs([{"lh": (130, 130, 0.0)}] * 4)
        before = contacts.read_bytes()
        out = self.tmp / "supplement_candidates.json"

        code, text = cli("supplements", "candidates", self.holds, self.tmp / "biomech.json", contacts,
                         "--phases", phases, "--evidence", evidence, "-o", out)

        self.assertEqual(code, 0, text)
        candidates = json.loads(out.read_text(encoding="utf-8"))["candidates"]
        candidate = next(c for c in candidates if c["kind"] == "suspicious_contact")
        self.assertEqual(candidate["frame_indices"], [0, 1, 2, 3])
        self.assertTrue(all(row["contact"]["reason"] == "contour_gap" for row in candidate["evidence"]))
        self.assertTrue(all(row["contact"]["status"] == "unknown" for row in candidate["evidence"]))
        self.assertEqual(contacts.read_bytes(), before)

    def test_latched_contact_beyond_normal_reach_is_a_neighbour_mismatch_candidate(self):
        # A's box ends at y=120. A supported wrist at y=140 is 20 px away: the
        # 30 px hanging-hand latch says on, but the normal 18 px reach does not.
        _, contacts, phases, evidence = self.inputs([{"lh": (110, 140, 0.0, True)}] * 4)
        out = self.tmp / "supplement_candidates.json"

        code, text = cli("supplements", "candidates", self.holds, self.tmp / "biomech.json", contacts,
                         "--phases", phases, "--evidence", evidence, "-o", out)

        self.assertEqual(code, 0, text)
        candidates = json.loads(out.read_text(encoding="utf-8"))["candidates"]
        candidate = next(c for c in candidates if c["kind"] == "neighbor_mismatch")
        self.assertEqual(candidate["matched_hold_id"], 1)
        self.assertEqual(candidate["frame_indices"], [0, 1, 2, 3])
        self.assertEqual(candidate["observed_tip"], [110.0, 140.0])
        frames = [json.loads(line) for line in contacts.read_text(encoding="utf-8").splitlines()[1:]]
        self.assertEqual([(f["lh"]["status"], f["lh"]["hold_id"]) for f in frames], [("on", 1)] * 4)

    def test_new_route_in_candidate_without_a_confirmed_center_is_rejected(self):
        _, contacts, phases, evidence = self.inputs([{"lh": (300, 200, 0.0)}] * 4)
        candidates_path = self.tmp / "candidates.json"
        code, text = cli("supplements", "candidates", self.holds, self.tmp / "biomech.json", contacts,
                         "--phases", phases, "--evidence", evidence, "-o", candidates_path)
        self.assertEqual(code, 0, text)
        candidates = json.loads(candidates_path.read_text(encoding="utf-8"))
        candidate = next(c for c in candidates["candidates"] if c["kind"] == "missing_hold")
        reviews = self.write("reviews.json", {
            "schema": "climbing_supplement_reviews_v1", "media": candidates["media"],
            "identity": {"candidates_sha256": hashlib.sha256(candidates_path.read_bytes()).hexdigest()},
            "reviews": [{"candidate_id": candidate["candidate_id"], "route": "in", "hold_id": None,
                         "center": None, "bbox": [290, 190, 310, 210],
                         "evidence_frames": candidate["evidence_frames"],
                         "agent_review": {"status": "approved", "reviewer": "agent:test",
                                          "reviewed_at": "2026-12-20T00:00:00Z", "note": "no independent centre"}},
            ],
        })
        out_holds, report = self.tmp / "supplemented_holds.json", self.tmp / "supplement_apply.json"

        code, text = cli("supplements", "apply", candidates_path, "--reviews", reviews,
                         "--out-holds", out_holds, "-o", report, "--grip-cli", "unused")

        self.assertEqual(code, 2, text)
        self.assertIn("confirmed center", text)
        self.assertFalse(out_holds.exists())
        self.assertFalse(report.exists())

    def test_approved_missing_hand_is_added_by_grip_and_reused_by_rerun_contacts(self):
        original = holds_doc(**COLOURED)
        image = self.tmp / "frame.png"
        image.write_bytes(b"synthetic wall")
        session = self.tmp / "grip_session"
        session.mkdir()
        original["source"].update(image=str(image), session=str(session),
                                  image_sha256=hashlib.sha256(image.read_bytes()).hexdigest())
        self.holds = self.write("holds.json", original)
        supplemented = holds_doc(entries=[(1, [100, 100, 120, 120]), (2, [200, 300, 220, 320]),
                                          (3, [300, 100, 302, 102], False), (4, [190, 550, 210, 570]),
                                          (5, [280, 180, 320, 220])],
                                 clusters=COLOURED["clusters"], of={**COLOURED["of"], 5: 1})
        supplemented["clusters"][1]["n_holds"] = 3
        supplemented["source"].update(image=str(image), session=str(session),
                                      image_sha256=original["source"]["image_sha256"])
        state, summary = session_payload(supplemented, image, session)
        grip = make_stub_grip(self.tmp / "stub", state, summary)
        initial_state, _ = session_payload(original, image, session)
        (session / "state.json").write_text(json.dumps(initial_state), encoding="utf-8")
        (session / "climbing-holds.source.json").write_text(json.dumps({
            "image": str(image), "image_sha256": original["source"]["image_sha256"], "max_dim": 3200,
        }), encoding="utf-8")
        _, contacts, phases, evidence = self.inputs([{"lh": (300, 200, 0.0)}] * 4)
        candidates_path = self.tmp / "candidates.json"
        code, text = cli("supplements", "candidates", self.holds, self.tmp / "biomech.json", contacts,
                         "--phases", phases, "--evidence", evidence, "-o", candidates_path)
        self.assertEqual(code, 0, text)
        candidate_doc = json.loads(candidates_path.read_text(encoding="utf-8"))
        candidate = next(c for c in candidate_doc["candidates"] if c["kind"] == "missing_hold")
        reviews = self.write("reviews.json", {
            "schema": "climbing_supplement_reviews_v1", "media": candidate_doc["media"],
            "identity": {"candidates_sha256": hashlib.sha256(candidates_path.read_bytes()).hexdigest()},
            "reviews": [{"candidate_id": candidate["candidate_id"], "route": "in", "hold_id": None,
                         "center": [300.0, 200.0], "bbox": [280.0, 180.0, 320.0, 220.0],
                         "evidence_frames": candidate["evidence_frames"],
                         "agent_review": {"status": "approved", "reviewer": "agent:test",
                                          "reviewed_at": "2026-12-20T00:00:00Z", "note": "centred on visible hand hold"}},
            ],
        })
        out_holds, report_path = self.tmp / "supplemented_holds.json", self.tmp / "supplement_apply.json"

        code, text = cli("supplements", "apply", candidates_path, "--reviews", reviews,
                         "--out-holds", out_holds, "-o", report_path, "--grip-cli", grip)

        self.assertEqual(code, 0, text)
        self.assertTrue(any(call[0] == "edit" and "--add" in call for call in calls(session)), calls(session))
        new_holds = json.loads(out_holds.read_text(encoding="utf-8"))
        self.assertIn(5, [hold["id"] for hold in new_holds["holds"]])
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(report["schema"], "climbing_supplement_apply_v1")
        self.assertEqual(report["decisions"][0]["hold_id"], 5)
        self.assertEqual(report["decisions"][0]["hold_source"], "grip_edit_add")
        self.assertEqual(report["decisions"][0]["geometry_type"], "pixels")
        self.assertEqual(report["decisions"][0]["agent_review"]["reviewer"], "agent:test")
        self.assertEqual(report["decisions"][0]["evidence_frames"], candidate["evidence_frames"])

        rerun = self.tmp / "contacts_supplemented.jsonl"
        code, text = cli("contacts", out_holds, self.tmp / "biomech.json", "-o", rerun,
                         "--ledger", self.tmp / "pose.jsonl")
        self.assertEqual(code, 0, text)
        frames = [json.loads(line) for line in rerun.read_text(encoding="utf-8").splitlines()[1:]]
        self.assertEqual([(f["lh"]["status"], f["lh"]["hold_id"]) for f in frames], [("on", 5)] * 4)

        reveal_path = self.tmp / "reveal.json"
        code, text = cli("reveal", out_holds, rerun, "-o", reveal_path, "--phases", phases,
                         "--color", "red", "--supplements", report_path)
        self.assertEqual(code, 0, text)
        reveal = json.loads(reveal_path.read_text(encoding="utf-8"))
        self.assertEqual(reveal["reveal_hold_ids"], [5])
        self.assertEqual([{key: reveal["events"][0][key] for key in
                           ("order", "hold_id", "t", "confirmed_t", "contact_source", "hold_source", "geometry_type")}],
                         [{"order": 1, "hold_id": 5, "t": 0.0, "confirmed_t": 0.3,
                           "contact_source": "agent_review", "hold_source": "grip_edit_add",
                           "geometry_type": "pixels"}])
        self.assertEqual(reveal["identity"]["supplements_sha256"], hashlib.sha256(report_path.read_bytes()).hexdigest())
        code, text = cli("check", "reveal", reveal_path, "--holds", out_holds, "--contacts", rerun,
                         "--phases", phases, "--supplements", report_path)
        self.assertEqual(code, 0, text)
        code, text = cli("check", "reveal", reveal_path, "--holds", out_holds, "--contacts", rerun,
                         "--phases", phases)
        self.assertEqual(code, 2, text)
        self.assertIn("--supplements", text)

        report["decisions"][0]["agent_review"]["note"] = "tampered after review"
        self.write("supplement_apply.json", report)
        code, text = cli("reveal", out_holds, rerun, "-o", self.tmp / "tampered_reveal.json",
                         "--phases", phases, "--color", "red", "--supplements", report_path)
        self.assertEqual(code, 2, text)
        self.assertIn("does not match the reviewed decision", text)

        candidates_path.unlink()
        code, text = cli("reveal", out_holds, rerun, "-o", self.tmp / "missing_review_reveal.json",
                         "--phases", phases, "--color", "red", "--supplements", report_path)
        self.assertEqual(code, 2, text)
        self.assertNotIn("Traceback", text)

    def test_new_supplements_can_formally_keep_only_reviewed_region_or_center_geometry(self):
        base_tmp = self.tmp
        for geometry_type in ("region", "center"):
            with self.subTest(geometry_type=geometry_type):
                self.tmp = base_tmp / geometry_type
                self.tmp.mkdir()
                original = holds_doc(**COLOURED)
                image = self.tmp / "frame.png"
                image.write_bytes(b"synthetic wall")
                session = self.tmp / "grip_session"
                session.mkdir()
                original["source"].update(image=str(image), session=str(session),
                                          image_sha256=hashlib.sha256(image.read_bytes()).hexdigest())
                self.holds = self.write("holds.json", original)
                supplemented = holds_doc(entries=[(1, [100, 100, 120, 120]), (2, [200, 300, 220, 320]),
                                                  (3, [300, 100, 302, 102], False), (4, [190, 550, 210, 570]),
                                                  (5, [280, 180, 320, 220])],
                                         clusters=COLOURED["clusters"], of={**COLOURED["of"], 5: 1})
                supplemented["clusters"][1]["n_holds"] = 3
                supplemented["source"].update(image=str(image), session=str(session),
                                              image_sha256=original["source"]["image_sha256"])
                state, summary = session_payload(supplemented, image, session)
                grip = make_stub_grip(self.tmp / "stub", state, summary)
                initial_state, _ = session_payload(original, image, session)
                (session / "state.json").write_text(json.dumps(initial_state), encoding="utf-8")
                (session / "climbing-holds.source.json").write_text(json.dumps({
                    "image": str(image), "image_sha256": original["source"]["image_sha256"], "max_dim": 3200,
                }), encoding="utf-8")
                _, contacts, phases, evidence = self.inputs([{"lh": (300, 200, 0.0)}] * 4)
                candidates_path = self.tmp / "candidates.json"
                code, text = cli("supplements", "candidates", self.holds, self.tmp / "biomech.json", contacts,
                                 "--phases", phases, "--evidence", evidence, "-o", candidates_path)
                self.assertEqual(code, 0, text)
                candidate_doc = json.loads(candidates_path.read_text(encoding="utf-8"))
                candidate = next(c for c in candidate_doc["candidates"] if c["kind"] == "missing_hold")
                review = {"candidate_id": candidate["candidate_id"], "route": "in", "hold_id": None,
                          "center": [300.0, 200.0], "bbox": [280.0, 180.0, 320.0, 220.0],
                          "geometry_type": geometry_type, "evidence_frames": candidate["evidence_frames"],
                          "agent_review": {"status": "approved", "reviewer": "agent:test",
                                            "reviewed_at": "2026-12-20T00:00:00Z",
                                            "note": "confirmed only weak geometry"}}
                if geometry_type == "center":
                    review["center_radius"] = 10.0
                    review["bbox"] = None
                reviews = self.write("reviews.json", {
                    "schema": "climbing_supplement_reviews_v1", "media": candidate_doc["media"],
                    "identity": {"candidates_sha256": hashlib.sha256(candidates_path.read_bytes()).hexdigest()},
                    "reviews": [review],
                })
                out_holds = self.tmp / "supplemented_holds.json"
                report_path = self.tmp / "supplement_apply.json"

                code, text = cli("supplements", "apply", candidates_path, "--reviews", reviews,
                                 "--out-holds", out_holds, "-o", report_path, "--grip-cli", grip)

                self.assertEqual(code, 0, text)
                new_hold = next(h for h in json.loads(out_holds.read_text(encoding="utf-8"))["holds"]
                                if h["id"] == 5)
                self.assertEqual(new_hold["outline_source"], geometry_type)
                self.assertEqual(new_hold["contours"], [])
                decision = json.loads(report_path.read_text(encoding="utf-8"))["decisions"][0]
                self.assertEqual(decision["hold_source"], "grip_edit_add")
                self.assertEqual(decision["geometry_type"], geometry_type)
                if geometry_type == "center":
                    self.assertEqual(new_hold["center_radius"], 10.0)
                    self.assertEqual(new_hold["center_radius_source"], "agent_review")
                    self.assertEqual(decision["center_radius"], 10.0)
                    self.assertEqual(decision["center_radius_source"], "agent_review")
                rerun = self.tmp / "contacts_supplemented.jsonl"
                code, text = cli("contacts", out_holds, self.tmp / "biomech.json", "-o", rerun,
                                 "--ledger", self.tmp / "pose.jsonl")
                self.assertEqual(code, 0, text)
                reveal_path = self.tmp / "reveal.json"
                code, text = cli("reveal", out_holds, rerun, "-o", reveal_path, "--phases", phases,
                                 "--color", "red", "--supplements", report_path)
                self.assertEqual(code, 0, text)
                event = json.loads(reveal_path.read_text(encoding="utf-8"))["events"][0]
                self.assertEqual(event["geometry_type"], geometry_type)
                if geometry_type == "center":
                    self.assertEqual(event["center_radius"], 10.0)
                    self.assertEqual(event["center_radius_source"], "agent_review")
                code, text = cli("check", "reveal", reveal_path, "--holds", out_holds, "--contacts", rerun,
                                 "--phases", phases, "--supplements", report_path)
                self.assertEqual(code, 0, text)

    def test_reviewed_existing_holds_keep_region_and_center_geometry_through_the_formal_loop(self):
        original = holds_doc(**COLOURED)
        original["holds"][0].update(outline_source="center", center_radius=8.0,
                                    center_radius_source="agent_review")
        original["holds"][1]["outline_source"] = "region"
        self.holds = self.write("holds.json", original)
        _, contacts, phases, evidence = self.inputs(
            [{"lh": (110, 110, 0.0)}] * 4 + [{"lh": (210, 310, 0.0)}] * 4)
        before = contacts.read_bytes()
        candidates_path = self.tmp / "candidates.json"
        code, text = cli("supplements", "candidates", self.holds, self.tmp / "biomech.json", contacts,
                         "--phases", phases, "--evidence", evidence, "-o", candidates_path)
        self.assertEqual(code, 0, text)
        candidate_doc = json.loads(candidates_path.read_text(encoding="utf-8"))
        by_hold = {c["matched_hold_id"]: c for c in candidate_doc["candidates"]
                   if c["kind"] == "route_contact"}
        reviews = self.write("reviews.json", {
            "schema": "climbing_supplement_reviews_v1", "media": candidate_doc["media"],
            "identity": {"candidates_sha256": hashlib.sha256(candidates_path.read_bytes()).hexdigest()},
            "reviews": [{
                "candidate_id": by_hold[hold_id]["candidate_id"], "route": "in", "hold_id": hold_id,
                "center": None, "bbox": None, "evidence_frames": by_hold[hold_id]["evidence_frames"],
                "agent_review": {"status": "approved", "reviewer": "agent:test",
                                  "reviewed_at": "2026-12-20T00:00:00Z", "note": "reviewed weak geometry"},
            } for hold_id in (1, 2)],
        })
        out_holds, report_path = self.tmp / "reviewed_holds.json", self.tmp / "supplement_apply.json"

        code, text = cli("supplements", "apply", candidates_path, "--reviews", reviews,
                         "--out-holds", out_holds, "-o", report_path)

        self.assertEqual(code, 0, text)
        self.assertEqual(contacts.read_bytes(), before)
        decisions = {d["hold_id"]: d for d in json.loads(report_path.read_text(encoding="utf-8"))["decisions"]}
        self.assertEqual(decisions[1]["geometry_type"], "center")
        self.assertEqual(decisions[1]["center_radius"], 8.0)
        self.assertEqual(decisions[1]["center_radius_source"], "agent_review")
        self.assertEqual(decisions[2]["geometry_type"], "region")
        reveal_path = self.tmp / "reveal.json"
        code, text = cli("reveal", out_holds, contacts, "-o", reveal_path, "--phases", phases,
                         "--color", "all", "--supplements", report_path)
        self.assertEqual(code, 0, text)
        reveal = json.loads(reveal_path.read_text(encoding="utf-8"))
        self.assertEqual([(e["hold_id"], e["geometry_type"]) for e in reveal["events"]],
                         [(1, "center"), (2, "region")])
        self.assertEqual(reveal["events"][0]["center_radius"], 8.0)
        self.assertEqual(reveal["events"][0]["center_radius_source"], "agent_review")
        code, text = cli("check", "reveal", reveal_path, "--holds", out_holds, "--contacts", contacts,
                         "--phases", phases, "--supplements", report_path)
        self.assertEqual(code, 0, text)

        report = json.loads(report_path.read_text(encoding="utf-8"))
        report["decisions"][0]["center_radius"] = 11.0
        self.write("supplement_apply.json", report)
        code, text = cli("reveal", out_holds, contacts, "-o", self.tmp / "tampered_reveal.json",
                         "--phases", phases, "--color", "all", "--supplements", report_path)
        self.assertEqual(code, 2, text)
        self.assertIn("geometry", text)

    def test_real_contact_can_override_colour_and_explicit_adjacent_line_is_out(self):
        spec = [{"lh": (110, 110, 0.0)}] * 4 + [{"lh": (210, 310, 0.0)}] * 4
        _, contacts, phases, evidence = self.inputs(spec)
        candidates_path = self.tmp / "candidates.json"
        code, text = cli("supplements", "candidates", self.holds, self.tmp / "biomech.json", contacts,
                         "--phases", phases, "--evidence", evidence, "-o", candidates_path)
        self.assertEqual(code, 0, text)
        candidate_doc = json.loads(candidates_path.read_text(encoding="utf-8"))
        by_hold = {c["matched_hold_id"]: c for c in candidate_doc["candidates"] if c["kind"] == "route_contact"}
        self.assertEqual(set(by_hold), {1, 2})

        def review(candidate, route, hold_id, note):
            return {"candidate_id": candidate["candidate_id"], "route": route, "hold_id": hold_id,
                    "center": None, "bbox": None, "evidence_frames": candidate["evidence_frames"],
                    "agent_review": {"status": "approved", "reviewer": "agent:test",
                                     "reviewed_at": "2026-12-20T00:00:00Z", "note": note}}

        reviews = self.write("reviews.json", {
            "schema": "climbing_supplement_reviews_v1", "media": candidate_doc["media"],
            "identity": {"candidates_sha256": hashlib.sha256(candidates_path.read_bytes()).hexdigest()},
            "reviews": [review(by_hold[1], "out", None, "explicit adjacent-line touch"),
                        review(by_hold[2], "in", 2, "real route contact despite black cluster")],
        })
        out_holds, report_path = self.tmp / "reviewed_holds.json", self.tmp / "supplement_apply.json"
        code, text = cli("supplements", "apply", candidates_path, "--reviews", reviews,
                         "--out-holds", out_holds, "-o", report_path)
        self.assertEqual(code, 0, text)

        reveal_path = self.tmp / "reveal.json"
        code, text = cli("reveal", out_holds, contacts, "-o", reveal_path, "--phases", phases,
                         "--color", "red", "--supplements", report_path)
        self.assertEqual(code, 0, text)
        reveal = json.loads(reveal_path.read_text(encoding="utf-8"))
        self.assertEqual(reveal["reveal_hold_ids"], [2])
        self.assertEqual([(e["order"], e["hold_id"], e["t"], e["confirmed_t"], e["contact_source"],
                           e["hold_source"], e["geometry_type"]) for e in reveal["events"]],
                         [(1, 2, 0.4, 0.7, "agent_review", "grip", "bbox")])
        code, text = cli("check", "reveal", reveal_path, "--holds", out_holds, "--contacts", contacts,
                         "--phases", phases, "--supplements", report_path)
        self.assertEqual(code, 0, text)

    def test_short_contact_remapped_to_an_existing_hold_needs_review_on_the_new_id(self):
        _, contacts, phases, evidence = self.inputs([{"lh": (110, 110, 0.0)}] * 3)
        candidates_path = self.tmp / "candidates.json"
        code, text = cli("supplements", "candidates", self.holds, self.tmp / "biomech.json", contacts,
                         "--phases", phases, "--evidence", evidence, "-o", candidates_path)
        self.assertEqual(code, 0, text)
        candidate_doc = json.loads(candidates_path.read_text(encoding="utf-8"))
        candidate = next(c for c in candidate_doc["candidates"] if c["kind"] == "route_contact")
        self.assertEqual(candidate["matched_hold_id"], 1)
        reviews = self.write("reviews.json", {
            "schema": "climbing_supplement_reviews_v1", "media": candidate_doc["media"],
            "identity": {"candidates_sha256": hashlib.sha256(candidates_path.read_bytes()).hexdigest()},
            "reviews": [{"candidate_id": candidate["candidate_id"], "route": "in", "hold_id": 2,
                         "center": None, "bbox": None, "evidence_frames": candidate["evidence_frames"],
                         "agent_review": {"status": "approved", "reviewer": "agent:test",
                                          "reviewed_at": "2026-12-20T00:00:00Z",
                                          "note": "the visible contact is existing hold 2, not neighbour 1"}}],
        })
        out_holds, report_path = self.tmp / "reviewed_holds.json", self.tmp / "supplement_apply.json"
        code, text = cli("supplements", "apply", candidates_path, "--reviews", reviews,
                         "--out-holds", out_holds, "-o", report_path)
        self.assertEqual(code, 0, text)

        initial_path = self.tmp / "initial_reveal.json"
        code, text = cli("reveal", out_holds, contacts, "-o", initial_path, "--phases", phases,
                         "--color", "red", "--supplements", report_path)
        self.assertEqual(code, 0, text)
        initial = json.loads(initial_path.read_text(encoding="utf-8"))
        short = next(c for c in initial["contact_review_candidates"] if c["hold_id"] == 2)
        self.assertEqual(short["frame_indices"], [0, 1, 2])
        self.assertEqual(initial["reveal_hold_ids"], [])
        contact_reviews = self.write("contact_reviews.json", {
            "schema": "climbing_contact_reviews_v1", "media": candidate_doc["media"],
            "identity": {"contacts_sha256": hashlib.sha256(contacts.read_bytes()).hexdigest(),
                         "phases_sha256": hashlib.sha256(phases.read_bytes()).hexdigest()},
            "reviews": [{"candidate_id": short["candidate_id"],
                         "evidence_frames": [{key: frame[key] for key in ("i", "t", "path", "sha256")}
                                             for frame in candidate["evidence_frames"]],
                         "agent_review": {"status": "approved", "reviewer": "agent:test",
                                          "reviewed_at": "2026-12-20T00:00:00Z",
                                          "note": "three visible frames confirm the short contact on hold 2"}}],
        })
        reveal_path = self.tmp / "reveal.json"
        code, text = cli("reveal", out_holds, contacts, "-o", reveal_path, "--phases", phases,
                         "--color", "red", "--supplements", report_path, "--contact-reviews", contact_reviews)
        self.assertEqual(code, 0, text)
        reveal = json.loads(reveal_path.read_text(encoding="utf-8"))
        self.assertEqual(reveal["reveal_hold_ids"], [2])
        self.assertEqual([(e["hold_id"], e["t"], e["confirmed_t"], e["contact_source"], e["hold_source"],
                           e["confirmation"]) for e in reveal["events"]],
                         [(2, 0.0, 0.2, "agent_review", "grip",
                           {"method": "agent_review", "candidate_id": short["candidate_id"]})])
        code, text = cli("check", "reveal", reveal_path, "--holds", out_holds, "--contacts", contacts,
                         "--phases", phases, "--supplements", report_path, "--contact-reviews", contact_reviews)
        self.assertEqual(code, 0, text)


if __name__ == "__main__":
    unittest.main()
