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
        env["CLIMBING_HF_ENV"] = os.devnull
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
    def test_prepare_parses_srt_and_writes_project_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "caption-smoke-1208"
            video = project / "assets" / "source.mp4"
            subtitles = project / "subs" / "subtitles.srt"
            design = project / "work" / "caption-motion" / "design.md"
            video.parent.mkdir(parents=True)
            subtitles.parent.mkdir(parents=True)
            design.parent.mkdir(parents=True)
            video.write_bytes(b"fixture video bytes")
            design.write_text("# 设计方案\n色彩、字级、四级字幕、六动效与安全区。\n", encoding="utf-8")
            subtitles.write_text(
                "1\n00:00:00,000 --> 00:00:01,200\n反提起步\n\n"
                "2\n00:00:01,200 --> 00:00:03,500\n交叉脚\n",
                encoding="utf-8",
            )
            (project / "assets" / "identity.json").write_text(json.dumps([{
                "local_copy": str(video.resolve()),
                "match": True,
                "media": {
                    "path": str(video.resolve()), "sha256": "0" * 64,
                    "duration": 3.0, "width": 1080, "height": 1920, "fps": 30.0,
                },
            }]), encoding="utf-8")

            result = self.run_cli(
                "prepare", "--project", project, "--video", video,
                "--subtitles", subtitles, "--design", design,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            captions = json.loads((design.parent / "captions.json").read_text(encoding="utf-8"))
            self.assertEqual(captions, [
                {"idx": 1, "start": 0.0, "end": 1.2, "text": "反提起步"},
                {"idx": 2, "start": 1.2, "end": 3.0, "text": "交叉脚"},
            ])
            manifest = json.loads((design.parent / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest, {
                "schema": "climbing_caption_motion_manifest_v1",
                "video": "assets/source.mp4",
                "subtitles": "subs/subtitles.srt",
                "design": "work/caption-motion/design.md",
                "captions": "work/caption-motion/captions.json",
                "plan": "work/caption-motion/PLAN.md",
                "generator": "work/caption-motion/build.mjs",
                "composition": "work/caption-motion/public/index.html",
                "duration": 3.0,
                "fps": 30.0,
                "caption_count": 2,
            })
    def test_check_enforces_plan_gate(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "caption-smoke-1208"
            work = project / "work" / "caption-motion"
            for relative in (
                "assets/source.mp4", "subs/subtitles.srt",
                "work/caption-motion/design.md", "work/caption-motion/captions.json",
            ):
                path = project / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("fixture", encoding="utf-8")
            fixtures = Path(__file__).resolve().parent / "fixtures"
            (work / "manifest.json").write_text(
                (fixtures / "caption_motion.valid.json").read_text(encoding="utf-8"), encoding="utf-8")
            (work / "captions.json").write_text(
                (fixtures / "captions.valid.json").read_text(encoding="utf-8"), encoding="utf-8")

            missing = self.run_cli("check", "--project", project, "--stage", "plan")
            self.assertEqual(missing.returncode, 2, missing.stderr)
            self.assertIn("PLAN.md", missing.stderr)

            (work / "PLAN.md").write_text(
                "## 全片结构图\n## 预算台账\n## 逐句字幕决策表\n", encoding="utf-8")
            invalid = self.run_cli("check", "--project", project, "--stage", "plan")
            self.assertEqual(invalid.returncode, 3, invalid.stderr)
            self.assertIn("元素落位总表", invalid.stderr)

            (work / "PLAN.md").write_text(
                "## 全片结构图\n## 预算台账\n## 逐句字幕决策表\n## 元素落位总表\n", encoding="utf-8")
            valid = self.run_cli("check", "--project", project, "--stage", "plan")
            self.assertEqual(valid.returncode, 0, valid.stderr)
            self.assertIn('"stage": "plan"', valid.stdout)
    def test_render_forwards_to_explicit_hyperframes_binary(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            work = root / "work" / "caption-motion"
            work.mkdir(parents=True)
            output = root / "dist" / "preview-1080.mp4"
            binary = root / "hyperframes-fixture.py"
            binary.write_text(
                "import json, sys\n"
                "from pathlib import Path\n"
                "args = sys.argv[1:]\n"
                "Path('argv.json').write_text(json.dumps(args), encoding='utf-8')\n"
                "out = Path(args[args.index('-o') + 1])\n"
                "out.parent.mkdir(parents=True, exist_ok=True)\n"
                "out.write_bytes(b'fake playable mp4')\n",
                encoding="utf-8",
            )

            result = self.run_cli(
                "render", "--hyperframes-bin", binary, "--node", sys.executable,
                "--cwd", work, "--composition", "public", "--output", output, "--fps", 30,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            forwarded = json.loads((work / "argv.json").read_text(encoding="utf-8"))
            self.assertEqual(forwarded, [
                "render", "public", "-o", str(output.resolve()), "--fps", "30",
                "--gpu", "--browser-gpu",
            ])
            self.assertEqual(output.read_bytes(), b"fake playable mp4")

    def test_render_delegates_to_shared_launcher_without_hyperframes_binary(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            work = root / "work" / "caption-motion"
            work.mkdir(parents=True)
            output = root / "dist" / "preview-1080.mp4"
            launcher = root / "launcher-fixture.py"
            launcher.write_text(
                "import json, sys\n"
                "from pathlib import Path\n"
                "Path('launcher-argv.json').write_text(json.dumps(sys.argv[1:]), encoding='utf-8')\n"
                "args = sys.argv[sys.argv.index('--') + 1:]\n"
                "out = Path(args[args.index('-o') + 1])\n"
                "out.parent.mkdir(parents=True, exist_ok=True)\n"
                "out.write_bytes(b'remote playable mp4')\n",
                encoding="utf-8",
            )

            result = self.run_cli(
                "render", "--hf-launcher", launcher, "--hf-version", "0.10.45",
                "--cwd", work, "--composition", "public", "--output", output, "--fps", 30,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            forwarded = json.loads((work / "launcher-argv.json").read_text(encoding="utf-8"))
            self.assertIn("--version", forwarded)
            self.assertIn("0.10.45", forwarded)
            self.assertNotIn("--bin", forwarded)
            self.assertEqual(forwarded[forwarded.index("--") + 1:], [
                "render", "public", "-o", str(output.resolve()), "--fps", "30",
                "--gpu", "--browser-gpu",
            ])
            self.assertEqual(output.read_bytes(), b"remote playable mp4")

    def test_prepare_accepts_srt_shaped_txt(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "caption-smoke-1208"
            video = project / "assets" / "source.mp4"
            subtitles = project / "subs" / "subtitles.txt"
            design = project / "work" / "caption-motion" / "design.md"
            video.parent.mkdir(parents=True)
            subtitles.parent.mkdir(parents=True)
            design.parent.mkdir(parents=True)
            video.write_bytes(b"fixture video bytes")
            design.write_text("设计方案", encoding="utf-8")
            subtitles.write_text(
                "00:00:00,000 --> 00:00:01,000\n先挂脚\n\n"
                "00:00:01,000 --> 00:00:02,800\n再反提\n",
                encoding="utf-8",
            )
            (project / "assets" / "identity.json").write_text(json.dumps([{
                "local_copy": str(video.resolve()), "match": True,
                "media": {"duration": 3.0, "fps": 30.0},
            }]), encoding="utf-8")

            result = self.run_cli(
                "prepare", "--project", project, "--video", video,
                "--subtitles", subtitles, "--design", design,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            captions = json.loads((design.parent / "captions.json").read_text(encoding="utf-8"))
            self.assertEqual(captions, [
                {"idx": 1, "start": 0.0, "end": 1.0, "text": "先挂脚"},
                {"idx": 2, "start": 1.0, "end": 2.8, "text": "再反提"},
            ])
    def test_prepare_rejects_out_of_order_subtitles(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "caption-smoke-1208"
            video = project / "assets" / "source.mp4"
            subtitles = project / "subs" / "subtitles.srt"
            design = project / "work" / "caption-motion" / "design.md"
            video.parent.mkdir(parents=True)
            subtitles.parent.mkdir(parents=True)
            design.parent.mkdir(parents=True)
            video.write_bytes(b"fixture video bytes")
            design.write_text("设计方案", encoding="utf-8")
            subtitles.write_text(
                "1\n00:00:01,000 --> 00:00:02,000\n后一句\n\n"
                "2\n00:00:00,500 --> 00:00:01,500\n先一句却排在后面\n",
                encoding="utf-8",
            )
            (project / "assets" / "identity.json").write_text(json.dumps([{
                "local_copy": str(video.resolve()), "match": True,
                "media": {"duration": 3.0, "fps": 30.0},
            }]), encoding="utf-8")

            result = self.run_cli(
                "prepare", "--project", project, "--video", video,
                "--subtitles", subtitles, "--design", design,
            )

            self.assertEqual(result.returncode, 3, result.stderr)
            self.assertIn("时间码顺序", result.stderr)
            self.assertFalse((design.parent / "captions.json").exists())


if __name__ == "__main__":
    unittest.main()
