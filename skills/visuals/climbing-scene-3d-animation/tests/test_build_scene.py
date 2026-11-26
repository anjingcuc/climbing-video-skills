# -*- coding: utf-8 -*-
"""Pure geometry, provenance and preview/final contract tests."""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from build_scene import (  # noqa: E402
    SceneContractError,
    build_scene,
    intersect_ray_plane,
    pixel_ray,
    pixel_to_world,
    validate_final_scene,
)


def camera():
    return json.loads((ROOT / "assets" / "camera.default.json").read_text(encoding="utf-8"))


def avatar(**updates):
    value = {
        "height_cm": 165,
        "arm_span_cm": 162,
        "weight_kg": 60,
        "model_file": "character.glb",
        "model_source": "prebuilt_glb",
        "generator": "CharacterCreator+MakeHuman/MPFB2",
        "rig": "makehuman_game_engine_53",
        "license_verified": True,
    }
    value.update(updates)
    return value


def route(**hold_updates):
    hold = {"id": 63, "x": 540, "y": 960, "r": 20,
            "limbs": ["lh"], "contact_pixel": [540, 960]}
    hold.update(hold_updates)
    return {"image_size": [1080, 1920], "route": "orange", "color": "orange",
            "holds": [hold], "candidate_holds": [dict(hold)]}


def test_pixel_ray_and_plane_intersection_with_distinct_fx_fy():
    cam = {"intrinsics": {"fx": 100, "fy": 200, "cx": 100, "cy": 50},
           "camera_center_world": [0, 0, 10]}
    hit = pixel_to_world([150, 75], cam, [200, 100])
    assert hit == pytest.approx([5.0, -1.25, 0.0])
    origin, direction = pixel_ray([100, 50], cam["intrinsics"], C=cam["camera_center_world"])
    assert origin == [0, 0, 10]
    assert direction == pytest.approx([0, 0, -1])
    assert intersect_ray_plane(origin, direction) == pytest.approx([0, 0, 0])


def test_optional_world_to_camera_rotation_and_camera_center():
    # Identity R means camera +Z is world +Z.  C is a centre, not translation t.
    origin, direction = pixel_ray(
        [50, 50], {"fx": 100, "fy": 100, "cx": 50, "cy": 50},
        R=[[1, 0, 0], [0, 1, 0], [0, 0, 1]], C=[1, 2, -5])
    assert direction == pytest.approx([0, 0, 1])
    assert intersect_ray_plane(origin, direction) == pytest.approx([1, 2, 0])


def test_parallel_plane_and_nonfinite_values_fail_hard():
    with pytest.raises(SceneContractError, match="平行"):
        intersect_ray_plane([0, 0, 5], [1, 0, 0])
    with pytest.raises(SceneContractError, match="有限"):
        pixel_ray([float("nan"), 0], {"fx": 1, "fy": 1, "cx": 0, "cy": 0})
    with pytest.raises(SceneContractError, match="有限"):
        intersect_ray_plane([0, 0, float("inf")], [0, 0, -1])
    with pytest.raises(SceneContractError, match="后方"):
        intersect_ray_plane([0, 0, 5], [0, 0, 1])


def test_scene_preserves_original_pixels_and_required_hold_fields():
    scene = build_scene(route(), {"tech": "side_on", "t0": 1, "t1": 2},
                        camera(), avatar(), mode="preview")
    assert set(("wall", "camera", "routes", "crux", "avatar",
                "provenance", "limitations", "assets")) <= set(scene)
    hold = scene["routes"][0]["holds"][0]
    assert hold["id"] == 63
    assert hold["source_pixel"] == [540, 960]
    assert hold["world_position"] == pytest.approx([0, 0, 0])
    assert hold["normal"] == [0, 0, 1]
    assert hold["contact_point"] == pytest.approx([0, 0, 0])
    assert hold["contact_point_source"] == "explicit_pixel"
    assert hold["contact_point_reviewed"] is True
    assert hold["radius"] == pytest.approx(20 * 5 / 1080)
    assert hold["limbs"] == ["lh"]
    assert scene["camera"]["mode"] == "synthetic_2p5d"
    assert scene["camera"]["depth_status"] == "declared_plane_intersection_not_measured_depth"
    assert scene["assets"] == {"wall_glb": "wall.glb", "holds_glb": "holds.glb",
                               "character_glb": "character.glb"}
    assert any("不能唯一恢复真实深度" in item for item in scene["limitations"])
    json.dumps(scene, allow_nan=False)


def test_surface_contact_fallback_is_explicitly_unreviewed():
    raw = route()
    del raw["holds"][0]["contact_pixel"]
    scene = build_scene(raw, {}, camera(), avatar(), mode="preview")
    hold = scene["routes"][0]["holds"][0]
    assert hold["contact_point"] == hold["world_position"]
    assert hold["contact_point_source"] == "surface_fallback_requires_review"
    assert hold["contact_point_reviewed"] is False


