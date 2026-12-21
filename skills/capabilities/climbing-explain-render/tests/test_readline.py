# -*- coding: utf-8 -*-
"""Public-CLI tests for the read-the-route segment renderer."""
import hashlib
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import runpy

import cv2
import jsonschema
import numpy as np
from referencing import Registry, Resource


SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / "scripts" / "readline.py"


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def media_description(path):
    data = path.read_bytes()
    return {
        "path": str(path.resolve()),
        "sha256": hashlib.sha256(data).hexdigest(),
        "duration": 2.0,
        "width": 160,
        "height": 240,
        "fps": 5.0,
    }


def hold(hold_id, x, y):
    return {
        "id": hold_id,
        "cluster": 3,
        "kind": "White",
        "x": x,
        "y": y,
        "bbox": [x - 12.0, y - 12.0, x + 12.0, y + 12.0],
        "area": 576.0,
        "usable": True,
        "color_hex": "#e0e0e0",
        "contours": [],
        "outline_source": "bbox",
    }


class ReadlineCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.video = self.root / "source.mp4"
        writer = cv2.VideoWriter(
            str(self.video), cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (160, 240))
        self.assertTrue(writer.isOpened())
        for _ in range(10):
            frame = np.full((240, 160, 3), 40, dtype=np.uint8)
            cv2.rectangle(frame, (38, 68), (62, 92), (30, 140, 240), -1)
            cv2.rectangle(frame, (98, 148), (122, 172), (40, 220, 40), -1)
            writer.write(frame)
        writer.release()
        self.media_path = self.root / "media.json"
        self.holds_path = self.root / "holds.json"
        self.reveal_path = self.root / "reveal.json"
        write_json(self.media_path, media_description(self.video))
        write_json(self.holds_path, {
            "schema": "climbing_holds_v1",
            "source": {
                "image": "frame.png",
                "image_sha256": "0" * 64,
                "session": "grip_session",
                "size": {"full": [160, 240], "analysis": [160, 240]},
                "params": {"max_dim": 3200, "min_area": 20.0},
                "grip_params": {},
                "selected_cluster": 3,
                "n_excluded": 0,
            },
            "width": 160,
            "height": 240,
            "n_holds": 2,
            "clusters": [{
                "id": 3, "name": "白 white", "kind": "White",
                "rgb": [224, 224, 224], "color_hex": "#e0e0e0",
                "n_holds": 2, "area_frac": 100.0,
            }],
            "holds": [hold(1, 50, 80), hold(2, 110, 160)],
        })
        write_json(self.reveal_path, {
            "schema": "climbing_reveal_v1",
            "selection": {"by": "color", "value": "白"},
            "clusters": [{"id": 3, "name": "白 white", "n_holds": 2}],
            "source": {"holds": "holds.json", "contacts": "contacts.jsonl"},
            "image_size": [160, 240],
            "params": {"min_frames": 1},
            "counts": {"candidates": 2, "contacted": 1, "reveal": 1},
            "reveal_hold_ids": [1],
            "events": [{
                "order": 1, "hold_id": 1, "t": 0.2, "t_end": 0.4,
                "limbs": ["lh"], "n_frames": 1, "x": 50.0, "y": 80.0,
                "bbox": [38.0, 68.0, 62.0, 92.0], "color_hex": "#e0e0e0",
            }],
            "unconfirmed_hold_ids": [2],
            "contacted_other_color": [],
        })
        self.out = self.root / "segments" / "readline" / "final.mp4"

    def tearDown(self):
        self.temp.cleanup()

    def run_cli(self, *extra):
        argv = [
            sys.executable, str(SCRIPT),
            "--holds", str(self.holds_path),
            "--reveal", str(self.reveal_path),
            "--media", str(self.media_path),
            "--out", str(self.out),
            "--end", "2.0",
            *extra,
        ]
        return subprocess.run(argv, capture_output=True, text=True, check=False)

    def use_two_hold_reveal(self):
        reveal = json.loads(self.reveal_path.read_text(encoding="utf-8"))
        first = reveal["events"][0]
        reveal["counts"] = {"candidates": 2, "contacted": 2, "reveal": 2}
        reveal["reveal_hold_ids"] = [1, 2]
        reveal["events"].append({
            "order": 2, "hold_id": 2, "t": 1.2, "t_end": 1.4,
            "limbs": ["rh"], "n_frames": 1, "x": 110.0, "y": 160.0,
            "bbox": [98.0, 148.0, 122.0, 172.0], "color_hex": "#e0e0e0",
        })
        reveal["unconfirmed_hold_ids"] = []
        write_json(self.reveal_path, reveal)
        return first

    def write_display_events(self, events):
        path = self.root / "readline_events.json"
        write_json(path, {"schema": "climbing_readline_events_v1", "events": events})
        return path

    def use_v2_reveal(self):
        self.use_two_hold_reveal()
        media = media_description(self.video)
        contacts = self.root / "contacts.jsonl"
        contacts.write_text(json.dumps({
            "schema": "climbing_contacts_v1", "width": 160, "height": 240, "fps": 5.0,
        }) + "\n", encoding="utf-8")
        interval = {
            "id": "climb", "kind": "climbing", "t0": 0.0, "t1": 2.0,
            "source": "reviewed-evidence-frames",
            "evidence_frames": [{"i": 0, "t": 0.0, "path": "work/review/climb.png",
                                 "sha256": "b" * 64}],
            "agent_review": {"status": "approved", "reviewer": "agent:test",
                             "reviewed_at": "2026-12-20T00:00:00Z", "note": "reviewed interval"},
        }
        phases = self.root / "phases.json"
        write_json(phases, {"schema": "climbing_climb_phases_v1", "media": media,
                            "intervals": [interval]})
        reveal = json.loads(self.reveal_path.read_text(encoding="utf-8"))
        reveal.update({
            "schema": "climbing_reveal_v2",
            "source": {"holds": "holds.json", "contacts": "contacts.jsonl", "phases": "phases.json"},
            "media": media,
            "identity": {
                "media_sha256": media["sha256"],
                "holds_sha256": hashlib.sha256(self.holds_path.read_bytes()).hexdigest(),
                "contacts_sha256": hashlib.sha256(contacts.read_bytes()).hexdigest(),
                "phases_sha256": hashlib.sha256(phases.read_bytes()).hexdigest(),
            },
            "phase_scope": {"interval_ids": ["climb"], "intervals": [interval]},
            "contact_review_candidates": [],
            "filter_audit": {
                "contacts_before": 2, "contacts_after": 2,
                "unique_hold_frames_before": 2, "unique_hold_frames_after": 2,
                "excluded_by_phase": [], "excluded_by_reason": [], "excluded_holds": [],
            },
        })
        for event in reveal["events"]:
            event.update({
                "confirmed_t": event["t"],
                "confirmation": {"method": "automatic", "limb": event["limbs"][0]},
                "contact_source": "contacts", "hold_source": "grip", "geometry_type": "bbox",
                "phase_id": "climb",
            })
        write_json(self.reveal_path, reveal)
        return reveal

    def test_v2_rejects_same_size_media_from_a_different_identity(self):
        self.use_v2_reveal()
        other = self.root / "other.mp4"
        other.write_bytes(self.video.read_bytes() + b"different-media")
        write_json(self.media_path, media_description(other))

        result = self.run_cli("--width", "160")

        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("媒体身份", result.stderr)
        self.assertFalse(self.out.exists())

    def test_v2_rejects_stale_contacts(self):
        self.use_v2_reveal()
        with (self.root / "contacts.jsonl").open("a", encoding="utf-8") as handle:
            handle.write("\n")
        result = self.run_cli("--width", "160")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("contacts_sha256", result.stderr)
        self.assertFalse(self.out.exists())

    def test_v2_rejects_tampered_event_geometry(self):
        reveal = self.use_v2_reveal()
        reveal["events"][0]["x"] += 1.0
        write_json(self.reveal_path, reveal)
        result = self.run_cli("--width", "160")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("确认几何", result.stderr)
        self.assertFalse(self.out.exists())

    def test_v2_center_radius_and_source_must_match_current_holds(self):
        reveal = self.use_v2_reveal()
        holds = json.loads(self.holds_path.read_text(encoding="utf-8"))
        holds["holds"][1].update(outline_source="center", center_radius=6.0,
                                 center_radius_source="agent_review")
        write_json(self.holds_path, holds)
        reveal["identity"]["holds_sha256"] = hashlib.sha256(self.holds_path.read_bytes()).hexdigest()
        reveal["events"][1].update(geometry_type="center", center_radius=6.0,
                                   center_radius_source="agent_review")
        write_json(self.reveal_path, reveal)
        reveal["events"][1]["center_radius"] = 7.0
        write_json(self.reveal_path, reveal)

        result = self.run_cli("--width", "160")

        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("center_radius", result.stderr)
        self.assertFalse(self.out.exists())

    def test_v2_rejects_stale_declared_contact_reviews_and_supplements(self):
        reveal = self.use_v2_reveal()
        media = reveal["media"]
        reviews = self.root / "contact_reviews.json"
        write_json(reviews, {
            "schema": "climbing_contact_reviews_v1", "media": media,
            "identity": {"contacts_sha256": reveal["identity"]["contacts_sha256"],
                         "phases_sha256": reveal["identity"]["phases_sha256"]},
            "reviews": [],
        })
        supplements = self.root / "supplements.json"
        write_json(supplements, {
            "schema": "climbing_supplement_apply_v1", "media": media,
            "source": {"candidates": "candidates.json", "reviews": "supplement_reviews.json",
                       "holds": "holds.json", "phases": "phases.json"},
            "identity": {"candidates_sha256": "1" * 64, "reviews_sha256": "2" * 64,
                         "holds_sha256": reveal["identity"]["holds_sha256"],
                         "phases_sha256": reveal["identity"]["phases_sha256"],
                         "source_contacts_sha256": reveal["identity"]["contacts_sha256"]},
            "phase_scope": reveal["phase_scope"], "decisions": [],
        })
        reveal["source"].update(contact_reviews="contact_reviews.json", supplements="supplements.json")
        reveal["identity"].update(
            contact_reviews_sha256=hashlib.sha256(reviews.read_bytes()).hexdigest(),
            supplements_sha256=hashlib.sha256(supplements.read_bytes()).hexdigest())
        write_json(self.reveal_path, reveal)
        baseline = self.run_cli("--width", "160")
        self.assertEqual(baseline.returncode, 0, baseline.stdout + baseline.stderr)

        for name, path, identity in (("contact_reviews", reviews, "contact_reviews_sha256"),
                                     ("supplements", supplements, "supplements_sha256")):
            with self.subTest(name=name):
                original = path.read_bytes()
                path.write_bytes(original + b"\n")
                result = self.run_cli("--width", "160")
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn(identity, result.stderr)
                path.write_bytes(original)

    def test_laser_display_order_is_independent_of_contact_numbering(self):
        self.use_two_hold_reveal()
        events_path = self.write_display_events([
            {"hold_id": 2, "contact_order": 2, "display_t": 0.2,
             "x": 110.0, "y": 160.0, "source": "manual_laser",
             "evidence": {"frame": 1, "ref": "laser.json#/events/0"}},
            {"hold_id": 1, "contact_order": 1, "display_t": 1.2,
             "x": 50.0, "y": 80.0, "source": "manual_laser",
             "evidence": {"frame": 6, "ref": "laser.json#/events/1"}},
        ])
        reveal_before = self.reveal_path.read_bytes()

        result = self.run_cli("--events", str(events_path), "--width", "160")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.reveal_path.read_bytes(), reveal_before)
        meta = json.loads(self.out.with_suffix(".meta.json").read_text(encoding="utf-8"))
        audit = json.loads(self.out.with_suffix(".audit.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["mode"], "laser")
        self.assertEqual([event["hold_id"] for event in meta["events"]], [2, 1])
        self.assertEqual([event["contact_order"] for event in meta["events"]], [2, 1])
        self.assertEqual([event["display_t"] for event in meta["events"]], [0.2, 1.2])
        self.assertEqual(meta["events"][0]["source"], "manual_laser")
        self.assertEqual(meta["events"][0]["evidence"],
                         {"frame": 1, "ref": "laser.json#/events/0"})
        self.assertEqual(meta["missing_events"], [])
        self.assertEqual(audit["mode"], "laser")
        self.assertEqual(audit["missing_events"], [])

        capture = cv2.VideoCapture(str(self.out))
        ok, first_frame = capture.read()
        capture.release()
        self.assertTrue(ok)
        laser = first_frame[160, 110].astype(int)
        self.assertGreater(int(laser[0]), 120)
        self.assertGreater(int(laser[1]), 200)
        no_laser = first_frame[80, 50].astype(int)
        self.assertLess(int(no_laser[0]), 100)

    def test_omitted_events_use_numbered_mode_with_legacy_evidence(self):
        result = self.run_cli("--width", "160")

        self.assertEqual(result.returncode, 0, result.stderr)
        meta = json.loads(self.out.with_suffix(".meta.json").read_text(encoding="utf-8"))
        audit = json.loads(self.out.with_suffix(".audit.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["mode"], "numbered")
        self.assertEqual(audit["mode"], "numbered")
        self.assertIsNone(meta["fallback_reason"])
        self.assertEqual(meta["events"], [{
            "hold_id": 1, "contact_order": 1, "display_t": 0.2,
            "x": 50.0, "y": 80.0, "source": "legacy_reveal",
            "evidence": {"reveal_order": 1, "contact_t": 0.2},
        }])
        capture = cv2.VideoCapture(str(self.out))
        ok, first_frame = capture.read()
        capture.release()
        self.assertTrue(ok)
        self.assertLess(int(first_frame[80, 50][0]), 100)

    def test_zero_laser_events_fall_back_to_contact_numbered_highlights(self):
        self.use_two_hold_reveal()
        events_path = self.write_display_events([])

        result = self.run_cli("--events", str(events_path), "--width", "160")

        self.assertEqual(result.returncode, 0, result.stderr)
        meta = json.loads(self.out.with_suffix(".meta.json").read_text(encoding="utf-8"))
        audit = json.loads(self.out.with_suffix(".audit.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["mode"], "numbered")
        self.assertEqual(meta["fallback_reason"], "no_usable_laser_events")
        self.assertEqual(audit["mode"], "numbered")
        self.assertEqual(audit["fallback_reason"], "no_usable_laser_events")
        self.assertEqual(meta["missing_events"], [])
        self.assertEqual(audit["missing_events"], [])
        self.assertEqual([event["hold_id"] for event in meta["events"]], [1, 2])
        self.assertEqual([event["contact_order"] for event in meta["events"]], [1, 2])
        self.assertEqual([event["display_t"] for event in meta["events"]], [0.2, 1.2])
        self.assertEqual([event["source"] for event in meta["events"]],
                         ["contact_order", "contact_order"])
        self.assertEqual(meta["events"][0]["evidence"], {
            "reason": "no_usable_laser_events", "reveal_order": 1, "contact_t": 0.2,
        })

        capture = cv2.VideoCapture(str(self.out))
        ok, first_frame = capture.read()
        capture.release()
        self.assertTrue(ok)
        no_laser = first_frame[80, 50].astype(int)
        self.assertLess(int(no_laser[0]), 100)

    def test_partial_laser_keeps_only_observed_events_and_audits_missing_holds(self):
        self.use_two_hold_reveal()
        events_path = self.write_display_events([
            {"hold_id": 2, "contact_order": 2, "display_t": 0.2,
             "x": 110.0, "y": 160.0, "source": "manual_laser",
             "evidence": {"frame": 1, "ref": "laser.json#/events/0"}},
        ])

        result = self.run_cli("--events", str(events_path), "--width", "160")

        self.assertEqual(result.returncode, 0, result.stderr)
        meta = json.loads(self.out.with_suffix(".meta.json").read_text(encoding="utf-8"))
        audit = json.loads(self.out.with_suffix(".audit.json").read_text(encoding="utf-8"))
        expected_missing = [{"hold_id": 1, "contact_order": 1, "reason": "no_laser_event"}]
        self.assertEqual(meta["mode"], "laser")
        self.assertIsNone(meta["fallback_reason"])
        self.assertEqual(meta["missing_events"], expected_missing)
        self.assertEqual(audit["missing_events"], expected_missing)
        self.assertEqual(len(meta["events"]), 1)
        self.assertEqual(meta["events"][0]["hold_id"], 2)
        self.assertEqual(meta["events"][0]["contact_order"], 2)
        self.assertEqual(audit["render_event_count"], 1)

    def test_invalid_display_events_are_rejected_before_artifacts(self):
        self.use_two_hold_reveal()

        def valid_document():
            return {"schema": "climbing_readline_events_v1", "events": [
                {"hold_id": 2, "contact_order": 2, "display_t": 0.2,
                 "x": 110.0, "y": 160.0, "source": "manual_laser",
                 "evidence": {"frame": 1}},
                {"hold_id": 1, "contact_order": 1, "display_t": 1.2,
                 "x": 50.0, "y": 80.0, "source": "manual_laser",
                 "evidence": {"frame": 6}},
            ]}

        cases = []
        document = valid_document()
        document["events"][0].pop("hold_id")
        cases.append(("missing_hold", document, "hold_id"))
        document = valid_document()
        document["events"][0]["hold_id"] = 3
        cases.append(("off_route_hold", document, "正式 reveal"))
        document = valid_document()
        document["events"].append(copy.deepcopy(document["events"][0]))
        cases.append(("duplicate_hold", document, "重复"))
        document = valid_document()
        document["events"][0]["contact_order"] = 1
        cases.append(("wrong_contact_order", document, "contact_order"))
        document = valid_document()
        document["events"][0]["display_t"] = 2.0
        cases.append(("out_of_window", document, "入出点"))
        document = valid_document()
        document["events"][0]["display_t"] = 1.4
        cases.append(("display_order", document, "display_t"))

        for name, document, expected_error in cases:
            with self.subTest(name=name):
                path = self.root / ("%s.json" % name)
                write_json(path, document)
                result = self.run_cli("--events", str(path), "--width", "160")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(expected_error, result.stderr)
                self.assertFalse(self.out.exists())
                self.assertFalse(self.out.with_suffix(".meta.json").exists())
                self.assertFalse(self.out.with_suffix(".audit.json").exists())

    def test_non_contiguous_reveal_contact_order_is_still_rejected(self):
        self.use_two_hold_reveal()
        reveal = json.loads(self.reveal_path.read_text(encoding="utf-8"))
        reveal["events"][0]["order"] = 2
        write_json(self.reveal_path, reveal)
        events_path = self.write_display_events([])

        result = self.run_cli("--events", str(events_path), "--width", "160")

        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("连续编号", result.stderr)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.out.with_suffix(".meta.json").exists())
        self.assertFalse(self.out.with_suffix(".audit.json").exists())

    def test_readline_event_contract_fixtures(self):
        schema = json.loads((SKILL / "contracts" / "readline_events.schema.json")
                            .read_text(encoding="utf-8"))
        valid = json.loads((SKILL / "tests" / "fixtures" / "readline_events.valid.json")
                           .read_text(encoding="utf-8"))
        invalid = json.loads((SKILL / "tests" / "fixtures" / "readline_events.invalid.json")
                             .read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(schema).validate(valid)
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.Draft202012Validator(schema).validate(invalid)

    def test_off_route_event_is_rejected_before_any_artifact_is_written(self):
        reveal = json.loads(self.reveal_path.read_text(encoding="utf-8"))
        event = dict(reveal["events"][0])
        event["hold_id"] = 2
        reveal["events"].append(event)
        write_json(self.reveal_path, reveal)

        result = self.run_cli()

        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("交集", result.stderr)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.out.with_suffix(".meta.json").exists())
        self.assertFalse(self.out.with_suffix(".audit.json").exists())

    def test_producer_schema_violation_is_rejected_without_artifacts(self):
        reveal = json.loads(self.reveal_path.read_text(encoding="utf-8"))
        reveal["not_in_the_contract"] = True
        write_json(self.reveal_path, reveal)

        result = self.run_cli("--width", "160")

        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("reveal", result.stderr)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.out.with_suffix(".meta.json").exists())
        self.assertFalse(self.out.with_suffix(".audit.json").exists())

    def test_render_keeps_only_the_route_in_colour_and_writes_measured_meta(self):
        result = self.run_cli("--width", "160")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.out.is_file())
        meta_path = self.out.with_suffix(".meta.json")
        audit_path = self.out.with_suffix(".audit.json")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        self.assertEqual(meta["schema"], "climbing_readline_meta_v1")
        self.assertEqual(meta["frames"], 10)
        self.assertEqual(meta["fps"], 5.0)
        self.assertEqual(meta["duration_s"], 2.0)
        self.assertEqual(meta["size"], [160, 240])
        self.assertEqual(meta["baseline_hold_ids"], [1])
        self.assertEqual(meta["reveal_hold_ids"], [1])
        self.assertEqual(meta["media"]["path"], str(self.out.resolve()))
        self.assertEqual(meta["media"]["sha256"], hashlib.sha256(self.out.read_bytes()).hexdigest())
        self.assertEqual(set(meta["media"]), {"path", "sha256", "duration", "width", "height", "fps"})
        self.assertTrue(audit["passed"])
        self.assertEqual(audit["off_route_hold_ids"], [2])

        capture = cv2.VideoCapture(str(self.out))
        frames = []
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            frames.append(frame)
        capture.release()
        self.assertEqual(len(frames), 10)
        # Before and after the laser event, the route keeps its orange source
        # colour and the off-route green hold remains low-saturation grey.
        for index in (0, 2, 4):
            route = frames[index][74, 46].astype(int)
            off_route = frames[index][160, 110].astype(int)
            self.assertGreater(int(route.max()) - int(route.min()), 100)
            self.assertGreater(int(route[2]) - int(route[0]), 80)
            self.assertLess(int(off_route.max()) - int(off_route.min()), 24)
        off_route_check = next(check for check in audit["checks"]
                               if check["gate"] == "off_route_kept_grey")
        self.assertEqual({row["frame"] for row in off_route_check["sample_frames"]}, {0, 5})
        self.assertIn("encoded", off_route_check["method"])
        self.assertTrue(off_route_check["results"])
        reveal_check = next(check for check in audit["checks"]
                            if check["gate"] == "reveal_kept_source_colour")
        self.assertEqual({row["frame"] for row in reveal_check["sample_frames"]}, {0, 5})
        self.assertTrue(reveal_check["results"])

    def test_noninteger_fps_preserves_frames_and_limits_audio_to_frame_window(self):
        import math

        fps = 30.03500260931554
        video_only = self.root / "video-only.mp4"
        writer = cv2.VideoWriter(
            str(video_only), cv2.VideoWriter_fourcc(*"mp4v"), fps, (160, 240))
        self.assertTrue(writer.isOpened())
        for _ in range(75):
            frame = np.full((240, 160, 3), 40, dtype=np.uint8)
            cv2.rectangle(frame, (38, 68), (62, 92), (30, 140, 240), -1)
            cv2.rectangle(frame, (98, 148), (122, 172), (40, 220, 40), -1)
            writer.write(frame)
        writer.release()
        ffmpeg = os.environ.get("READLINE_TEST_FFMPEG") or shutil.which("ffmpeg")
        ffprobe = shutil.which("ffprobe")
        self.assertTrue(ffmpeg)
        self.assertTrue(ffprobe)
        subprocess.run([
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(video_only), "-f", "lavfi", "-i",
            "sine=frequency=440:sample_rate=48000:duration=4",
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
            str(self.video),
        ], check=True)
        command_log = self.root / "ffmpeg-command.json"
        recorder = self.root / "record_ffmpeg.py"
        recorder.write_text(
            "import json, pathlib, subprocess, sys\n"
            "args = sys.argv[1:]\n"
            "pathlib.Path(%r).write_text(json.dumps(args), encoding='utf-8')\n"
            "raise SystemExit(subprocess.call([%r, *args]))\n" % (str(command_log), ffmpeg),
            encoding="utf-8")
        if sys.platform == "win32":
            wrapper = self.root / "record_ffmpeg.cmd"
            wrapper.write_text('@echo off\r\n"%s" "%s" %%*\r\n' % (sys.executable, recorder),
                               encoding="utf-8")
        else:
            wrapper = recorder
            wrapper.chmod(0o755)
        media = media_description(self.video)
        media.update(fps=fps, duration=75.0 / fps)
        write_json(self.media_path, media)
        expected = math.ceil((1.4 - 0.1) * fps - 1e-9)

        result = self.run_cli("--width", "160", "--start", "0.1", "--end", "1.4",
                              "--ffmpeg", str(wrapper))

        self.assertEqual(result.returncode, 0, result.stderr)
        meta = json.loads(self.out.with_suffix(".meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["frames"], expected)
        capture = cv2.VideoCapture(str(self.out))
        decoded = 0
        while capture.read()[0]:
            decoded += 1
        capture.release()
        self.assertEqual(decoded, expected)
        probe = json.loads(subprocess.check_output([
            ffprobe, "-v", "error", "-show_entries",
            "stream=codec_type,duration:format=duration", "-of", "json", str(self.out),
        ], text=True))
        audio = next(stream for stream in probe["streams"] if stream["codec_type"] == "audio")
        expected_duration = expected / fps
        self.assertAlmostEqual(float(audio["duration"]), expected_duration, delta=0.04)
        self.assertAlmostEqual(float(probe["format"]["duration"]), expected_duration, delta=0.04)
        self.assertEqual(meta["media"]["duration"], float(probe["format"]["duration"]))
        self.assertEqual(meta["duration_s"], meta["frames"] / meta["fps"])
        self.assertNotEqual(meta["media"]["duration"], meta["duration_s"])
        media_prep = SKILL.parents[2] / "skills" / "capabilities" / "climbing-media-prep" / "scripts" / "run.py"
        probed_media = json.loads(subprocess.check_output([
            sys.executable, str(media_prep), "probe", str(self.out), "--ffprobe", ffprobe,
        ], text=True))
        self.assertEqual(meta["media"], probed_media)
        command = json.loads(command_log.read_text(encoding="utf-8"))
        self.assertIn("-t", command)
        self.assertAlmostEqual(float(command[command.index("-t") + 1]), expected_duration,
                               delta=1e-6)

    def test_ffprobe_media_duration_priority_and_stream_fallback(self):
        cases = (
            ("format", {"duration": 2.0}, 9.0, 2.0),
            ("stream", {}, 2.0, 2.0),
        )
        for name, format_document, stream_duration, expected in cases:
            with self.subTest(name=name):
                report = json.dumps({
                    "streams": [{"width": 160, "height": 240, "avg_frame_rate": "5/1",
                                 "duration": stream_duration}],
                    "format": format_document,
                })
                called = self.root / (name + "-ffprobe-called")
                script = self.root / (name + "-ffprobe.py")
                script.write_text(
                    "import pathlib\n"
                    "pathlib.Path(%r).write_text('called', encoding='utf-8')\n"
                    "print(%r)\n" % (str(called), report), encoding="utf-8")
                if sys.platform == "win32":
                    wrapper = self.root / (name + "-ffprobe.cmd")
                    wrapper.write_text('@echo off\r\n"%s" "%s" %%*\r\n' % (sys.executable, script),
                                       encoding="utf-8")
                else:
                    wrapper = script
                    wrapper.chmod(0o755)
                self.out = self.root / name / "final.mp4"

                result = self.run_cli("--width", "160", "--ffprobe", str(wrapper))

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(called.is_file())
                meta = json.loads(self.out.with_suffix(".meta.json").read_text(encoding="utf-8"))
                self.assertEqual(meta["media"]["duration"], expected)
                self.assertEqual(meta["duration_s"], meta["frames"] / meta["fps"])

    def test_ffprobe_failure_returns_two_without_publishing_outputs(self):
        missing = self.root / "no-such-ffprobe"

        result = self.run_cli("--width", "160", "--ffprobe", str(missing))

        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("ffprobe", result.stderr)
        self.assertNotIn("unrecognized arguments", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.out.with_suffix(".meta.json").exists())
        self.assertFalse(self.out.with_suffix(".audit.json").exists())

    def test_encoded_all_grey_output_is_rejected_instead_of_claiming_pixel_pass(self):
        ffmpeg = shutil.which("ffmpeg")
        self.assertTrue(ffmpeg)
        script = self.root / "grey_ffmpeg.py"
        script.write_text(
            "import subprocess, sys\n"
            "args = sys.argv[1:]\n"
            "raise SystemExit(subprocess.call([%r, *args[:-1], '-vf', 'hue=s=0', args[-1]]))\n" % ffmpeg,
            encoding="utf-8")
        if sys.platform == "win32":
            wrapper = self.root / "grey_ffmpeg.cmd"
            wrapper.write_text('@echo off\r\n"%s" "%s" %%*\r\n' % (sys.executable, script),
                               encoding="utf-8")
        else:
            wrapper = script
            wrapper.chmod(0o755)

        result = self.run_cli("--width", "160", "--ffmpeg", str(wrapper))

        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("像素", result.stderr)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.out.with_suffix(".meta.json").exists())
        self.assertFalse(self.out.with_suffix(".audit.json").exists())

    def test_meta_reuses_the_producer_media_description(self):
        schema = json.loads((SKILL / "contracts" / "readline_meta.schema.json").read_text(encoding="utf-8"))
        expected = "../../climbing-media-prep/contracts/media_description.schema.json"
        self.assertEqual(schema["properties"]["source"], {"$ref": expected})
        self.assertEqual(schema["properties"]["media"], {"$ref": expected})
        self.assertNotIn("media", schema["$defs"])

    def test_inputs_and_render_outputs_validate_against_their_contracts(self):
        result = self.run_cli("--width", "160")
        self.assertEqual(result.returncode, 0, result.stderr)
        repo = SKILL.parents[2]

        def validate(document_path, schema_path):
            document = json.loads(document_path.read_text(encoding="utf-8"))
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            media_schema = json.loads((repo / "skills" / "capabilities" /
                "climbing-media-prep" / "contracts" / "media_description.schema.json")
                .read_text(encoding="utf-8"))
            registry = Registry().with_resource(
                media_schema["$id"], Resource.from_contents(media_schema))
            jsonschema.Draft202012Validator(schema, registry=registry).validate(document)

        validate(self.media_path, repo / "skills" / "capabilities" /
                 "climbing-media-prep" / "contracts" / "media_description.schema.json")
        validate(self.holds_path, repo / "skills" / "capabilities" /
                 "climbing-grip-contact" / "contracts" / "holds.schema.json")
        validate(self.reveal_path, repo / "skills" / "capabilities" /
                 "climbing-grip-contact" / "contracts" / "reveal.schema.json")
        validate(self.out.with_suffix(".meta.json"),
                 SKILL / "contracts" / "readline_meta.schema.json")
        validate(self.out.with_suffix(".audit.json"),
                 SKILL / "contracts" / "readline_audit.schema.json")

    def test_region_and_center_render_as_fixed_outlines_with_encoded_grey_interior_audit(self):
        self.use_two_hold_reveal()
        holds = json.loads(self.holds_path.read_text(encoding="utf-8"))
        holds["holds"][0]["outline_source"] = "region"
        holds["holds"][1].update(outline_source="center", center_radius=6.0,
                                 center_radius_source="agent_review")
        write_json(self.holds_path, holds)
        reveal = json.loads(self.reveal_path.read_text(encoding="utf-8"))
        reveal["events"][0]["geometry_type"] = "region"
        reveal["events"][1].update(geometry_type="center", center_radius=6.0,
                                   center_radius_source="agent_review")
        write_json(self.reveal_path, reveal)

        result = self.run_cli("--width", "160")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        capture = cv2.VideoCapture(str(self.out))
        capture.set(cv2.CAP_PROP_POS_FRAMES, 8)
        ok, frame = capture.read()
        capture.release()
        self.assertTrue(ok)
        for x, y in ((50, 80), (110, 160)):
            pixel = frame[y, x].astype(int)
            self.assertLessEqual(int(pixel.max() - pixel.min()), 36,
                                 "region/center 内部不得整框恢复源片本色")
        region_top = frame[68, 38:63].astype(int)
        self.assertTrue(any(pixel[0] > 120 and pixel[2] > 100 for pixel in region_top),
                        "region 应显示虚线区域圈")
        center_ring = frame[160, 114:118].astype(int)
        self.assertTrue(any(pixel[0] > 120 and pixel[2] > 100 for pixel in center_ring),
                        "center 应显示固定半径点圈")
        audit = json.loads(self.out.with_suffix(".audit.json").read_text(encoding="utf-8"))
        weak = next(check for check in audit["checks"] if check["gate"] == "weak_geometry_kept_grey_interior")
        self.assertEqual(weak["hold_ids"], [1, 2])
        self.assertEqual(len(weak["results"]), 4)
        colour = next(check for check in audit["checks"] if check["gate"] == "reveal_kept_source_colour")
        self.assertEqual((colour["hold_ids"], colour["results"]), ([], []))

    def test_future_contacts_do_not_expand_the_delivered_laser_window(self):
        self.use_two_hold_reveal()
        reveal = json.loads(self.reveal_path.read_text(encoding="utf-8"))
        reveal["events"][1]["t"] = 8.0
        reveal["events"][1]["t_end"] = 8.4
        write_json(self.reveal_path, reveal)
        media = media_description(self.video)
        media["duration"] = 10.0
        write_json(self.media_path, media)
        events_path = self.write_display_events([
            {"hold_id": 1, "contact_order": 1, "display_t": 0.2,
             "x": 50.0, "y": 80.0, "source": "manual_laser",
             "evidence": {"frame": 1}},
        ])

        result = self.run_cli("--events", str(events_path), "--end", "1.2", "--width", "160")

        self.assertEqual(result.returncode, 0, result.stderr)
        meta = json.loads(self.out.with_suffix(".meta.json").read_text(encoding="utf-8"))
        self.assertEqual((meta["frames"], meta["end"]), (6, 1.2))
        self.assertEqual(meta["missing_events"], [])
        self.assertEqual([event["hold_id"] for event in meta["events"]], [1])

    def test_unchanged_inputs_reuse_ready_outputs_and_corruption_is_rerendered(self):
        first = self.run_cli("--width", "160")
        self.assertEqual(first.returncode, 0, first.stderr)
        meta_before = self.out.with_suffix(".meta.json").read_bytes()

        second = self.run_cli("--width", "160")

        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertTrue(json.loads(second.stdout)["reused"])
        self.assertEqual(self.out.with_suffix(".meta.json").read_bytes(), meta_before)
        self.out.write_bytes(b"not-a-video")
        third = self.run_cli("--width", "160")
        self.assertEqual(third.returncode, 0, third.stderr)
        self.assertNotIn("reused", json.loads(third.stdout))
        self.assertTrue(self.out.with_suffix(".meta.json").is_file())

    def test_highlight_uses_contour_not_bounding_rectangle(self):
        sys.path.insert(0, str(SCRIPT.parent))
        namespace = runpy.run_path(str(SCRIPT))
        custom = {
            "id": 9,
            "bbox": [20.0, 50.0, 60.0, 90.0],
            "outline_source": "pixels",
            "contours": [[[20.0, 90.0], [20.0, 50.0], [60.0, 90.0]]],
        }
        asset = namespace["hold_asset"](custom, (160, 240), (160, 240))
        frame = np.zeros((240, 160, 3), dtype=np.uint8)
        source = np.zeros_like(frame)
        namespace["highlight"](frame, source, asset,
                               {"contact_order": 1}, 0.7, (160, 240))
        self.assertLess(int(frame[50, 60].max()), 20,
                        "bbox 右上角在轮廓外，不应被方形描边覆盖")
        self.assertGreater(int(frame[89, 20, 0]), 150, "轮廓应落在岩点 bbox 内")
        self.assertLess(int(frame[40, 0].max()), 20,
                        "局部 mask 坐标不应泄漏到画布左上角")

    def test_draw_badge_keeps_long_labels_inside_the_rect(self):
        """牌上写三位或更长的 label 时缩小字号：牌外一个像素都不动，图块与画布上同一枚牌逐像素相同；
        两位数（含 int 的 "%02d"）保持原来的字号。"""
        sys.path.insert(0, str(SCRIPT.parent))
        namespace = runpy.run_path(str(SCRIPT))
        rect = (10, 10, 44, 32)
        x0, y0, x1, y1 = rect
        self.assertEqual([namespace["badge_text_scale"](text) for text in ("7", "07", "107", "1007")],
                         [0.43, 0.43, 0.34, 0.28])
        self.assertLess(namespace["badge_text_scale"]("1234567890"), 0.28, "更长的 label 继续缩小")
        for label in ("7", "107", "1007", "1234567890"):
            with self.subTest(label=label):
                frame = np.full((60, 80, 3), 77, dtype=np.uint8)
                namespace["draw_badge"](frame, rect, label)
                outside = frame.copy()
                outside[y0:y1 + 1, x0:x1 + 1] = 77
                self.assertTrue(np.all(outside == 77), "牌外像素不得改动")
                tile = np.zeros((y1 - y0 + 1, x1 - x0 + 1, 3), dtype=np.uint8)
                namespace["draw_badge"](tile, (0, 0, 34, 22), label)
                np.testing.assert_array_equal(tile, frame[y0:y1 + 1, x0:x1 + 1])
                blank = np.zeros_like(tile)
                namespace["draw_badge"](blank, (0, 0, 34, 22), "")
                self.assertGreater(int(np.any(tile != blank, axis=-1).sum()), 3, "label 必须真的画出来")
        by_int, by_text = np.zeros((23, 35, 3), dtype=np.uint8), np.zeros((23, 35, 3), dtype=np.uint8)
        namespace["draw_badge"](by_int, (0, 0, 34, 22), 7)
        namespace["draw_badge"](by_text, (0, 0, 34, 22), "07")
        np.testing.assert_array_equal(by_int, by_text, "int 7 仍写成 %02d，像素不变")

    def test_highlight_draws_the_event_label_when_it_has_one(self):
        """highlight 有 label 就画 label（字符串），没有或为 null 才画 contact_order 的两位数。"""
        sys.path.insert(0, str(SCRIPT.parent))
        namespace = runpy.run_path(str(SCRIPT))
        asset = namespace["hold_asset"](
            {"id": 9, "bbox": [20.0, 50.0, 60.0, 90.0], "outline_source": "bbox"}, (160, 240), (160, 240))
        x0, y0, x1, y1 = namespace["sequence_label_rect"](asset, (160, 240))

        def badge_pixels(event):
            frame = np.zeros((240, 160, 3), dtype=np.uint8)
            namespace["highlight"](frame, np.zeros_like(frame), asset, event, 0.7, (160, 240))
            return frame[y0:y1 + 1, x0:x1 + 1].copy()

        def reference(label):
            tile = np.zeros((23, 35, 3), dtype=np.uint8)
            namespace["draw_badge"](tile, (0, 0, 34, 22), label)
            return tile

        np.testing.assert_array_equal(badge_pixels({"contact_order": 1, "label": "9"}), reference("9"))
        np.testing.assert_array_equal(badge_pixels({"contact_order": 1, "label": "12"}), reference("12"))
        np.testing.assert_array_equal(badge_pixels({"contact_order": 1}), reference(1))
        np.testing.assert_array_equal(badge_pixels({"contact_order": 1, "label": None}), reference(1))
        self.assertFalse(np.array_equal(badge_pixels({"contact_order": 1, "label": "9"}), reference(1)))


if __name__ == "__main__":
    unittest.main()
