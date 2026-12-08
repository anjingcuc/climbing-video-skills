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


class ThreeBuildCliTests(unittest.TestCase):
    def test_build_three_stages_offline_runtime_and_glb_manifest(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            kpts = [[540, 700]] * 17
            frames = [{"i": i, "k": kpts, "com": [540, 800], "c": ["lh"], "h": {"lh": 7}} for i in range(30)]
            data = {
                "meta": {"name_zh": "折膝", "name_en": "Drop knee", "tech": "drop_knee",
                         "principle_short": "转髋贴墙", "citation": "通用生物力学"},
                "stage": {"x0": 60, "y0": 310, "x1": 1020, "y1": 1400},
                "holds": [{"id": 7, "x": 540, "y": 960, "r": 20, "limb": "lh",
                           "contact": [540, 960], "contour": [[520, 940], [560, 940], [540, 980]],
                           "source_pixel": [540, 960], "world_radius": 0.1, "depth": 0.05,
                           "world_position": [0, 0, 0], "surface_normal": [0, 0, 1]}],
                "context_holds": [], "frames": frames, "steps": [], "shots": [],
                "timings": {"dur": 1.0, "intro": 0.0, "dA": 0.5, "hold": 0.0, "dB": 0.5,
                            "outro": 1.0, "wa": 0, "kf": 15, "wb": 29, "fps": 30},
            }
            (root / "data.js").write_text("window.__ANIM_DATA = " + json.dumps(data, ensure_ascii=False) + ";", encoding="utf-8")
            route = {"width": 1080, "height": 1920, "holds": [{"id": 7, "x": 540, "y": 960,
                     "bbox": [520, 940, 560, 980], "contact_pixel": [540, 960], "color_hex": "#123abc"}]}
            avatar = {"height_cm": 165, "arm_span_cm": 162, "weight_kg": 60,
                      "model_file": "character.glb", "model_source": "prebuilt_glb",
                      "license_verified": False, "clean_single_rig": True,
                      "asset_pack": {"root": ".", "base_body_joints": "base_body.joints.json"}}
            camera = {"mode": "synthetic_2p5d", "wall": {"kind": "plane", "tilt_deg": 0},
                      "assets": {"wall_glb": None, "holds_glb": None}}
            for name, value in (("holds", route), ("crux", {"id": "drop_knee", "tech": "drop_knee", "t0": 0, "t1": 1}),
                                ("avatar", avatar), ("camera", camera)):
                write_json(root / f"{name}.json", value)
            (root / "character.glb").write_bytes(b"glTF-character")
            write_json(root / "base_body.joints.json", {"bones": {"pelvis": [0, 0, 0]}})
            write_json(root / "asset_licenses.json", {"character": "CC0-test"})
            (root / "LICENSE-NOTES.md").write_text("test license\n", encoding="utf-8")
            scene_result = subprocess.run(
                [sys.executable, str(RUN), "scene", "--route", str(root / "holds.json"),
                 "--crux", str(root / "crux.json"), "--camera", str(root / "camera.json"),
                 "--avatar", str(root / "avatar.json"), "--out", str(root / "scene.json")],
                capture_output=True, text=True, encoding="utf-8", check=False,
            )
            self.assertEqual(scene_result.returncode, 0, scene_result.stdout + scene_result.stderr)
            out = root / "segments" / "drop_knee"
            env = dict(os.environ, CLIMBING_CRUX_SCRIPTS=str(root / "missing-legacy-engine"))
            result = subprocess.run(
                [sys.executable, str(RUN), "build-three", "--data", str(root / "data.js"),
                 "--scene", str(root / "scene.json"), "--out-dir", str(out),
                 "--character-assets", str(root), "--mode", "preview"],
                capture_output=True, text=True, encoding="utf-8", env=env, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            for relative in ("index.html", "scene.json", "three.module.js", "three.min.js", "gsap.min.js",
                             "loaders/GLTFLoader.js", "utils/BufferGeometryUtils.js", "glb_runtime.js", "scene_visuals.js"):
                self.assertTrue((out / relative).is_file(), relative)
            self.assertEqual((out / "scene_assets" / "character.glb").read_bytes(), b"glTF-character")
            html = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn("window.__CLIMBING_TOKENS__", html)
            self.assertIn("#080d14", html)
            self.assertIn("const PAL = window.__CLIMBING_TOKENS__.palette", html)
            self.assertNotIn("{{", html)
            manifest = json.loads((out / "glb_manifest.json").read_text(encoding="utf-8"))
            schema = json.loads((SKILL / "contracts" / "glb_manifest.schema.json").read_text(encoding="utf-8"))
            jsonschema.Draft202012Validator(schema).validate(manifest)
            self.assertEqual(manifest["mode"], "preview")
            self.assertFalse(manifest["character"]["prebuilt_renderer_verified"])
            roles = {asset["role"] for asset in manifest["assets"]}
            self.assertIn("character", roles)
            self.assertIn("character_joints", roles)
            self.assertIn("license", roles)
            for asset in manifest["assets"]:
                self.assertFalse(Path(asset["path"]).is_absolute())
                self.assertTrue((out / asset["path"]).is_file())
                self.assertEqual(len(asset["sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
