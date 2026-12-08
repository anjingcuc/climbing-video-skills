import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image


SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / "scripts" / "contact_pixels_from_pose.py"


class ThreeContactPixelTests(unittest.TestCase):
    def test_contact_pixel_tool_reads_current_biomech_contacts_and_holds(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            kpts = [[50, 50]] * 17
            kpts[9] = [51, 52]
            biomech = {"schema": "climbing_biomech_v1", "frames": [
                {"i": 0, "t": 0.0, "kpts": kpts},
                {"i": 1, "t": 1 / 30, "kpts": kpts},
            ]}
            (root / "biomech.json").write_text(json.dumps(biomech), encoding="utf-8")
            off = {"status": "off", "reason": "away", "hold_id": None}
            rows = [{"kind": "meta", "schema": "climbing_contacts_v1"}]
            for i in (0, 1):
                rows.append({"kind": "frame", "i": i, "t": i / 30,
                             "lh": {"status": "on", "reason": "grip", "hold_id": 7},
                             "rh": off, "lf": off, "rf": off})
            (root / "contacts.jsonl").write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
            holds = {"schema": "climbing_holds_v1", "width": 100, "height": 100,
                     "holds": [{"id": 7, "x": 50, "y": 50, "bbox": [40, 40, 60, 60]}]}
            (root / "holds.json").write_text(json.dumps(holds), encoding="utf-8")
            Image.new("RGB", (100, 100), "white").save(root / "wall.png")
            result = subprocess.run([
                sys.executable, str(SCRIPT), "--analysis", str(root / "biomech.json"),
                "--contacts", str(root / "contacts.jsonl"), "--route", str(root / "holds.json"),
                "--frame", str(root / "wall.png"), "--t0", "0", "--t1", "1",
                "--out", str(root / "route_3d.json"), "--review-out", str(root / "review.jpg"),
            ], capture_output=True, text=True, encoding="utf-8", check=False)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            route = json.loads((root / "route_3d.json").read_text(encoding="utf-8"))
            self.assertEqual(route["image_size"], [100, 100])
            self.assertEqual(route["holds"][0]["contact_pixel"], [51.0, 52.0])
            self.assertTrue(route["holds"][0]["contact_point_reviewed"])
            self.assertEqual(route["holds"][0]["contact_review"]["n_frames"], 2)
            self.assertTrue((root / "review.jpg").is_file())


if __name__ == "__main__":
    unittest.main()
