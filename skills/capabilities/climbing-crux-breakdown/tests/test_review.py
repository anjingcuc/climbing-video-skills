import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[4]
SKILL = ROOT / "skills" / "capabilities" / "climbing-crux-breakdown"
CAPS = ROOT / "skills" / "capabilities"
TECHNIQUES = CAPS / "climbing-pose-tracking" / "tests" / "fixtures" / "techniques.good.json"
BIOMECH = CAPS / "climbing-pose-tracking" / "tests" / "fixtures" / "biomech.good.json"
HOLDS = CAPS / "climbing-grip-contact" / "tests" / "fixtures" / "holds.valid.json"
CONTACTS = CAPS / "climbing-grip-contact" / "tests" / "fixtures" / "contacts.valid.jsonl"
sys.path.insert(0, str(SKILL / "scripts"))
import crux_common  # noqa: E402
import review  # noqa: E402


def evidence(status, hold_id=96):
    if status == "on":
        return {"status": "on", "reason": "grip", "hold_id": hold_id, "nearest_hold_id": hold_id, "edge_d": 0.0}
    if status == "off":
        return {"status": "off", "reason": "away", "hold_id": None, "nearest_hold_id": hold_id, "edge_d": 80.0}
    return {"status": "unknown", "reason": "keypoint", "hold_id": None, "nearest_hold_id": None, "edge_d": None}


class ReviewCliTest(unittest.TestCase):
    def test_geometry_review_combines_pose_holds_and_contacts(self):
        techniques = json.loads(TECHNIQUES.read_text(encoding="utf-8"))
        techniques["phases"] = []
        techniques["events"] = [{"name": "dyno", "t": 0.05, "side": "", "conf": 1.0, "air_s": 0.57, "rise": 1.43}]
        holds = json.loads(HOLDS.read_text(encoding="utf-8"))
        holds["holds"][0]["id"] = 96
        meta = json.loads(CONTACTS.read_text(encoding="utf-8").splitlines()[0])
        meta.update({"n_frames": 5, "width": holds["width"], "height": holds["height"]})
        foot_states = [("on", "off", "unknown", "off", "on"), ("on", "off", "unknown", "off", "on")]
        records = [meta]
        for i in range(5):
            records.append({
                "kind": "frame", "i": i, "t": round(i / 30, 4), "pose": True, "climbing": True,
                "lh": evidence("on"), "rh": evidence("on"),
                "lf": evidence(foot_states[0][i]), "rf": evidence(foot_states[1][i]),
            })
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            techniques_path = tmp / "techniques.json"
            holds_path = tmp / "holds.json"
            contacts_path = tmp / "contacts.jsonl"
            techniques_path.write_text(json.dumps(techniques), encoding="utf-8")
            holds_path.write_text(json.dumps(holds), encoding="utf-8")
            contacts_path.write_text("".join(json.dumps(item) + "\n" for item in records), encoding="utf-8")
            candidates_path = tmp / "candidates.json"
            made = subprocess.run(
                [sys.executable, str(SKILL / "scripts" / "candidates.py"),
                 "--techniques", str(techniques_path), "--contacts", str(contacts_path),
                 "--output", str(candidates_path)],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(made.returncode, 0, made.stderr)
            output = tmp / "reviewed.json"
            result = subprocess.run(
                [sys.executable, str(SKILL / "scripts" / "review.py"),
                 "--candidates", str(candidates_path), "--biomech", str(BIOMECH),
                 "--holds", str(holds_path), "--contacts", str(contacts_path), "--output", str(output)],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            reviewed = json.loads(output.read_text(encoding="utf-8"))["candidates"]
            dyno = next(item for item in reviewed if item["tech"] == "dyno")
            self.assertEqual(dyno["review"]["status"], "ready")
            self.assertEqual(dyno["review"]["route_hold_ids"], [96])
            self.assertEqual(dyno["review"]["dyno"]["air_s"], 0.57)
            self.assertEqual(dyno["review"]["dyno"]["rise"], 1.43)
            self.assertEqual(dyno["review"]["both_feet_off_frames"], 2)
            self.assertGreater(dyno["review"]["unknown_frames"], 0)
            self.assertEqual({ref["artifact"] for ref in dyno["evidence_refs"]},
                             {"techniques", "biomech", "holds", "contacts"})

            contract_path = CAPS / "climbing-pose-tracking" / "contracts" / "techniques.schema.json"
            contract = json.loads(contract_path.read_text(encoding="utf-8"))
            contract["$defs"]["event"]["properties"]["air_s"]["minimum"] = 0.60
            changed_contract = tmp / "techniques.schema.json"
            changed_contract.write_text(json.dumps(contract), encoding="utf-8")
            original_schema_path = crux_common.schema_path

            def use_changed_contract(skill, name):
                if skill == "climbing-pose-tracking" and name == "techniques":
                    return changed_contract
                return original_schema_path(skill, name)

            reviewed_again = tmp / "reviewed-changed-contract.json"
            argv = [
                "--candidates", str(candidates_path), "--biomech", str(BIOMECH),
                "--holds", str(holds_path), "--contacts", str(contacts_path),
                "--output", str(reviewed_again),
            ]
            with mock.patch("crux_common.schema_path", side_effect=use_changed_contract):
                self.assertEqual(review.main(argv), 0)
            dyno_again = next(item for item in json.loads(
                reviewed_again.read_text(encoding="utf-8"))["candidates"] if item["tech"] == "dyno")
            self.assertEqual(dyno_again["review"]["status"], "insufficient_evidence")
            self.assertFalse(dyno_again["review"]["dyno"]["sufficient"])


if __name__ == "__main__":
    unittest.main()
