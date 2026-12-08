# -*- coding: utf-8 -*-
"""Build an auditable 2.5D/light-3D climbing scene from GRIP pixel holds.

The geometry functions are deliberately NumPy-free and directly testable.  This
module does not infer metric depth from a photograph: without explicit user
geometry every hold is projected onto the declared synthetic wall plane.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Any, Sequence

SCHEMA_VERSION = "climbing-scene-3d/v1"
DEFAULT_R = ((1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, -1.0))
DEFAULT_C = (0.0, 0.0, 5.0)
DEFAULT_POINT = (0.0, 0.0, 0.0)
DEFAULT_NORMAL = (0.0, 0.0, 1.0)
EPSILON = 1e-9
ROUTE_COLORS = {
    "red": "#d95545", "orange": "#d96d24", "yellow": "#e4bf45",
    "green": "#4f9c68", "blue": "#4c83b6", "purple": "#8a68a6",
    "cyan": "#42a7b5", "magenta": "#bd5d91", "pink": "#d87998",
    "white": "#d9d9d2", "black": "#343a40", "gray": "#858b8d",
    "grey": "#858b8d", "brown": "#8a6548",
}
HOLD_DEPTHS = {
    "foothold": 0.30, "jib": 0.24, "crimp": 0.32, "sloper": 0.52,
    "jug": 0.68, "pinch": 0.58, "rail": 0.55, "undercling": 0.58,
    "volume": 0.85, "handhold": 0.46,
}
LIMITATIONS = [
    "单张照片不能唯一恢复真实深度、遮挡面或背面；本场景只用于动作解说。",
    "synthetic_2p5d 的尺度和墙面几何是人工声明的相对几何，不是摄影测量结果。",
    "surface_fallback_requires_review 接触点只是墙面投影，正式交付前必须人工复核。",
    "MoGe 仅可作为粗模辅助；关键岩点仍需用 GRIP 原始像素和人工几何复核。",
    "自由环绕、真实局部几何和工程测量需要多视角摄影测量或实测升级。",
    "wall.tilt_deg 是人工声明的墙面倾角，不从单张照片自动推断。",
    "bbox_inferred 岩点类型只用于视觉塑形，不等于已识别真实抓握方式。",
]


def _wall_tilt(wall_input: dict[str, Any]) -> float:
    value = wall_input.get("tilt_deg", 0.0)
    tilt = _number(value, "wall.tilt_deg")
    if not -60.0 <= tilt <= 60.0:
        raise SceneContractError("wall.tilt_deg 必须在 [-60, 60] 度；正值为仰角，负值为正倾角")
    return tilt


def _hold_type(hold: dict[str, Any], limbs: list[str]) -> tuple[str, str]:
    explicit = hold.get("type") or hold.get("hold_type")
    if explicit is not None:
        if not isinstance(explicit, str) or explicit.lower() not in HOLD_DEPTHS:
            raise SceneContractError(
                f"岩点 {hold.get('id')!r} 的 type 必须是 {sorted(HOLD_DEPTHS)} 之一")
        return explicit.lower(), "explicit"
    shape = hold.get("shape")
    if isinstance(shape, str) and shape.lower() in HOLD_DEPTHS:
        return shape.lower(), "explicit_shape"
    bbox = hold.get("bbox")
    if (isinstance(bbox, Sequence) and not isinstance(bbox, (str, bytes))
            and len(bbox) == 4):
        values = [_number(v, "hold.bbox") for v in bbox]
        width, height = abs(values[2] - values[0]), abs(values[3] - values[1])
        if width > EPSILON and height / width >= 1.8:
            return "rail", "bbox_inferred"
    if limbs and all(limb in {"lf", "rf"} for limb in limbs):
        return "foothold", "contact_limb_inferred"
    return "handhold", "generic_default"


def _hold_color(hold: dict[str, Any], route: dict[str, Any]) -> str:
    value = hold.get("color_hex") or hold.get("color") or route.get("color")
    if isinstance(value, str) and value.startswith("#"):
        if len(value) != 7 or any(c not in "0123456789abcdefABCDEF" for c in value[1:]):
            raise SceneContractError(f"岩点 {hold.get('id')!r} 的 color_hex 必须是 #RRGGBB")
        return value.lower()
    return ROUTE_COLORS.get(str(value or "orange").lower(), "#ed9148")


class SceneContractError(ValueError):
    """An input cannot produce a truthful, finite scene."""


def _number(value: Any, name: str, *, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SceneContractError(f"{name} 必须是有限数值，收到 {value!r}")
    result = float(value)
    if not math.isfinite(result):
        raise SceneContractError(f"{name} 必须是有限数值，收到 {value!r}")
    if positive and result <= 0:
        raise SceneContractError(f"{name} 必须大于 0，收到 {result}")
    return result


def _vector(value: Any, name: str, length: int = 3) -> list[float]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)) or len(value) != length:
        raise SceneContractError(f"{name} 必须是长度为 {length} 的数值数组")
    return [_number(v, f"{name}[{i}]") for i, v in enumerate(value)]


def _normal(value: Any, name: str = "wall.normal") -> list[float]:
    result = _vector(value, name)
    length = math.sqrt(sum(v * v for v in result))
    if length <= EPSILON:
        raise SceneContractError(f"{name} 不能是零向量")
    return [v / length for v in result]


def _rotation(value: Any) -> list[list[float]]:
    if not isinstance(value, Sequence) or len(value) != 3:
        raise SceneContractError("R 必须是 3x3 世界到相机旋转矩阵")
    rows = [_vector(row, f"R[{i}]") for i, row in enumerate(value)]
    for i in range(3):
        for j in range(3):
            dot = sum(rows[i][k] * rows[j][k] for k in range(3))
            expected = 1.0 if i == j else 0.0
            if abs(dot - expected) > 1e-6:
                raise SceneContractError("R 必须是正交旋转矩阵（R·Rᵀ=I）")
    det = (
        rows[0][0] * (rows[1][1] * rows[2][2] - rows[1][2] * rows[2][1])
        - rows[0][1] * (rows[1][0] * rows[2][2] - rows[1][2] * rows[2][0])
        + rows[0][2] * (rows[1][0] * rows[2][1] - rows[1][1] * rows[2][0])
    )
    if abs(det - 1.0) > 1e-6:
        raise SceneContractError("R 的行列式必须为 +1")
    return rows


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def _transpose_multiply(matrix: Sequence[Sequence[float]], vector: Sequence[float]) -> list[float]:
    return [sum(matrix[row][col] * vector[row] for row in range(3)) for col in range(3)]


def image_dimensions(image_size: Any) -> tuple[float, float]:
    """Accept GRIP's [width, height] or an explicit width/height object."""
    if isinstance(image_size, dict):
        raw = [image_size.get("width"), image_size.get("height")]
    else:
        raw = _vector(image_size, "route.image_size", 2)
    return (_number(raw[0], "image width", positive=True),
            _number(raw[1], "image height", positive=True))


