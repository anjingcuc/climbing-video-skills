import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import jsonschema


SKILL = Path(__file__).resolve().parents[1]
RUN = SKILL / "scripts" / "run.py"


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class ThreeSceneCliTests(unittest.TestCase):
    def test_scene_command_writes_contract_valid_preview_without_legacy_engine_env(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            route = {
                "schema": "climbing_holds_v1",
                "width": 1080,
                "height": 1920,
                "holds": [{
                    "id": 7, "x": 540, "y": 960, "bbox": [520, 940, 560, 980],
                    "color_hex": "#123abc", "contours": [[[520, 940], [560, 940], [540, 980]]],
                    "outline_source": "pixels", "limbs": ["lh"], "contact_pixel": [540, 960],
                }],
            }
            crux = {"id": "drop_knee", "tech": "drop_knee", "t0": 1.0, "t1": 2.0}
            camera = {
                "mode": "synthetic_2p5d",
                "intrinsics": {"fx": 1080, "fy": 1080, "cx": 540, "cy": 960},
                "R_world_to_camera": [[1, 0, 0], [0, -1, 0], [0, 0, -1]],
                "camera_center_world": [0, 0, 5],
                "wall": {"kind": "plane", "tilt_deg": 0},
                "assets": {"wall_glb": None, "holds_glb": None},
            }
            avatar = {
                "height_cm": 165, "arm_span_cm": 162, "weight_kg": 60,
                "model_file": "character.glb", "model_source": "procedural",
                "license_verified": False,
            }
            for name, value in (("holds", route), ("crux", crux), ("camera", camera), ("avatar", avatar)):
                write_json(root / f"{name}.json", value)
            out = root / "segments" / "drop_knee" / "scene.json"
            env = dict(os.environ, CLIMBING_CRUX_SCRIPTS=str(root / "missing-legacy-engine"))
            result = subprocess.run(
                [sys.executable, str(RUN), "scene", "--route", str(root / "holds.json"),
                 "--crux", str(root / "crux.json"), "--camera", str(root / "camera.json"),
                 "--avatar", str(root / "avatar.json"), "--out", str(out), "--mode", "preview"],
                capture_output=True, text=True, encoding="utf-8", env=env, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            scene = json.loads(out.read_text(encoding="utf-8"))
            schema = json.loads((SKILL / "contracts" / "scene.schema.json").read_text(encoding="utf-8"))
            jsonschema.Draft202012Validator(schema).validate(scene)
            self.assertEqual(scene["delivery"]["mode"], "preview")
            self.assertEqual(scene["camera"]["mode"], "synthetic_2p5d")
            self.assertEqual(scene["routes"][0]["holds"][0]["source_pixel"], [540, 960])
            self.assertEqual(scene["provenance"]["generator"], "climbing-explain-render/scripts/build_scene.py")


if __name__ == "__main__":
    unittest.main()
