import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[4]
SKILL = ROOT / "skills" / "capabilities" / "climbing-crux-breakdown"
CAPS = ROOT / "skills" / "capabilities"
TECHNIQUES = CAPS / "climbing-pose-tracking" / "tests" / "fixtures" / "techniques.good.json"
CONTACTS = CAPS / "climbing-grip-contact" / "tests" / "fixtures" / "contacts.valid.jsonl"


class CandidatesCliTest(unittest.TestCase):
    def test_pose_events_become_candidates_and_dyno_uses_upstream_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "candidates.json"
            result = subprocess.run(
                [
                    sys.executable,
                    str(SKILL / "scripts" / "candidates.py"),
                    "--techniques", str(TECHNIQUES),
                    "--contacts", str(CONTACTS),
                    "--output", str(output),
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(output.read_text(encoding="utf-8"))
            candidates = payload["candidates"]
            self.assertEqual(len(candidates), 8)
            dyno = next(item for item in candidates if item["tech"] == "dyno")
            self.assertEqual(dyno["evidence"]["air_s"], 0.57)
            self.assertEqual(dyno["evidence"]["rise"], 1.43)
            self.assertNotIn("both_feet_off_s", dyno["evidence"])
            self.assertTrue(any(ref["artifact"] == "techniques" for ref in dyno["evidence_refs"]))
            self.assertFalse(any(item["tech"] == "contact_transition" for item in candidates))


if __name__ == "__main__":
    unittest.main()
