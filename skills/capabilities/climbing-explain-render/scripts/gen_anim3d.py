# -*- coding: utf-8 -*-
"""Build a generic, offline Three.js crux explainer from an existing data.js.

The upstream gen_anim.py owns pose fitting, GRIP contact evidence, audio-anchored
 timings and narration cues.  This wrapper deliberately does not recalculate any
of them: it copies that data and its metadata, injects only short structural UI
labels, and renders the reusable anim3d_template.html.

Usage:
  python gen_anim3d.py --data <existing/data.js> --out-dir <new-animation-dir>

Output: index.html, data.js, three.min.js, gsap.min.js and, when present in the
source directory, narration_track.wav, meta.json and narration.json.  The copied
meta/narration files keep absolute cue WAV paths intact for mux_narration.py and
subsequent JianYing native-caption assembly; this script never edits JianYing.
"""

from __future__ import annotations

import argparse
import copy
from html import escape
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
from typing import Any


HERE = Path(__file__).resolve().parent
ASSETS = HERE.parent / "assets"
TEMPLATE = ASSETS / "anim3d_template.html"
GLB_RUNTIME = ASSETS / "glb_runtime.js"
SCENE_VISUALS = ASSETS / "scene_visuals.js"
THREE_R160 = ASSETS / "three-r160"
CHARACTER_ASSETS = (Path(os.environ["CLIMBING_CHARACTER_ASSETS"])
                    if os.environ.get("CLIMBING_CHARACTER_ASSETS") else None)
ATTACHMENT_FILES = (("hair", "hair_short02.glb"), ("tshirt", "clothing_tshirt.glb"),
                    ("shorts", "clothing_shorts.glb"), ("shoes", "clothing_shoes.glb"))
FPS = 30
LIMBS = ("lh", "rh", "lf", "rf")


def load_data_js(path: Path) -> dict[str, Any]:
    """Parse the assignment without executing JavaScript or accepting code."""
    text = path.read_text(encoding="utf-8-sig").lstrip()
    match = re.match(r"(?:window\.)?__ANIM_DATA\s*=", text)
    if not match:
        raise ValueError(f"{path} must start with window.__ANIM_DATA = <JSON>")
    payload = text[match.end():].lstrip()
    try:
        data, _end = json.JSONDecoder().raw_decode(payload)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("window.__ANIM_DATA must contain a JSON object")
    validate_data(data)
    return data


def validate_data(data: dict[str, Any]) -> None:
    """Fail early on malformed input; preserve all valid upstream fields as-is."""
    meta = data.get("meta")
    timings = data.get("timings")
    frames = data.get("frames")
    stage = data.get("stage")
    if not isinstance(meta, dict):
        raise ValueError("data.meta must be an object")
    if not isinstance(timings, dict):
        raise ValueError("data.timings must be an object")
    if not isinstance(frames, list) or not frames:
        raise ValueError("data.frames must be a non-empty array")
    if not isinstance(stage, dict) or any(k not in stage for k in ("x0", "y0", "x1", "y1")):
        raise ValueError("data.stage requires x0/y0/x1/y1")
    duration = float(timings.get("dur", 0))
    if not 0 < duration <= 3600:
        raise ValueError("timings.dur must be in (0, 3600] seconds")
    for key in ("intro", "dA", "hold", "dB", "outro"):
        if key in timings and float(timings[key]) < 0:
            raise ValueError(f"timings.{key} cannot be negative")
    for index, frame in enumerate(frames):
        if not isinstance(frame, dict) or not isinstance(frame.get("k"), list):
            raise ValueError(f"frames[{index}] requires a k array")
        if frame["k"] and len(frame["k"]) < 17:
            raise ValueError(f"frames[{index}].k needs 17 COCO keypoints")
        contacts = frame.get("c", [])
        if not isinstance(contacts, list) or any(c not in LIMBS for c in contacts):
            raise ValueError(f"frames[{index}].c must contain only lh/rh/lf/rf")
        holds_for_frame = frame.get("h")
        if holds_for_frame is not None and not isinstance(holds_for_frame, dict):
            raise ValueError(f"frames[{index}].h must be an object when present")
    if not isinstance(data.get("holds", []), list):
        raise ValueError("data.holds must be an array")
    if not isinstance(data.get("steps", []), list):
        raise ValueError("data.steps must be an array")
    if not isinstance(data.get("shots", []), list):
        raise ValueError("data.shots must be an array")


