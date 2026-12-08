# -*- coding: utf-8 -*-
from pathlib import Path
import unittest


class GlossaryTest(unittest.TestCase):
    def test_reuse_legacy_confirmation_is_defined(self):
        glossary = (Path(__file__).resolve().parents[2] / "GLOSSARY.md").read_text(encoding="utf-8")
        self.assertIn("**复跑沿用旧确认**:", glossary)
        self.assertIn("不冒充一次新的用户确认", glossary)


if __name__ == "__main__":
    unittest.main()
