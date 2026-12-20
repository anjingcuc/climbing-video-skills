"""Suite compliance seam: the repository's checker (scripts/check_skills.py, R1-R11)
reports zero violations for this skill directory.

Run with `python -B -m unittest discover -s skills/capabilities/climbing-hold-map/tests`,
or set PYTHONDONTWRITEBYTECODE=1: without -B the tests leave __pycache__ behind.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import unittest
from pathlib import Path

import support

sys.path.insert(0, str(support.SCRIPTS))
import hold_common as common  # noqa: E402
import run as launcher  # noqa: E402

SKILL = Path(__file__).resolve().parents[1]
CHECK_SKILLS = SKILL.parents[2] / "scripts" / "check_skills.py"


def load_checker():
    sys.dont_write_bytecode = True  # leave no __pycache__ under the repository's scripts/
    spec = importlib.util.spec_from_file_location("check_skills", CHECK_SKILLS)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # the checker's dataclass must find its own module in sys.modules
    spec.loader.exec_module(module)
    return module


class SkillTest(unittest.TestCase):
    def test_skill_passes_the_suite_rules(self) -> None:
        violations = [violation.line() for violation in load_checker().check_skill(SKILL)]
        hint = ""
        if any("__pycache__" in line for line in violations):
            hint = "（有缓存：用 python -B 跑测试，或设 PYTHONDONTWRITEBYTECODE=1）"
        self.assertEqual(violations, [], "\n".join(violations) + hint)

    def test_every_contract_is_named_in_skill_md(self) -> None:
        body = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        for schema in sorted(p.name for p in (SKILL / "contracts").glob("*.schema.json")):
            self.assertIn(schema, body)

    def test_launcher_knows_every_command_and_refuses_others(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(launcher.main([]), 2)
            self.assertEqual(launcher.main(["--help"]), 0)
        self.assertIn("sample", out.getvalue())
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(launcher.main(["fly"]), 2)

    def test_common_vocabulary(self) -> None:
        self.assertEqual(common.HOLDS_SCHEMA, "climbing_holds_v1")          # climbing-grip-contact's contract, unchanged
        self.assertEqual(common.interpolate_m([{"i": 0, "ok": True, "M": [[1, 0, 0], [0, 1, 0]]},
                                                {"i": 10, "ok": True, "M": [[1, 0, 20], [0, 1, 0]]}], 5)[0][2], 10.0)
        self.assertEqual(common.interpolate_m([{"i": 0, "ok": False, "M": None}], 0), None)


if __name__ == "__main__":
    unittest.main()
