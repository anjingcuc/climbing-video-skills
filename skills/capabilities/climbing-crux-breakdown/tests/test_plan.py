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
TIMED_REVIEW = ROOT / "skills" / "capabilities" / "climbing-narration" / "tests" / "fixtures" / "narration_timed.review.valid.json"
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
            self.assertEqual(direction["crux"], "crux/crux_drop_knee.json")
            retired = copy.deepcopy(direction)
            retired["crux"] = "crux.json"
            self.assertFalse(Draft202012Validator(schema).is_valid(retired))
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
            self.assertTrue((tmp / "crux" / "crux_drop_knee.json").is_file())
            self.assertFalse((output.parent / "crux.json").exists())

            pending = copy.deepcopy(manifest())
            pending["confirmation"]["status"] = "pending"
            manifest_path.write_text(json.dumps(pending), encoding="utf-8")
            blocked_output = tmp / "blocked" / "direction.json"
            blocked = subprocess.run(command[:-1] + [str(blocked_output)], text=True, capture_output=True, check=False)
            self.assertNotEqual(blocked.returncode, 0)
            self.assertFalse(blocked_output.exists())

    def test_omitted_optional_cues_keep_the_existing_peak_anchor_math(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            manifest_path = tmp / "crux" / "manifest.json"
            manifest_path.parent.mkdir(parents=True)
            manifest_path.write_text(json.dumps(manifest()), encoding="utf-8")
            output = tmp / "crux" / "plan" / "crux_drop_knee" / "direction.json"
            result = subprocess.run(
                [sys.executable, str(SKILL / "scripts" / "plan.py"), str(manifest_path),
                 "--crux-id", "crux_drop_knee", "--narration", str(TIMED), "--output", str(output)],
                text=True, capture_output=True, check=False,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            direction = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual([cue["role"] for cue in direction["cues"]],
                             ["hook", "step1", "principle"])
            self.assertEqual([cue["moment"] for cue in direction["cues"]], [1.5, 2.0, 2.5])
            self.assertEqual(direction["cues"][1]["moment"], 2.0)
            self.assertEqual([cue["slow_motion"]["src"] for cue in direction["cues"]],
                             [[1.0, 1.75], [1.75, 2.25], [2.25, 3.0]])

    def test_review_direction_enforces_good_fix_structure(self):
        content = {
            "g1": {"label": "脚点稳定", "source": "通用生物力学"},
            "f1": {"label": "出手时机", "source": "《示例书》p.12", "correct": "先蹬直右腿再出手"},
            "f2": {"label": "重心跟进", "source": "通用生物力学", "correct": "手到位后髋跟上去"},
        }
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            manifest_path = tmp / "crux" / "manifest.json"
            manifest_path.parent.mkdir(parents=True)
            manifest_path.write_text(json.dumps(manifest()), encoding="utf-8")
            content_path = tmp / "review-content.json"
            content_path.write_text(json.dumps(content), encoding="utf-8")
            output = tmp / "crux" / "plan" / "review_crux_drop_knee" / "direction.json"
            result = subprocess.run(
                [sys.executable, str(SKILL / "scripts" / "plan.py"), str(manifest_path),
                 "--crux-id", "crux_drop_knee", "--narration", str(TIMED_REVIEW),
                 "--kind", "review", "--review-content", str(content_path), "--output", str(output)],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            direction = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(direction["segment_id"], "review_crux_drop_knee")
            self.assertEqual(direction["crux"], "crux/review_crux_drop_knee.json")
            self.assertTrue((tmp / "crux" / "review_crux_drop_knee.json").is_file())
            self.assertFalse((output.parent / "crux.json").exists())
            schema = json.loads((SKILL / "contracts" / "direction.schema.json").read_text(encoding="utf-8"))
            validator = Draft202012Validator(schema)
            validator.validate(direction)
            f1 = next(cue for cue in direction["cues"] if cue["role"] == "f1")
            self.assertEqual(f1["correct"], "先蹬直右腿再出手")
            beats = json.loads((output.parent / "beats.json").read_text(encoding="utf-8"))
            self.assertEqual(beats["beats"]["f1"]["correct"], "先蹬直右腿再出手")

            invalid = copy.deepcopy(direction)
            next(cue for cue in invalid["cues"] if cue["role"] == "f1").pop("correct")
            self.assertFalse(validator.is_valid(invalid), "review 的 fN 缺少正确做法必须被 schema 拒绝")


if __name__ == "__main__":
    unittest.main()
