# -*- coding: utf-8 -*-
"""Build a metrically calibrated, single-rig climbing avatar in Blender.

Run with Blender --background --python blender_prepare_climber.py -- --input-dir <assets> --out-dir <out>.
No MPFB installation is required: the verified CharacterCreator/MakeHuman GLBs are the source.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import struct
import sys

import bpy
import bmesh
from mathutils import Matrix, Vector


TARGET_BODY_HEIGHT_M = 1.650
TARGET_ARM_SPAN_M = 1.620
HEIGHT_TOLERANCE_M = 0.003
ARM_SPAN_TOLERANCE_M = 0.010
EXPECTED_BONES = 53
ARM_CHAIN = ("upperarm", "lowerarm", "hand", "middle_01", "middle_02", "middle_03")
FINGER_NAMES = ("thumb", "index", "middle", "ring", "pinky")


HEX_DIGITS = set("0123456789abcdefABCDEF")
DEFAULT_TSHIRT = "2e6593"      # series default: climbing-blue tee
DEFAULT_SHORTS = "7a7750"      # series default: khaki shorts


def hex_color(value, name):
    text = str(value)
    if len(text) != 6 or not set(text) <= HEX_DIGITS:
        raise argparse.ArgumentTypeError(f"{name} must be RRGGBB hex, got {value!r}")
    return text.lower()


def args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    # Match the real climber's outfit so viewers map the 3D figure onto the
    # footage (dyno_1124: off-white tee + black trousers -> black shorts here).
    parser.add_argument("--tshirt-color", default=DEFAULT_TSHIRT, type=lambda v: hex_color(v, "--tshirt-color"))
    parser.add_argument("--shorts-color", default=DEFAULT_SHORTS, type=lambda v: hex_color(v, "--shorts-color"))
    return parser.parse_args(argv)


def activate(obj):
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def bake_male_shape(obj):
    keys = obj.data.shape_keys
    if not keys:
        return 0
    basis = keys.key_blocks[0]
    coords = [vertex.co.copy() for vertex in basis.data]
    for key in keys.key_blocks[1:]:
        key.value = 1.0 if key.name == "gender_male" else 0.0
        if not key.value:
            continue
        for index, vertex in enumerate(key.data):
            coords[index] += (vertex.co - basis.data[index].co) * key.value
    for vertex, co in zip(obj.data.vertices, coords):
        vertex.co = co
    count = len(keys.key_blocks)
    obj.shape_key_clear()
    obj.data.update()
    return count


def gltf_joint_to_blender(value):
    return Vector((value[0], -value[2], value[1]))


def blender_joint_to_gltf(value):
    return [float(value[0]), float(value[2]), float(-value[1])]


def edit_armature(armature):
    activate(armature)
    bpy.ops.object.mode_set(mode="EDIT")
    for bone in armature.data.edit_bones:
        bone.use_connect = False


def bake_male_armature(armature, joint_document):
    source = joint_document["bones"]
    male = joint_document["morphs"]["gender_male"]
    if set(source) != set(armature.data.bones.keys()):
        raise RuntimeError("Joint sidecar and imported 53-bone armature differ")
    target = {
        name: gltf_joint_to_blender([value[axis] + male.get(name, [0, 0, 0])[axis] for axis in range(3)])
        for name, value in source.items()
    }
    old = {bone.name: (bone.head_local.copy(), bone.tail_local.copy()) for bone in armature.data.bones}
    old_parent = {bone.name: bone.parent.name if bone.parent else None for bone in armature.data.bones}
    edit_armature(armature)
    for bone in armature.data.edit_bones:
        bone.head = target[bone.name]
    for bone in armature.data.edit_bones:
        child_name = next(
            (name for name, parent in old_parent.items()
             if parent == bone.name and (old[name][0] - old[bone.name][1]).length < 1e-5),
            None,
        )
        tail = target[child_name] if child_name else target[bone.name] + old[bone.name][1] - old[bone.name][0]
        if (tail - bone.head).length < 1e-6:
            raise RuntimeError(f"Degenerate male bone: {bone.name}")
        bone.tail = tail
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.update()


def linear_hex(value):
    value = value.lstrip("#")
    rgb = [int(value[index:index + 2], 16) / 255 for index in (0, 2, 4)]
    return tuple(channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4 for channel in rgb) + (1.0,)


def flat_material(name, color, roughness=0.7, bump_distance=0.0, noise_scale=160.0):
    material = bpy.data.materials.new(name)
    material.diffuse_color = linear_hex(color)
    material.use_nodes = True
    bsdf = material.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = linear_hex(color)
    bsdf.inputs["Roughness"].default_value = roughness
    if bump_distance:
        noise = material.node_tree.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = noise_scale
        noise.inputs["Detail"].default_value = 2.0
        bump = material.node_tree.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.16
        bump.inputs["Distance"].default_value = bump_distance
        material.node_tree.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        material.node_tree.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return material


def mesh_z_extent(obj):
    values = [(obj.matrix_world @ vertex.co).z for vertex in obj.data.vertices]
    return min(values), max(values)


def all_mesh_z_extent(meshes):
    bounds = [mesh_z_extent(obj) for obj in meshes]
    return min(bound[0] for bound in bounds), max(bound[1] for bound in bounds)


def rescale_uniform(armature, meshes, factor):
    if factor <= 0:
        raise ValueError("Uniform scale must be positive")
    for obj in meshes:
        for vertex in obj.data.vertices:
            vertex.co *= factor
        obj.data.update()
    edit_armature(armature)
    for bone in armature.data.edit_bones:
        bone.head *= factor
        bone.tail *= factor
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.update()


def arm_chain_metrics(armature):
    bones = armature.data.bones
    shoulder_width = (bones["upperarm_l"].head_local - bones["upperarm_r"].head_local).length
    result = {"shoulder_width_m": shoulder_width, "sides": {}}
    for side in ("l", "r"):
        upper = bones[f"upperarm_{side}"]
        lower = bones[f"lowerarm_{side}"]
        hand = bones[f"hand_{side}"]
        middle_01 = bones[f"middle_01_{side}"]
        middle_02 = bones[f"middle_02_{side}"]
        middle_03 = bones[f"middle_03_{side}"]
        segments = {
            "upperarm": (lower.head_local - upper.head_local).length,
            "lowerarm": (hand.head_local - lower.head_local).length,
            "hand": (middle_01.head_local - hand.head_local).length,
            "middle_01": (middle_02.head_local - middle_01.head_local).length,
            "middle_02_to_terminal_joint": (middle_03.head_local - middle_02.head_local).length,
        }
        result["sides"][side] = {"segments_m": segments, "sum_m": sum(segments.values())}
    result["arm_span_m"] = shoulder_width + sum(side["sum_m"] for side in result["sides"].values())
    return result


def deform_meshes_with_armature(meshes, transforms):
    identity = Matrix.Identity(4)
    for obj in meshes:
        group_names = {group.index: group.name for group in obj.vertex_groups}
        for vertex in obj.data.vertices:
            if not vertex.groups:
                continue
            original = vertex.co.copy()
            blended = Vector((0.0, 0.0, 0.0))
            total = 0.0
            for membership in vertex.groups:
                weight = membership.weight
                if weight <= 0:
                    continue
                transform = transforms.get(group_names.get(membership.group), identity)
                blended += (transform @ original) * weight
                total += weight
            if total > 1e-8:
                vertex.co = blended / total
        obj.data.update()


def calibrate_arm_span(armature, meshes, target=TARGET_ARM_SPAN_M):
    before = arm_chain_metrics(armature)
    fixed_shoulder = before["shoulder_width_m"]
    current_sum = sum(side["sum_m"] for side in before["sides"].values())
    ratio = (target - fixed_shoulder) / current_sum
    if not 0.5 < ratio < 1.5:
        raise RuntimeError(f"Unsafe arm-chain calibration ratio: {ratio}")
    old = {
        bone.name: {
            "head": bone.head_local.copy(),
            "tail": bone.tail_local.copy(),
            "matrix": bone.matrix_local.copy(),
        }
        for bone in armature.data.bones
    }
    targets = {}
    for side in ("l", "r"):
        upper_name = f"upperarm_{side}"
        lower_name = f"lowerarm_{side}"
        hand_name = f"hand_{side}"
        upper_head = old[upper_name]["head"]
        lower_head = upper_head + (old[lower_name]["head"] - upper_head) * ratio
        hand_head = lower_head + (old[hand_name]["head"] - old[lower_name]["head"]) * ratio
        middle_01_head = hand_head + (old[f"middle_01_{side}"]["head"] - old[hand_name]["head"]) * ratio
        middle_02_head = middle_01_head + (old[f"middle_02_{side}"]["head"] - old[f"middle_01_{side}"]["head"]) * ratio
        middle_03_head = middle_02_head + (old[f"middle_03_{side}"]["head"] - old[f"middle_02_{side}"]["head"]) * ratio
        targets[upper_name] = (upper_head, lower_head)
        targets[lower_name] = (lower_head, hand_head)
        targets[hand_name] = (hand_head, hand_head + (old[hand_name]["tail"] - old[hand_name]["head"]) * ratio)
        targets[f"middle_01_{side}"] = (middle_01_head, middle_02_head)
        targets[f"middle_02_{side}"] = (middle_02_head, middle_03_head)
        targets[f"middle_03_{side}"] = (
            middle_03_head,
            middle_03_head + (old[f"middle_03_{side}"]["tail"] - old[f"middle_03_{side}"]["head"]) * ratio,
        )
        for finger in FINGER_NAMES:
            if finger == "middle":
                continue
            for index in ("01", "02", "03"):
                name = f"{finger}_{index}_{side}"
                targets[name] = (
                    hand_head + (old[name]["head"] - old[hand_name]["head"]) * ratio,
                    hand_head + (old[name]["tail"] - old[hand_name]["head"]) * ratio,
                )
    edit_armature(armature)
    for name, (head, tail) in targets.items():
        bone = armature.data.edit_bones[name]
        bone.head = head
        bone.tail = tail
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.update()
    transforms = {}
    length_scale = Matrix.Diagonal((1.0, ratio, 1.0, 1.0))
    for name in targets:
        bone = armature.data.bones[name]
        old_matrix = old[name]["matrix"]
        old_rotation = old_matrix.to_quaternion().to_matrix().to_4x4()
        new_rotation = bone.matrix_local.to_quaternion().to_matrix().to_4x4()
        transforms[name] = (
            Matrix.Translation(bone.head_local)
            @ new_rotation
            @ length_scale
            @ old_rotation.inverted()
            @ Matrix.Translation(-old[name]["head"])
        )
    deform_meshes_with_armature(meshes, transforms)
    bpy.context.view_layer.update()
    after = arm_chain_metrics(armature)
    if abs(after["arm_span_m"] - target) > 1e-5:
        raise RuntimeError("Arm-chain calibration did not converge")
    return {
        "method": "fixed shoulder line; symmetric longitudinal scaling of both upperarm/lowerarm/hand/middle-finger chains with normalized linear-blend skin deformation",
        "ratio_per_arm_chain": ratio,
        "before": before,
        "after": after,
    }


def make_scalp_hair(body, armature):
    mesh = body.data
    world = body.matrix_world
    max_z = max((world @ vertex.co).z for vertex in mesh.vertices)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bm.normal_update()
    deform = bm.verts.layers.deform.verify()
    selected = []
    for face in bm.faces:
        center = world @ face.calc_center_median()
        if center.z > max_z - 0.160 and (center.z > max_z - 0.062 or center.y > -0.025):
            selected.append(face)
    if not selected:
        bm.free()
        raise RuntimeError("No scalp faces found for black hair")
    vertices, faces, weights = [], [], []
    mapping = {}
    for face in selected:
        indices = []
        for vertex in face.verts:
            if vertex.index not in mapping:
                mapping[vertex.index] = len(vertices)
                vertices.append(vertex.co + vertex.normal * 0.0030)
                weights.append(list(vertex[deform].items()))
            indices.append(mapping[vertex.index])
        faces.append(indices)
    bm.free()
    source_faces = len(faces)
    data = bpy.data.meshes.new("FittedBlackScalpMesh")
    data.from_pydata(vertices, [], faces)
    data.update()
    hair = bpy.data.objects.new("Hair_Black_FittedScalp", data)
    bpy.context.collection.objects.link(hair)
    hair.matrix_world = body.matrix_world.copy()
    hair.parent = armature
    for source_group in body.vertex_groups:
        hair.vertex_groups.new(name=source_group.name)
    for index, groups in enumerate(weights):
        for group_index, weight in groups:
            hair.vertex_groups[group_index].add([index], weight, "REPLACE")
    bm = bmesh.new()
    bm.from_mesh(hair.data)
    bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=0.00002)
    bm.normal_update()
    bm.to_mesh(hair.data)
    bm.free()
    hair.data.update()
    hair.data.materials.append(flat_material("Hair_NearBlack", "0d1014", 0.82, 0.00025, 240.0))
    for polygon in hair.data.polygons:
        polygon.use_smooth = True
    activate(hair)
    subdivision = hair.modifiers.new("ScalpSmoothing", "SUBSURF")
    subdivision.levels = 2
    subdivision.render_levels = 2
    bpy.ops.object.modifier_apply(modifier=subdivision.name)
    solidify = hair.modifiers.new("RealHairCapThickness", "SOLIDIFY")
    solidify.thickness = 0.0030
    solidify.offset = 0.0
    solidify.use_even_offset = True
    bpy.ops.object.modifier_apply(modifier=solidify.name)
    modifier = hair.modifiers.new("Armature", "ARMATURE")
    modifier.object = armature
    hair["construction"] = "closed thickened scalp; subdivision applied; original head weights retained"
    hair["source_scalp_faces"] = source_faces
    return hair, source_faces


def assign_shoe_materials(shoes):
    materials = [
        flat_material("Shoe_RubberSole", "15181b", 0.92, 0.00035, 210.0),
        flat_material("Shoe_ToeRubber", "272b2e", 0.88, 0.00030, 190.0),
        flat_material("Shoe_HeelRubber", "34383b", 0.86, 0.00030, 190.0),
        flat_material("Shoe_UpperFabric", "35586b", 0.76, 0.00045, 240.0),
    ]
    shoes.data.materials.clear()
    for material in materials:
        shoes.data.materials.append(material)
    shoes.data.update()
    min_y = min(vertex.co.y for vertex in shoes.data.vertices)
    max_y = max(vertex.co.y for vertex in shoes.data.vertices)
    min_z = min(vertex.co.z for vertex in shoes.data.vertices)
    max_z = max(vertex.co.z for vertex in shoes.data.vertices)
    depth = max_y - min_y
    height = max_z - min_z
    counts = [0, 0, 0, 0]
    for polygon in shoes.data.polygons:
        center = polygon.center
        normal = polygon.normal
        y = (center.y - min_y) / depth
        z = (center.z - min_z) / height
        if normal.z < -0.30 or center.z < min_z + 0.012:
            material_index = 0
        elif y < 0.38 and (normal.y < 0.35 or z < 0.64):
            material_index = 1
        elif y > 0.77 and (normal.y > -0.20 or z < 0.60):
            material_index = 2
        else:
            material_index = 3
        polygon.material_index = material_index
        polygon.use_smooth = True
        counts[material_index] += 1
    if not all(counts):
        raise RuntimeError(f"Shoe material region is empty: {counts}")
    return {
        "method": "per-face rest position and normal; sole/downward faces, anterior toe, posterior heel, remaining upper",
        "materials": [material.name for material in materials],
        "face_counts": dict(zip([material.name for material in materials], counts)),
    }


def rigid_mesh_object(name, vertices, faces, materials, armature, material_indices=None):
    data = bpy.data.meshes.new(f"{name}_Mesh")
    data.from_pydata(vertices, [], faces)
    data.update()
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    obj.parent = armature
    for material in materials:
        data.materials.append(material)
    for index, polygon in enumerate(data.polygons):
        polygon.use_smooth = True
        if material_indices:
            polygon.material_index = material_indices[index]
    group = obj.vertex_groups.new(name="pelvis")
    group.add(list(range(len(vertices))), 1.0, "REPLACE")
    modifier = obj.modifiers.new("Armature", "ARMATURE")
    modifier.object = armature
    obj["binding"] = "rigid_pelvis_weight_1"
    return obj


def make_chalk_bag_and_belt(body, clothes, armature):
    pelvis_z = armature.data.bones["pelvis"].head_local.z
    bag_fabric = flat_material("ChalkBag_FabricTeal", "24545a", 0.88, 0.00055, 180.0)
    bag_rim = flat_material("ChalkBag_RimDark", "202a2d", 0.84)
    bag_inner = flat_material("ChalkBag_ChalkInterior", "c7c5b9", 0.96, 0.00070, 220.0)
    nearby_rear = [
        vertex.co.y for vertex in body.data.vertices
        if abs(vertex.co.z - (pelvis_z - 0.045)) < 0.10
    ]
    rear_y = max(nearby_rear)
    center = Vector((0.035, rear_y + 0.043, pelvis_z - 0.045))
    profile = [
        (0.040, 0.029, -0.075),
        (0.057, 0.041, -0.064),
        (0.066, 0.047, -0.015),
        (0.063, 0.044, 0.067),
        (0.067, 0.048, 0.076),
        (0.056, 0.037, 0.076),
        (0.055, 0.036, 0.064),
        (0.034, 0.022, -0.054),
    ]
    segments = 48
    vertices = []
    for radius_x, radius_y, z in profile:
        for index in range(segments):
            angle = 2 * math.pi * index / segments
            vertices.append(center + Vector((radius_x * math.cos(angle), radius_y * math.sin(angle), z)))
    faces = []
    material_indices = []
    for ring in range(len(profile) - 1):
        for index in range(segments):
            next_index = (index + 1) % segments
            faces.append((ring * segments + index, ring * segments + next_index,
                          (ring + 1) * segments + next_index, (ring + 1) * segments + index))
            material_indices.append(2 if ring >= 5 else 1 if ring >= 3 else 0)
    faces.append(tuple(reversed(range(segments))))
    material_indices.append(0)
    faces.append(tuple((len(profile) - 1) * segments + index for index in range(segments)))
    material_indices.append(2)
    bag = rigid_mesh_object("ChalkBag", vertices, faces, [bag_fabric, bag_rim, bag_inner], armature, material_indices)

    belt_material = flat_material("ChalkBelt_Webbing", "252c30", 0.90, 0.00035, 260.0)
    belt_z = pelvis_z + 0.025
    waist_vertices = [
        obj.matrix_world @ vertex.co for obj in (body, *clothes)
        for vertex in obj.data.vertices
        if abs((obj.matrix_world @ vertex.co).z - belt_z) < 0.045
        and abs((obj.matrix_world @ vertex.co).x) < 0.23
    ]
    radius_x = max(abs(vertex.x) for vertex in waist_vertices) + 0.012
    min_y = min(vertex.y for vertex in waist_vertices) - 0.012
    max_y = max(vertex.y for vertex in waist_vertices) + 0.012
    center_y = (min_y + max_y) / 2
    radius_y = (max_y - min_y) / 2
    vertices = []
    for index in range(segments):
        angle = 2 * math.pi * index / segments
        direction = Vector((math.cos(angle), math.sin(angle), 0))
        for radial, z_offset in ((-0.003, -0.014), (0.003, -0.014), (0.003, 0.014), (-0.003, 0.014)):
            vertices.append(Vector((
                (radius_x + radial) * direction.x,
                center_y + (radius_y + radial) * direction.y,
                belt_z + z_offset,
            )))
    faces = []
    for index in range(segments):
        next_index = (index + 1) % segments
        for edge in range(4):
            faces.append((index * 4 + edge, next_index * 4 + edge,
                          next_index * 4 + (edge + 1) % 4, index * 4 + (edge + 1) % 4))
    belt = rigid_mesh_object("ChalkBelt", vertices, faces, [belt_material], armature)
    return [bag, belt], {
        "bag": "closed thick-walled open vessel with inner chalk surface, bottom and raised drawcord rim",
        "belt": "closed elliptical webbing volume fitted around clothed waist",
        "binding": "all vertices pelvis=1.0 on the existing armature; no new armature",
    }


def export_joint_sidecar(armature, path):
    if armature.parent is not None or abs(armature.rotation_euler.z) > 1e-8:
        raise RuntimeError("Joint sidecar must be exported before ClimberBackRoot rotation")
    bones = {
        bone.name: [round(value, 8) for value in blender_joint_to_gltf(bone.matrix_local.translation)]
        for bone in armature.data.bones
    }
    document = {"version": 1, "rig": "game_engine", "bones": bones}
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return document


def render_previews(out_dir, armature):
    scene = bpy.context.scene
    bpy.ops.object.camera_add(location=(0, -4.2, 1.18))
    camera = bpy.context.object
    camera.name = "ClimberPreviewCamera"
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = 1.92
    scene.camera = camera
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "MATERIAL"
    scene.display.shading.show_cavity = True
    scene.display.shading.show_object_outline = False
    scene.render.resolution_x = 640
    scene.render.resolution_y = 800
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    if scene.world is None:
        scene.world = bpy.data.worlds.new("ClimberPreviewWorld")
    scene.world.color = (0.04, 0.04, 0.04)
    views = {
        "climber_back_preview.png": (0.0, -4.2, 1.18),
        "climber_three_quarter_preview.png": (2.8, -4.0, 1.38),
    }
    for filename, location in views.items():
        camera.location = location
        camera.rotation_euler = (Vector((0, 0, 0.84)) - camera.location).to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = str(out_dir / filename)
        bpy.ops.render.render(write_still=True)
    camera.location = views["climber_back_preview.png"]
    camera.rotation_euler = (Vector((0, 0, 0.84)) - camera.location).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = str(out_dir / "climber_back_preview.png")
    bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / "climber.blend"))


def read_glb_json(path):
    data = path.read_bytes()
    if data[:4] != b"glTF":
        raise RuntimeError("Not a GLB file")
    declared_length = struct.unpack_from("<I", data, 8)[0]
    if declared_length != len(data):
        raise RuntimeError("GLB declared length differs from file length")
    json_length, chunk_type = struct.unpack_from("<II", data, 12)
    if chunk_type != 0x4E4F534A:
        raise RuntimeError("GLB first chunk is not JSON")
    return json.loads(data[20:20 + json_length].decode("utf-8"))


def verify_export(glb_path, sidecar_path, expected_bone_names, expected_mesh_names):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb_path))
    armatures = [obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE"]
    meshes = [
        obj for obj in bpy.context.scene.objects
        if obj.type == "MESH" and obj.get("asset_role") == "climber_clean_baked"
    ]
    if len(armatures) != 1:
        raise RuntimeError(f"Round-trip armature count is {len(armatures)}")
    armature = armatures[0]
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    errors = {}
    for name, expected in sidecar["bones"].items():
        actual = blender_joint_to_gltf(armature.data.bones[name].matrix_local.translation)
        errors[name] = max(abs(actual[axis] - expected[axis]) for axis in range(3))
    body = bpy.data.objects.get("Body")
    if body is None:
        raise RuntimeError("Round-trip Body mesh missing")
    body_min, body_max = mesh_z_extent(body)
    visible_min, visible_max = all_mesh_z_extent(meshes)
    metrics = arm_chain_metrics(armature)
    document = read_glb_json(glb_path)
    glb_morphs = sum(
        len(primitive.get("targets", []))
        for mesh in document.get("meshes", []) for primitive in mesh.get("primitives", [])
    )
    root = bpy.data.objects.get("ClimberBackRoot")
    forward = root.matrix_world.to_quaternion() @ Vector((0, -1, 0)) if root else Vector((0, 0, 0))
    attachments = {}
    for name in ("ChalkBag", "ChalkBelt"):
        obj = bpy.data.objects.get(name)
        rigid = bool(obj and obj.vertex_groups.get("pelvis"))
        if rigid:
            group_index = obj.vertex_groups["pelvis"].index
            rigid = all(
                any(membership.group == group_index and abs(membership.weight - 1.0) < 1e-6 for membership in vertex.groups)
                for vertex in obj.data.vertices
            )
        same_rig = bool(obj and any(modifier.type == "ARMATURE" and modifier.object == armature for modifier in obj.modifiers))
        attachments[name] = {"rigid_pelvis": rigid, "same_armature": same_rig}
    result = {
        "armature_count": len(armatures),
        "bone_count": len(armature.data.bones),
        "bone_names_match": set(armature.data.bones.keys()) == set(expected_bone_names),
        "mesh_count": len(meshes),
        "mesh_names_match": set(obj.name for obj in meshes) == set(expected_mesh_names),
        "meshes": [obj.name for obj in meshes],
        "glb_mesh_count": len(document.get("meshes", [])),
        "blender_remaining_shape_keys": sum(len(obj.data.shape_keys.key_blocks) if obj.data.shape_keys else 0 for obj in meshes),
        "glb_morph_target_primitives": glb_morphs,
        "glb_skin_count": len(document.get("skins", [])),
        "glb_skin_joint_counts": [len(skin.get("joints", [])) for skin in document.get("skins", [])],
        "body_standing_height_m": body_max - body_min,
        "visible_mesh_height_m": visible_max - visible_min,
        "arm_span_chain_estimate_m": metrics["arm_span_m"],
        "arm_chain": metrics,
        "sidecar_space": "Y-up meters from unrotated armature matrix_local; ClimberBackRoot excluded",
        "sidecar_max_joint_error_m": max(errors.values()),
        "materials_by_mesh": {obj.name: [material.name for material in obj.data.materials] for obj in meshes},
        "climber_back_root_present": root is not None,
        "forward_vector_after_back_root_blender": list(forward),
        "attachments": attachments,
    }
    result["checks"] = {
        "one_armature": result["armature_count"] == 1,
        "53_bones": result["bone_count"] == EXPECTED_BONES and result["bone_names_match"],
        "one_glb_skin_53_joints": result["glb_skin_count"] == 1 and result["glb_skin_joint_counts"] == [EXPECTED_BONES],
        "expected_meshes_only": result["mesh_names_match"] and result["mesh_count"] == result["glb_mesh_count"] == len(expected_mesh_names),
        "zero_morph": result["blender_remaining_shape_keys"] == 0 and glb_morphs == 0,
        "body_height": abs(result["body_standing_height_m"] - TARGET_BODY_HEIGHT_M) <= HEIGHT_TOLERANCE_M,
        "arm_span_chain": abs(result["arm_span_chain_estimate_m"] - TARGET_ARM_SPAN_M) <= ARM_SPAN_TOLERANCE_M,
        "sidecar_matches_glb": result["sidecar_max_joint_error_m"] <= 1e-6,
        "back_root": root is not None and (forward - Vector((0, 1, 0))).length < 1e-4,
        "rigid_attachments_same_rig": all(item["rigid_pelvis"] and item["same_armature"] for item in attachments.values()),
    }
    result["ok"] = all(result["checks"].values())
    if not result["ok"]:
        raise RuntimeError("Round-trip verification failed: " + json.dumps(result, ensure_ascii=False))
    return result


def main():
    options = args()
    options.out_dir.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.filepaths.save_version = 0
    sources = ["base_body.glb", "hair_short02.glb", "clothing_tshirt.glb", "clothing_shorts.glb", "clothing_shoes.glb"]
    imported = {}
    for filename in sources:
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(options.input_dir / filename))
        imported[filename] = set(bpy.data.objects) - before
    for obj in list(imported["hair_short02.glb"]):
        bpy.data.objects.remove(obj, do_unlink=True)
    for obj in list(imported["base_body.glb"]):
        if obj.type == "MESH" and obj.name != "Body":
            bpy.data.objects.remove(obj, do_unlink=True)
    for obj in list(bpy.context.scene.objects):
        if obj.type == "MESH" and obj.name.startswith("Icosphere"):
            bpy.data.objects.remove(obj, do_unlink=True)
    armatures = [obj for obj in bpy.data.objects if obj.type == "ARMATURE"]
    armature = next((obj for obj in armatures if obj.name == "Armature"), armatures[0])
    keep_names = {"Body", "Cloth_tshirt", "Cloth_shorts", "Cloth_shoes"}
    morphs_baked = {}
    for obj in list(bpy.context.scene.objects):
        if obj.type != "MESH" or obj.name not in keep_names:
            continue
        morphs_baked[obj.name] = bake_male_shape(obj)
        obj.parent = armature
        obj.matrix_parent_inverse = Matrix.Identity(4)
        for modifier in obj.modifiers:
            if modifier.type == "ARMATURE":
                modifier.object = armature
    for obj in armatures:
        if obj != armature:
            bpy.data.objects.remove(obj, do_unlink=True)
    if len(armature.data.bones) != EXPECTED_BONES:
        raise RuntimeError(f"Expected {EXPECTED_BONES} bones")
    body = bpy.data.objects.get("Body")
    clothes = [bpy.data.objects[name] for name in ("Cloth_tshirt", "Cloth_shorts", "Cloth_shoes")]
    joint_source = json.loads((options.input_dir / "base_body.joints.json").read_text(encoding="utf-8"))
    bake_male_armature(armature, joint_source)
    main_meshes = [body, *clothes]
    male_body_height = mesh_z_extent(body)[1] - mesh_z_extent(body)[0]
    uniform_scale = TARGET_BODY_HEIGHT_M / male_body_height
    rescale_uniform(armature, main_meshes, uniform_scale)
    arm_calibration = calibrate_arm_span(armature, main_meshes)

    skin = flat_material("Skin_WarmEastAsianStyle", "d8a184", 0.72, 0.00022, 190.0)
    body.data.materials.clear()
    body.data.materials.append(skin)
    palette = {
        "Cloth_tshirt": ("Tshirt_ClimbingBlue", options.tshirt_color),
        "Cloth_shorts": ("Shorts_ClimbingKhaki", options.shorts_color),
    }
    for name, (material_name, color) in palette.items():
        obj = bpy.data.objects[name]
        obj.data.materials.clear()
        obj.data.materials.append(flat_material(material_name, color, 0.78, 0.00050, 230.0))
    shoe_detail = assign_shoe_materials(bpy.data.objects["Cloth_shoes"])
    hair, hair_source_faces = make_scalp_hair(body, armature)
    attachments, attachment_detail = make_chalk_bag_and_belt(body, clothes, armature)
    meshes = [body, *clothes, hair, *attachments]
    for obj in meshes:
        obj["asset_role"] = "climber_clean_baked"
        obj["units"] = "meters"
    sidecar_path = options.out_dir / "climber.joints.json"
    sidecar = export_joint_sidecar(armature, sidecar_path)
    armature.rotation_euler.z = 0
    back_root = bpy.data.objects.new("ClimberBackRoot", None)
    bpy.context.collection.objects.link(back_root)
    back_root.rotation_euler.z = math.pi
    armature.parent = back_root
    back_root["orientation"] = "back_facing_baked"
    armature["orientation"] = "back_facing_baked_by_parent"
    armature["user_parameters"] = "height_cm=165; arm_span_cm=162; weight_kg=60_recorded_only"
    bpy.context.view_layer.update()
    bpy.ops.object.select_all(action="DESELECT")
    back_root.select_set(True)
    armature.select_set(True)
    for obj in meshes:
        obj.select_set(True)
    blend_path = options.out_dir / "climber.blend"
    glb_path = options.out_dir / "climber.glb"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
    bpy.ops.export_scene.gltf(
        filepath=str(glb_path), export_format="GLB", use_selection=True,
        export_animations=False, export_skins=True, export_morph=False,
        export_yup=True, export_apply=True, export_extras=True,
    )
    report = {
        "schema": "climbing_clean_avatar_v2",
        "source": "CharacterCreator/MakeHuman supplied CC0 asset records",
        "blender_version": bpy.app.version_string,
        "armatures": 1,
        "bones": len(armature.data.bones),
        "meshes": [obj.name for obj in meshes],
        "mesh_count": len(meshes),
        "shape_keys_baked_and_removed": morphs_baked,
        "remaining_shape_keys": sum(bool(obj.data.shape_keys) for obj in meshes),
        "hair": "thickened smooth fitted scalp with original head weights; near-black #0d1014",
        "hair_source_faces": hair_source_faces,
        "hair_export_faces": len(hair.data.polygons),
        "skin": "warm East Asian style #d8a184; procedural micro-bump; no external texture",
        "shoe_detail": shoe_detail,
        "attachments": attachment_detail,
        "orientation": "back facing via ClimberBackRoot; sidecar remains in unrotated armature space",
        "user_parameters": {"height_cm": 165, "arm_span_cm": 162, "weight_kg": 60},
        "calibration": {
            "units": "meters",
            "body_height_target_m": TARGET_BODY_HEIGHT_M,
            "body_height_tolerance_m": HEIGHT_TOLERANCE_M,
            "male_baked_body_height_before_scale_m": male_body_height,
            "uniform_scale_all_meshes_and_bones": uniform_scale,
            "nonuniform_global_stretch": False,
            "arm_span_target_m": TARGET_ARM_SPAN_M,
            "arm_span_tolerance_m": ARM_SPAN_TOLERANCE_M,
            "arm_span": arm_calibration,
            "weight_kg": {"value": 60, "status": "recorded_user_parameter_only", "mesh_mass_verified": False},
        },
        "sidecar": str(sidecar_path),
        "sidecar_joint_count": len(sidecar["bones"]),
        "blend": str(blend_path),
        "glb": str(glb_path),
        "previews": [str(options.out_dir / "climber_back_preview.png"), str(options.out_dir / "climber_three_quarter_preview.png")],
        "license_records": [str(options.input_dir / "LICENSE-NOTES.md"), str(options.input_dir / "asset_licenses.json")],
        "license_verified": False,
        "limitations": [
            "Arm span is an auditable skeleton-chain estimate from shoulder line through upper arm, forearm, wrist-to-middle-finger base and middle_01/middle_02, ending at the middle_03 distal joint; it excludes fingertip soft tissue and is not a T-pose mesh measurement.",
            "The 60 kg value is a recorded user parameter; neither body volume nor physical mass has been inferred from the mesh.",
            "Body standing height excludes hair, shoes and chalk-bag accessories; visible mesh height is reported separately after GLB round-trip.",
            "Procedural base colors and material regions export to GLB; Blender-only procedural bump nodes may not survive glTF shading exactly.",
            "CC0 provenance follows the supplied local records; upstream license pages were not independently re-fetched by this build.",
        ],
    }
    manifest_path = options.out_dir / "climber_manifest.json"
    manifest_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    render_previews(options.out_dir, armature)
    report["roundtrip_verification"] = verify_export(
        glb_path, sidecar_path, set(armature.data.bones.keys()), {obj.name for obj in meshes}
    )
    manifest_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "glb": str(glb_path),
        "blend": str(blend_path),
        "joints": str(sidecar_path),
        "manifest": str(manifest_path),
        "roundtrip": report["roundtrip_verification"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
