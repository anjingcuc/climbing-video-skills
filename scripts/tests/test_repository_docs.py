from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]


class RepositoryDocsTest(unittest.TestCase):
    def test_readme_does_not_restore_local_cover_typesetting(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("本地中文排版", text)
        self.assertIn("libtv 整版图生图与中文排版", text)

    def test_finish_command_is_the_single_maintenance_workflow(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("python scripts/finish_skill.py --skill <name>", agents)
        self.assertTrue((ROOT / "scripts/finish_skill.py").is_file())

    def test_domain_doc_distinguishes_glossary_from_machine_lexicon(self):
        text = (ROOT / "docs/agents/domain.md").read_text(encoding="utf-8")
        self.assertIn("GLOSSARY.md", text)
        self.assertIn("DICT.md", text)
        self.assertIn("机器听写", text)


if __name__ == "__main__":
    unittest.main()
