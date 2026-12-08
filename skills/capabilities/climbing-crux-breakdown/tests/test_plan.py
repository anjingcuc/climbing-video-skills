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
TIMED = ROOT / "skills" / "capabilities" / "climbing-narration" / "tests" / "fixtures" / "narration_timed.valid.json"
BEATS_SCHEMA = ROOT / "skills" / "capabilities" / "climbing-explain-render" / "contracts" / "beats.schema.json"


def manifest():
    return {
        "schema": "climbing_crux_manifest_v1", "video": "assets/source.mp4", "route_color": "black",
        "route_file": "holds/reveal.json", "candidates_file": "crux/reviewed.json", "user_directed": [],
        "selected": [{
            "id": "crux_drop_knee", "origin": "candidate", "tech": "drop_knee",
            "t0": 1.0, "t1": 3.0, "t_peak": 2.0,
            "refine": {"status": "ready", "pose_frames": 60, "contact_frames": 60,
                       "unknown_frames": 1, "both_feet_off_frames": 0,
                       "route_hold_ids": [96], "invalid_hold_ids": []},
            "evidence": {"kind": "candidate + pose + GRIP + visual", "route_hold_ids": [96],
                         "vision_check": "峰值帧确认折膝。", "pose_note": "姿态与接触连续。",
                         "refs": [{"artifact": "biomech", "path": "pose/biomech.json", "pointer": "/frames/60"}]},
        }],
        "superseded": [],
        "confirmation": {"status": "confirmed", "selected_ids": ["crux_drop_knee"],
                         "authorized_by": "user", "authorization": "确认。",
                         "confirmed_at": "2026-12-08T13:00:00+08:00", "note": "只选一个。"},
    }


class PlanCliTest(unittest.TestCase):
    def test_confirmed_manifest_and_timed_narration_make_direction_and_beats(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            manifest_path = tmp / "crux" / "manifest.json"
            manifest_path.parent.mkdir(parents=True)
            manifest_path.write_text(json.dumps(manifest()), encoding="utf-8")
            output = tmp / "crux" / "plan" / "crux_drop_knee" / "direction.json"
            command = [
                sys.executable, str(SKILL / "scripts" / "plan.py"), str(manifest_path),
                "--crux-id", "crux_drop_knee", "--narration", str(TIMED), "--output", str(output),
            ]
            confirmed = subprocess.run(command, text=True, capture_output=True, check=False)
            self.assertEqual(confirmed.returncode, 0, confirmed.stderr)
            direction = json.loads(output.read_text(encoding="utf-8"))
            schema = json.loads((SKILL / "contracts" / "direction.schema.json").read_text(encoding="utf-8"))
            Draft202012Validator(schema).validate(direction)
            self.assertEqual(direction["crux_id"], "crux_drop_knee")
            self.assertEqual(direction["tokens"], {"schema": "climbing_design_tokens_v1", "tiles": "top-right"})
            moments = [cue["moment"] for cue in direction["cues"]]
            self.assertEqual(moments, sorted(moments))
            self.assertEqual(len(set(moments)), len(moments))
            self.assertEqual(direction["cues"][0]["start"], 0.3)
            self.assertEqual(direction["cues"][0]["dur"], 2.4)
            for cue in direction["cues"]:
                self.assertLess(cue["slow_motion"]["src"][0], cue["moment"])
                self.assertGreater(cue["slow_motion"]["src"][1], cue["moment"])
                self.assertTrue(cue["evidence_refs"])
            beats = json.loads((output.parent / "beats.json").read_text(encoding="utf-8"))
            Draft202012Validator(json.loads(BEATS_SCHEMA.read_text(encoding="utf-8"))).validate(beats)
            self.assertEqual(beats["window"], [1.0, 3.0])
            self.assertTrue((output.parent / "crux.json").exists())

            pending = copy.deepcopy(manifest())
            pending["confirmation"]["status"] = "pending"
            manifest_path.write_text(json.dumps(pending), encoding="utf-8")
            blocked_output = tmp / "blocked" / "direction.json"
            blocked = subprocess.run(command[:-1] + [str(blocked_output)], text=True, capture_output=True, check=False)
            self.assertNotEqual(blocked.returncode, 0)
            self.assertFalse(blocked_output.exists())


if __name__ == "__main__":
    unittest.main()