def test_avatar_default_has_fixed_user_body_rig_and_licence_gates():
    value = json.loads((ROOT / "assets" / "avatar.default.json").read_text(encoding="utf-8"))
    assert (value["height_cm"], value["arm_span_cm"], value["weight_kg"]) == (165, 162, 60)
    assert value["user"] == {"height_cm": 165, "arm_span_cm": 162, "weight_kg": 60}
    assert value["model_file"] == "character.glb"
    assert value["model_source"] == "prebuilt_glb"
    assert value["generator"] == "CharacterCreator+MakeHuman/MPFB2"
    assert value["rig"] == "makehuman_game_engine_53"
    assert value["procedural_policy"] == "preview_only_never_final"
    assert value["license"]["character_creator_code"] == "GPL-3.0-or-later"
    assert value["license"]["makehuman_output_baseline"] == "CC0"
    assert value["license_verified"] is False
    assert len(value["license"]["third_party_assets"]) >= 5


def test_preview_allows_procedural_but_final_rejects_it():
    procedural = avatar(model_source="procedural", license_verified=False)
    scene = build_scene(route(), {}, camera(), procedural, mode="preview")
    assert scene["delivery"]["procedural_character_allowed"] is True
    with pytest.raises(SceneContractError, match="procedural 仅限 preview"):
        build_scene(route(), {}, camera(), procedural, mode="final")


def test_final_requires_prebuilt_file_and_cannot_promote_preview(tmp_path):
    final_scene = build_scene(route(), {}, camera(), avatar(), mode="final")
    with pytest.raises(SceneContractError, match="不存在"):
        validate_final_scene(final_scene, tmp_path, check_files=True)
    (tmp_path / "character.glb").write_bytes(b"glTF-test-placeholder")
    validate_final_scene(final_scene, tmp_path, check_files=True)

    preview_scene = build_scene(route(), {}, camera(), avatar(), mode="preview")
    with pytest.raises(SceneContractError, match="禁止把 preview 当 final"):
        validate_final_scene(preview_scene, tmp_path, check_files=True)


def test_final_rejects_unverified_licence_and_unreviewed_contact(tmp_path):
    (tmp_path / "character.glb").write_bytes(b"glb")
    with pytest.raises(SceneContractError, match="license_verified"):
        build_scene(route(), {}, camera(), avatar(license_verified=False), mode="final")
    raw = route()
    del raw["holds"][0]["contact_pixel"]
    with pytest.raises(SceneContractError, match="接触点未复核"):
        build_scene(raw, {}, camera(), avatar(), mode="final")


def test_contact_review_flag_must_be_json_boolean():
    with pytest.raises(SceneContractError, match="布尔值"):
        build_scene(route(contact_point_reviewed="false"), {}, camera(), avatar())


def test_matched_camera_requires_real_fspy_or_blender_evidence(tmp_path):
    matched = camera()
    matched["mode"] = "matched"
    with pytest.raises(SceneContractError, match="禁止伪造"):
        build_scene(route(), {}, matched, avatar(), camera_base=tmp_path)
    matched["fspy_file"] = "camera.fspy"
    with pytest.raises(SceneContractError, match="不存在"):
        build_scene(route(), {}, matched, avatar(), camera_base=tmp_path)
    (tmp_path / "camera.fspy").write_text("human supplied calibration", encoding="utf-8")
    scene = build_scene(route(), {}, matched, avatar(), camera_base=tmp_path)
    assert scene["camera"]["mode"] == "matched"
    assert len(scene["camera"]["match_evidence"]) == 1
    assert len(scene["provenance"]["camera_match_evidence"][0]["sha256"]) == 64


def test_duplicate_ids_and_invalid_rotation_fail():
    raw = route()
    raw["holds"].append(copy.deepcopy(raw["holds"][0]))
    with pytest.raises(SceneContractError, match="重复"):
        build_scene(raw, {}, camera(), avatar())
    bad = camera()
    bad["R_world_to_camera"] = [[1, 0, 0], [0, 1, 0], [0, 0, 0]]
    with pytest.raises(SceneContractError, match="正交"):
        build_scene(route(), {}, bad, avatar())


def test_declared_wall_tilt_and_hold_surface_geometry():
    cam = camera()
    cam["wall"] = {"tilt_deg": 10.0}
    raw = route(type="undercling", color_hex="#123abc")
    scene = build_scene(raw, {}, cam, avatar(), mode="preview")
    hold = scene["routes"][0]["holds"][0]
    assert scene["wall"]["tilt_deg"] == 10.0
    assert hold["normal"][1] == pytest.approx(-math.sin(math.radians(10)))
    assert hold["normal"][2] == pytest.approx(math.cos(math.radians(10)))
    assert hold["type"] == "undercling" and hold["type_source"] == "explicit"
    assert hold["color_hex"] == "#123abc"
    assert hold["depth"] == pytest.approx(hold["radius"] * 0.58)
    assert hold["surface_contact_point"] == pytest.approx([
        hold["contact_point"][i] + hold["normal"][i] * hold["depth"] for i in range(3)])


def test_hold_type_inference_is_marked_and_tilt_is_bounded():
    raw = route()
    raw["holds"][0].update({"bbox": [0, 0, 20, 50], "type": None})
    scene = build_scene(raw, {}, camera(), avatar(), mode="preview")
    hold = scene["routes"][0]["holds"][0]
    assert hold["type"] == "rail" and hold["type_source"] == "bbox_inferred"
    bad = camera()
    bad["wall"] = {"tilt_deg": 75}
    with pytest.raises(SceneContractError, match="tilt_deg"):
        build_scene(route(), {}, bad, avatar())
