import ast
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "blender_prepare_climber.py"


def load_tree():
    return ast.parse(SCRIPT.read_text(encoding="utf-8"))


def function_map(tree):
    return {node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def test_avatar_metric_calibration_contract():
    tree = load_tree()
    constants = {
        node.targets[0].id: ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id in {
            "TARGET_BODY_HEIGHT_M", "TARGET_ARM_SPAN_M", "HEIGHT_TOLERANCE_M",
            "ARM_SPAN_TOLERANCE_M", "EXPECTED_BONES",
        }
    }
    assert constants == {
        "TARGET_BODY_HEIGHT_M": 1.65,
        "TARGET_ARM_SPAN_M": 1.62,
        "HEIGHT_TOLERANCE_M": 0.003,
        "ARM_SPAN_TOLERANCE_M": 0.010,
        "EXPECTED_BONES": 53,
    }
    assert {
        "bake_male_armature", "rescale_uniform", "arm_chain_metrics",
        "calibrate_arm_span", "export_joint_sidecar", "verify_export",
    } <= function_map(tree).keys()


def test_material_and_attachment_contract():
    functions = function_map(load_tree())
    assert {"make_scalp_hair", "assign_shoe_materials", "make_chalk_bag_and_belt", "rigid_mesh_object"} <= functions.keys()
    source = SCRIPT.read_text(encoding="utf-8")
    for material in ("Shoe_RubberSole", "Shoe_ToeRubber", "Shoe_HeelRubber", "Shoe_UpperFabric"):
        assert material in source
    assert '"ChalkBag"' in source
    assert '"ChalkBelt"' in source
    assert 'group = obj.vertex_groups.new(name="pelvis")' in source
    assert 'solidify.thickness = 0.0030' in source


def test_glb_export_and_sidecar_contract():
    tree = load_tree()
    export_calls = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "gltf"
        and isinstance(node.func.value, ast.Attribute) and node.func.value.attr == "export_scene"
    ]
    assert len(export_calls) == 1
    export_keywords = {keyword.arg: keyword.value for keyword in export_calls[0].keywords}
    assert ast.literal_eval(export_keywords["export_morph"]) is False
    assert ast.literal_eval(export_keywords["export_skins"]) is True
    source = SCRIPT.read_text(encoding="utf-8")
    assert '"version": 1, "rig": "game_engine", "bones": bones' in source
    assert "bone.matrix_local.translation" in source
    assert '"climber.joints.json"' in source
    assert '"climber_back_preview.png"' in source
    assert '"climber_three_quarter_preview.png"' in source
