import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from cover_prompt import build_prompt, validate_prompt


class PromptTest(unittest.TestCase):
    def manifest(self):
        return {
            "route": {"color": "黄色"},
            "plate": {"origin": "libtv", "canvas_url": "https://example.test/canvas"},
            "cover": {"layout": "libtv-simple-v1"},
            "text": {"focus": "高脚与倒重心", "subtitle": "mellow十一月难度5.10a黄色"},
        }

    def test_generated_prompt_passes_manifest_validation(self):
        manifest = self.manifest()
        manifest["plate"]["prompt"] = build_prompt(
            "黄色", "高脚与倒重心", "mellow十一月难度5.10a黄色")
        self.assertEqual(validate_prompt(manifest), [])

    def test_reuse_requires_actual_canvas_and_prompt(self):
        manifest = self.manifest()
        manifest["plate"] = {"origin": "reused"}
        self.assertEqual(len(validate_prompt(manifest)), 2)

    def test_prompt_rejects_missing_focus_and_clearance(self):
        manifest = self.manifest()
        manifest["plate"]["prompt"] = "黄色简约封面，360×480，角落醒目"
        errors = validate_prompt(manifest)
        self.assertTrue(any("高脚与倒重心" in error for error in errors))
        self.assertTrue(any("安全绳" in error for error in errors))
        self.assertTrue(any("不遮挡" in error for error in errors))

    def test_explicit_photo_source_does_not_invent_libtv_provenance(self):
        manifest = self.manifest()
        manifest["plate"] = {"origin": "photo"}
        self.assertEqual(validate_prompt(manifest), [])

    def test_cli_writes_exact_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "prompt.txt"
            result = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS / "cover_prompt.py"),
                 "--color", "黄色", "--focus", "高脚与倒重心",
                 "--subtitle", "mellow十一月难度5.10a黄色", "--out", str(out)],
                capture_output=True, text=True, encoding="utf-8", check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            document = json.loads(result.stdout)
            self.assertEqual(out.read_text(encoding="utf-8"), document["prompt"] + "\n")
            self.assertEqual(document["prompt"], build_prompt(
                "黄色", "高脚与倒重心", "mellow十一月难度5.10a黄色"))


if __name__ == "__main__":
    unittest.main()
