import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import finish_skill


class FinishSkillTest(unittest.TestCase):
    def test_tests_precede_install_and_strict_suite_checks(self):
        commands = []
        with mock.patch.object(finish_skill, "run_command", side_effect=lambda command, dry: commands.append(command) or 0):
            result = finish_skill.finish(["climbing-cover"], dry_run=True)

        self.assertEqual(result, 0)
        self.assertEqual(commands[0][1:5], ["-B", "-m", "unittest", "discover"])
        self.assertIn("scripts/tests", commands[1])
        self.assertEqual(commands[2][-2:], ["--skill", "climbing-cover"])
        self.assertEqual(commands[3][-2:], ["--check", "--strict"])
        self.assertEqual(commands[4][-1], "scripts/check_skills.py")

    def test_pose_tests_use_the_configured_gpu_python(self):
        with mock.patch.dict(os.environ, {"CLIMBING_PYTHON_POSE": "pose-python"}, clear=False):
            command = finish_skill.test_command(finish_skill.ROOT / "skills/capabilities/climbing-pose-tracking")
        self.assertEqual(command[:4], ["pose-python", "-B", "-m", "pytest"])

    def test_unknown_skill_is_rejected(self):
        with self.assertRaises(ValueError):
            finish_skill.discover("not-a-climbing-skill")

    def test_dry_run_is_read_only(self):
        result = subprocess.run(
            [sys.executable, "-B", "scripts/finish_skill.py", "--skill", "climbing-cover", "--dry-run"],
            cwd=finish_skill.ROOT, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("unittest", result.stdout)
        self.assertIn("--check --strict", result.stdout)


if __name__ == "__main__":
    unittest.main()
