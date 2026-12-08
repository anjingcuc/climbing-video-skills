import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SKILL = Path(__file__).resolve().parents[1]
RUN = SKILL / "scripts" / "run.py"
FIXTURES = SKILL / "tests" / "fixtures"


class GeneratedAngleCompositeTests(unittest.TestCase):
    def test_composite_uses_local_assets_and_writes_only_draft_meta(self):
        with tempfile.TemporaryDirectory() as raw:
            segment = Path(raw) / "segments" / "drop_knee"
            real = segment / "real"
            fitted = segment / "shots"
            generation = segment / "generation"
            real.mkdir(parents=True)
            fitted.mkdir()
            generation.mkdir()
            shutil.copyfile(FIXTURES / "shots.gen.valid.json", segment / "shots.json")
            shutil.copyfile(FIXTURES / "beats.gen.valid.json", segment / "beats.json")
            (real / "retimed.mp4").write_bytes(b"real-video-placeholder")
            (real / "narration_track.wav").write_bytes(b"audio-placeholder")
            (real / "narration.json").write_text("[]", encoding="utf-8")
            real_data = {
                "dur": 11.2, "fps": 30, "n": 336, "crop": [0, 0, 1080, 1920],
                "anchor_x": 0.54, "anchor_y": 0.47, "frames": [],
                "principle": {"short": "转髋贴墙", "citation": "通用生物力学"},
                "cues": [], "seg": [], "pieces": [], "flow_anchors": [],
            }
            (real / "data.js").write_text("window.__EXPL = " + json.dumps(real_data, ensure_ascii=False) + ";", encoding="utf-8")
            (real / "meta.draft.json").write_text(json.dumps({"narration_timed": "narration/narration_timed.json", "hook_window": [1.0, 2.0]}), encoding="utf-8")
            fit_shots = []
            for index, role in enumerate(("hook", "step1", "principle")):
                (fitted / (role + ".mp4")).write_bytes(b"fitted-placeholder")
                fit_shots.append({"role": role, "out_dur": 3.0, "window": [index * 3.0, (index + 1) * 3.0]})
            (fitted / "fit.json").write_text(json.dumps({"fps": 30, "shots": fit_shots}), encoding="utf-8")
            (generation / "gen.json").write_text(json.dumps({"shots": {}, "canvas": {"url": "https://example.invalid/canvas"}}), encoding="utf-8")

            result = subprocess.run([
                sys.executable, str(RUN), "gen", "composite", "--shots", str(segment / "shots.json"),
                "--out-dir", str(segment),
            ], capture_output=True, text=True, encoding="utf-8", check=False)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((segment / "index.html").is_file())
            self.assertTrue((segment / "data.js").is_file())
            self.assertTrue((segment / "meta.draft.json").is_file())
            self.assertFalse((segment / "meta.json").exists())
            html = (segment / "index.html").read_text(encoding="utf-8")
            self.assertNotIn("cdn.jsdelivr", html)
            self.assertIn("G.tokens", html)
            self.assertEqual((segment / "gsap.min.js").read_bytes(), (SKILL / "assets" / "gsap.min.js").read_bytes())
            composition = json.loads((segment / "data.js").read_text(encoding="utf-8").split("=", 1)[1].rstrip(";"))
            self.assertEqual(composition["tokens"]["schema"], "climbing_design_tokens_v1")
            self.assertEqual(composition["kind"], "gen_angle_explainer")


if __name__ == "__main__":
    unittest.main()