def number(value: Any, default: float = 0.0) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    if result != result or result in (float("inf"), float("-inf")):
        return default
    return result


def seconds(value: Any) -> str:
    """Frame-friendly, stable markup values; data.js itself remains untouched."""
    return f"{max(0.0, number(value)):.3f}".rstrip("0").rstrip(".")


def step_cards(steps: list[Any], duration: float) -> str:
    cards: list[str] = []
    for index, raw in enumerate(steps):
        if not isinstance(raw, dict):
            continue
        start = min(duration, max(0.0, number(raw.get("s"))))
        end = min(duration, max(start + 1 / FPS, number(raw.get("e"), start + 0.5)))
        if end <= start:
            continue
        title = str(raw.get("t") or f"动作要点 {index + 1}")
        cards.append(
            f'  <div id="step-{index + 1}" class="clip step-card" '
            f'data-start="{seconds(start)}" data-duration="{seconds(end - start)}" '
            f'data-track-index="5">\n'
            f'    <div class="inner panel"><div class="step-no">{index + 1:02d}</div>'
            f'<div class="step-title">{escape(title)}</div></div>\n  </div>'
        )
    return "\n".join(cards)


def citation_text(meta: dict[str, Any]) -> str:
    citation = str(meta.get("citation") or "通用生物力学")
    page = meta.get("page")
    if page is None or str(page).strip() == "":
        return citation
    page_text = str(page).strip()
    if re.fullmatch(r"\d+(?:\s*[-–—]\s*\d+)?", page_text):
        page_text = f"第 {page_text} 页"
    return f"{citation} · {page_text}"


def copy_if_present(source: Path, destination: Path) -> bool:
    if not source.is_file():
        return False
    if source.resolve() != destination.resolve():
        shutil.copy2(source, destination)
    return True


def _read_json_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"无法读取 JSON {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"JSON 必须是对象：{path}")
    return value


def _resolve_asset(raw: Any, base: Path) -> Path | None:
    if raw is None or not str(raw).strip():
        return None
    path = Path(str(raw)).expanduser()
    return path if path.is_absolute() else base / path


