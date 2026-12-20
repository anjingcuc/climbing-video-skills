"""Occlusion-aware contacts, human labels and audit through the public run.py CLI."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import B_FPS, B_HEIGHT, B_TORSO, B_WIDTH, COLOURED, IDENTITY, SKILL, biomech, holds_doc, motion_doc, shift_x, \
    write_motion

import grip_common  # noqa: E402  (support put scripts/ on sys.path)

RUN = SKILL / "scripts" / "run.py"
TIP_INDEX = {"lh": 9, "rh": 10, "lf": 15, "rf": 16}
KEYPOINTS = ["nose", "leye", "reye", "lear", "rear", "lsho", "rsho", "lel", "rel",
             "lwr", "rwr", "lhip", "rhip", "lknee", "rknee", "lank", "rank"]
FAR = (20, 20, 0.0)


def cli(*args):
    proc = subprocess.run([sys.executable, "-B", str(RUN), *(str(a) for a in args)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    return proc.returncode, proc.stdout + proc.stderr


class ContactV2(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.out = self.tmp / "contacts.jsonl"

    def write(self, name, doc):
        path = self.tmp / name
        path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        return path

    def products(self, spec, holds=None, confidence=0.9, overrides=None, states=None, trunk_xy=None, missing_people=(),
                 missing_frames=()):
        """Write biomech plus the main track's raw ledger; overrides keyed by (frame, limb)."""
        bio = biomech(spec)
        for i, state in enumerate(states or []):
            if state is not None and bio["frames"][i]["state"] is not None:
                bio["frames"][i]["state"] = state
        overrides = overrides or {}
        records = [{"kind": "meta", "schema": "climbing_pose_ledger_v1", "fps": B_FPS,
                    "n_frames": len(spec), "width": B_WIDTH, "height": B_HEIGHT,
                    "keypoints": KEYPOINTS}]
        for i, frame in enumerate(bio["frames"]):
            if i in missing_frames:
                continue
            people = []
            if frame["state"] is not None and i not in missing_people:
                kpts = [[0.0, 0.0, 0.9] for _ in KEYPOINTS]
                for limb, index in TIP_INDEX.items():
                    xy = frame["limbs"][limb]["xy"] or [0.0, 0.0]
                    kpts[index] = [xy[0], xy[1], overrides.get((i, limb), confidence)]
                if trunk_xy is not None:
                    for index in (5, 6, 11, 12):
                        kpts[index] = [trunk_xy[0], trunk_xy[1], 0.9]
                people.append({"track_id": 1, "conf": 0.9, "bbox": [0, 0, B_WIDTH, B_HEIGHT], "kpts": kpts})
            records.append({"kind": "frame", "i": i, "t": frame["t"], "people": people})
        ledger = self.tmp / "pose.jsonl"
        ledger.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
        self.holds_path = self.write("holds.json", holds or holds_doc())
        self.biomech_path = self.write("biomech.json", bio)
        return self.holds_path, self.biomech_path, ledger

    def check_contacts(self, *flags):
        return cli("check", "contacts", self.out, "--holds", self.holds_path, *flags)

    def contacts(self, spec, labels=None, audit=False, **kwargs):
        holds, bio, ledger = self.products(spec, **kwargs)
        flags = []
        if labels is not None:
            flags += ["--labels", self.write("labels.json", labels)]
        if audit:
            flags += ["--audit", self.tmp / "audit.json"]
        code, text = cli("contacts", holds, bio, "-o", self.out, "--ledger", ledger, *flags)
        self.assertEqual(code, 0, text)
        lines = [json.loads(line) for line in self.out.read_text(encoding="utf-8").splitlines()]
        return lines[0], lines[1:]

    def test_public_contacts_cli_requires_the_raw_ledger(self):
        holds, bio, _ = self.products([{"lh": (110, 110, 0.0)}])
        code, text = cli("contacts", holds, bio, "-o", self.out)
        self.assertEqual(code, 2)
        self.assertIn("--ledger", text)
        self.assertFalse(self.out.exists())

    def test_raw_confidence_gates_interpolated_on_and_off(self):
        meta, frames = self.contacts([
            {"lh": (110, 110, 0.0), "rh": FAR},
            {"lh": (110, 110, 0.0), "rh": FAR},
        ], overrides={(0, "rh"): 0.0, (1, "lh"): 0.29, (1, "rh"): 0.29})
        self.assertEqual((frames[0]["lh"]["status"], frames[0]["lh"]["hold_id"]), ("on", 1))
        for frame, limb in ((frames[0], "rh"), (frames[1], "lh"), (frames[1], "rh")):
            self.assertEqual(frame[limb], {"status": "unknown", "reason": "keypoint", "hold_id": None,
                                           "nearest_hold_id": None, "edge_d": None})
        self.assertEqual(meta["params"]["min_conf"], 0.30)

    def test_missing_raw_main_track_is_keypoint_unknown(self):
        _, frames = self.contacts([{"lh": (110, 110, 0.0), "rh": FAR}], missing_people=(0,))
        for limb in ("lh", "rh"):
            self.assertEqual((frames[0][limb]["status"], frames[0][limb]["reason"]), ("unknown", "keypoint"))

    def test_missing_raw_frame_is_keypoint_unknown(self):
        _, frames = self.contacts([{"lh": (110, 110, 0.0)}], missing_frames=(0,))
        self.assertEqual(frames[0]["lh"], {"status": "unknown", "reason": "keypoint", "hold_id": None,
                                           "nearest_hold_id": None, "edge_d": None})

    def test_trunk_overlap_is_only_a_risk_not_an_off_rule(self):
        _, frames = self.contacts([{"lh": (110, 110, 0.0)}], trunk_xy=(110, 110))
        self.assertEqual(frames[0]["lh"], {"status": "on", "reason": "grip", "hold_id": 1,
                                           "nearest_hold_id": 1, "edge_d": 0.0})

    def test_contour_gap_beyond_the_limb_tolerance_is_unknown(self):
        holds = holds_doc([(1, [100, 100, 150, 150])])
        holds["holds"][0].update(contours=[[[100, 100], [102, 100], [102, 102], [100, 102]]],
                                 outline_source="pixels")
        _, frames = self.contacts([{"lh": (130, 130, 0.0)}], holds=holds)
        self.assertEqual(frames[0]["lh"], {"status": "unknown", "reason": "contour_gap", "hold_id": None,
                                           "nearest_hold_id": None, "edge_d": None})
        code, text = self.check_contacts()
        self.assertEqual(code, 0, text)

    def test_contour_gap_keeps_only_high_confidence_reliable_support(self):
        holds = holds_doc([(1, [100, 100, 150, 150])])
        holds["holds"][0].update(contours=[[[100, 100], [102, 100], [102, 102], [100, 102]]],
                                 outline_source="pixels")
        _, frames = self.contacts([{"lh": (130, 130, 0.0, True)}, {"lh": (130, 130, 0.0, True)}],
                                  holds=holds, overrides={(1, "lh"): 0.2})
        self.assertEqual((frames[0]["lh"]["status"], frames[0]["lh"]["reason"], frames[0]["lh"]["hold_id"]),
                         ("on", "grip", 1))
        self.assertEqual((frames[1]["lh"]["status"], frames[1]["lh"]["reason"]), ("unknown", "keypoint"))

    def test_short_fast_visible_run_without_any_support_passes_through(self):
        _, frames = self.contacts([{"lh": (110, 110, 1.2)}] * 3,
                                  states=["no_support"] * 3)
        self.assertEqual([(f["lh"]["status"], f["lh"]["reason"], f["lh"]["hold_id"]) for f in frames],
                         [("off", "pass_through", None)] * 3)

    def test_short_unsupported_run_with_mixed_speed_is_ambiguous(self):
        _, frames = self.contacts([{"lh": (110, 110, s)} for s in (1.2, 0.2, 1.3)],
                                  states=["no_support"] * 3)
        for frame in frames:
            self.assertEqual(frame["lh"], {"status": "unknown", "reason": "ambiguous_motion", "hold_id": None,
                                           "nearest_hold_id": None, "edge_d": None})
        code, text = self.check_contacts()
        self.assertEqual(code, 0, text)

    def test_moving_then_settling_beyond_the_short_window_stays_on(self):
        _, frames = self.contacts([{"lh": (110, 110, s)} for s in (1.2, 1.2, 0.1, 0.1)],
                                  states=["no_support"] * 4)
        self.assertEqual([f["lh"]["status"] for f in frames], ["on"] * 4)

    def test_low_confidence_unknown_is_neither_bridged_nor_reviewed_off(self):
        spec = [{"lh": (110, 110, 0.0)}] * 6
        _, frames = self.contacts(spec, overrides={(2, "lh"): 0.1, (3, "lh"): 0.1})
        self.assertEqual([f["lh"]["status"] for f in frames],
                         ["on", "on", "unknown", "unknown", "on", "on"])
        self.assertEqual([f["lh"]["reason"] for f in frames[2:4]], ["keypoint", "keypoint"])

    def test_off_span_does_not_cancel_a_contact_on_another_hold(self):
        labels = {"schema": "climbing_contact_labels_v1", "labels": [
            {"frame": 0, "frame_end": 1, "limb": "lf", "hold_id": 1, "status": "off", "labeler": "tester"}
        ]}
        _, frames = self.contacts([{"lf": (110, 110, 0.0)}, {"lf": (210, 310, 0.0)}], labels=labels)
        self.assertEqual((frames[0]["lf"]["status"], frames[0]["lf"]["reason"]), ("off", "human_label"))
        self.assertEqual((frames[1]["lf"]["status"], frames[1]["lf"]["hold_id"]), ("on", 2))

    def test_reveal_ignores_human_unknown(self):
        labels = {"schema": "climbing_contact_labels_v1", "labels": [
            {"frame": 0, "limb": "lh", "hold_id": 1, "status": "unknown", "labeler": "tester"}
        ]}
        self.contacts([{"lh": (110, 110, 0.0)}], holds=holds_doc(**COLOURED), labels=labels)
        reveal = self.tmp / "reveal.json"
        code, text = cli("reveal", self.holds_path, self.out, "-o", reveal,
                         "--color", "red", "--min-frames", 1)
        self.assertEqual(code, 0, text)
        self.assertEqual(json.loads(reveal.read_text(encoding="utf-8"))["reveal_hold_ids"], [])

    def test_human_on_no_pose_does_not_turn_unrelated_limbs_off(self):
        labels = {"schema": "climbing_contact_labels_v1", "labels": [
            {"frame": 0, "limb": "lh", "hold_id": 1, "status": "on", "labeler": "tester"},
            {"frame": 0, "limb": "rh", "hold_id": 1, "status": "off", "labeler": "tester"},
            {"frame": 0, "limb": "lf", "hold_id": 1, "status": "unknown", "labeler": "tester"}
        ]}
        _, frames = self.contacts([None], labels=labels)
        self.assertEqual((frames[0]["lh"]["status"], frames[0]["lh"]["reason"]), ("on", "human_label"))
        self.assertEqual((frames[0]["rh"]["status"], frames[0]["rh"]["reason"]), ("unknown", "no_pose"))
        self.assertEqual((frames[0]["lf"]["status"], frames[0]["lf"]["reason"]), ("unknown", "no_pose"))
        self.assertEqual((frames[0]["rf"]["status"], frames[0]["rf"]["reason"]), ("unknown", "no_pose"))
        code, text = self.check_contacts("--min-pose", 0)
        self.assertEqual(code, 0, text)

    def test_audit_separates_automatic_and_human_label_assisted_counts(self):
        labels = {"schema": "climbing_contact_labels_v1", "labels": [
            {"frame": 1, "limb": "lh", "hold_id": 1, "status": "off", "labeler": "tester"}
        ]}
        self.contacts([{"lh": (110, 110, 0.0)}, {"lh": (110, 110, 0.0)}],
                      overrides={(1, "lh"): 0.1}, labels=labels, audit=True)
        audit = json.loads((self.tmp / "audit.json").read_text(encoding="utf-8"))
        self.assertEqual(audit["baseline"], "bbox_rules")
        self.assertEqual(audit["automatic"], {"on_to_unknown": 1, "on_to_off": 0, "unknown": 7,
                                               "unknown_ratio": 0.875, "baseline_on": 2, "retained_on": 1})
        self.assertEqual(audit["human_label_assisted"], {"on_to_unknown": 0, "on_to_off": 1, "unknown": 6,
                                                          "unknown_ratio": 0.75, "baseline_on": 2, "retained_on": 1})

    def test_human_off_overrides_the_named_automatic_contact(self):
        labels = {"schema": "climbing_contact_labels_v1", "labels": [
            {"frame": 0, "limb": "lh", "hold_id": 1, "status": "off", "labeler": "tester",
             "note": "reviewed non-contact", "evidence": ["direct review"]}
        ]}
        meta, frames = self.contacts([{"lh": (110, 110, 0.0)}], labels=labels)
        self.assertEqual(frames[0]["lh"], {"status": "off", "reason": "human_label", "hold_id": None,
                                           "nearest_hold_id": 1, "edge_d": 0.0})
        self.assertTrue(meta["source"]["labels"].endswith("labels.json"))
        code, text = self.check_contacts()
        self.assertEqual(code, 0, text)

    def test_human_on_is_the_only_override_of_automatic_unknown_to_on(self):
        labels = {"schema": "climbing_contact_labels_v1", "labels": [
            {"frame": 0, "limb": "lh", "hold_id": 1, "status": "on", "labeler": "tester",
             "note": "directly reviewed contact"}
        ]}
        _, frames = self.contacts([{"lh": (110, 110, 0.0)}], overrides={(0, "lh"): 0.1}, labels=labels)
        self.assertEqual(frames[0]["lh"], {"status": "on", "reason": "human_label", "hold_id": 1,
                                           "nearest_hold_id": 1, "edge_d": None})
        code, text = self.check_contacts()
        self.assertEqual(code, 0, text)

    def test_human_unknown_clears_the_named_contact_geometry(self):
        labels = {"schema": "climbing_contact_labels_v1", "labels": [
            {"frame": 0, "limb": "lh", "hold_id": 1, "status": "unknown", "labeler": "tester"}
        ]}
        _, frames = self.contacts([{"lh": (110, 110, 0.0)}], labels=labels)
        self.assertEqual(frames[0]["lh"], {"status": "unknown", "reason": "human_label", "hold_id": None,
                                           "nearest_hold_id": None, "edge_d": None})
        code, text = self.check_contacts()
        self.assertEqual(code, 0, text)


    def test_public_cli_names_the_motion_and_window_flags(self):
        code, text = cli()                                                   # no command: the launcher's help
        self.assertEqual(code, 2)
        self.assertIn("--motion", text)
        self.assertIn("--t0/--t1", text)
        self.assertIn("--motion", cli("contacts", "--help")[1])
        help_text = cli("reveal", "--help")[1]
        self.assertIn("--t0", help_text)
        self.assertIn("--t1", help_text)

    def test_public_contacts_cli_compensates_camera_motion(self):
        """A hand 30 px left of A throughout, a 20 px nudge around frame 15: on A only with --motion."""
        holds, bio, ledger = self.products([{"lh": (70, 110, 0.0)}] * 30)
        motion = write_motion(self.tmp, motion_doc([(0, IDENTITY), (15, shift_x(20)), (29, IDENTITY)], 30))
        code, text = cli("contacts", holds, bio, "-o", self.out, "--ledger", ledger)
        self.assertEqual(code, 0, text)
        meta, *frames = grip_common.read_jsonl(self.out)
        self.assertEqual([f["i"] for f in frames if f["lh"]["status"] == "on"], [])
        self.assertNotIn("motion", meta["params"])
        code, text = cli("contacts", holds, bio, "-o", self.out, "--ledger", ledger, "--motion", motion)
        self.assertEqual(code, 0, text)
        self.assertIn("camera micro_shift (20.0 px) compensated on 3 sampled frames", text)
        meta, *frames = grip_common.read_jsonl(self.out)
        self.assertEqual((meta["source"]["motion"], meta["params"]["motion"]["n_frames"]), (str(motion), 3))
        self.assertEqual([f["i"] for f in frames if f["lh"]["status"] == "on"], list(range(9, 21)))
        code, text = self.check_contacts()
        self.assertEqual(code, 0, text)

    def test_public_reveal_cli_limits_the_analysis_window(self):
        away, on_a, on_b = {"lh": (20, 20, 0.0)}, {"lh": (110, 110, 0.0)}, {"lh": (210, 310, 0.0)}
        holds, bio, ledger = self.products([away] * 8 + [on_a] * 5 + [away] * 35 + [on_b] * 5)
        code, text = cli("contacts", holds, bio, "-o", self.out, "--ledger", ledger)
        self.assertEqual(code, 0, text)
        reveal = self.tmp / "reveal.json"
        code, text = cli("reveal", self.holds_path, self.out, "-o", reveal, "--cluster", "0", "--t0", "3", "--t1", "10")
        self.assertEqual(code, 0, text)
        self.assertIn("window 3-10 s", text)
        doc = json.loads(reveal.read_text(encoding="utf-8"))
        self.assertEqual((doc["params"]["window"], doc["reveal_hold_ids"]), ([3.0, 10.0], [2]))
        code, text = cli("check", "reveal", reveal, "--holds", self.holds_path, "--contacts", self.out)
        self.assertEqual(code, 0, text)
        code, text = cli("reveal", self.holds_path, self.out, "-o", reveal, "--cluster", "0", "--t0", "10", "--t1", "3")
        self.assertEqual(code, 2)
        self.assertIn("0 <= t0 < t1", text)


if __name__ == "__main__":
    unittest.main()