def camera_parameters(camera: dict[str, Any], image_size: Any) -> dict[str, Any]:
    """Normalize intrinsics and the optional world-to-camera R / camera centre C.

    Missing intrinsics use fx=fy=image_width, cx=width/2, cy=height/2.  The
    default R maps the Three.js-style world (Y up, Z toward viewer) into an
    OpenCV camera (Y down, Z forward); C defaults to (0,0,5).
    """
    width, height = image_dimensions(image_size)
    intrinsics = camera.get("intrinsics", camera)
    if not isinstance(intrinsics, dict):
        raise SceneContractError("camera.intrinsics 必须是对象")
    extrinsics = camera.get("extrinsics", {})
    if not isinstance(extrinsics, dict):
        raise SceneContractError("camera.extrinsics 必须是对象")
    fx = _number(intrinsics.get("fx", width), "fx", positive=True)
    fy = _number(intrinsics.get("fy", width), "fy", positive=True)
    cx = _number(intrinsics.get("cx", width / 2), "cx")
    cy = _number(intrinsics.get("cy", height / 2), "cy")
    r_value = camera.get("R_world_to_camera", camera.get("R"))
    if r_value is None:
        r_value = extrinsics.get("R_world_to_camera", extrinsics.get("R", DEFAULT_R))
    c_value = camera.get("camera_center_world", camera.get("C"))
    if c_value is None:
        c_value = extrinsics.get("camera_center_world", extrinsics.get("C", DEFAULT_C))
    return {
        "intrinsics": {"fx": fx, "fy": fy, "cx": cx, "cy": cy},
        "R_world_to_camera": _rotation(r_value),
        "camera_center_world": _vector(c_value, "C"),
    }


