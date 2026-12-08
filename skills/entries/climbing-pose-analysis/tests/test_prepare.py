"""The public prepare seam turns producer contracts into a real-time film spec."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import jsonschema

from support import CAP, SCRIPT, SKILL, make_project, prepare_args, read


class PrepareFilmTest(unittest.TestCase):
    def test_prepare_requires_an_explicit_external_contracts_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_project(tmp)
            argv = prepare_args(paths)
            index = argv.index("--contracts-root")
            del argv[index:index + 2]
            env = dict(os.environ)
            env.pop("CLIMBING_SKILLS_ROOT", None)
            result = subprocess.run(
                [sys.executable, str(SCRIPT), *argv],
                capture_output=True, text=True, encoding="utf-8", env=env,
            )
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("--contracts-root", result.stderr)

    def test_prepare_writes_real_time_analysis_render_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_project(tmp)
            result = subprocess.run(
                [sys.executable, str(SCRIPT), *prepare_args(paths)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            work = paths["project"] / "work" / "pose-analysis"
            spec = read(work / "film.json")
            beats = read(work / "render" / "beats.json")
            timed = read(work / "render" / "narration_timed.json")
            crux = read(work / "render" / "crux.json")

            jsonschema.Draft202012Validator(read(
                SKILL / "contracts" / "film_spec.schema.json"
            )).validate(spec)
            jsonschema.Draft202012Validator(read(
                CAP / "climbing-explain-render/contracts/beats.schema.json"
            )).validate(beats)

            self.assertEqual(spec["schema"], "climbing_pose_analysis_film_v1")
            self.assertEqual(spec["source"], "assets/source.mp4")
            self.assertEqual(spec["window"], [0.0, 2.0])
            self.assertEqual(spec["output"], "segments/pose_analysis")
            self.assertTrue(all(spec["panels"].values()))
            self.assertEqual(spec["parameters"]["speed"], 1.0)
            self.assertEqual(spec["parameters"]["tail_s"], 1.0)
            self.assertEqual(spec["parameters"]["caption_max_s"], 7.0)

            self.assertEqual(crux["id"], "pose_analysis")
            self.assertEqual(crux["t0"], 0.0)
            self.assertEqual(crux["t1"], 2.0)
            self.assertEqual(beats["style"], "analysis")
            self.assertEqual(beats["kind"], "review")
            self.assertEqual(beats["speed"], {"min": 1.0, "max": 1.0})
            self.assertEqual(beats["window"], [0.0, 2.0])
            self.assertEqual(beats["tiles"], "hidden")
            self.assertEqual(len(beats["analysis"]["arrow_track"]), 1)
            self.assertEqual(list(beats["beats"]), ["r0", "r9"])

            self.assertEqual(timed["kind"], "review")
            self.assertEqual(timed["total"], 2.0)
            self.assertEqual([cue["role"] for cue in timed["cues"]], ["r0", "r9"])
            self.assertEqual(timed["cues"][-1]["end"], 2.0)
            self.assertEqual(timed["cues"][0]["terms"][0], {"term": "贴墙", "off": 0})
            self.assertTrue((work / "render" / "narration_preview.wav").is_file())
            summary = json.loads(result.stdout)
            self.assertEqual(summary["status"], "prepared")
            self.assertEqual(summary["cue_count"], 2)

    def test_real_time_film_has_no_caption_flow_anchors(self):
        """An unanchored real-time window renders as one continuous MCI chain."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_project(tmp)
            result = subprocess.run(
                [sys.executable, str(SCRIPT), *prepare_args(paths)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            beats = read(paths["project"] / "work/pose-analysis/render/beats.json")
            anchored = [role for role, beat in beats["beats"].items() if "moment" in beat]
            self.assertEqual(anchored, [])


if __name__ == "__main__":
    unittest.main()
