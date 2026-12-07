"""套件合规接缝：仓库的套件校验（scripts/check_skills.py 的 R1–R9）对本技能目录零违规。

测试请用 `python -B -m unittest discover -s skills/entries/climbing-cover/tests` 跑，
或先设 PYTHONDONTWRITEBYTECODE=1：不带 -B 跑测试会在 tests/ 下留下 __pycache__，那是规则 R7 的违规。
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
CHECK_SKILLS = SKILL.parents[2] / "scripts" / "check_skills.py"


def load_checker():
    sys.dont_write_bytecode = True  # 别在仓库的 scripts/ 下留 __pycache__
    spec = importlib.util.spec_from_file_location("check_skills", CHECK_SKILLS)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # check_skills 里的 dataclass 要能在 sys.modules 里找到自己的模块
    spec.loader.exec_module(module)
    return module


class SkillTest(unittest.TestCase):
    def test_skill_passes_the_suite_rules(self) -> None:
        violations = [violation.line() for violation in load_checker().check_skill(SKILL)]
        hint = ""
        if any("__pycache__" in line for line in violations):
            hint = "（tests/ 下有缓存：用 python -B 跑测试，或设 PYTHONDONTWRITEBYTECODE=1）"
        self.assertEqual(violations, [], "\n".join(violations) + hint)

    def test_description_names_the_trigger_words_and_the_boundary(self) -> None:
        """description 是入口被模型选中的唯一依据：三个触发词与「不负责发布」都要在。"""
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        description = text.split("description:", 1)[1].split("\n---", 1)[0]
        for word in ("攀岩封面", "视频封面图", "封面重做", "发布文案", "不负责发布"):
            self.assertIn(word, description, word)


if __name__ == "__main__":
    unittest.main()