def pixel_ray(
    pixel: Sequence[float],
    intrinsics: dict[str, Any],
    R: Sequence[Sequence[float]] | None = None,
    C: Sequence[float] | None = None,
) -> tuple[list[float], list[float]]:
    """Return (world_origin, unit_world_direction) for pixel (u,v).

    R is world-to-camera and C is the camera centre in world coordinates, so
    the world direction is Rᵀ * [(u-cx)/fx, (v-cy)/fy, 1].
    """
    u, v = _vector(pixel, "source_pixel", 2)
    for key in ("fx", "fy", "cx", "cy"):
        if key not in intrinsics:
            raise SceneContractError(f"intrinsics 缺少 {key}")
    fx = _number(intrinsics["fx"], "fx", positive=True)
    fy = _number(intrinsics["fy"], "fy", positive=True)
    cx = _number(intrinsics["cx"], "cx")
    cy = _number(intrinsics["cy"], "cy")
    rotation = _rotation(R if R is not None else DEFAULT_R)
    origin = _vector(C if C is not None else DEFAULT_C, "C")
    direction = _transpose_multiply(rotation, [(u - cx) / fx, (v - cy) / fy, 1.0])
    length = math.sqrt(_dot(direction, direction))
    if not math.isfinite(length) or length <= EPSILON:
        raise SceneContractError("像素射线长度无效")
    return origin, [v / length for v in direction]


def _intersection_with_t(
    origin: Sequence[float], direction: Sequence[float],
    plane_point: Sequence[float], plane_normal: Sequence[float],
) -> tuple[list[float], float]:
    o = _vector(origin, "ray.origin")
    d = _vector(direction, "ray.direction")
    p = _vector(plane_point, "wall.point")
    n = _normal(plane_normal)
    d_len = math.sqrt(_dot(d, d))
    if d_len <= EPSILON:
        raise SceneContractError("射线方向不能是零向量")
    denominator = _dot(d, n)
    if abs(denominator) <= EPSILON * d_len:
        raise SceneContractError("像素射线与岩壁平面平行，无法求交")
    t = _dot([p[i] - o[i] for i in range(3)], n) / denominator
    if not math.isfinite(t):
        raise SceneContractError("射线与平面的交点不是有限数")
    if t <= EPSILON:
        raise SceneContractError("岩壁交点位于相机后方或相机原点，请检查 R/C 与墙面")
    point = [o[i] + t * d[i] for i in range(3)]
    if not all(math.isfinite(v) for v in point):
        raise SceneContractError("岩壁交点包含 NaN/Infinity")
    return point, t


def intersect_ray_plane(
    origin: Sequence[float], direction: Sequence[float],
    plane_point: Sequence[float] = DEFAULT_POINT,
    plane_normal: Sequence[float] = DEFAULT_NORMAL,
) -> list[float]:
    """Intersect a ray and plane; parallel or behind-camera hits fail hard."""
    return _intersection_with_t(origin, direction, plane_point, plane_normal)[0]


def pixel_to_world(
    pixel: Sequence[float], camera: dict[str, Any], image_size: Any,
    plane_point: Sequence[float] = DEFAULT_POINT,
    plane_normal: Sequence[float] = DEFAULT_NORMAL,
) -> list[float]:
    params = camera_parameters(camera, image_size)
    origin, direction = pixel_ray(
        pixel, params["intrinsics"], params["R_world_to_camera"],
        params["camera_center_world"])
    return intersect_ray_plane(origin, direction, plane_point, plane_normal)


def _source_pixel(hold: dict[str, Any]) -> list[float]:
    if "source_pixel" in hold:
        return _vector(hold["source_pixel"], "hold.source_pixel", 2)
    if "pixel" in hold:
        return _vector(hold["pixel"], "hold.pixel", 2)
    if "x" in hold and "y" in hold:
        return [_number(hold["x"], "hold.x"), _number(hold["y"], "hold.y")]
    raise SceneContractError(f"岩点 {hold.get('id')!r} 缺少 source_pixel 或 x/y")


