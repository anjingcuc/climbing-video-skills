"""Suite compliance seam: the repository's checker (scripts/check_skills.py, R1-R9)
reports zero violations for this skill directory.

Run with `python -B -m unittest discover -s skills/capabilities/climbing-grip-contact/tests`,
or set PYTHONDONTWRITEBYTECODE=1: without -B the tests leave __pycache__ behind.
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
