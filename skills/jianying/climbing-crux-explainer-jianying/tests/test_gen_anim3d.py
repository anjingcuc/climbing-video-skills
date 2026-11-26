# -*- coding: utf-8 -*-
"""Generic Three.js wrapper: schema validation, verbatim data, UI injection."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from gen_anim3d import generate, load_data_js, stage_scene  # noqa: E402


def sample():
    k = [[540, 600, .9] for _ in range(17)]
    return {"meta": {"name_zh": "反提 · 向右倒", "name_en": "Undercling",
                     "tech": "undercling_barndoor", "principle_short": "反提托住",
                     "citation": "通用生物力学", "page": None},
            "stage": {"x0": 60, "y0": 310, "x1": 1020, "y1": 1400},
            "timings": {"dur": 8.0, "intro": 1.0, "dA": 2.0, "hold": 1.0,
                        "dB": 2.0, "outro": 6.0, "wa": 0, "kf": 1, "wb": 1},
            "frames": [{"i": 0, "k": k, "com": [540, 800], "c": ["lh"],
                        "h": {"lh": 63}, "a": .2},
                       {"i": 1, "k": k, "com": [540, 800], "c": [], "h": {}, "a": .2}],
            "holds": [{"id": 63, "x": 540, "y": 600, "r": 30, "limb": "lh"}],
            "steps": [{"t": "建立反提", "d": "完整口播不应烘焙", "s": 1.0, "e": 3.0}],
            "shots": [{"t0": 1.0, "dur": 2.0, "scale": 1.4, "focus": ["lh"],
                        "label": "左手 · 抓握细节"}]}


def write_input(tmp_path, data=None):
    src = tmp_path / "src"
    src.mkdir()
    payload = data or sample()
    (src / "data.js").write_text("window.__ANIM_DATA = " +
                                 json.dumps(payload, ensure_ascii=False) + ";",
                                 encoding="utf-8")
    (src / "narration_track.wav").write_bytes(b"wav")
    (src / "meta.json").write_text("{}", encoding="utf-8")
    (src / "narration.json").write_text("[]", encoding="utf-8")
    return src / "data.js"


def test_generate_three_project_preserves_data_and_audio(tmp_path):
    src = write_input(tmp_path)
    out = tmp_path / "out"
    files = generate(src, out)
    assert (out / "data.js").read_bytes() == src.read_bytes()
    assert (out / "narration_track.wav").read_bytes() == b"wav"
    assert (out / "meta.json").exists() and (out / "narration.json").exists()
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "反提 · 向右倒" in html and "建立反提" in html
    assert "完整口播不应烘焙" not in html
    assert 'src="narration_track.wav"' in html
    assert 'window.__timelines.main = tl' in html
    assert 'type="importmap"' in html and 'GLTFLoader' in html
    assert (out / "three.module.js").is_file()
    assert (out / "loaders" / "GLTFLoader.js").is_file()
    assert (out / "utils" / "BufferGeometryUtils.js").is_file()
    assert (out / "glb_runtime.js").is_file()
    assert (out / "scene_visuals.js").is_file()
    assert "null" in (out / "scene_runtime.js").read_text(encoding="utf-8")
    assert not __import__("re").findall(r"\{\{[A-Z][A-Z0-9_]*\}\}", html)
    assert len(files) == 13


def test_scene_staging_keeps_body_attachments_and_licenses_separate(tmp_path):
    pack = tmp_path / "pack"
    pack.mkdir()
    filenames = ["base_body.glb", "hair_short02.glb", "clothing_tshirt.glb",
                 "clothing_shorts.glb", "clothing_shoes.glb"]
    for name in filenames:
        (pack / name).write_bytes(name.encode("utf-8"))
    (pack / "base_body.joints.json").write_text(json.dumps({"bones": {"pelvis": [0, 1, 0]}}),
                                                   encoding="utf-8")
    (pack / "asset_licenses.json").write_text("[]", encoding="utf-8")
    (pack / "LICENSE-NOTES.md").write_text("CC0", encoding="utf-8")
    scene = {
        "avatar": {"height_cm": 165, "arm_span_cm": 162, "weight_kg": 60,
                   "model_file": str(pack / "base_body.glb"), "prebuilt_glb": {}},
        "assets": {"character_glb": str(pack / "base_body.glb"),
                   "attachments": [{"role": role, "path": str(pack / name)} for role, name in zip(
                       ("hair", "tshirt", "shorts", "shoes"), filenames[1:])]},
        "provenance": {"avatar_asset_pack": {"root": str(pack),
                                             "base_body_joints": str(pack / "base_body.joints.json")}},
        "delivery": {"mode": "preview"}, "limitations": [],
    }
    scene_path = tmp_path / "scene.json"
    scene_path.write_text(json.dumps(scene), encoding="utf-8")
    staged, runtime = stage_scene(scene_path, tmp_path / "out")
    assert staged["assets"]["character_glb"] == "scene_assets/character.glb"
    assert [item["role"] for item in runtime["character"]["attachments"]] == [
        "hair", "tshirt", "shorts", "shoes"]
    assert runtime["character"]["body"] == "scene_assets/character.glb"
    assert staged["delivery"]["avatar_parameters"] == {
        "height_cm": 165, "arm_span_cm": 162, "weight_kg": 60}
    assert staged["delivery"]["prebuilt_character"]["base_mesh_exactly_matched_to_user"] is False
    assert (tmp_path / "out" / "scene_assets" / "licenses" / "LICENSE-NOTES.md").is_file()
    assert scene_path.read_text(encoding="utf-8") == json.dumps(scene)


def test_three_input_rejects_bad_frame(tmp_path):
    data = sample()
    data["frames"][0]["k"] = data["frames"][0]["k"][:16]
    src = write_input(tmp_path, data)
    with pytest.raises(ValueError, match="17 COCO"):
        load_data_js(src)


def test_three_template_guards_centering_stability_and_detailed_body():
    template = (Path(__file__).resolve().parent.parent / "scripts" /
                "anim3d_template.html").read_text(encoding="utf-8")
    assert "i === 0 || i >= 5" in template       # eyes/ears cannot shrink the body
    assert "const POSE = FR.map" in template     # pure five-point stabilization
    assert "baseViewH *= lerp(1.30, 1, push)" in template
    assert "function makeTorso()" in template
    assert "function makeJoint(radius, frontColor)" in template
    assert "backHead" in template and "hairCap" in template
    assert "collar" not in template               # no bone-scaled decorative tube
    visuals = (Path(__file__).resolve().parent.parent / "scripts" /
               "scene_visuals.js").read_text(encoding="utf-8")
    assert "new THREE.ExtrudeGeometry" in visuals
    assert "new THREE.PerspectiveCamera" in template
    assert "window.__CLIMBING_SCENE_GEOMETRY__" in template
    assert "window.__CLIMBING_GRIP_CONTOURS__" in template
    assert "contour[0][0] - hold.x" in visuals
    assert "hold.y - contour[0][1]" in visuals


def test_glb_runtime_backs_camera_binds_joints_and_resets_morphs():
    runtime = (Path(__file__).resolve().parent.parent / "scripts" /
               "glb_runtime.js").read_text(encoding="utf-8")
    assert "this.cleanSingleRig ? 0 : Math.PI" in runtime
    assert "backFacing: frontWorld.z < -0.999" in runtime
    assert "bone.parent.worldToLocal(jointTarget.clone())" in runtime
    assert "jointErrorsPx" in runtime and "positionBindings" in runtime
    assert "morphTargetInfluences.fill(0)" in runtime
    assert 'color: 0x0d1014' in runtime
    assert "StableNearBlackHairCap" in runtime
    assert "head.add(cap)" in runtime
    assert "hairSourceCardsHidden: true" in runtime
    assert "ethnicityReconstruction: false" in runtime