def _limbs(hold: dict[str, Any]) -> list[str]:
    raw = hold.get("limbs")
    if raw is None and hold.get("limb") is not None:
        raw = [hold["limb"]]
    if raw is None:
        return []
    if not isinstance(raw, list) or any(not isinstance(v, str) or not v for v in raw):
        raise SceneContractError(f"岩点 {hold.get('id')!r} 的 limbs 必须是非空字符串数组")
    return list(dict.fromkeys(raw))


def _hold_world(
    hold: dict[str, Any], normalized_camera: dict[str, Any], image_size: Any,
    plane_point: Sequence[float], plane_normal: Sequence[float],
    route: dict[str, Any],
) -> dict[str, Any]:
    pixel = _source_pixel(hold)
    origin, direction = pixel_ray(
        pixel, normalized_camera["intrinsics"],
        normalized_camera["R_world_to_camera"], normalized_camera["camera_center_world"])
    position = intersect_ray_plane(origin, direction, plane_point, plane_normal)
    radius_px = _number(hold.get("r", hold.get("radius_px", 20.0)),
                        f"hold[{hold.get('id')}].radius_px", positive=True)
    # Project two neighbouring pixels instead of assuming a metric depth scale.
    radius_samples = []
    for offset in ((radius_px, 0.0), (0.0, radius_px)):
        o, d = pixel_ray([pixel[0] + offset[0], pixel[1] + offset[1]],
                         normalized_camera["intrinsics"],
                         normalized_camera["R_world_to_camera"],
                         normalized_camera["camera_center_world"])
        q = intersect_ray_plane(o, d, plane_point, plane_normal)
        radius_samples.append(math.sqrt(sum((q[i] - position[i]) ** 2 for i in range(3))))
    radius = sum(radius_samples) / 2

    if "contact_pixel" in hold:
        contact = pixel_to_world(hold["contact_pixel"], {
            "intrinsics": normalized_camera["intrinsics"],
            "R_world_to_camera": normalized_camera["R_world_to_camera"],
            "camera_center_world": normalized_camera["camera_center_world"],
        }, image_size, plane_point, plane_normal)
        contact_source = "explicit_pixel"
    elif isinstance(hold.get("contact_point"), Sequence) and len(hold["contact_point"]) == 2:
        contact = pixel_to_world(hold["contact_point"], {
            "intrinsics": normalized_camera["intrinsics"],
            "R_world_to_camera": normalized_camera["R_world_to_camera"],
            "camera_center_world": normalized_camera["camera_center_world"],
        }, image_size, plane_point, plane_normal)
        contact_source = "explicit_pixel"
    elif "contact_point" in hold:
        contact = _vector(hold["contact_point"], "hold.contact_point")
        contact_source = "explicit_world"
    else:
        offset = _number(hold.get("contact_offset_m", 0.0), "hold.contact_offset_m")
        contact = [position[i] + plane_normal[i] * offset for i in range(3)]
        contact_source = "surface_fallback_requires_review"

    reviewed = hold.get("contact_point_reviewed",
                        contact_source != "surface_fallback_requires_review")
    if not isinstance(reviewed, bool):
        raise SceneContractError("hold.contact_point_reviewed 必须是 JSON 布尔值")
    limbs = _limbs(hold)
    hold_type, type_source = _hold_type(hold, limbs)
    depth_ratio = _number(hold.get("depth_ratio", HOLD_DEPTHS[hold_type]),
                          f"hold[{hold.get('id')}].depth_ratio", positive=True)
    if depth_ratio > 1.5:
        raise SceneContractError("hold.depth_ratio 不应超过 1.5，避免岩点凸出比例失真")
    depth = radius * depth_ratio
    surface_contact = [contact[i] + plane_normal[i] * depth for i in range(3)]
    result: dict[str, Any] = {
        "id": hold.get("id"),
        "source_pixel": pixel,
        "world_position": position,
        "normal": list(plane_normal),
        "contact_point": contact,
        "contact_point_source": contact_source,
        "contact_point_reviewed": reviewed,
        "surface_contact_point": surface_contact,
        "surface_normal": list(plane_normal),
        "radius": radius,
        "depth": depth,
        "depth_ratio": depth_ratio,
        "type": hold_type,
        "type_source": type_source,
        "color_hex": _hold_color(hold, route),
        "source_radius_px": radius_px,
        "limbs": limbs,
    }
    if result["id"] is None or isinstance(result["id"], (dict, list)):
        raise SceneContractError("每个岩点都需要标量 id")
    for key in ("color", "shape", "route_order", "status"):
        if key in hold:
            result[key] = copy.deepcopy(hold[key])
    return result


