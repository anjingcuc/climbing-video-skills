import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import wave


SKILL = Path(__file__).resolve().parents[1]
RUN = SKILL / "scripts" / "run.py"


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_wav(path, seconds=0.4):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(22050)
        output.writeframes(b"\0\0" * round(22050 * seconds))


class ThreeDataCliTests(unittest.TestCase):
    def test_build_data_consumes_current_contracts_and_real_narration(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            frames = []
            contact_rows = [{"kind": "meta", "schema": "climbing_contacts_v1"}]
            for i in range(120):
                kpts = [[540, 500]] + [[540, 700]] * 16
                kpts[9] = [540, 960]
                frames.append({"i": i, "t": i / 30, "kpts": kpts, "com": [540, 800]})
                evidence = {"status": "off", "reason": "away", "hold_id": None}
                contact_rows.append({
                    "kind": "frame", "i": i, "t": i / 30,
                    "lh": {"status": "on", "reason": "grip", "hold_id": 7},
                    "rh": evidence, "lf": evidence, "rf": evidence,
                })
            biomech = {"schema": "climbing_biomech_v1", "stats": {"fps": 30, "torso_px": 200}, "frames": frames}
            holds = {
                "schema": "climbing_holds_v1", "width": 1080, "height": 1920,
                "holds": [{"id": 7, "x": 540, "y": 960, "bbox": [520, 940, 560, 980],
                           "color_hex": "#123abc", "contours": [[[520, 940], [560, 940], [540, 980]]],
                           "outline_source": "pixels", "contact_pixel": [540, 960],
                           "contact_point_reviewed": True, "limbs": ["lh"]}],
            }
            crux = {"id": "drop_knee", "tech": "drop_knee", "t0": 1.0, "t1": 2.0}
            principle = {
                "schema": "climbing_principle_v1", "id": "drop_knee", "name_zh": "折膝",
                "hook": "为什么折膝？", "principle_short": "转髋贴墙", "principle": "髋转向岩壁。",
                "steps": [{"t": "踩高脚点", "d": "脚尖踩高。", "focus": ["lf"]}],
                "basis": "general_biomechanics", "citations": [], "citation": "通用生物力学",
            }
            beats = {
                "schema": "climbing_explain_beats_v1", "crux_id": "drop_knee", "style": "three",
                "timing": "flow", "window": [1.0, 2.0], "window_limits": [0.5, 2.5],
                "beats": {"hook": {"label": "折膝"}, "step1": {"moment": 1.5, "label": "踩高"}, "principle": {"label": "贴墙"}},
                "arrows": [],
            }
            camera = {"mode": "synthetic_2p5d", "wall": {"kind": "plane", "tilt_deg": 0},
                      "assets": {"wall_glb": None, "holds_glb": None}}
            avatar = {"height_cm": 165, "arm_span_cm": 162, "weight_kg": 60,
                      "model_file": "character.glb", "model_source": "prebuilt_glb", "license_verified": True}
            (root / "character.glb").write_bytes(b"glTF-test-placeholder")
            for name, value in (("biomech", biomech), ("holds", holds), ("crux", crux),
                                ("principle", principle), ("beats", beats), ("camera", camera), ("avatar", avatar)):
                write_json(root / f"{name}.json", value)
            (root / "contacts.jsonl").write_text("\n".join(json.dumps(row) for row in contact_rows) + "\n", encoding="utf-8")
            scene_result = subprocess.run(
                [sys.executable, str(RUN), "scene", "--route", str(root / "holds.json"),
                 "--crux", str(root / "crux.json"), "--camera", str(root / "camera.json"),
                 "--avatar", str(root / "avatar.json"), "--out", str(root / "scene.json"), "--mode", "final"],
                capture_output=True, text=True, encoding="utf-8", check=False,
            )
            self.assertEqual(scene_result.returncode, 0, scene_result.stdout + scene_result.stderr)
            starts = [0.3, 1.15, 2.0]
            roles = ["hook", "step1", "principle"]
            texts = [principle["hook"], principle["steps"][0]["d"], principle["principle"]]
            cues = []
            for role, text, start in zip(roles, texts, starts):
                wav = root / "narration" / "wav" / f"cue_{role}.wav"
                write_wav(wav)
                cues.append({"role": role, "text": text, "wav": f"wav/cue_{role}.wav", "dur": 0.4,
                             "start": start, "end": start + 0.4})
            timed = {"schema": "climbing_narration_timed_v1", "kind": "principle", "principle_id": "drop_knee",
                     "citation": "通用生物力学", "speed": 1.15, "total": 2.4, "cues": cues}
            write_json(root / "narration" / "narration_timed.json", timed)
            out = root / "segments" / "drop_knee" / "work"
            env = dict(os.environ, CLIMBING_CRUX_SCRIPTS=str(root / "missing-legacy-engine"))
            result = subprocess.run(
                [sys.executable, str(RUN), "build-data", str(root / "biomech.json"),
                 "--route", str(root / "holds.json"), "--contacts", str(root / "contacts.jsonl"),
                 "--crux", str(root / "crux.json"), "--principle", str(root / "principle.json"),
                 "--narration", str(root / "narration" / "narration_timed.json"),
                 "--scene", str(root / "scene.json"), "--flow-beats", str(root / "beats.json"),
                 "--out-dir", str(out), "--mode", "final"],
                capture_output=True, text=True, encoding="utf-8", env=env, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((out / "narration_track.wav").is_file())
            delivery = json.loads((out / "animation_delivery.json").read_text(encoding="utf-8"))
            self.assertEqual(delivery["engine"], "climbing-explain-render/scripts/gen_anim.py")
            self.assertEqual(delivery["narration_contract"], "climbing_narration_timed_v1")
            self.assertTrue(delivery["narration_enriched"])
            data_text = (out / "data.js").read_text(encoding="utf-8")
            payload = data_text.split("=", 1)[1].strip().rstrip(";")
            data = json.loads(payload)
            self.assertEqual(data["timings"]["mode"], "flow")
            self.assertEqual(data["tokens"]["schema"], "climbing_design_tokens_v1")
            self.assertEqual(data["tokens"]["tiles"], "top-right")
            self.assertEqual(data["frames"][45]["h"], {"lh": 7})
            self.assertEqual((out / "beats.json").read_text(encoding="utf-8"), (root / "beats.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
