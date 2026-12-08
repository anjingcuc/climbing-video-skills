import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[4]
SKILL = ROOT / "skills" / "capabilities" / "climbing-crux-breakdown"


def ready_candidate():
    return {
        "id": "cand_contact_transition_0001000",
        "tech": "contact_transition",
        "origin": "candidate",
        "t0": 1.0,
        "t1": 3.0,
        "t_peak": 2.0,
        "evidence": {"limb": "lh", "off_frames": 2, "unknown_frames": 1, "off_s": 0.0667},
        "evidence_refs": [{"artifact": "contacts", "path": "holds/contacts.jsonl", "pointer": "line:31/lh"}],
        "review": {
            "status": "ready", "pose_frames": 60, "contact_frames": 60,
            "unknown_frames": 1, "both_feet_off_frames": 0,
            "route_hold_ids": [96], "invalid_hold_ids": [],
        },
    }


class ManifestCliTest(unittest.TestCase):
    def test_confirmation_is_hard_gate_and_manifest_preserves_rename(self):
        reviewed = {
            "schema": "climbing_crux_review_v1",
            "sources": {"techniques": "pose/techniques.json", "biomech": "pose/biomech.json",
                        "holds": "holds/holds.json", "contacts": "holds/contacts.jsonl"},
            "user_directed": [],
            "candidates": [ready_candidate()],
        }
        selection = {
            "candidate_id": "cand_contact_transition_0001000",
            "id": "crux_side_on_start",
            "tech": "side_on",
            "vision_check": "起止与峰值帧均可见侧身，左手离开是明确 off。",
        }
        confirmation = {
            "status": "pending",
            "selected": [selection],
            "superseded": [{
                "id": "cand_contact_transition_0001000", "tech": "contact_transition",
                "superseded_by": {"id": "crux_side_on_start", "tech": "side_on"},
                "reason": "用户把泛化的接触转移更正为侧身。",
            }],
            "authorized_by": "user", "authorization": "确认难点名称与窗口。",
            "confirmed_at": "2026-12-08T13:00:00+08:00", "note": "只选一个难点。",
        }
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            reviewed_path = tmp / "reviewed.json"
            confirmation_path = tmp / "confirmation.json"
            output = tmp / "crux" / "manifest.json"
            reviewed_path.write_text(json.dumps(reviewed), encoding="utf-8")
            confirmation_path.write_text(json.dumps(confirmation), encoding="utf-8")
            command = [
                sys.executable, str(SKILL / "scripts" / "export_manifest.py"), "build",
                "--candidates", str(reviewed_path), "--confirmation", str(confirmation_path),
                "--video", "assets/source.mp4", "--route-color", "black",
                "--route-file", "holds/reveal.json", "--output", str(output),
            ]
            pending = subprocess.run(command, text=True, capture_output=True, check=False)
            self.assertNotEqual(pending.returncode, 0)
            self.assertFalse(output.exists())

            confirmation["status"] = "confirmed"
            confirmation_path.write_text(json.dumps(confirmation), encoding="utf-8")
            confirmed = subprocess.run(command, text=True, capture_output=True, check=False)
            self.assertEqual(confirmed.returncode, 0, confirmed.stderr)
            manifest = json.loads(output.read_text(encoding="utf-8"))
            schema = json.loads((SKILL / "contracts" / "crux_manifest.schema.json").read_text(encoding="utf-8"))
            Draft202012Validator(schema).validate(manifest)
            self.assertEqual(manifest["confirmation"]["selected_ids"], ["crux_side_on_start"])
            self.assertEqual(manifest["selected"][0]["tech"], "side_on")
            self.assertEqual(manifest["selected"][0]["evidence"]["route_hold_ids"], [96])
            self.assertEqual(manifest["superseded"][0]["superseded_by"]["tech"], "side_on")
            self.assertTrue(manifest["superseded"][0]["evidence_refs"])

            instance = tmp / "crux" / "plan" / "crux_side_on_start" / "crux.json"
            exported = subprocess.run(
                [sys.executable, str(SKILL / "scripts" / "export_manifest.py"), "instance",
                 str(output), "--crux-id", "crux_side_on_start", "--output", str(instance)],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(exported.returncode, 0, exported.stderr)
            raw = json.loads(instance.read_text(encoding="utf-8"))
            self.assertEqual(raw["id"], "crux_side_on_start")
            self.assertEqual(raw["evidence"]["route_hold_ids"], [96])

            unconfirmed = copy.deepcopy(manifest)
            unconfirmed["confirmation"]["status"] = "pending"
            output.write_text(json.dumps(unconfirmed), encoding="utf-8")
            blocked = subprocess.run(
                [sys.executable, str(SKILL / "scripts" / "export_manifest.py"), "instance",
                 str(output), "--crux-id", "crux_side_on_start", "--output", str(tmp / "blocked.json")],
                text=True, capture_output=True, check=False,
            )
            self.assertNotEqual(blocked.returncode, 0)
            self.assertFalse((tmp / "blocked.json").exists())


if __name__ == "__main__":
    unittest.main()
