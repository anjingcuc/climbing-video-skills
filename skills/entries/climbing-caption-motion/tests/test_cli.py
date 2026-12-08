from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SKILL_DIR = Path(__file__).resolve().parents[1]
RUN_PY = SKILL_DIR / "scripts" / "run.py"


class CaptionMotionCliTest(unittest.TestCase):
    def run_cli(self, *args: object) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            [sys.executable, "-B", str(RUN_PY), *(str(arg) for arg in args)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            check=False,
        )

    def test_prepare_reports_every_missing_prerequisite(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "caption-smoke-1208"
            result = self.run_cli(
                "prepare",
                "--project", project,
                "--video", project / "assets" / "source.mp4",
                "--subtitles", project / "subs" / "subtitles.srt",
                "--design", project / "work" / "caption-motion" / "design.md",
            )

            self.assertEqual(result.returncode, 2, result.stderr)
            for label in ("视频", "带时间码字幕", "设计方案"):
                self.assertIn(label, result.stderr)
            self.assertFalse((project / "work" / "caption-motion" / "captions.json").exists())
            self.assertFalse((project / "work" / "caption-motion" / "manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
