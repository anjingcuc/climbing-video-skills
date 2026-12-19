# -*- coding: utf-8 -*-
from pathlib import Path
import unittest


class GlossaryTest(unittest.TestCase):
    def test_reuse_legacy_confirmation_is_defined(self):
        glossary = (Path(__file__).resolve().parents[2] / "GLOSSARY.md").read_text(encoding="utf-8")
        self.assertIn("**复跑沿用旧确认**:", glossary)
        self.assertIn("不冒充一次新的用户确认", glossary)

    def test_cover_terms_match_the_libtv_plate_contract(self):
        glossary = (Path(__file__).resolve().parents[2] / "GLOSSARY.md").read_text(encoding="utf-8")
        self.assertIn("**整版成图**:", glossary)
        self.assertIn("清单沿用 `plate` 字段名", glossary)
        self.assertNotIn("**底图**:", glossary)

    def test_glossary_defines_subtitle_lines_without_layout_constants(self):
        glossary = (Path(__file__).resolve().parents[2] / "GLOSSARY.md").read_text(encoding="utf-8")
        entry = glossary.split("**字幕线**:", 1)[1].split("**屏幕占用区**:", 1)[0]
        self.assertIn("源片与读线保持一致", entry)
        self.assertNotIn("72%", entry)
        self.assertNotIn("88%", entry)


if __name__ == "__main__":
    unittest.main()
