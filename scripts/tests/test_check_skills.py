"""scripts/check_skills.py 的接缝测试：每条规则「违规夹具必败、合规夹具必过」。

只通过命令行这一条公共接缝观察行为：把夹具复制进临时仓库根的 skills/entries/，
跑脚本，断言退出码与输出行。夹具在 fixtures/ 下，按规则命名（rN-…）。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
CHECK = SCRIPTS / "check_skills.py"


class CheckSkillsCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def suite(self, fixture: str, group: str = "entries") -> Path:
        """把一个夹具的技能目录复制进 <root>/skills/<group>/，返回仓库根。"""
        dest = self.root / "skills" / group
        dest.mkdir(parents=True)
        shutil.copytree(FIXTURES / fixture, dest, dirs_exist_ok=True)
        return self.root

    def check(self, *args: str):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        proc = subprocess.run(
            [sys.executable, str(CHECK), "--root", str(self.root), *args],
            capture_output=True, text=True, encoding="utf-8", env=env,
        )
        return proc.returncode, proc.stdout, proc.stderr

    def violation_lines(self, out: str) -> list[str]:
        return [line for line in out.splitlines() if line.strip() and not line.startswith("checked ")]


class SuiteShapeTest(CheckSkillsCase):
    def test_compliant_fixture_passes(self) -> None:
        self.suite("compliant")
        code, out, err = self.check()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.violation_lines(out), [], out)
        self.assertIn("checked 1 skill", out)


class RuleR1Test(CheckSkillsCase):
    def test_name_must_equal_directory(self) -> None:
        self.suite("r1-name-mismatch")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("climbing-demo: SKILL.md: R1: name 'climbing-other' != 目录名 'climbing-demo'", out)

    def test_name_must_match_lowercase_hyphen_pattern(self) -> None:
        self.suite("r1-bad-name")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.violation_lines(out), ["climbing_demo: SKILL.md: R1: name 'climbing_demo' 不匹配 ^[a-z0-9]+(?:-[a-z0-9]+)*$"], out)


class RuleR2Test(CheckSkillsCase):
    def test_description_over_150_chars_fails(self) -> None:
        self.suite("r2-long-description")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.violation_lines(out), ["climbing-demo: SKILL.md: R2: description 去空白后 151 字 > 150"], out)

    def test_whitespace_inside_description_is_not_counted(self) -> None:
        self.suite("r2-spaces-not-counted")
        code, out, err = self.check()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.violation_lines(out), [], out)


class RuleR3Test(CheckSkillsCase):
    def test_skill_md_over_120_lines_fails(self) -> None:
        self.suite("r3-long-skill")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.violation_lines(out), ["climbing-demo: SKILL.md: R3: 121 行 > 120"], out)

    def test_exactly_120_lines_passes(self) -> None:
        self.suite("r3-120-lines-ok")
        code, out, err = self.check()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.violation_lines(out), [], out)


class RuleR9Test(CheckSkillsCase):
    def test_extra_frontmatter_key_fails(self) -> None:
        self.suite("r9-extra-frontmatter-key")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertEqual(
            self.violation_lines(out),
            ["climbing-demo: SKILL.md: R9: frontmatter 只允许 name、description 两个键，多出：license"],
            out,
        )


class RuleR4Test(CheckSkillsCase):
    def test_unmentioned_reference_file_fails(self) -> None:
        self.suite("r4-unmentioned-reference")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.violation_lines(out), ["climbing-demo: references/HIDDEN.md: R4: 文件名未在 SKILL.md 正文出现"], out)

    def test_nested_reference_directory_fails(self) -> None:
        self.suite("r4-nested-reference")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.violation_lines(out), ["climbing-demo: references/sub: R4: references 只允许一层，不能有子目录"], out)


class RuleR5Test(CheckSkillsCase):
    def test_long_reference_without_toc_fails(self) -> None:
        self.suite("r5-long-reference-without-toc")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertEqual(
            self.violation_lines(out),
            ["climbing-demo: references/LONG.md: R5: 101 行 > 100，且前 30 行内没有目录"
             "（标题含「目录」或 Contents，且下面有列表项）"],
            out,
        )

    def test_toc_heading_without_list_items_fails(self) -> None:
        self.suite("r5-toc-without-list")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertEqual([line.split(": R5:")[0] for line in self.violation_lines(out)], ["climbing-demo: references/LONG.md"], out)

    def test_english_contents_heading_passes(self) -> None:
        self.suite("r5-english-contents-ok")
        code, out, err = self.check()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.violation_lines(out), [], out)


class RuleR6Test(CheckSkillsCase):
    def test_orphan_file_fails(self) -> None:
        self.suite("r6-orphan-file")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertEqual(
            self.violation_lines(out),
            ["climbing-demo: scripts/orphan.py: R6: 孤儿文件：文件名未在 SKILL.md / references/*.md / scripts 下文本 / tests 下文本出现"],
            out,
        )

    def test_file_mentioning_only_itself_is_still_an_orphan(self) -> None:
        self.suite("r6-self-mention-only")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertEqual([line.split(": R6:")[0] for line in self.violation_lines(out)], ["climbing-demo: scripts/lonely.py"], out)

    def test_mentioned_by_script_or_test_text_passes(self) -> None:
        self.suite("r6-mentioned-by-script-or-test-ok")
        code, out, err = self.check()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.violation_lines(out), [], out)


class RuleR7Test(CheckSkillsCase):
    def test_cache_dirs_and_pyc_files_fail(self) -> None:
        # 缓存被 .gitignore 排除、无法作为夹具入库，所以在临时副本里现场制造。
        skill = self.suite("compliant") / "skills" / "entries" / "climbing-demo"
        (skill / "scripts" / "__pycache__").mkdir()
        (skill / "scripts" / "__pycache__" / "run.cpython-313.pyc").write_bytes(b"\x00cache")
        (skill / ".pytest_cache").mkdir()
        (skill / ".pytest_cache" / "CACHEDIR.TAG").write_text("x", encoding="utf-8")
        (skill / "scripts" / "stale.pyc").write_bytes(b"\x00cache")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertEqual(
            self.violation_lines(out),
            [
                "climbing-demo: .pytest_cache: R7: 缓存目录 .pytest_cache 不应出现在技能目录",
                "climbing-demo: scripts/__pycache__: R7: 缓存目录 __pycache__ 不应出现在技能目录",
                "climbing-demo: scripts/stale.pyc: R7: 缓存文件 stale.pyc 不应出现在技能目录",
            ],
            out,
        )

    def test_cache_under_tests_is_ignored(self) -> None:
        # tests/ 不进安装副本也不进包，跑测试留下的缓存不算违规。
        skill = self.suite("compliant") / "skills" / "entries" / "climbing-demo"
        (skill / "tests" / "__pycache__").mkdir(parents=True)
        (skill / "tests" / "__pycache__" / "test_demo.cpython-313.pyc").write_bytes(b"\x00cache")
        code, out, err = self.check()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.violation_lines(out), [], out)


class RuleR8Test(CheckSkillsCase):
    def test_personal_absolute_paths_fail_in_skill_references_and_scripts(self) -> None:
        self.suite("r8-absolute-path")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertEqual(
            self.violation_lines(out),
            [
                "climbing-demo: SKILL.md: R8: 含个人机器绝对路径 'C:\\Users\\'",
                "climbing-demo: references/remote.md: R8: 含个人机器绝对路径 '/home/'",
                "climbing-demo: scripts/hard.py: R8: 含个人机器绝对路径 '~/.dsh'",
            ],
            out,
        )


class ProgressiveDisclosureStructureTest(CheckSkillsCase):
    def test_core_sections_are_required(self) -> None:
        self.suite("r10-missing-core-sections")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("SKILL.md: R10: 缺少核心节：前置、契约、分支、排错", out)

    def test_numbered_and_s_steps_need_criterion_lines(self) -> None:
        self.suite("r11-step-without-criterion")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        violations = [line for line in self.violation_lines(out) if ": R11:" in line]
        self.assertTrue(any("步骤 1" in line for line in violations), violations)
        self.assertTrue(any("S1" in line for line in violations), violations)


class StructureAndCliTest(CheckSkillsCase):
    def test_zero_skills_passes(self) -> None:
        code, out, err = self.check()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(out.strip(), "checked 0 skill(s), 0 violation(s)")

    def test_capabilities_group_is_scanned(self) -> None:
        self.suite("compliant", group="capabilities")
        code, out, err = self.check()
        self.assertEqual(code, 0, out + err)
        self.assertIn("checked 1 skill", out)

    def test_old_category_dirs_are_not_scanned(self) -> None:
        self.suite("structure-missing-frontmatter", group="analysis")
        code, out, err = self.check()
        self.assertEqual(code, 0, out + err)
        self.assertIn("checked 0 skill", out)

    def test_missing_frontmatter_reports_name_and_description(self) -> None:
        self.suite("structure-missing-frontmatter")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertEqual(
            self.violation_lines(out),
            ["climbing-demo: SKILL.md: R1: frontmatter 缺少 name", "climbing-demo: SKILL.md: R2: frontmatter 缺少 description"],
            out,
        )

    def test_missing_skill_md_fails(self) -> None:
        (self.root / "skills" / "entries" / "climbing-demo").mkdir(parents=True)
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.violation_lines(out), ["climbing-demo: SKILL.md: R9: 缺少 SKILL.md"])

    def test_non_utf8_skill_md_fails_cleanly(self) -> None:
        skill = self.root / "skills" / "entries" / "climbing-demo"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_bytes(b"\xff\xfe\x00n\x00a\x00m\x00e\x00")
        code, out, err = self.check()
        self.assertEqual(code, 1, out + err)
        self.assertEqual(self.violation_lines(out), ["climbing-demo: SKILL.md: R9: SKILL.md 不是 UTF-8 文本，无法解析"], out)
        self.assertEqual(err, "")

    def test_json_output(self) -> None:
        self.suite("r9-extra-frontmatter-key")
        code, out, _ = self.check("--json")
        self.assertEqual(code, 1, out)
        report = json.loads(out)
        self.assertEqual(report["ok"], False)
        self.assertEqual(report["skills"], ["climbing-demo"])
        self.assertEqual(report["violations"], [{
            "skill": "climbing-demo", "file": "SKILL.md", "rule": "R9",
            "message": "frontmatter 只允许 name、description 两个键，多出：license",
        }])


if __name__ == "__main__":
    unittest.main()
