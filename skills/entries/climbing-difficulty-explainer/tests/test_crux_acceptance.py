"""难度入口对核心口播与 ready 难点段的编排契约。"""
from pathlib import Path
import unittest


SKILL = Path(__file__).resolve().parents[1]


class CruxAcceptanceTest(unittest.TestCase):
    def test_entry_consumes_only_single_theme_guarded_and_frame_reviewed_cruxes(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        step = text.split("5. **可选难点精讲**", 1)[1].split("6. **计划与装配**", 1)[0]

        self.assertIn("crux-breakdown", step)
        for expected in ("t_peak", "核心技术主题", "直接力学条件", "下一动作", "climber_occlusion.py crux", "编码后抽帧"):
            self.assertIn(expected, step)


if __name__ == "__main__":
    unittest.main()
