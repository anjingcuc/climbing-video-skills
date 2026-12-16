"""难点段写作与 ready 判据的公开说明契约。"""
from pathlib import Path
import unittest


SKILL = Path(__file__).resolve().parents[1]


class DirectionAcceptanceTest(unittest.TestCase):
    def test_core_theme_review_precedes_planning_without_schema_semantics(self):
        text = (SKILL / "references" / "direction.md").read_text(encoding="utf-8")
        section = text.split("## 核心主题与写稿复核", 1)[1].split("## 口播锚点", 1)[0]

        for expected in ("t_peak", "核心技术主题", "直接力学条件", "下一动作", "zoom", "step3", "不判断动作语义"):
            self.assertIn(expected, section)

    def test_real_crux_ready_requires_guard_and_encoded_frame_review(self):
        text = (SKILL / "references" / "direction.md").read_text(encoding="utf-8")
        completion = text.split("## 完成与交回", 1)[1]

        self.assertIn("climber_occlusion.py crux", completion)
        self.assertIn("occlusion_audit.json", completion)
        self.assertIn("编码后抽帧", completion)
        self.assertIn("gen_explainer.py", completion)
        self.assertIn("不能仅", completion)


if __name__ == "__main__":
    unittest.main()
