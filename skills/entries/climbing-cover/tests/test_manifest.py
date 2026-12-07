"""清单校验接缝：python scripts/cover_manifest.py check|render 的进程边界。

接缝说明见 test_contracts.py 的模块注释。规则以外的行为都不测：这里只看
退出码、stdout 的 JSON 与 render 落盘的 Markdown。不调 libtv。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / "scripts" / "cover_manifest.py"
FIXTURES = Path(__file__).parent / "fixtures"

PASS, INPUT_ERROR, FAILED, NO_DEPENDENCY = 0, 2, 3, 4


def run(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, encoding="utf-8", env=env)


def valid() -> dict:
    return json.loads((FIXTURES / "cover_manifest.valid.json").read_text(encoding="utf-8"))


def write_manifest(root: Path, manifest: dict) -> Path:
    path = root / "work" / "cover" / "cover_manifest.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


class Project:
    """一个最小项目目录：清单 + 清单指向的三张小图（都是 3:4）。"""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.manifest = valid()
        self.manifest["plate"].update(width=75, height=100)
        self.manifest["cover"].update(width=75, height=100)
        self.put_image("work/cover/source.png", 75, 100)
        self.put_image("work/cover/plate.png", 75, 100)
        self.put_image("dist/封面-力量流动.png", 75, 100)
        video = root / "assets" / "boulder-mellow-black-v3.mp4"  # 只查在不在，不读内容
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"")

    def put_image(self, rel: str, width: int, height: int) -> None:
        from PIL import Image

        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (width, height), (90, 120, 140)).save(path)

    def write(self) -> Path:
        return write_manifest(self.root, self.manifest)


class CheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Project(Path(self._tmp.name))

    def check(self, *extra: str) -> subprocess.CompletedProcess:
        return run("check", str(self.project.write()), *extra)

    def test_valid_manifest_passes(self) -> None:
        done = self.check()
        self.assertEqual((done.returncode, json.loads(done.stdout)["ok"]), (PASS, True), done.stdout + done.stderr)

    def test_schema_violation_fails_the_check(self) -> None:
        manifest = json.loads((FIXTURES / "cover_manifest.invalid.json").read_text(encoding="utf-8"))
        done = run("check", str(write_manifest(self.project.root, manifest)))
        self.assertEqual(done.returncode, FAILED)
        self.assertTrue(any(line.startswith("schema:") for line in json.loads(done.stdout)["violations"]), done.stdout)

    def test_focus_word_must_appear_in_every_platform(self) -> None:
        copy = self.project.manifest["copy"]
        copy["douyin"] = dict(copy["douyin"], title="这条黑V3讲明白了", body="起步挂高、点墙反提。")
        done = self.check()
        self.assertEqual(done.returncode, FAILED)
        self.assertTrue(any("douyin" in line and "力量流动" in line for line in json.loads(done.stdout)["violations"]), done.stdout)

    def test_claim_must_appear_in_some_platform(self) -> None:
        self.project.manifest["claims"][0]["action"] = "太空步"
        done = self.check()
        self.assertEqual(done.returncode, FAILED)
        self.assertTrue(any("太空步" in line for line in json.loads(done.stdout)["violations"]), done.stdout)

    def test_cover_that_is_not_three_by_four_fails(self) -> None:
        self.project.manifest["cover"].update(width=100, height=100)
        done = self.check()
        self.assertEqual(done.returncode, FAILED)
        self.assertTrue(any(line.startswith("cover:") for line in json.loads(done.stdout)["violations"]), done.stdout)

    def test_plate_that_is_not_three_by_four_fails(self) -> None:
        self.project.manifest["plate"].update(width=100, height=100)
        self.assertEqual(self.check().returncode, FAILED)

    def test_path_outside_the_project_fails(self) -> None:
        """视频只写项目里的本地副本：指向项目外（网络盘源片）的路径不过。"""
        self.project.manifest["source"]["video"] = "../../nas/video_20261201.mp4"
        done = self.check()
        self.assertEqual(done.returncode, FAILED)
        self.assertTrue(any("source" in line for line in json.loads(done.stdout)["violations"]), done.stdout)

    def test_without_project_flag_files_are_not_inspected(self) -> None:
        """不给 --project：只查契约与清单规则，不看盘上有没有图。"""
        (self.project.root / "dist" / "封面-力量流动.png").unlink()
        self.assertEqual(self.check().returncode, PASS)

    def test_with_project_flag_declared_sizes_must_match_the_files(self) -> None:
        done = self.check("--project", str(self.project.root))
        self.assertEqual(done.returncode, PASS, done.stdout + done.stderr)
        self.project.manifest["cover"].update(width=750, height=1000)
        done = self.check("--project", str(self.project.root))
        self.assertEqual(done.returncode, FAILED)
        self.assertTrue(any("750×1000" in line and "75×100" in line for line in json.loads(done.stdout)["violations"]), done.stdout)

    def test_with_project_flag_a_square_cover_file_fails(self) -> None:
        """清单写 3:4，盘上的成图却是方的：以文件为准报出来。"""
        self.project.put_image("dist/封面-力量流动.png", 75, 75)
        done = self.check("--project", str(self.project.root))
        self.assertEqual(done.returncode, FAILED)
        self.assertTrue(any(line.startswith("cover:") and "75×75" in line for line in json.loads(done.stdout)["violations"]), done.stdout)

    def test_with_project_flag_a_non_three_by_four_file_fails_even_when_declared_honestly(self) -> None:
        """清单如实写了方图：文件本身不是 3:4 也要报。"""
        self.project.put_image("dist/封面-力量流动.png", 75, 75)
        self.project.manifest["cover"].update(width=75, height=75)
        done = self.check("--project", str(self.project.root))
        self.assertEqual(done.returncode, FAILED)
        self.assertTrue(any(line.startswith("cover:") and "3:4" in line for line in json.loads(done.stdout)["violations"]), done.stdout)

    def test_with_project_flag_missing_file_fails(self) -> None:
        (self.project.root / "work" / "cover" / "plate.png").unlink()
        done = self.check("--project", str(self.project.root))
        self.assertEqual(done.returncode, FAILED)
        self.assertTrue(any("plate.png" in line for line in json.loads(done.stdout)["violations"]), done.stdout)

    def test_unreadable_manifest_is_an_input_error(self) -> None:
        self.assertEqual(run("check", str(self.project.root / "nope.json")).returncode, INPUT_ERROR)
        broken = self.project.root / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        self.assertEqual(run("check", str(broken)).returncode, INPUT_ERROR)


class RenderTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.manifest = valid()
        self.out = self.root / "dist" / "文案-三平台.md"

    def test_writes_three_platforms_in_order_with_verbatim_text(self) -> None:
        path = write_manifest(self.root, self.manifest)
        done = run("render", str(path), "--out", str(self.out))
        self.assertEqual(done.returncode, PASS, done.stdout + done.stderr)
        text = self.out.read_text(encoding="utf-8")
        heads = [text.index("## " + name) for name in ("小红书", "抖音", "视频号")]
        self.assertEqual(heads, sorted(heads))
        copy = self.manifest["copy"]
        for platform in ("xiaohongshu", "douyin", "weixin_channels"):
            self.assertIn(copy[platform]["title"], text)
            self.assertIn(copy[platform]["body"], text)
        self.assertIn("#攀岩 #抱石 #力量流动", text)
        header = text.splitlines()
        self.assertIn("「力量流动」", header[0])  # 首行点明主题词
        self.assertIn("**流畅衔接动作 力量流动**", header[2])  # 引导语与焦点词在封面上是两行，稿里用空格分开

    def test_refuses_a_manifest_that_fails_the_check_and_writes_nothing(self) -> None:
        self.manifest["copy"]["douyin"]["body"] = "这条黑V3没有焦点词。"
        self.manifest["copy"]["douyin"]["title"] = "这条黑V3"
        path = write_manifest(self.root, self.manifest)
        done = run("render", str(path), "--out", str(self.out))
        self.assertEqual(done.returncode, FAILED)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