def _copy_required(source: Path | None, destination: Path, label: str) -> Path:
    if source is None or not source.is_file():
        raise ValueError(f"必需{label}不存在：{source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    copy_if_present(source, destination)
    return destination


def _avatar_parameters(scene: dict[str, Any]) -> dict[str, float]:
    avatar = scene.get("avatar") if isinstance(scene.get("avatar"), dict) else {}
    user = avatar.get("user") if isinstance(avatar.get("user"), dict) else {}
    return {
        "height_cm": number(avatar.get("height_cm", user.get("height_cm")), 165),
        "arm_span_cm": number(avatar.get("arm_span_cm", user.get("arm_span_cm")), 162),
        "weight_kg": number(avatar.get("weight_kg", user.get("weight_kg")), 60),
    }


def _avatar_anthropometry(scene_path: Path, scene: dict[str, Any]) -> dict[str, Any]:
    avatar = scene.get("avatar", {})
    blender = avatar.get("blender", {}) if isinstance(avatar.get("blender"), dict) else {}
    raw = blender.get("manifest")
    if not raw:
        return {}
    path = _resolve_asset(raw, scene_path.parent)
    if path is None or not path.is_file():
        return {}
    manifest = _read_json_object(path)
    return {"calibration": manifest.get("calibration", {}),
            "roundtrip_verification": manifest.get("roundtrip_verification", {})}


def stage_scene(scene_path: Path, out_dir: Path,
                character_assets: Path | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Stage a separable MakeHuman body, four attachments and their licence records.

    The input scene stays untouched. Absolute asset paths in a preview scene are
    resolved read-only, then copied into the portable Three.js output directory.
    """
    scene_path = scene_path.resolve()
    scene = _read_json_object(scene_path)
    staged = copy.deepcopy(scene)
    assets = staged.setdefault("assets", {})
    avatar = staged.setdefault("avatar", {})
    clean_single_rig = bool(avatar.get("clean_single_rig"))
    provenance = staged.setdefault("provenance", {})
    delivery = staged.setdefault("delivery", {})
    mode = str(delivery.get("mode") or "preview")
    source_dir = scene_path.parent
    pack_info = provenance.get("avatar_asset_pack") if isinstance(
        provenance.get("avatar_asset_pack"), dict) else {}
    default_pack = (character_assets or CHARACTER_ASSETS)
    default_pack = default_pack.resolve() if default_pack is not None else None

    body_source = _resolve_asset(
        assets.get("character_glb") or avatar.get("model_file") or
        (avatar.get("prebuilt_glb") or {}).get("path"), source_dir)
    if (body_source is None or not body_source.is_file()) and mode != "final" and default_pack is not None:
        fallback = default_pack / "base_body.glb"
        if fallback.is_file():
            print(f"提示：preview 使用已校验缓存基础人物：{fallback}")
            body_source = fallback
    body_relative = Path("scene_assets") / "character.glb"
    _copy_required(body_source, out_dir / body_relative, " MakeHuman base_body.glb")

    pack_root = _resolve_asset(pack_info.get("root"), source_dir) or default_pack
    if default_pack is not None and body_source and body_source.parent == default_pack:
        pack_root = default_pack
    joints_source = _resolve_asset(pack_info.get("base_body_joints"), source_dir)
    if joints_source is None and pack_root is not None:
        joints_source = pack_root / "base_body.joints.json"
    joints_relative = Path("scene_assets") / "character" / "base_body.joints.json"
    _copy_required(joints_source, out_dir / joints_relative, "米制关节 sidecar")
    joints_data = _read_json_object(out_dir / joints_relative)
    if not isinstance(joints_data.get("bones"), dict):
        raise ValueError(f"关节 sidecar 缺少 bones：{joints_source}")

    raw_attachments = assets.get("attachments")
    by_role = {str(item.get("role")): item for item in raw_attachments
               if isinstance(item, dict)} if isinstance(raw_attachments, list) else {}
    attachment_runtime = []
    staged_attachments = []
    for role, filename in ([] if clean_single_rig else ATTACHMENT_FILES):
        raw = by_role.get(role, {}).get("path")
        source = _resolve_asset(raw, source_dir)
        if source is None and pack_root is not None:
            source = pack_root / filename
        relative = Path("scene_assets") / "character" / filename
        _copy_required(source, out_dir / relative, f" {role} GLB")
        item = {"role": role, "path": relative.as_posix()}
        staged_attachments.append(item)
        attachment_runtime.append({"role": role, "url": relative.as_posix()})

    licence_sources = ([pack_root / "asset_licenses.json", pack_root / "LICENSE-NOTES.md"]
                       if pack_root is not None else [])
    explicit_licences = assets.get("license_files")
    if isinstance(explicit_licences, list) and explicit_licences:
        licence_sources = [_resolve_asset(item, source_dir) for item in explicit_licences]
    if not licence_sources:
        raise ValueError("缺少人物许可记录：请在 avatar.asset_pack.root 或 --character-assets / CLIMBING_CHARACTER_ASSETS 指向资产包")
    licence_files = []
    for source in licence_sources:
        if source is None:
            raise ValueError("许可清单含空路径")
        relative = Path("scene_assets") / "licenses" / source.name
        _copy_required(source, out_dir / relative, "角色许可记录")
        licence_files.append(relative.as_posix())

    for kind, key in (("wall", "wall_glb"), ("holds", "holds_glb")):
        source = _resolve_asset(assets.get(key), source_dir)
        if source is not None and source.is_file():
            relative = Path("scene_assets") / f"{kind}.glb"
            copy_if_present(source, out_dir / relative)
            assets[key] = relative.as_posix()
        elif source is not None:
            print(f"提示：可选 {kind} GLB 尚未提供，使用参数化几何：{source}")
            assets[key] = None

    # Real-wall photo (appearance only): staged next to the GLB assets so the
    # browser can map it onto the declared wall plane behind the GRIP holds.
    photo = staged.get("wall", {}).get("photo") if isinstance(staged.get("wall"), dict) else None
    assets["wall_photo"] = None
    if isinstance(photo, dict) and photo.get("file"):
        source = Path(str(photo["file"]))
        if source.is_file():
            relative = Path("scene_assets") / ("wall_photo" + source.suffix.lower())
            copy_if_present(source, out_dir / relative)
            assets["wall_photo"] = relative.as_posix()
            photo["staged"] = relative.as_posix()
        else:
            print(f"提示：wall.photo 不存在，使用参数化岩壁：{source}")

    assets["character_glb"] = body_relative.as_posix()
    assets["character_joints"] = joints_relative.as_posix()
    assets["attachments"] = staged_attachments
    assets["license_files"] = licence_files
    avatar["model_file"] = body_relative.as_posix()
    if isinstance(avatar.get("prebuilt_glb"), dict):
        avatar["prebuilt_glb"]["path"] = body_relative.as_posix()
    parameters = _avatar_parameters(staged)
    anthropometry = _avatar_anthropometry(scene_path, scene)
    roundtrip = anthropometry.get("roundtrip_verification", {})
    measured_height = number(roundtrip.get("body_standing_height_m"), 0)
    measured_span = number(roundtrip.get("arm_span_chain_estimate_m"), 0)
    height_matched = abs(measured_height - parameters["height_cm"] / 100) <= 0.003
    span_matched = abs(measured_span - parameters["arm_span_cm"] / 100) <= 0.01
    character_delivery = {
        **parameters,
        "model_source": "blender_clean_single_rig" if clean_single_rig else "prebuilt_makehuman_glb",
        "rig": "makehuman_game_engine_53",
        "base_body": body_relative.as_posix(),
        "attachments": [item["role"] for item in staged_attachments],
        "independent_armatures": not clean_single_rig,
        "male_morph": "baked_and_removed_in_blender" if clean_single_rig else "gender_male=1 on every mesh exposing that target",
        "base_mesh_exactly_matched_to_user": False,
        "body_height_matched": height_matched,
        "arm_span_chain_estimate_matched": span_matched,
        "anthropometry": anthropometry,
        "unit_rule": "max(median COCO torso/rest torso, p85 full-limb/rest-limb ratio)",
        "retarget_method": "COCO17 image-plane + audited contact-surface Z + fixed-rest-length two-bone IK",
        "motion_capture_3d": False,
    }
    delivery["avatar_parameters"] = parameters
    delivery["prebuilt_character"] = character_delivery
    provenance["staged_character_assets"] = {
        "body": {"source": str(body_source), "path": body_relative.as_posix()},
        "joints": joints_relative.as_posix(), "attachments": staged_attachments,
        "license_files": licence_files,
    }
    for limitation in (
        "COCO17 仅提供二维投影方向；接触面深度来自声明几何，本重定向不是三维动捕，未恢复遮挡深度或真实关节轴向。",
        ("人物 Body 赤足高度与骨架链臂展已按 GLB 回读校准；60kg 仅为记录参数，臂展不含指尖软组织。"
         if height_matched and span_matched else
         "165cm/162cm/60kg 是目标参数；基础网格尚未全部精确匹配这些体型参数。"),
    ):
        limitations = staged.setdefault("limitations", [])
        if limitation not in limitations:
            limitations.append(limitation)

    scene_out = out_dir / "scene.json"
    scene_out.write_text(json.dumps(staged, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                         encoding="utf-8")
    runtime = {
        "schema_version": "climbing-glb-runtime/v1",
        "sceneUrl": "scene.json", "mode": mode,
        "sceneData": staged,
        "character": {"body": body_relative.as_posix(), "joints": joints_relative.as_posix(),
                      "attachments": attachment_runtime, "cleanSingleRig": clean_single_rig,
                      "backFacingBaked": clean_single_rig},
        "avatar": parameters,
        "delivery": character_delivery,
    }
    return staged, runtime


def render_template(data: dict[str, Any], has_audio: bool) -> str:
    meta = data["meta"]
    timings = data["timings"]
    tokens = data.get("tokens") or json.loads((ASSETS / "tokens.json").read_text(encoding="utf-8"))
    palette = tokens["palette"]
    typography = tokens["typography"]
    duration = number(timings["dur"])
    intro = min(duration, max(0.0, number(timings.get("intro"))))
    outro_default = intro + sum(number(timings.get(k)) for k in ("dA", "hold", "dB"))
    outro = min(duration, max(intro, number(timings.get("outro"), outro_default)))
    replacements = {
        "DURATION": seconds(duration),
        "INTRO": seconds(intro),
        "OUTRO": seconds(outro),
        "REPLAY_DURATION": seconds(max(0.0, outro - intro)),
        "OUTRO_DURATION": seconds(max(0.0, duration - outro)),
        "TITLE_ZH": escape(str(meta.get("name_zh") or meta.get("tech") or "攀岩难点")),
        "TITLE_EN": escape(str(meta.get("name_en") or "Climbing crux")),
        "TECH": escape(str(meta.get("tech") or "crux"), quote=True),
        "PRINCIPLE_SHORT": escape(str(meta.get("principle_short") or "观察接触与重心")),
        "CITATION": escape(citation_text(meta)),
        "STEP_CARDS": step_cards(data.get("steps", []), duration),
        "TOKENS_JSON": json.dumps(tokens, ensure_ascii=False, separators=(",", ":")),
        "PANEL": palette["panel"], "TEXT": palette["text"], "MUTED": palette["muted"],
        "HOLD": palette["hold"], "FORCE": palette["force"], "MOTION": palette["motion"],
        "CONTACT_ON": palette["contact_on"], "TORQUE": palette["torque"],
        "PRIMARY": str(typography["primary"]), "SECONDARY": str(typography["secondary"]),
        "TITLE_SIZE": str(typography["boulder_title"]),
        "PRINCIPLE_SIZE": str(typography["boulder_principle"]),
        "SUPPORT_SIZE": str(typography["boulder_support"]),
    }
    html = TEMPLATE.read_text(encoding="utf-8")
    for token, value in replacements.items():
        html = html.replace("{{" + token + "}}", value)
    if not has_audio:
        html = re.sub(
            r"\s*<!-- AUDIO:BEGIN -->.*?<!-- AUDIO:END -->",
            "\n  <!-- 源目录无 narration_track.wav：保留静音预览，不伪造音频。 -->",
            html,
            count=1,
            flags=re.DOTALL,
        )
    unresolved = sorted(set(re.findall(r"\{\{[A-Z][A-Z0-9_]*\}\}", html)))
    if unresolved:
        raise ValueError("unresolved template placeholders: " + ", ".join(unresolved))
    return html


def write_glb_manifest(out_dir: Path, staged: dict[str, Any], runtime: dict[str, Any]) -> dict[str, Any]:
    """Inventory every staged asset independently; no monolithic GLB is implied."""
    def digest(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def role_and_required(relative: Path) -> tuple[str, bool]:
        parts = relative.parts
        name = relative.name
        if relative.as_posix() == "scene_assets/character.glb":
            return "character", True
        if name == "wall.glb":
            return "wall", False
        if name == "holds.glb":
            return "holds", False
        if name == "base_body.joints.json":
            return "character_joints", True
        if "licenses" in parts:
            return "license", True
        if name.startswith("wall_photo"):
            return "wall_photo", False
        if "character" in parts and name.endswith(".glb"):
            return "attachment", True
        return "support", True

    assets = []
    asset_root = out_dir / "scene_assets"
    for path in sorted(asset_root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(out_dir)
        role, required = role_and_required(relative)
        assets.append({"role": role, "path": relative.as_posix(), "sha256": digest(path),
                       "bytes": path.stat().st_size, "required": required})
    character = runtime.get("delivery", {})
    manifest = {
        "schema": "climbing_glb_manifest_v1",
        "mode": runtime.get("mode", "preview"),
        "scene": "scene.json",
        "scene_sha256": digest(out_dir / "scene.json"),
        "data_sha256": digest(out_dir / "data.js"),
        "character": {
            "model_source": character.get("model_source", "prebuilt_makehuman_glb"),
            "rig": character.get("rig", "makehuman_game_engine_53"),
            "clean_single_rig": bool(runtime.get("character", {}).get("cleanSingleRig")),
            "prebuilt_renderer_verified": False,
        },
        "assets": assets,
    }
    (out_dir / "glb_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return manifest


def generate(data_path: Path, out_dir: Path, scene_path: Path | None = None,
             character_assets: Path | None = None) -> list[Path]:
    data_path = data_path.resolve()
    out_dir = out_dir.resolve()
    if not data_path.is_file():
        raise ValueError(f"data.js not found: {data_path}")
    if data_path.parent == out_dir:
        raise ValueError("--out-dir must be a new directory, not the input data.js directory")
    data = load_data_js(data_path)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Copy the source data verbatim: h mappings, timings and future upstream fields
    # must not be lost through a JSON round trip or a second fitting algorithm.
    copy_if_present(data_path, out_dir / "data.js")
    for asset_name in ("three.min.js", "gsap.min.js"):
        source = ASSETS / asset_name
        if not source.is_file():
            raise ValueError(f"required offline asset not found: {source}")
        copy_if_present(source, out_dir / asset_name)
    for relative in (Path("three.module.js"), Path("loaders") / "GLTFLoader.js",
                     Path("utils") / "BufferGeometryUtils.js"):
        _copy_required(THREE_R160 / relative, out_dir / relative, f" Three r160 模块 {relative}")
    _copy_required(GLB_RUNTIME, out_dir / "glb_runtime.js", "独立 GLB runtime")
    _copy_required(SCENE_VISUALS, out_dir / "scene_visuals.js", "三维岩壁与岩点 runtime")

    copied_audio = copy_if_present(data_path.parent / "narration_track.wav",
                                   out_dir / "narration_track.wav")
    for optional_name in ("meta.json", "narration.json", "beats.json", "work_meta.json"):
        copy_if_present(data_path.parent / optional_name, out_dir / optional_name)
    (out_dir / "index.html").write_text(render_template(data, copied_audio), encoding="utf-8")

    runtime: dict[str, Any] | None = None
    if scene_path is not None:
        staged, runtime = stage_scene(scene_path, out_dir, character_assets)
        source_delivery_path = data_path.parent / "animation_delivery.json"
        source_delivery = _read_json_object(source_delivery_path) if source_delivery_path.is_file() else {}
        scene_delivery = staged.get("delivery", {})
        delivery = {
            "schema_version": "climbing-animation-delivery/v1",
            **source_delivery,
            "mode": scene_delivery.get("mode", "preview"),
            "scene_path": str((out_dir / "scene.json").resolve()),
            "three_data": str(data_path),
            "avatar_parameters": scene_delivery.get("avatar_parameters"),
            "prebuilt_character": scene_delivery.get("prebuilt_character"),
            # Generation/static staging is not a browser playback verification.
            "prebuilt_renderer_verified": False,
            "limitations": staged.get("limitations", []),
        }
        (out_dir / "animation_delivery.json").write_text(
            json.dumps(delivery, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    (out_dir / "scene_runtime.js").write_text(
        "window.__CLIMBING_SCENE_RUNTIME__ = " +
        json.dumps(runtime, ensure_ascii=False, allow_nan=False) + ";\n", encoding="utf-8")
    if runtime is not None:
        write_glb_manifest(out_dir, staged, runtime)
    return sorted(path for path in out_dir.rglob("*") if path.is_file())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="从现有攀岩 data.js 生成通用 Three.js / HyperFrames 动画目录")
    parser.add_argument("--data", required=True, type=Path, help="现有 data.js")
    parser.add_argument("--scene", type=Path, help="scene.json；staging 现成 MakeHuman/Blender GLB 与分资产清单")
    parser.add_argument("--character-assets", type=Path, default=None,
                        help="人物基础资产包；缺省回退 CLIMBING_CHARACTER_ASSETS，不内置个人机器路径")
    parser.add_argument("--out-dir", required=True, type=Path, help="新动画输出目录")
    args = parser.parse_args(argv)
    try:
        data = load_data_js(args.data)
        files = generate(args.data, args.out_dir, args.scene, args.character_assets)
    except (OSError, ValueError) as exc:
        print(f"生成失败：{exc}", file=sys.stderr)
        return 2

    timings = data["timings"]
    frames = data.get("frames", [])
    mapped_frames = sum(isinstance(f.get("h"), dict) for f in frames)
    print(f"生成完成：{args.out_dir.resolve()}")
    print(f"时长：{number(timings['dur']):.2f}s · 30fps · 1080x1920 · "
          f"帧 {len(frames)} · 岩点 {len(data.get('holds', []))} · "
          f"步骤 {len(data.get('steps', []))} · 分镜 {len(data.get('shots', []))}")
    print(f"逐帧 h 映射：{mapped_frames}/{len(frames)}（无 h 时模板使用最近岩点容差回退）")
    print("生成文件清单：")
    for path in files:
        print(f"  - {path} ({path.stat().st_size:,} bytes)")
    if not (args.out_dir.resolve() / "narration_track.wav").exists():
        print("提示：未找到 narration_track.wav，本次为静音预览。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
