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

    def test_user_directive_keeps_its_origin_and_identity(self):
        directives = [{"id": "user_start", "tech": "side_on", "t0": 50.0, "t1": 53.0,
                       "t_peak": 51.5, "note": "用户指定起步侧身"}]
        with tempfile.TemporaryDirectory() as tmp:
            directives_path = Path(tmp) / "directives.json"
            directives_path.write_text(json.dumps(directives), encoding="utf-8")
            output = Path(tmp) / "candidates.json"
            result = subprocess.run(
                [sys.executable, str(SKILL / "scripts" / "candidates.py"),
                 "--techniques", str(TECHNIQUES), "--contacts", str(CONTACTS),
                 "--directives", str(directives_path), "--output", str(output)],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(payload["user_directed"], directives)
            chosen = next(item for item in payload["candidates"] if item.get("directive_id") == "user_start")
            self.assertEqual(chosen["origin"], "user")
            self.assertEqual(chosen["t_peak"], 51.5)
            self.assertEqual(chosen["evidence_refs"][0]["artifact"], "user")

    def test_contact_candidate_counts_only_explicit_off_frames(self):
        def evidence(status):
            if status == "on":
                return {"status": "on", "reason": "grip", "hold_id": 96, "nearest_hold_id": 96, "edge_d": 0.0}
            if status == "off":
                return {"status": "off", "reason": "away", "hold_id": None, "nearest_hold_id": 96, "edge_d": 100.0}
            return {"status": "unknown", "reason": "keypoint", "hold_id": None, "nearest_hold_id": None, "edge_d": None}

        meta = json.loads(CONTACTS.read_text(encoding="utf-8").splitlines()[0])
        meta["n_frames"] = 5
        states = ["on", "off", "unknown", "off", "on"]
        records = [meta]
        for i, lh in enumerate(states):
            records.append({
                "kind": "frame", "i": i, "t": round(i / 30, 4), "pose": True, "climbing": True,
                "lh": evidence(lh), "rh": evidence("unknown"),
                "lf": evidence("unknown"), "rf": evidence("unknown"),
            })
        with tempfile.TemporaryDirectory() as tmp:
            contacts = Path(tmp) / "contacts.jsonl"
            contacts.write_text("".join(json.dumps(item) + "\n" for item in records), encoding="utf-8")
            output = Path(tmp) / "candidates.json"
            result = subprocess.run(
                [sys.executable, str(SKILL / "scripts" / "candidates.py"),
                 "--techniques", str(TECHNIQUES), "--contacts", str(contacts), "--output", str(output)],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            candidates = json.loads(output.read_text(encoding="utf-8"))["candidates"]
            transition = next(item for item in candidates if item["tech"] == "contact_transition")
            self.assertEqual(transition["evidence"]["off_frames"], 2)
            self.assertEqual(transition["evidence"]["unknown_frames"], 1)
            self.assertAlmostEqual(transition["evidence"]["off_s"], 2 / 30)
            self.assertEqual(transition["evidence"]["limb"], "lh")


if __name__ == "__main__":
    unittest.main()
