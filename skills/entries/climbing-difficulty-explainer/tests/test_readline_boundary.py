# -*- coding: utf-8 -*-
"""The entry owns chapter assembly, not the readline rendering engine."""
from pathlib import Path
import unittest


SKILL = Path(__file__).resolve().parents[1]


class ReadlineEntryBoundaryTests(unittest.TestCase):
    def test_renderer_and_its_output_contracts_live_in_render_capability(self):
        self.assertFalse((SKILL / "scripts" / "readline.py").exists())
        self.assertFalse((SKILL / "contracts" / "readline_meta.schema.json").exists())
        self.assertFalse((SKILL / "contracts" / "readline_audit.schema.json").exists())
        self.assertFalse((SKILL / "contracts" / "readline_events.schema.json").exists())
        self.assertTrue((SKILL / "scripts" / "build_plan.py").is_file())


if __name__ == "__main__":
    unittest.main()
