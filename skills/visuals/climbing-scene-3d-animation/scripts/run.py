# -*- coding: utf-8 -*-
"""Thin adapter over the shared climbing crux animation engines.

No pose fitting, Three.js template or mux implementation is copied here.  The
shared scripts remain the single source of truth; this entry point adds scene
asset staging and explicit preview/final gates.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any

from build_scene import SceneContractError
from build_scene import main as scene_main
from build_scene import validate_final_scene

SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SHARED_SCRIPTS = (
    SKILL_ROOT.parent / "climbing-crux-explainer-jianying" / "scripts"
)
SHARED_ENV = "CLIMBING_CRUX_SCRIPTS"
DELIVERY_FILE = "animation_delivery.json"


class AdapterError(RuntimeError):
    """Missing shared engine, broken delivery chain or failed child process."""


def shared_script(name: str, shared_dir: Path | str | None = None) -> Path:
    """Resolve one required shared script and fail before doing any work."""
    root = Path(shared_dir or os.environ.get(SHARED_ENV) or DEFAULT_SHARED_SCRIPTS)
    path = root / name
    if not path.is_file():
        raise AdapterError(
            f"共享引擎缺失：{path}。请恢复 climbing-crux-explainer-jianying，"
            f"或用 --shared-scripts / {SHARED_ENV} 指向其 scripts 目录；"
            "本技能不会复制旧实现。")
    return path


def run_shared(name: str, argv: list[str], shared_dir: Path | str | None = None) -> None:
    script = shared_script(name, shared_dir)
    command = [sys.executable, str(script), *argv]
    print("共享引擎：" + " ".join(command), flush=True)
    result = subprocess.run(command, check=False)
    if result.returncode:
        raise AdapterError(f"共享引擎 {name} 失败（exit {result.returncode}）；请根据上方引擎错误修复输入。")


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AdapterError(f"无法读取 JSON {path}: {exc}") from exc


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2,
                               allow_nan=False) + "\n", encoding="utf-8")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_scene(path: Path, mode: str) -> dict[str, Any]:
    scene = _read_json(path)
    if not isinstance(scene, dict):
        raise AdapterError(f"scene 必须是对象：{path}")
    if mode == "final":
        try:
            validate_final_scene(scene, path.resolve().parent, check_files=True)
        except SceneContractError as exc:
            raise AdapterError(str(exc)) from exc
    return scene


def _narration_gate(path: Path | None, mode: str) -> bool:
    if mode == "preview":
        return False
    if path is None:
        raise AdapterError("final 口播门禁：build-data 必须显式传 --narration narration_enriched.json；估算时长只供 preview。")
    cues = _read_json(path)
    if not isinstance(cues, list) or not cues:
        raise AdapterError(f"final 口播门禁：narration_enriched.json 必须是非空 cue 数组：{path}")
    roles = set()
    for index, cue in enumerate(cues):
        if not isinstance(cue, dict) or not cue.get("text") or not cue.get("role"):
            raise AdapterError(f"final 口播门禁：cue[{index}] 必须是含非空 role/text 的对象")
        role = cue["role"]
        if role in roles:
            raise AdapterError(f"final 口播门禁：重复 role={role}")
        roles.add(role)
        wav = cue.get("wav")
        duration = cue.get("dur")
        if not wav or not Path(wav).is_file():
            raise AdapterError(f"final 口播门禁：cue[{index}] 缺少真实存在的 WAV：{wav!r}")
        if isinstance(duration, bool) or not isinstance(duration, (int, float)) \
                or not math.isfinite(duration) or duration <= 0:
            raise AdapterError(f"final 口播门禁：cue[{index}] 缺少有限实测正时长 dur")
    return True


def build_data(args: argparse.Namespace) -> None:
    scene_path = args.scene.resolve()
    _load_scene(scene_path, args.mode)
    enriched = _narration_gate(args.narration, args.mode)
    argv = [
        str(args.analysis.resolve()), "--crux", str(args.crux.resolve()),
        "--principle", str(args.principle.resolve()), "--holds", str(args.route.resolve()),
        "--out-dir", str(args.out_dir.resolve()), "--speed", str(args.speed),
        "--hold", str(args.hold), "--pad", str(args.pad), "--no-html",
        "--scene", str(scene_path),
    ]
    if args.narration is not None:
        argv.extend(["--narration", str(args.narration.resolve())])
    if args.flow_beats is not None:
        if args.narration is None:
            raise AdapterError("--flow-beats 需要真实口播：同时传 --narration narration_enriched.json")
        argv.extend(["--flow-beats", str(args.flow_beats.resolve())])
    run_shared("gen_anim.py", argv, args.shared_scripts)
    crux_path = args.crux.resolve()
    crux = _read_json(crux_path)
    crux_id = str(crux.get("crux_id") or crux.get("id") or "") if isinstance(crux, dict) else ""
    if args.mode == "final" and not crux_id:
        raise AdapterError("final 实例门禁：crux 必须是 export-crux 输出并含 crux_id")
    delivery = {
        "schema_version": "climbing-animation-delivery/v1",
        "mode": args.mode,
        "scene_path": str(scene_path),
        "scene_sha256": _sha256(scene_path),
        "crux_id": crux_id,
        "crux_sha256": _sha256(crux_path),
        "data_sha256": _sha256(args.out_dir.resolve() / "data.js"),
        "narration_enriched": enriched,
        "narration_path": str(args.narration.resolve()) if args.narration else None,
        "engine": "climbing-crux-explainer-jianying/scripts/gen_anim.py",
        "pose_source": str(args.analysis.resolve()),
        "grip_route_source": str(args.route.resolve()),
        "flow_beats": ({"path": str(args.flow_beats.resolve()), "sha256": _sha256(args.flow_beats.resolve())}
                       if args.flow_beats is not None else None),
    }
    _write_json(args.out_dir.resolve() / DELIVERY_FILE, delivery)
    print(f"build-data 完成：mode={args.mode} · narration_enriched={enriched}")


def _copy_asset(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() != destination.resolve():
        shutil.copy2(source, destination)


def _stage_scene(scene_path: Path, out_dir: Path, mode: str) -> Path:
    """Keep wall/holds/character GLBs separable inside the Three.js project."""
    scene = _load_scene(scene_path, mode)
    staged = copy.deepcopy(scene)
    staged["delivery"] = copy.deepcopy(staged.get("delivery", {}))
    staged["delivery"]["mode"] = mode
    staged["delivery"]["procedural_character_allowed"] = mode == "preview"
    staged["delivery"]["requires_prebuilt_glb"] = mode == "final"
    staged["delivery"]["requires_enriched_narration"] = mode == "final"
    copied: dict[str, str] = {}
    for kind, key in (("wall", "wall_glb"), ("holds", "holds_glb"),
                      ("character", "character_glb")):
        raw = staged.get("assets", {}).get(key)
        if not raw:
            continue
        source = Path(raw).expanduser()
        if not source.is_absolute():
            source = scene_path.resolve().parent / source
        if not source.is_file():
            if mode == "final" and kind == "character":
                raise AdapterError(f"final 门禁失败：prebuilt character.glb 不存在：{source}")
            print(f"提示：可选 {kind} GLB 尚未提供，保留 scene.json 路径声明：{source}")
            continue
        relative = Path("scene_assets") / f"{kind}.glb"
        _copy_asset(source, out_dir / relative)
        staged["assets"][key] = relative.as_posix()
        copied[kind] = relative.as_posix()
        if kind == "character":
            staged["avatar"]["model_file"] = relative.as_posix()
            if isinstance(staged["avatar"].get("prebuilt_glb"), dict):
                staged["avatar"]["prebuilt_glb"]["path"] = relative.as_posix()
    staged["provenance"]["staged_glb_assets"] = copied
    destination = out_dir / "scene.json"
    _write_json(destination, staged)
    if mode == "final":
        try:
            validate_final_scene(staged, out_dir, check_files=True)
        except SceneContractError as exc:
            raise AdapterError(str(exc)) from exc
    return destination


def _source_delivery(data_path: Path) -> dict[str, Any]:
    path = data_path.resolve().parent / DELIVERY_FILE
    if not path.is_file():
        return {}
    value = _read_json(path)
    if not isinstance(value, dict):
        raise AdapterError(f"{DELIVERY_FILE} 必须是对象")
    return value


def _verify_prebuilt_renderer(out_dir: Path) -> None:
    """Prevent a copied-but-unused GLB from laundering the procedural renderer."""
    index = out_dir / "index.html"
    try:
        html = index.read_text(encoding="utf-8")
    except OSError as exc:
        raise AdapterError(f"final 人物门禁：无法读取 Three.js index.html：{index}: {exc}") from exc
    integrated = (
        "window.__CLIMBING_PREBUILT_GLB__" in html
        and "GLTFLoader" in html
        and "scene.json" in html
        and (out_dir / "scene_assets" / "character.glb").is_file()
    )
    if not integrated:
        raise AdapterError(
            "final 人物门禁：共享 Three.js 模板仍使用 procedural 主角色，或缺少 GLB 加载证据。"
            "请在实际 Three.js 模板接入 GLTFLoader + scene.json/scene_assets/character.glb，"
            "并设置 window.__CLIMBING_PREBUILT_GLB__ = true；当前产物只能 preview，"
            "仅复制 prebuilt GLB 不算接入。")


def build_three(args: argparse.Namespace) -> None:
    source_delivery = _source_delivery(args.data)
    if args.mode == "final":
        if source_delivery.get("mode") != "final" or not source_delivery.get("narration_enriched"):
            raise AdapterError(
                "final 口播门禁：data.js 不是 run.py build-data --mode final 的真实口播产物；"
                "请先使用 narration_enriched.json 重建，preview 不能晋级。")
        if Path(source_delivery.get("scene_path", "")).resolve() != args.scene.resolve():
            raise AdapterError("final 身份门禁：build-data 与 build-three 的 scene 路径不一致")
        scene_value = _load_scene(args.scene, "final")
        scene_crux = scene_value.get("crux") or {}
        scene_crux_id = str(scene_crux.get("crux_id") or scene_crux.get("id") or "")
        if source_delivery.get("crux_id") != scene_crux_id:
            raise AdapterError("final 身份门禁：scene/crux_id 与 build-data 不一致")
    out_dir = args.out_dir.resolve()
    # The shared generator now owns portable staging of body/attachments/licenses.
    # Keep _stage_scene for backwards-compatible unit/users, but do not stage twice.
    run_shared("gen_anim3d.py", ["--data", str(args.data.resolve()),
                                  "--scene", str(args.scene.resolve()),
                                  "--out-dir", str(out_dir)], args.shared_scripts)
    staged_scene = out_dir / "scene.json"
    staged_value = _load_scene(staged_scene, args.mode)
    if args.mode == "final" and not (out_dir / "narration_track.wav").is_file():
        raise AdapterError("final 口播门禁：Three.js 项目缺少 narration_track.wav")
    if args.mode == "final":
        _verify_prebuilt_renderer(out_dir)
    delivery = {
        **source_delivery,
        "mode": args.mode,
        "scene_path": str(staged_scene),
        "three_engine": "climbing-crux-explainer-jianying/scripts/gen_anim3d.py",
        "three_data": str(args.data.resolve()),
        "prebuilt_renderer_verified": args.mode == "final",
        "avatar_parameters": staged_value.get("delivery", {}).get("avatar_parameters"),
        "prebuilt_character": staged_value.get("delivery", {}).get("prebuilt_character"),
        "scene_assets": "scene.json 与 scene_assets/ 下的独立 wall/holds/character GLB、附件和许可",
        "render_gate": "hf check 0 error；逐 shot 抽帧确认居中推进、真实 GLB、GRIP 接触，再渲染",
    }
    _write_json(out_dir / DELIVERY_FILE, delivery)
    print(f"build-three 完成：{out_dir} · mode={args.mode}")
    print("下一步：对开场、每个 focus shot 和结尾做 hf check/snapshot；通过后才 render/mux。")


def _verify_browser_evidence(anim_dir: Path) -> None:
    path = anim_dir / "verification.json"
    if not path.is_file():
        raise AdapterError(
            "final 浏览器门禁：缺少 verification.json；请先用 verify_clean_glb.py "
            "对实际 Three.js 项目完成 GLB/接触/侧视/非线性 seek 验证。")
    value = _read_json(path)
    if value.get("ok") is not True or value.get("deterministicSeek") is not True:
        raise AdapterError("final 浏览器门禁：verification.json 未同时满足 ok=true 与 deterministicSeek=true")
    if value.get("consoleErrors"):
        raise AdapterError(f"final 浏览器门禁：控制台仍有错误：{value['consoleErrors']}")
    samples = value.get("samples")
    if not isinstance(samples, list) or not samples:
        raise AdapterError("final 浏览器门禁：verification.json 缺少逐帧 samples")
    for index, item in enumerate(samples):
        glb = item.get("sample", {}).get("glb", {})
        geometry = item.get("sceneGeometry", {})
        if not glb.get("depthModel") or not glb.get("grip"):
            raise AdapterError(f"final 浏览器门禁：samples[{index}] 缺少深度/抓握诊断")
        if geometry.get("wallFrontZ") != 0 or not geometry.get("holds"):
            raise AdapterError(f"final 浏览器门禁：samples[{index}] 缺少 Z=0 墙面与岩点几何证据")
        if item.get("sceneAssets", {}).get("error"):
            raise AdapterError(f"final 浏览器门禁：samples[{index}] 场景资产错误")


def mux(args: argparse.Namespace) -> None:
    anim_dir = args.anim_dir.resolve()
    delivery_path = anim_dir / DELIVERY_FILE
    if not delivery_path.is_file():
        raise AdapterError(
            f"final 门禁失败：缺少 {delivery_path}；必须经 run.py build-data/build-three --mode final，"
            "不能把手工或 preview 项目直接 mux 成 final。")
    delivery = _read_json(delivery_path)
    if delivery.get("mode") != "final" or not delivery.get("narration_enriched"):
        raise AdapterError("final 门禁失败：animation_delivery.json 标记为 preview 或缺少真实口播。")
    if delivery.get("prebuilt_renderer_verified") is not True:
        raise AdapterError("final 人物门禁：缺少已验证的 prebuilt GLB Three.js 渲染链；procedural 只能 preview。")
    scene_path = Path(delivery.get("scene_path", ""))
    if not scene_path.is_file():
        raise AdapterError(f"final 门禁失败：Three.js 项目缺少 staged scene.json：{scene_path}")
    _load_scene(scene_path, "final")
    _verify_prebuilt_renderer(anim_dir)
    _verify_browser_evidence(anim_dir)
    run_shared("mux_narration.py", [str(anim_dir)], args.shared_scripts)


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="攀岩 2.5D/轻量 3D 场景与共享 Three.js 引擎适配器")
    sub = parser.add_subparsers(dest="command", required=True)
    scene = sub.add_parser("scene", help="GRIP route + camera/avatar → scene.json",
                           description="转发给 build_scene.py；支持 --route/--crux/--camera/--avatar/--out/--mode")
    scene.add_argument("args", nargs=argparse.REMAINDER)

    def shared_option(item: argparse.ArgumentParser) -> None:
        item.add_argument("--shared-scripts", type=Path,
                          default=Path(os.environ.get(SHARED_ENV, str(DEFAULT_SHARED_SCRIPTS))),
                          help=f"共享引擎 scripts 目录（也可用 {SHARED_ENV}）")
        item.add_argument("--mode", choices=("preview", "final"), default="preview")

    data = sub.add_parser("build-data", help="复用 gen_anim.py，生成姿态/GRIP/口播对齐 data.js")
    data.add_argument("analysis", type=Path, help="第一技能 analysis_route.json")
    data.add_argument("--route", required=True, type=Path, help="第一技能 GRIP route.json")
    data.add_argument("--crux", required=True, type=Path)
    data.add_argument("--principle", required=True, type=Path, help="第二技能 principle.json")
    data.add_argument("--narration", type=Path, help="第二技能 narration_enriched.json；final 必填")
    data.add_argument("--scene", required=True, type=Path)
    data.add_argument("--out-dir", required=True, type=Path)
    data.add_argument("--speed", type=float, default=0.45)
    data.add_argument("--hold", type=float, default=1.4)
    data.add_argument("--pad", type=float, default=0.8)
    data.add_argument("--flow-beats", type=Path, default=None,
                      help="实拍分支的 beats.json：三维时间轴改用同一张口播锚点分段慢放表（需 --narration）")
    shared_option(data)

    three = sub.add_parser("build-three", help="复用 gen_anim3d.py 并打包独立 scene/GLB 资产")
    three.add_argument("--data", required=True, type=Path, help="build-data 生成的 data.js")
    three.add_argument("--scene", required=True, type=Path)
    three.add_argument("--out-dir", required=True, type=Path)
    shared_option(three)

    mux_parser = sub.add_parser("mux", help="仅对完整 final 链复用 mux_narration.py")
    mux_parser.add_argument("anim_dir", type=Path)
    mux_parser.add_argument("--shared-scripts", type=Path,
                            default=Path(os.environ.get(SHARED_ENV, str(DEFAULT_SHARED_SCRIPTS))))
    return parser


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    # Forward scene options before the outer parser can reject --route & friends.
    if raw[:1] == ["scene"]:
        return scene_main(raw[1:])
    args = make_parser().parse_args(raw)
    try:
        if args.command == "scene":
            return scene_main(args.args)
        if args.command == "build-data":
            build_data(args)
        elif args.command == "build-three":
            build_three(args)
        elif args.command == "mux":
            mux(args)
        return 0
    except (AdapterError, OSError, SceneContractError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
