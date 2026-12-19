import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import wave

import jsonschema


SKILL = Path(__file__).resolve().parents[1]
RUN = SKILL / "scripts" / "run.py"


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ThreeMuxCliTests(unittest.TestCase):
    def test_mux_writes_contract_valid_ready_segment_after_all_gates(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            anim = root / "segments" / "drop_knee"
            (anim / "renders").mkdir(parents=True)
            (anim / "scene_assets").mkdir()
            subprocess.run([
                "ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                "color=c=black:s=1080x1920:r=30:d=1", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                str(anim / "renders" / "silent.mp4"),
            ], check=True, capture_output=True)
            wav = anim / "narration_track.wav"
            with wave.open(str(wav), "wb") as output:
                output.setnchannels(1)
                output.setsampwidth(2)
                output.setframerate(22050)
                output.writeframes(b"\0\0" * 22050)
            (anim / "scene_assets" / "character.glb").write_bytes(b"glTF-character")
            (anim / "scene_assets" / "base_body.joints.json").write_text('{"bones":{}}', encoding="utf-8")
            (anim / "scene_assets" / "LICENSE-NOTES.md").write_text("test license\n", encoding="utf-8")
            scene = {
                "schema_version": "climbing-scene-3d/v1",
                "coordinate_system": {"world": "test", "camera": "test", "pixels": "test", "default_wall": "Z=0"},
                "wall": {"kind": "plane", "plane": {"point": [0, 0, 0], "normal": [0, 0, 1]},
                         "tilt_deg": 0, "front_surface": "Z=0", "photo": None},
                "camera": {"mode": "synthetic_2p5d", "intrinsics": {"fx": 1080, "fy": 1080, "cx": 540, "cy": 960},
                           "R_world_to_camera": [[1, 0, 0], [0, -1, 0], [0, 0, -1]],
                           "camera_center_world": [0, 0, 5], "image_size": [1080, 1920],
                           "match_evidence": [], "depth_status": "declared_plane_intersection_not_measured_depth"},
                "routes": [{"id": "route", "holds": [{"id": 7, "source_pixel": [540, 960],
                    "world_position": [0, 0, 0], "normal": [0, 0, 1], "contact_point": [0, 0, 0],
                    "contact_point_source": "explicit_pixel", "contact_point_reviewed": True,
                    "surface_contact_point": [0, 0, 0.1], "surface_normal": [0, 0, 1],
                    "radius": 0.1, "depth": 0.1, "depth_ratio": 1.0, "type": "handhold",
                    "type_source": "explicit", "color_hex": "#123abc", "source_radius_px": 20, "limbs": ["lh"]}]}],
                "crux": {"id": "drop_knee"},
                "avatar": {"height_cm": 165, "arm_span_cm": 162, "weight_kg": 60,
                           "model_file": "scene_assets/character.glb", "model_source": "prebuilt_glb", "license_verified": True},
                "assets": {"wall_glb": None, "holds_glb": None, "character_glb": "scene_assets/character.glb"},
                "delivery": {"mode": "final", "procedural_character_allowed": False,
                             "requires_prebuilt_glb": True, "requires_enriched_narration": True},
                "provenance": {"generator": "climbing-explain-render/scripts/build_scene.py",
                               "route_geometry_source": "test", "inputs": {}, "camera_match_evidence": []},
                "limitations": ["declared depth only"],
            }
            write_json(anim / "scene.json", scene)
            (anim / "index.html").write_text(
                "GLTFLoader scene.json <script>window.__CLIMBING_PREBUILT_GLB__=true</script>", encoding="utf-8")
            verification = {"ok": True, "deterministicSeek": True, "consoleErrors": [], "samples": [{
                "sample": {"glb": {"depthModel": {"method": "declared"}, "grip": {"mode": "preset"}}},
                "sceneGeometry": {"wallFrontZ": 0, "holds": [{"id": 7}]}, "sceneAssets": {"error": None}}]}
            write_json(anim / "verification.json", verification)
            manifest_assets = []
            for relative, role in (("character.glb", "character"), ("base_body.joints.json", "character_joints"),
                                   ("LICENSE-NOTES.md", "license")):
                path = anim / "scene_assets" / relative
                manifest_assets.append({"role": role, "path": f"scene_assets/{relative}", "sha256": sha(path),
                                        "bytes": path.stat().st_size, "required": True})
            manifest = {"schema": "climbing_glb_manifest_v1", "mode": "final", "scene": "scene.json",
                        "scene_sha256": sha(anim / "scene.json"), "data_sha256": "0" * 64,
                        "character": {"model_source": "blender_clean_single_rig", "rig": "makehuman_game_engine_53",
                                      "clean_single_rig": True, "prebuilt_renderer_verified": True},
                        "assets": manifest_assets}
            write_json(anim / "glb_manifest.json", manifest)
            delivery = {"schema_version": "climbing-animation-delivery/v1", "mode": "final", "crux_id": "drop_knee",
                        "narration_enriched": True, "prebuilt_renderer_verified": True,
                        "scene_path": str(anim / "scene.json")}
            write_json(anim / "animation_delivery.json", delivery)
            data = {"meta": {"citation": "通用生物力学"}}
            (anim / "data.js").write_text("window.__ANIM_DATA = " + json.dumps(data) + ";", encoding="utf-8")
            manifest["data_sha256"] = sha(anim / "data.js")
            write_json(anim / "glb_manifest.json", manifest)
            timings = {"mode": "flow", "fps": 30, "dur": 1.0, "flow": list(range(30)),
                       "pieces": [{"beat": "step1", "o0": 0, "o1": 1, "s0": 10, "s1": 11,
                                   "speed": 1, "hold": 0, "cut": 0}]}
            work_meta = {"duration_s": 1.0, "timings": timings,
                         "cues": [{"role": "step1", "text": "测试", "wav": str(wav), "dur": 1.0, "start": 0, "end": 1.0}]}
            write_json(anim / "meta.json", work_meta)
            write_json(anim / "work_meta.json", work_meta)
            beats = {"schema": "climbing_explain_beats_v1", "crux_id": "drop_knee", "style": "three",
                     "timing": "flow", "window": [10, 11], "beats": {"step1": {"moment": 10.5}},
                     "arrows": [], "tiles": "hidden"}
            write_json(anim / "beats.json", beats)
            (anim / "hf_last.log").write_text("[hf.py] version=0.10.45 attempt=1 exit=0\n", encoding="utf-8")
            result = subprocess.run([sys.executable, str(RUN), "mux", str(anim)],
                                    capture_output=True, text=True, encoding="utf-8", check=False)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((anim / "final.mp4").is_file())
            meta = json.loads((anim / "meta.json").read_text(encoding="utf-8"))
            schema = json.loads((SKILL / "contracts" / "segment.schema.json").read_text(encoding="utf-8"))
            jsonschema.Draft202012Validator(schema).validate(meta)
            self.assertEqual(meta["branch"], "three")
            self.assertEqual(meta["video"]["path"], "final.mp4")
            self.assertEqual(meta["video"]["width"], 1080)
            self.assertEqual(meta["video"]["height"], 1920)
            self.assertEqual(meta["video"]["fps"], 30)
            self.assertEqual(meta["hyperframes"]["version"], "0.10.45")
            self.assertTrue(meta["three"]["prebuilt_glb"])


if __name__ == "__main__":
    unittest.main()