def _resolve_evidence(camera: dict[str, Any], base: Path | None) -> list[dict[str, str]]:
    evidence: list[dict[str, str]] = []
    for key in ("fspy_file", "blender_file"):
        value = camera.get(key)
        if not value:
            continue
        if not isinstance(value, str):
            raise SceneContractError(f"camera.{key} 必须是文件路径")
        path = Path(value).expanduser()
        if not path.is_absolute() and base is not None:
            path = base / path
        if not path.is_file():
            raise SceneContractError(f"camera.mode=matched 但 {key} 不存在：{path}")
        evidence.append({"kind": key, "path": str(path.resolve()),
                         "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    return evidence


def _resolve_photo(wall_input: dict[str, Any], base: Path | None) -> dict[str, Any] | None:
    """Optional real-wall photo (an empty-wall frame) projected on the declared plane.

    It only supplies appearance: the geometry still comes from GRIP pixels and
    the declared pinhole camera. The path is resolved next to camera.json and
    hashed, so a final scene can be audited like every other input.
    """
    photo = wall_input.get("photo")
    if photo is None:
        return None
    if not isinstance(photo, dict) or not isinstance(photo.get("file"), str):
        raise SceneContractError("wall.photo 必须是含 file 路径的对象")
    path = Path(photo["file"]).expanduser()
    if not path.is_absolute() and base is not None:
        path = base / path
    if not path.is_file():
        raise SceneContractError(f"wall.photo.file 不存在：{path}")
    if path.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
        raise SceneContractError(f"wall.photo.file 必须是 jpg/png/webp 图片：{path}")
    return {"file": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "source_time": photo.get("source_time"), "note": photo.get("note"),
            "role": "appearance only; geometry from GRIP pixels + declared camera"}


def validate_final_scene(scene: dict[str, Any], asset_root: Path | None = None,
                         *, check_files: bool = True) -> None:
    """Gate final delivery: prebuilt GLB, verified licences and reviewed contacts."""
    if scene.get("delivery", {}).get("mode") != "final":
        raise SceneContractError("final 门禁失败：scene.delivery.mode 不是 final（禁止把 preview 当 final）")
    avatar = scene.get("avatar", {})
    if avatar.get("model_source") != "prebuilt_glb":
        raise SceneContractError("final 门禁失败：avatar.model_source 必须为 prebuilt_glb；procedural 仅限 preview")
    if avatar.get("license_verified") is not True:
        raise SceneContractError("final 门禁失败：请逐项核验人物、骨骼、服装、鞋、头发和纹理许可后设 license_verified=true")
    model_file = scene.get("assets", {}).get("character_glb") or avatar.get("model_file")
    if not isinstance(model_file, str) or not model_file.lower().endswith(".glb"):
        raise SceneContractError("final 门禁失败：character_glb 必须指向 .glb 文件")
    if check_files:
        path = Path(model_file).expanduser()
        if not path.is_absolute():
            path = (asset_root or Path.cwd()) / path
        if not path.is_file():
            raise SceneContractError(f"final 门禁失败：prebuilt character.glb 不存在：{path}")
    unreviewed = [
        hold.get("id") for route in scene.get("routes", [])
        for hold in route.get("holds", []) if not hold.get("contact_point_reviewed")
    ]
    if unreviewed:
        raise SceneContractError(f"final 门禁失败：以下岩点接触点未复核：{unreviewed}")


def normalize_route(route: dict[str, Any]) -> dict[str, Any]:
    """Accept the current climbing_holds_v1 contract without importing its producer."""
    if not isinstance(route, dict):
        raise SceneContractError("route 必须是 JSON 对象")
    if "image_size" in route:
        return route
    if "width" not in route or "height" not in route:
        raise SceneContractError("route 需要 image_size，或 climbing_holds_v1 的 width/height")
    normalized = copy.deepcopy(route)
    normalized["image_size"] = [route["width"], route["height"]]
    normalized.setdefault("candidate_holds", copy.deepcopy(route.get("holds", [])))
    return normalized


def build_scene(
    route: dict[str, Any], crux: dict[str, Any], camera: dict[str, Any],
    avatar: dict[str, Any], *, mode: str = "preview",
    camera_base: Path | None = None,
    provenance_paths: dict[str, Path] | None = None,
) -> dict[str, Any]:
    """Build scene.json data without reading a photograph or inventing depth."""
    route = normalize_route(route)
    if mode not in {"preview", "final"}:
        raise SceneContractError("mode 只能是 preview 或 final")
    for name, value in (("route", route), ("crux", crux), ("camera", camera), ("avatar", avatar)):
        if not isinstance(value, dict):
            raise SceneContractError(f"{name} 必须是 JSON 对象")
    if "image_size" not in route or not isinstance(route.get("holds"), list) or not route["holds"]:
        raise SceneContractError("route.json 必须包含 image_size 和非空 holds（来自 GRIP）")
    params = camera_parameters(camera, route["image_size"])
    wall_input = camera.get("wall", {})
    if not isinstance(wall_input, dict):
        raise SceneContractError("camera.wall 必须是对象")
    plane = wall_input.get("plane", wall_input)
    tilt = _wall_tilt(wall_input)
    tilt_radians = math.radians(tilt)
    point = _vector(plane.get("point", DEFAULT_POINT), "wall.point")
    default_normal = [0.0, -math.sin(tilt_radians), math.cos(tilt_radians)]
    normal = _normal(plane.get("normal", default_normal))
    camera_mode = camera.get("mode", "synthetic_2p5d")
    if camera_mode not in {"synthetic_2p5d", "matched"}:
        raise SceneContractError("camera.mode 只能是 synthetic_2p5d 或 matched")
    evidence = _resolve_evidence(camera, camera_base) if camera_mode == "matched" else []
    if camera_mode == "matched" and not evidence:
        raise SceneContractError("禁止伪造 fSpy/Blender 匹配：matched 必须提供存在的 fspy_file 或 blender_file")

    holds: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in route["holds"]:
        if not isinstance(raw, dict):
            raise SceneContractError("route.holds 的每一项必须是对象")
        hold = _hold_world(raw, params, route["image_size"], point, normal, route)
        key = str(hold["id"])
        if key in seen:
            raise SceneContractError(f"岩点 id 重复：{hold['id']!r}")
        seen.add(key)
        holds.append(hold)

    for key in ("height_cm", "arm_span_cm", "weight_kg"):
        _number(avatar.get(key), f"avatar.{key}", positive=True)
    if avatar.get("model_source", "prebuilt_glb") not in {"prebuilt_glb", "procedural"}:
        raise SceneContractError("avatar.model_source 只能是 prebuilt_glb 或 procedural")
    asset_input = camera.get("assets", {})
    if not isinstance(asset_input, dict):
        raise SceneContractError("camera.assets 必须是对象")
    assets = {
        "wall_glb": asset_input.get("wall_glb", "wall.glb"),
        "holds_glb": asset_input.get("holds_glb", "holds.glb"),
        "character_glb": avatar.get("model_file", "character.glb"),
    }
    for key, value in assets.items():
        if value is not None and not isinstance(value, str):
            raise SceneContractError(f"assets.{key} 必须是路径字符串或 null")

    additional_limitations = camera.get("additional_limitations", [])
    if not isinstance(additional_limitations, list) or any(
            not isinstance(item, str) for item in additional_limitations):
        raise SceneContractError("camera.additional_limitations 必须是字符串数组")
    route_id = route.get("id", route.get("route", route.get("color", "route")))
    scene: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "coordinate_system": {
            "world": "right-handed; +X image-right, +Y up, +Z toward viewer; lengths use declared scene units",
            "camera": "OpenCV optical coordinates: +X right, +Y down, +Z forward; R is world_to_camera; C is camera centre in world coordinates",
            "pixels": "zero-based source-image pixel centres (u,v); original GRIP pixels are never overwritten",
            "default_wall": "point=(0,0,0), normal=(0,0,1), i.e. Z=0",
        },
        "wall": {
            "kind": wall_input.get("kind", "plane"),
            "plane": {"point": point, "normal": normal},
            "tilt_deg": tilt,
            "tilt_semantics": "positive=overhang; negative=slab; human-declared, not inferred from the photograph",
            "front_surface": "wall-local Z=0; holds protrude along the outward normal",
            "panels": copy.deepcopy(wall_input.get("panels", [])),
            "volumes": copy.deepcopy(wall_input.get("volumes", [])),
            "photo": _resolve_photo(wall_input, camera_base),
            "editable_source": camera.get("blender_file"),
            "model_file": assets["wall_glb"],
        },
        "camera": {
            **copy.deepcopy(camera), **params,
            "mode": camera_mode,
            "image_size": copy.deepcopy(route["image_size"]),
            "match_evidence": evidence,
            "depth_status": "declared_plane_intersection_not_measured_depth",
        },
        "routes": [{
            "id": route_id,
            "name": route.get("name", str(route_id)),
            "color": route.get("color"),
            "holds": holds,
            "candidate_holds": copy.deepcopy(route.get("candidate_holds", [])),
        }],
        "crux": copy.deepcopy(crux),
        "avatar": copy.deepcopy(avatar),
        "assets": assets,
        "delivery": {
            "mode": mode,
            "procedural_character_allowed": mode == "preview",
            "requires_prebuilt_glb": mode == "final",
            "requires_enriched_narration": mode == "final",
        },
        "provenance": {
            "generator": "climbing-explain-render/scripts/build_scene.py",
            "route_geometry_source": "GRIP source pixels + declared pinhole camera + wall plane",
            "inputs": {},
            "camera_match_evidence": evidence,
            "avatar_asset_pack": copy.deepcopy(avatar.get("asset_pack", {})),
        },
        "limitations": list(dict.fromkeys(LIMITATIONS + additional_limitations)),
    }
    if provenance_paths:
        for name, raw_path in provenance_paths.items():
            path = Path(raw_path).resolve()
            scene["provenance"]["inputs"][name] = {
                "path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    if mode == "final":
        validate_final_scene(scene, check_files=False)
    return scene


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"),
                           parse_constant=lambda token: (_ for _ in ()).throw(
                               SceneContractError(f"JSON 含非法非有限数 {token}: {path}")))
    except (OSError, json.JSONDecodeError) as exc:
        raise SceneContractError(f"无法读取 JSON {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise SceneContractError(f"{path} 顶层必须是 JSON 对象")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GRIP 像素 → 针孔射线 → 墙面交点 → scene.json")
    parser.add_argument("--route", required=True, type=Path, help="第一技能 route.json")
    parser.add_argument("--crux", required=True, type=Path, help="第一技能 crux.json")
    parser.add_argument("--camera", required=True, type=Path, help="合成或人工匹配 camera.json")
    parser.add_argument("--avatar", required=True, type=Path, help="人物参数与 GLB 清单")
    parser.add_argument("--out", required=True, type=Path, help="输出 scene.json")
    parser.add_argument("--mode", choices=("preview", "final"), default="preview")
    args = parser.parse_args(argv)
    try:
        paths = {"route": args.route, "crux": args.crux,
                 "camera": args.camera, "avatar": args.avatar}
        values = {name: _read_json(path) for name, path in paths.items()}
        scene = build_scene(values["route"], values["crux"], values["camera"],
                            values["avatar"], mode=args.mode,
                            camera_base=args.camera.resolve().parent,
                            provenance_paths=paths)
        if args.mode == "final":
            validate_final_scene(scene, args.out.resolve().parent, check_files=True)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(scene, ensure_ascii=False, indent=2,
                                       allow_nan=False) + "\n", encoding="utf-8")
    except (OSError, SceneContractError) as exc:
        print(f"scene 构建失败：{exc}", file=sys.stderr)
        return 2
    count = sum(len(item["holds"]) for item in scene["routes"])
    print(f"scene: {args.out.resolve()} · mode={args.mode} · camera={scene['camera']['mode']} · holds={count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
