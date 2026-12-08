"""The public check seam accepts only playable, contract-ready analysis films."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import SCRIPT, SKILL, make_project, prepare_args, read, write

sys.path.insert(0, str(SKILL / "scripts"))
import make_film  # noqa: E402


def ffprobe(path):
    result = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries",
        "stream=codec_type,width,height,avg_frame_rate:format=duration",
        "-of", "json", str(path),
    ], check=True, capture_output=True, text=True, encoding="utf-8")
    return json.loads(result.stdout)


class CheckFilmTest(unittest.TestCase):
    def test_check_runs_without_any_sibling_skill_contracts(self):
        """The public check CLI must not scan ancestors for producer skills."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, segment, _ = self.make_segment(tmp)
            isolated = Path(tmp) / "isolated" / "climbing-pose-analysis"
            (isolated / "scripts").mkdir(parents=True)
            (isolated / "contracts").mkdir()
            shutil.copyfile(SCRIPT, isolated / "scripts" / "make_film.py")
            shutil.copyfile(
                SKILL / "contracts" / "film_spec.schema.json",
                isolated / "contracts" / "film_spec.schema.json",
            )
            env = dict(os.environ)
            env.pop("CLIMBING_SKILLS_ROOT", None)
            result = subprocess.run(
                [sys.executable, str(isolated / "scripts" / "make_film.py"),
                 *self.check_args(paths)],
                capture_output=True, text=True, encoding="utf-8", env=env,
                cwd=isolated, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(read(segment / "verification.json")["status"], "verified")

    def make_segment(self, root):
        paths = make_project(root)
        prepared = subprocess.run(
            [sys.executable, str(SCRIPT), *prepare_args(paths)],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(prepared.returncode, 0, prepared.stderr)
        project = paths["project"]
        segment = project / "segments" / "pose_analysis"
        segment.mkdir(parents=True)
        shutil.copyfile(project / "work/pose-analysis/render/beats.json", segment / "beats.json")
        final = segment / "final.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=black:s=1080x1920:r=30:d=3",
            "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono:d=3",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(final),
        ], check=True, capture_output=True)
        media = ffprobe(final)
        meta = {
            "schema": "climbing_explain_segment_v1", "crux_id": "pose_analysis",
            "branch": "analysis", "style": "analysis", "timing": "flow",
            "video": {
                "path": "final.mp4", "sha256": hashlib.sha256(final.read_bytes()).hexdigest(),
                "duration": 3.0, "width": 1080, "height": 1920, "fps": 30.0,
            },
            "beats": "beats.json",
            "tokens": {"schema": "climbing_design_tokens_v1", "tiles": "hidden"},
            "hyperframes": {"version": "0.9.84"}, "source_time_monotonic": True,
            "n_frames": 90,
            "segments": [
                {"beat": "r0", "mode": "play", "out_t0": 0.0, "out_t1": 2.0,
                 "src_t0": 0.0, "src_t1": 2.0, "speed": 1.0},
                {"beat": "tail", "mode": "hold", "out_t0": 2.0, "out_t1": 3.0,
                 "src_t0": 2.0, "src_t1": 2.0, "speed": 0.0},
            ],
            "citation": "教练原声",
        }
        write(segment / "meta.json", meta)
        beats = read(segment / "beats.json")
        data = {
            "frames": [{"t": i / 30.0} for i in range(90)],
            "analysis": {
                "panels": dict(beats["analysis"]["panels"]),
                "captions": [{"start": 0.0, "end": 0.9}, {"start": 1.0, "end": 2.0}],
                "events": [],
            },
        }
        (segment / "data.js").write_text(
            "window.__EXPL = " + json.dumps(data, ensure_ascii=False) + ";", encoding="utf-8")
        return paths, segment, media

    def check_args(self, paths):
        return [
            "check", "--project", str(paths["project"]),
            "--spec", str(paths["project"] / "work/pose-analysis/film.json"),
            "--segment", str(paths["project"] / "segments/pose_analysis"),
        ]

    def test_check_verifies_contract_media_and_panels(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths, segment, _ = self.make_segment(tmp)
            result = subprocess.run(
                [sys.executable, str(SCRIPT), *self.check_args(paths)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            report = read(segment / "verification.json")
            self.assertEqual(report["status"], "verified")
            self.assertEqual(report["video"]["width"], 1080)
            self.assertEqual(report["video"]["height"], 1920)
            self.assertEqual(report["video"]["fps"], 30.0)
            self.assertTrue(report["checks"]["decode"])
            self.assertTrue(report["checks"]["audio"])
            self.assertTrue(report["checks"]["panels"])
            self.assertTrue(report["checks"]["source_time_monotonic"])

    def test_check_rejects_disabled_panel_without_ready_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths, segment, _ = self.make_segment(tmp)
            data_path = segment / "data.js"
            data = json.loads(data_path.read_text(encoding="utf-8")[len("window.__EXPL = "):-1])
            data["analysis"]["panels"]["contacts"] = False
            data_path.write_text("window.__EXPL = " + json.dumps(data) + ";", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), *self.check_args(paths)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(result.returncode, 3, result.stderr)
            self.assertIn("contacts", result.stderr)
            self.assertFalse((segment / "verification.json").exists())


if __name__ == "__main__":
    unittest.main()
