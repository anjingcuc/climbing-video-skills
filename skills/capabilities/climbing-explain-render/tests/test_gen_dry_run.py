import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import jsonschema


SKILL = Path(__file__).resolve().parents[1]
RUN = SKILL / "scripts" / "run.py"


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def validate(value, schema_name):
    schema = json.loads((SKILL / "contracts" / schema_name).read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema).validate(value)


class GeneratedAngleDryRunTests(unittest.TestCase):
    def test_gen_is_dispatched_by_run_without_a_forwarding_module(self):
        self.assertFalse((SKILL / "scripts" / "gen_run.py").exists())
        result = subprocess.run(
            [sys.executable, str(RUN), "gen", "--help"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("plan|refs|generate|composite", result.stdout)

    def test_plan_and_refs_dry_run_write_only_schema_valid_plans(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            crux = root / "crux.json"
            biomech = root / "biomech.json"
            contacts = root / "contacts.jsonl"
            cues = root / "narration_timed.json"
            principle = root / "principle.json"
            write_json(crux, {"id": "drop_knee", "tech": "drop_knee", "t0": 10.0, "t1": 16.0, "t_peak": 14.0})
            write_json(biomech, {
                "schema": "climbing_biomech_v1", "stats": {"duration_s": 60.0},
                "frames": [
                    {"t": 10.0, "com": [500, 600]}, {"t": 10.4, "com": [500, 580]},
                    {"t": 11.0, "com": [500, 540]}, {"t": 14.0, "com": [500, 500]},
                ],
            })
            contact_rows = [
                {"kind": "meta", "schema": "climbing_contacts_v1"},
                {"kind": "frame", "t": 10.0, **{limb: {"status": "off", "hold_id": None} for limb in ("lh", "rh", "lf", "rf")}},
                {"kind": "frame", "t": 10.4, **{limb: {"status": "on", "hold_id": 7} for limb in ("lh", "rh", "lf", "rf")}},
            ]
            contacts.write_text("\n".join(json.dumps(row) for row in contact_rows) + "\n", encoding="utf-8")
            write_json(cues, {
                "schema": "climbing_narration_timed_v1", "kind": "principle", "total": 10.2,
                "cues": [
                    {"role": "hook", "text": "为什么这一下要折膝？", "start": 0.3, "end": 3.3, "dur": 3.0, "wav": "wav/hook.wav"},
                    {"role": "step1", "text": "右脚踩高，折膝送髋。", "start": 3.75, "end": 6.75, "dur": 3.0, "wav": "wav/step1.wav"},
                    {"role": "principle", "text": "膝盖转向能帮助髋部贴墙。", "start": 7.2, "end": 10.2, "dur": 3.0, "wav": "wav/principle.wav"},
                ],
            })
            write_json(principle, {
                "name_zh": "折膝", "principle_short": "转髋贴墙",
                "steps": [{"t": "折膝送髋", "d": "右脚踩高后折膝送髋"}],
            })
            segment = root / "segments" / "drop_knee"
            missing = root / "missing-bin"
            env = dict(os.environ, CLIMBING_LIBTV=str(missing), PYTHONDONTWRITEBYTECODE="1")
            planned = subprocess.run([
                sys.executable, str(RUN), "gen", "plan", "--crux", str(crux),
                "--biomech", str(biomech), "--contacts", str(contacts), "--cues", str(cues),
                "--principle", str(principle), "--out-dir", str(segment),
                "--appearance", "浅色上衣、深色长裤", "--dry-run",
            ], capture_output=True, text=True, encoding="utf-8", env=env, check=False)
            self.assertEqual(planned.returncode, 0, planned.stdout + planned.stderr)
            shots = json.loads((segment / "shots.json").read_text(encoding="utf-8"))
            beats = json.loads((segment / "beats.json").read_text(encoding="utf-8"))
            validate(shots, "shots.schema.json")
            validate(beats, "beats.schema.json")
            self.assertTrue(shots["dry_run"])
            self.assertEqual([shot["role"] for shot in shots["shots"]], ["hook", "step1", "principle"])
            self.assertEqual(shots["shots"][1]["angle"], "close_feet")
            self.assertNotEqual(shots["shots"][1]["angle"], shots["shots"][2]["angle"])
            self.assertEqual(shots["shots"][1]["moment"], 14.0)

            refs_dir = segment / "references"
            referenced = subprocess.run([
                sys.executable, str(RUN), "gen", "refs", "--shots", str(segment / "shots.json"),
                "--video", str(root / "assets" / "local-copy.mp4"), "--out-dir", str(refs_dir),
                "--dry-run", "--ffmpeg", str(missing), "--ffprobe", str(missing),
            ], capture_output=True, text=True, encoding="utf-8", env=env, check=False)
            self.assertEqual(referenced.returncode, 0, referenced.stdout + referenced.stderr)
            refs = json.loads((refs_dir / "refs.json").read_text(encoding="utf-8"))
            validate(refs, "refs.schema.json")
            self.assertEqual(refs["mode"], "dry-run")
            self.assertEqual([clip["role"] for clip in refs["clips"]], ["hook", "step1", "principle"])
            self.assertTrue(all(clip["status"] == "planned" for clip in refs["clips"]))
            self.assertEqual(refs["shots_sha256"], hashlib.sha256((segment / "shots.json").read_bytes()).hexdigest())
            self.assertFalse(list(refs_dir.glob("*.mp4")) + list(refs_dir.glob("*.jpg")))
            self.assertFalse((segment / "generation" / "gen.json").exists())

            generated = subprocess.run([
                sys.executable, str(RUN), "gen", "generate", "--shots", str(segment / "shots.json"),
                "--refs", str(refs_dir), "--out-dir", str(segment / "generation"),
                "--dry-run", "--libtv", str(missing),
            ], capture_output=True, text=True, encoding="utf-8", env=env, check=False)
            self.assertEqual(generated.returncode, 0, generated.stdout + generated.stderr)
            generation_plan = json.loads((segment / "generation" / "plan.json").read_text(encoding="utf-8"))
            self.assertEqual(generation_plan["jobs"], 2)
            self.assertEqual(generation_plan["minimum_libtv"], "1.2.0")
            self.assertEqual(generation_plan["shots"], ["hook", "step1", "principle"])
            self.assertFalse((segment / "generation" / "gen.json").exists())
            self.assertFalse((segment / "generation" / "libtv").exists())


if __name__ == "__main__":
    unittest.main()
