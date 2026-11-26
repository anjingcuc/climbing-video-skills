import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from gen_anim3d import stage_scene  # noqa: E402


def test_blender_clean_single_rig_staging(tmp_path):
    pack = tmp_path / "pack"
    pack.mkdir()
    body = tmp_path / "climber.glb"
    body.write_bytes(b"clean-single-rig")
    for name in ("base_body.joints.json", "asset_licenses.json", "LICENSE-NOTES.md"):
        (pack / name).write_text(json.dumps({"bones": {"pelvis": [0, 1, 0]}})
                                  if name.endswith(".json") else "CC0", encoding="utf-8")
    scene = {
        "avatar": {"clean_single_rig": True, "height_cm": 165,
                   "arm_span_cm": 162, "weight_kg": 60, "model_file": str(body)},
        "assets": {"character_glb": str(body), "attachments": []},
        "provenance": {"avatar_asset_pack": {"root": str(pack)}},
        "delivery": {"mode": "preview"}, "limitations": [],
    }
    path = tmp_path / "scene.json"
    path.write_text(json.dumps(scene), encoding="utf-8")
    staged, runtime = stage_scene(path, tmp_path / "out")
    assert runtime["character"]["cleanSingleRig"] is True
    assert runtime["character"]["backFacingBaked"] is True
    assert runtime["character"]["attachments"] == []
    assert staged["delivery"]["prebuilt_character"]["model_source"] == "blender_clean_single_rig"
    assert staged["delivery"]["prebuilt_character"]["independent_armatures"] is False
    assert staged["delivery"]["prebuilt_character"]["male_morph"] == "baked_and_removed_in_blender"


def test_blender_cleanup_script_is_single_rig_and_baked():
    script = (Path(__file__).resolve().parent.parent.parent /
              "climbing-scene-3d-animation" / "scripts" /
              "blender_prepare_climber.py").read_text(encoding="utf-8")
    assert "shape_key_clear" in script
    assert "FittedBlackScalpMesh" in script
    assert "ClimberBackRoot" in script
    assert "modifier.object = armature" in script
    assert "export_morph=False" in script
