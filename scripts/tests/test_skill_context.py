import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "skill_context.py"
DESIGN_ONLY = [
    "GLOSSARY.md",
    "docs/adr/0004-contact-evidence-and-route-overlays.md",
    "docs/adr/0005-caption-segmentation-and-terminology.md",
]
SUBTITLE_RECUT = [
    "skills/capabilities/climbing-transcribe/SKILL.md",
    "skills/capabilities/climbing-transcribe/references/contract.md",
    "skills/capabilities/climbing-transcribe/references/recut.md",
    "skills/capabilities/climbing-jianying-draft/SKILL.md",
    "skills/capabilities/climbing-jianying-draft/references/draft-gates.md",
]
EXPLAIN_CRUX = [
    "skills/capabilities/climbing-explain-render/SKILL.md",
    "skills/capabilities/climbing-explain-render/references/real.md",
    "skills/capabilities/climbing-explain-render/references/contract.md",
]


class SkillContextCliTest(unittest.TestCase):
    def run_cli(self, root, task):
        return subprocess.run(
            [sys.executable, str(SCRIPT), task, "--root", str(root)],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def write(self, root, relative, text="context\n"):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def assert_operational_paths(self, report, expected_paths):
        self.assertEqual(
            [item["path"] for item in report["documents"]], expected_paths
        )
        self.assertEqual(
            [item["path"] for item in report["design_only"]], DESIGN_ONLY
        )
        self.assertTrue(set(DESIGN_ONLY).isdisjoint(expected_paths))

    def test_readline_lists_verified_document_metadata_and_totals(self):
        expected_paths = [
            "skills/entries/climbing-difficulty-explainer/SKILL.md",
            "skills/entries/climbing-difficulty-explainer/references/readline.md",
            "skills/capabilities/climbing-explain-render/SKILL.md",
            "skills/capabilities/climbing-explain-render/references/readline.md",
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for index, relative in enumerate(expected_paths + DESIGN_ONLY, 1):
                self.write(root, relative, f"文档 {index}\n第二行\n")

            result = self.run_cli(root, "readline")

            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["task"], "readline")
            self.assert_operational_paths(report, expected_paths)
            expected_bytes = 0
            for item in report["documents"] + report["design_only"]:
                raw = (root / item["path"]).read_bytes()
                self.assertEqual(item["sha256"], hashlib.sha256(raw).hexdigest())
                self.assertEqual(item["bytes"], len(raw))
                self.assertEqual(item["lines"], 2)
            for item in report["documents"]:
                expected_bytes += (root / item["path"]).stat().st_size
            self.assertEqual(
                report["totals"], {"documents": 4, "bytes": expected_bytes, "lines": 8}
            )
            self.assertEqual(
                report["suggested_cli"], "python scripts/skill_context.py readline"
            )
            self.assertNotIn("tokens", report)

    def test_difficulty_with_boulder_crux_loads_real_render_not_static_png(self):
        expected_paths = [
            "skills/entries/climbing-difficulty-explainer/SKILL.md",
            "skills/entries/climbing-difficulty-explainer/references/readline.md",
            "skills/entries/climbing-difficulty-explainer/references/blueprint-hud.md",
            "skills/capabilities/climbing-crux-breakdown/SKILL.md",
            "skills/capabilities/climbing-crux-breakdown/references/contract.md",
            "skills/capabilities/climbing-crux-breakdown/references/direction.md",
        ] + EXPLAIN_CRUX + [
            "skills/capabilities/climbing-explain-render/references/readline.md",
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative in expected_paths + DESIGN_ONLY:
                self.write(root, relative)

            result = self.run_cli(root, "difficulty-with-boulder-crux")

            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assert_operational_paths(report, expected_paths)
            self.assertNotIn(
                "skills/entries/climbing-boulder-explainer/references/boulder-style.md",
                [item["path"] for item in report["documents"]],
            )

    def test_crux_render_and_contact_review_have_distinct_context_sets(self):
        crux_common = [
            "skills/capabilities/climbing-crux-breakdown/SKILL.md",
            "skills/capabilities/climbing-crux-breakdown/references/contract.md",
        ]
        expected = {
            "crux-render": crux_common
            + ["skills/capabilities/climbing-crux-breakdown/references/direction.md"]
            + EXPLAIN_CRUX,
            "contact-review": crux_common
            + [
                "skills/capabilities/climbing-grip-contact/SKILL.md",
                "skills/capabilities/climbing-grip-contact/references/contract.md",
                "skills/capabilities/climbing-grip-contact/references/labels.md",
                "skills/capabilities/climbing-grip-contact/references/occlusion.md",
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            all_paths = DESIGN_ONLY + [
                path for paths in expected.values() for path in paths
            ]
            for relative in dict.fromkeys(all_paths):
                self.write(root, relative)

            for task, expected_paths in expected.items():
                with self.subTest(task=task):
                    result = self.run_cli(root, task)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assert_operational_paths(json.loads(result.stdout), expected_paths)

    def test_subtitle_recut_loads_producer_contract_and_draft_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative in SUBTITLE_RECUT + DESIGN_ONLY:
                self.write(root, relative)

            result = self.run_cli(root, "subtitle-recut")

            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["task"], "subtitle-recut")
            self.assert_operational_paths(report, SUBTITLE_RECUT)
            self.assertEqual(
                report["suggested_cli"], "python scripts/skill_context.py subtitle-recut"
            )
            self.assertNotIn(
                "skills/capabilities/climbing-narration/SKILL.md",
                [item["path"] for item in report["documents"]],
            )

    def test_missing_operational_document_fails_without_partial_json(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self.run_cli(Path(directory), "contact-review")

            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")
            self.assertIn("climbing-crux-breakdown", result.stderr)
            self.assertIn("SKILL.md", result.stderr)

    def test_difficulty_operational_context_stays_within_byte_budget(self):
        result = self.run_cli(REPO_ROOT, "difficulty-with-boulder-crux")

        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertLessEqual(report["totals"]["bytes"], 51361)
        self.assertNotIn("GLOSSARY.md", [item["path"] for item in report["documents"]])

    def test_subtitle_recut_operational_context_stays_within_byte_budget(self):
        result = self.run_cli(REPO_ROOT, "subtitle-recut")

        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assert_operational_paths(report, SUBTITLE_RECUT)
        self.assertLessEqual(report["totals"]["bytes"], 36000)
        for relative in DESIGN_ONLY:
            self.assertNotIn(
                relative, [item["path"] for item in report["documents"]]
            )


if __name__ == "__main__":
    unittest.main()
