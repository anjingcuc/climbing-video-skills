"""scripts/install.py 的接缝测试：只通过命令行观察安装副本、安装清单与退出码。

每个测试都在临时仓库（skills/entries/ 下放夹具）与临时技能目录里进行，不碰真实的
~/.agents/skills。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
INSTALL = SCRIPTS / "install.py"
MANIFEST_NAME = ".climbing-skills-install.json"
DEMO_FILES = ["SKILL.md", "references/LONG.md", "references/NOTES.md", "scripts/data/table.json", "scripts/run.py"]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class InstallCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name) / "repo"
        self.dest = Path(self._tmp.name) / "agents-skills"
        self.backup = Path(self._tmp.name) / "backup"
        self.dest.mkdir()

    def skill(self, fixture: str = "compliant", group: str = "entries") -> Path:
        """把夹具技能复制进临时仓库，返回仓库里的技能目录。"""
        dest = self.repo / "skills" / group
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copytree(FIXTURES / fixture, dest, dirs_exist_ok=True)
        return dest / "climbing-demo"

    def install(self, *args: str):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        proc = subprocess.run(
            [sys.executable, str(INSTALL), "--repo", str(self.repo), "--dest", str(self.dest),
             "--backup-dir", str(self.backup), *args],
            capture_output=True, text=True, encoding="utf-8", env=env,
        )
        return proc.returncode, proc.stdout, proc.stderr

    def manifest(self) -> dict:
        return json.loads((self.dest / MANIFEST_NAME).read_text(encoding="utf-8"))

    def add_caches(self, skill: Path) -> None:
        (skill / "scripts" / "__pycache__").mkdir()
        (skill / "scripts" / "__pycache__" / "run.cpython-313.pyc").write_bytes(b"\x00cache")
        (skill / "scripts" / "stale.pyc").write_bytes(b"\x00cache")


class InstallTest(InstallCase):
    def test_install_mirrors_skill_excluding_tests_and_caches(self) -> None:
        source = self.skill()
        self.add_caches(source)
        code, out, err = self.install()
        self.assertEqual(code, 0, out + err)
        target = self.dest / "climbing-demo"
        for name in DEMO_FILES:
            self.assertEqual((target / name).read_bytes(), (source / name).read_bytes(), name)
        self.assertFalse((target / "tests").exists())
        self.assertFalse((target / "scripts" / "__pycache__").exists())
        self.assertFalse((target / "scripts" / "stale.pyc").exists())
        manifest = self.manifest()
        self.assertEqual(sorted(manifest["skills"]), ["climbing-demo"])
        self.assertEqual(sorted(manifest["skills"]["climbing-demo"]["files"]), DEMO_FILES)
        self.assertEqual(manifest["skills"]["climbing-demo"]["files"]["scripts/run.py"], sha256(source / "scripts" / "run.py"))
        self.assertIn("installed climbing-demo (5 files)", out)


class CheckTest(InstallCase):
    def test_check_passes_when_installed_copy_matches_repo(self) -> None:
        self.skill()
        code, out, err = self.install()
        self.assertEqual(code, 0, out + err)
        code, out, err = self.install("--check")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(out.strip().splitlines()[-1], "checked 1 skill(s): 1 ok, 0 drift; 0 extra")

    def test_check_reports_one_changed_byte_as_drift(self) -> None:
        self.skill()
        self.install()
        target = self.dest / "climbing-demo" / "scripts" / "run.py"
        data = bytearray(target.read_bytes())
        data[-1] ^= 1
        target.write_bytes(bytes(data))
        code, out, err = self.install("--check")
        self.assertEqual(code, 1, out + err)
        self.assertIn("drift climbing-demo: scripts/run.py changed (安装副本 != 仓库)", out)
        self.assertIn("0 ok, 1 drift", out)

    def test_check_reports_missing_and_extra_files(self) -> None:
        self.skill()
        self.install()
        (self.dest / "climbing-demo" / "references" / "NOTES.md").unlink()
        (self.dest / "climbing-demo" / "stray.txt").write_text("x", encoding="utf-8")
        code, out, err = self.install("--check")
        self.assertEqual(code, 1, out + err)
        self.assertEqual(
            [line for line in out.splitlines() if line.startswith("drift")],
            [
                "drift climbing-demo: references/NOTES.md missing (安装副本缺这个文件)",
                "drift climbing-demo: stray.txt extra (安装副本多出文件)",
            ],
            out,
        )

    def test_check_ignores_tests_and_caches_in_installed_copy(self) -> None:
        self.skill()
        self.install()
        installed = self.dest / "climbing-demo"
        (installed / "tests").mkdir()
        (installed / "tests" / "test_run.py").write_text("x", encoding="utf-8")
        self.add_caches(installed)
        code, out, err = self.install("--check")
        self.assertEqual(code, 0, out + err)
        self.assertIn("1 ok, 0 drift", out)

    def test_check_passes_with_zero_managed_skills(self) -> None:
        code, out, err = self.install("--check")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(out.strip().splitlines()[-1], "checked 0 skill(s): 0 ok, 0 drift; 0 extra")

    def test_check_reports_skill_that_was_never_installed(self) -> None:
        self.skill()
        code, out, err = self.install("--check")
        self.assertEqual(code, 1, out + err)
        self.assertIn("drift climbing-demo: 未安装（技能目录不存在）", out)


class SameNameProtectionTest(InstallCase):
    def test_unmanaged_directory_is_not_overwritten(self) -> None:
        self.skill()
        target = self.dest / "climbing-demo"
        target.mkdir()
        (target / "SKILL.md").write_text("old content\n", encoding="utf-8")
        code, out, err = self.install()
        self.assertEqual(code, 1, out + err)
        self.assertIn("error: climbing-demo: 目标目录已存在且不在安装清单里（不受管），拒绝覆盖；确认无误后用 --replace", out)
        self.assertEqual((target / "SKILL.md").read_text(encoding="utf-8"), "old content\n")
        self.assertEqual([p.name for p in target.iterdir()], ["SKILL.md"])
        self.assertFalse((self.dest / MANIFEST_NAME).exists())
        self.assertEqual(list(self.backup.glob("*.zip")), [])

    def test_managed_directory_is_overwritten_without_replace(self) -> None:
        source = self.skill()
        self.install()
        target = self.dest / "climbing-demo"
        (target / "SKILL.md").write_text("hand edit\n", encoding="utf-8")
        (target / "stray.txt").write_text("stale\n", encoding="utf-8")
        code, out, err = self.install()
        self.assertEqual(code, 0, out + err)
        self.assertEqual((target / "SKILL.md").read_bytes(), (source / "SKILL.md").read_bytes())
        self.assertFalse((target / "stray.txt").exists())
        self.assertEqual(list(self.backup.glob("*.zip")), [])

    def test_replace_backs_up_unmanaged_directory_then_overwrites(self) -> None:
        source = self.skill()
        target = self.dest / "climbing-demo"
        (target / "scripts" / "__pycache__").mkdir(parents=True)
        (target / "SKILL.md").write_bytes(b"old content\n")
        (target / "scripts" / "old.py").write_text("old\n", encoding="utf-8")
        (target / "scripts" / "__pycache__" / "old.pyc").write_bytes(b"\x00cache")
        code, out, err = self.install("--replace")
        self.assertEqual(code, 0, out + err)
        self.assertEqual((target / "SKILL.md").read_bytes(), (source / "SKILL.md").read_bytes())
        self.assertFalse((target / "scripts" / "old.py").exists())
        self.assertFalse((target / "scripts" / "__pycache__").exists())
        zips = list(self.backup.glob("*.zip"))
        self.assertEqual(len(zips), 1, out)
        with zipfile.ZipFile(zips[0]) as archive:
            self.assertEqual(sorted(archive.namelist()), [
                "climbing-demo/SKILL.md", "climbing-demo/scripts/__pycache__/old.pyc", "climbing-demo/scripts/old.py"])
            self.assertEqual(archive.read("climbing-demo/SKILL.md"), b"old content\n")
        self.assertIn(f"backup: {zips[0]}", out)
        self.assertEqual(sorted(self.manifest()["skills"]), ["climbing-demo"])

    def test_replace_on_managed_directory_does_not_back_up(self) -> None:
        self.skill()
        code, out, err = self.install("--replace")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(list(self.backup.glob("*.zip")), [])
        self.assertNotIn("backup:", out)


class SelectAndExtraTest(InstallCase):
    def second_skill(self) -> Path:
        """在 capabilities 目录组下再放一个合规技能 climbing-core。"""
        self.skill()
        dest = self.repo / "skills" / "capabilities"
        dest.mkdir(parents=True)
        shutil.copytree(FIXTURES / "compliant", dest, dirs_exist_ok=True)
        core = dest / "climbing-demo"
        core.rename(dest / "climbing-core")
        skill_md = dest / "climbing-core" / "SKILL.md"
        skill_md.write_text(skill_md.read_text(encoding="utf-8").replace("climbing-demo", "climbing-core"), encoding="utf-8")
        return dest / "climbing-core"

    def test_skill_option_installs_only_that_skill(self) -> None:
        core = self.second_skill()
        code, out, err = self.install("--skill", "climbing-core")
        self.assertEqual(code, 0, out + err)
        self.assertEqual((self.dest / "climbing-core" / "SKILL.md").read_bytes(), (core / "SKILL.md").read_bytes())
        self.assertFalse((self.dest / "climbing-demo").exists())
        self.assertEqual(sorted(self.manifest()["skills"]), ["climbing-core"])

    def test_unknown_skill_name_fails(self) -> None:
        self.skill()
        code, out, err = self.install("--skill", "climbing-nope")
        self.assertEqual(code, 1)
        self.assertIn("error: 仓库里没有技能 'climbing-nope'", out)

    def test_extra_climb_directory_is_a_hint_not_a_failure(self) -> None:
        self.skill()
        self.install()
        (self.dest / "climbing-legacy-thing").mkdir()
        (self.dest / "climbing-legacy-thing" / "SKILL.md").write_text("old\n", encoding="utf-8")
        code, out, err = self.install("--check")
        self.assertEqual(code, 0, out + err)
        self.assertIn("extra climbing-legacy-thing (已安装但仓库没有；不受管，不算失败)", out)
        self.assertIn("1 ok, 0 drift; 1 extra", out)
        self.assertTrue((self.dest / "climbing-legacy-thing" / "SKILL.md").exists())

    def test_strict_fails_on_extra(self) -> None:
        self.skill()
        self.install()
        (self.dest / "climbing-legacy-thing").mkdir()
        code, out, err = self.install("--check", "--strict")
        self.assertEqual(code, 1, out + err)
        self.assertIn("extra climbing-legacy-thing (已安装但仓库没有；--strict 下算失败)", out)

    def test_foreign_directories_are_not_reported_as_extra(self) -> None:
        self.skill()
        self.install()
        (self.dest / "lark-doc").mkdir()
        (self.dest / "course-voice").mkdir()
        (self.dest / ".climbing-skills-backup").mkdir()
        code, out, err = self.install("--check")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("extra ", out)
        self.assertIn("; 0 extra", out)

    def test_same_name_in_both_groups_is_refused(self) -> None:
        self.second_skill()
        shutil.copytree(FIXTURES / "compliant", self.repo / "skills" / "capabilities", dirs_exist_ok=True)
        code, out, err = self.install()
        self.assertEqual(code, 1, out + err)
        self.assertIn("error: climbing-demo 同时出现在 entries 与 capabilities；技能名必须唯一", out)
        self.assertFalse((self.dest / "climbing-demo").exists())
        self.assertFalse((self.dest / MANIFEST_NAME).exists())
        code, out, err = self.install("--check")
        self.assertEqual(code, 1, out + err)
        self.assertIn("error: climbing-demo 同时出现在 entries 与 capabilities；技能名必须唯一", out)


if __name__ == "__main__":
    unittest.main()
