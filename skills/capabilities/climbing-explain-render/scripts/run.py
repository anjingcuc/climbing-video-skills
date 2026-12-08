# -*- coding: utf-8 -*-
"""Optional Three.js branch; every animation engine is inside this skill."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any

import jsonschema

import flow_retime as fr

from build_scene import SceneContractError
from build_scene import main as scene_main
from build_scene import validate_final_scene


SKILL_ROOT = Path(__file__).resolve().parent.parent
DELIVERY_FILE = "animation_delivery.json"
GEN_STEPS = {"plan": "plan_shots.py", "refs": "make_refs.py", "generate": "libtv_gen.py",
             "composite": "gen_composite.py"}


class AdapterError(RuntimeError):
    """A scene, asset, narration or delivery gate failed."""


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AdapterError(f"无法读取 JSON {path}: {exc}") from exc


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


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
    if path is None:
        if mode == "final":
            raise AdapterError("final 口播门禁：build-data 必须显式传 --narration narration_timed.json")
        return False
    value = _read_json(path)
    if not isinstance(value, dict) or value.get("schema") != "climbing_narration_timed_v1":
        raise AdapterError("口播门禁：只接受 climbing_narration_timed_v1 对象，不接受旧 enriched 数组")
    if value.get("kind") != "principle":
        raise AdapterError("三维书源讲解段只接受 kind=principle 的口播时间轴")
    cues = value.get("cues")
    if not isinstance(cues, list) or not cues:
        raise AdapterError("口播门禁：narration_timed.cues 必须是非空数组")
    roles = set()
    previous_end = 0.0
    for index, cue in enumerate(cues):
        if not isinstance(cue, dict) or not cue.get("text") or not cue.get("role"):
            raise AdapterError(f"口播门禁：cue[{index}] 必须含非空 role/text")
        role = cue["role"]
        if role in roles:
            raise AdapterError(f"口播门禁：重复 role={role}")
        roles.add(role)
        try:
            dur = float(cue.get("dur"))
            start = float(cue.get("start"))
            end = float(cue.get("end"))
        except (TypeError, ValueError) as exc:
            raise AdapterError(f"口播门禁：cue[{index}] 的 dur/start/end 必须是数值") from exc
        if not all(math.isfinite(item) for item in (dur, start, end)) or dur <= 0 or start < 0:
            raise AdapterError(f"口播门禁：cue[{index}] 缺少有限实测正时长或合法起点")
        if not math.isclose(end, start + dur, rel_tol=0, abs_tol=1e-6):
            raise AdapterError(f"口播门禁：cue[{index}] 不满足 end=start+dur")
        if start < previous_end - 1e-6:
            raise AdapterError("口播门禁：cue 重叠或未按时间排序")
        previous_end = end
        raw_wav = cue.get("wav")
        if not isinstance(raw_wav, str) or not raw_wav or Path(raw_wav).is_absolute() or "\\" in raw_wav:
            raise AdapterError(f"口播门禁：cue[{index}].wav 必须是相对 narration_timed.json 的正斜杠路径")
        wav = path.resolve().parent / raw_wav
        if not wav.is_file():
            raise AdapterError(f"口播门禁：cue[{index}] 缺少真实存在的 WAV：{wav}")
    if not math.isclose(float(value.get("total", -1)), previous_end, rel_tol=0, abs_tol=1e-6):
        raise AdapterError("口播门禁：total 必须等于最后一句 end")
    return True


def _run_internal(name: str, argv: list[str]) -> None:
    script = SKILL_ROOT / "scripts" / name
    if not script.is_file():
        raise AdapterError(f"技能内引擎缺失：{script}")
    result = subprocess.run([sys.executable, str(script), *argv], check=False)
    if result.returncode:
        raise AdapterError(f"技能内引擎 {name} 失败（exit {result.returncode}）")


def build_data(args: argparse.Namespace) -> None:
    scene_path = args.scene.resolve()
    _load_scene(scene_path, args.mode)
    timed = _narration_gate(args.narration, args.mode)
    if args.mode == "final" and args.flow_beats is None:
        raise AdapterError("final 时间轴门禁：必须传 --flow-beats；三维 ready 段沿用单调 flow")
    principle = _read_json(args.principle)
    narration = _read_json(args.narration) if timed else None
    if narration is not None:
        if narration.get("principle_id") != principle.get("id"):
            raise AdapterError("口播身份门禁：narration_timed.principle_id 与 principle.id 不一致")
        if narration.get("citation") != principle.get("citation"):
            raise AdapterError("口播身份门禁：narration_timed.citation 与 principle.citation 不一致")
    argv = [
        str(args.analysis.resolve()), "--crux", str(args.crux.resolve()),
        "--principle", str(args.principle.resolve()), "--holds", str(args.route.resolve()),
        "--out-dir", str(args.out_dir.resolve()), "--speed", str(args.speed),
        "--hold", str(args.hold), "--pad", str(args.pad), "--no-html",
        "--scene", str(scene_path),
    ]
    if args.contacts is not None:
        argv.extend(["--contacts", str(args.contacts.resolve())])
    if args.narration is not None:
        argv.extend(["--narration", str(args.narration.resolve())])
    if args.flow_beats is not None:
        beats = _read_json(args.flow_beats)
        if not isinstance(beats, dict) or beats.get("schema") != "climbing_explain_beats_v1" or beats.get("timing") != "flow":
            raise AdapterError("--flow-beats 必须是 climbing_explain_beats_v1 且 timing=flow")
        if beats.get("style") != "three":
            raise AdapterError("三维分支的 beats.style 必须为 three")
        argv.extend(["--flow-beats", str(args.flow_beats.resolve())])
    _run_internal("gen_anim.py", argv)
    out_dir = args.out_dir.resolve()
    if args.flow_beats is not None:
        shutil.copy2(args.flow_beats.resolve(), out_dir / "beats.json")
    if (out_dir / "meta.json").is_file():
        shutil.copy2(out_dir / "meta.json", out_dir / "work_meta.json")
    crux_path = args.crux.resolve()
    crux = _read_json(crux_path)
    crux_id = str(crux.get("crux_id") or crux.get("id") or "") if isinstance(crux, dict) else ""
    if args.mode == "final" and not crux_id:
        raise AdapterError("final 实例门禁：crux 必须含 id/crux_id")
    delivery = {
        "schema_version": "climbing-animation-delivery/v1",
        "mode": args.mode,
        "scene_path": str(scene_path),
        "scene_sha256": _sha256(scene_path),
        "crux_id": crux_id,
        "crux_sha256": _sha256(crux_path),
        "data_sha256": _sha256(out_dir / "data.js"),
        "narration_enriched": timed,
        "narration_contract": "climbing_narration_timed_v1" if timed else None,
        "narration_path": str(args.narration.resolve()) if args.narration else None,
        "engine": "climbing-explain-render/scripts/gen_anim.py",
        "pose_source": str(args.analysis.resolve()),
        "grip_route_source": str(args.route.resolve()),
        "contacts_source": str(args.contacts.resolve()) if args.contacts else None,
        "flow_beats": ({"path": str(args.flow_beats.resolve()), "sha256": _sha256(args.flow_beats.resolve())}
                       if args.flow_beats is not None else None),
    }
    _write_json(out_dir / DELIVERY_FILE, delivery)
    print(f"build-data 完成：mode={args.mode} · narration_timed={timed}")


def _source_delivery(data_path: Path) -> dict[str, Any]:
    path = data_path.resolve().parent / DELIVERY_FILE
    if not path.is_file():
        return {}
    value = _read_json(path)
    if not isinstance(value, dict):
        raise AdapterError(f"{DELIVERY_FILE} 必须是对象")
    return value


def _verify_prebuilt_renderer(out_dir: Path) -> None:
    try:
        html = (out_dir / "index.html").read_text(encoding="utf-8")
    except OSError as exc:
        raise AdapterError(f"final 人物门禁：无法读取 Three.js index.html：{exc}") from exc
    integrated = (
        "window.__CLIMBING_PREBUILT_GLB__" in html
        and "GLTFLoader" in html
        and "scene.json" in html
        and (out_dir / "scene_assets" / "character.glb").is_file()
    )
    if not integrated:
        raise AdapterError("final 人物门禁：Three.js 未接入 GLTFLoader + scene_assets/character.glb；procedural 只能 preview")


def build_three(args: argparse.Namespace) -> None:
    source_delivery = _source_delivery(args.data)
    if args.mode == "final":
        if source_delivery.get("mode") != "final" or not source_delivery.get("narration_enriched"):
            raise AdapterError("final 口播门禁：data.js 不是 build-data --mode final 的 narration_timed 产物")
        if Path(source_delivery.get("scene_path", "")).resolve() != args.scene.resolve():
            raise AdapterError("final 身份门禁：build-data 与 build-three 的 scene 路径不一致")
        scene_value = _load_scene(args.scene, "final")
        scene_crux = scene_value.get("crux") or {}
        scene_crux_id = str(scene_crux.get("crux_id") or scene_crux.get("id") or "")
        if source_delivery.get("crux_id") != scene_crux_id:
            raise AdapterError("final 身份门禁：scene/crux_id 与 build-data 不一致")
    out_dir = args.out_dir.resolve()
    argv = ["--data", str(args.data.resolve()), "--scene", str(args.scene.resolve()),
            "--out-dir", str(out_dir)]
    if args.character_assets is not None:
        argv.extend(["--character-assets", str(args.character_assets.resolve())])
    _run_internal("gen_anim3d.py", argv)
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
        "three_engine": "climbing-explain-render/scripts/gen_anim3d.py",
        "three_data": str(args.data.resolve()),
        "prebuilt_renderer_verified": args.mode == "final",
        "avatar_parameters": staged_value.get("delivery", {}).get("avatar_parameters"),
        "prebuilt_character": staged_value.get("delivery", {}).get("prebuilt_character"),
        "scene_assets": "scene.json 与 glb_manifest.json 记录的独立 wall/holds/character GLB、附件和许可",
        "render_gate": "hf check 0 error；逐 shot 抽帧与 verification.json 通过后才 render/mux",
    }
    _write_json(out_dir / DELIVERY_FILE, delivery)
    manifest_path = out_dir / "glb_manifest.json"
    manifest = _read_json(manifest_path)
    manifest["character"]["prebuilt_renderer_verified"] = args.mode == "final"
    _write_json(manifest_path, manifest)
    print(f"build-three 完成：{out_dir} · mode={args.mode}")
    print("下一步：用 scripts/hf.py check/snapshot；真实浏览器 verification 通过后才 render/mux。")


def _validate_json_contract(value: Any, schema_name: str) -> None:
    schema = _read_json(SKILL_ROOT / "contracts" / schema_name)
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(value), key=lambda item: list(item.path))
    if errors:
        error = errors[0]
        location = "/".join(str(item) for item in error.path) or "<root>"
        raise AdapterError(f"契约 {schema_name} 校验失败 at {location}: {error.message}")


def _verify_browser_evidence(anim_dir: Path) -> None:
    path = anim_dir / "verification.json"
    if not path.is_file():
        raise AdapterError("final 浏览器门禁：缺少 verification.json；先对实际 Three.js 项目运行 verify_clean_glb.py")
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


def _verify_glb_manifest(anim_dir: Path) -> dict[str, Any]:
    manifest = _read_json(anim_dir / "glb_manifest.json")
    _validate_json_contract(manifest, "glb_manifest.schema.json")
    if manifest.get("mode") != "final" or not manifest.get("character", {}).get("prebuilt_renderer_verified"):
        raise AdapterError("final GLB 门禁：清单不是 final 或未验证 prebuilt 渲染链")
    if manifest.get("scene_sha256") != _sha256(anim_dir / "scene.json"):
        raise AdapterError("final GLB 门禁：scene.json 在清单后发生变化，请重建 build-three")
    if manifest.get("data_sha256") != _sha256(anim_dir / "data.js"):
        raise AdapterError("final GLB 门禁：data.js 在清单后发生变化，请重建 build-three")
    for asset in manifest.get("assets", []):
        path = anim_dir / asset["path"]
        if not path.is_file():
            raise AdapterError(f"final GLB 门禁：清单资产不存在：{asset['path']}")
        if _sha256(path) != asset["sha256"] or path.stat().st_size != asset["bytes"]:
            raise AdapterError(f"final GLB 门禁：资产哈希/大小漂移：{asset['path']}")
    return manifest


def _probe_media(path: Path) -> dict[str, Any]:
    result = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,width,height,avg_frame_rate", "-of", "json", str(path),
    ], capture_output=True, text=True, check=False)
    if result.returncode:
        raise AdapterError(f"ffprobe 失败：{result.stderr[-500:]}")
    info = json.loads(result.stdout)
    video = next((stream for stream in info.get("streams", []) if stream.get("codec_type") == "video"), None)
    if video is None:
        raise AdapterError("final.mp4 没有视频流")
    raw_fps = video.get("avg_frame_rate", "0/1")
    try:
        numerator, denominator = raw_fps.split("/", 1)
        fps = float(numerator) / float(denominator)
    except (ValueError, ZeroDivisionError) as exc:
        raise AdapterError(f"final.mp4 帧率不可解析：{raw_fps}") from exc
    return {"path": "final.mp4", "sha256": _sha256(path),
            "duration": float(info.get("format", {}).get("duration", 0)),
            "width": int(video.get("width", 0)), "height": int(video.get("height", 0)), "fps": fps}


def _hf_version(anim_dir: Path) -> str:
    log = anim_dir / "hf_last.log"
    text = log.read_text(encoding="utf-8") if log.is_file() else ""
    match = re.search(r"version=([0-9]+\.[0-9]+\.[0-9]+)", text)
    if not match:
        raise AdapterError("final HyperFrames 门禁：hf_last.log 没有 check/render 实际版本记录")
    return match.group(1)


def _data_meta(anim_dir: Path) -> dict[str, Any]:
    text = (anim_dir / "data.js").read_text(encoding="utf-8-sig").lstrip()
    match = re.match(r"(?:window\.)?__ANIM_DATA\s*=", text)
    if not match:
        raise AdapterError("data.js 不是 window.__ANIM_DATA = <JSON>")
    value, _ = json.JSONDecoder().raw_decode(text[match.end():].lstrip())
    if not isinstance(value, dict) or not isinstance(value.get("meta"), dict):
        raise AdapterError("data.js 缺少 meta 对象")
    return value["meta"]


def _ready_segment_meta(anim_dir: Path, crux_id: str, scene: dict[str, Any]) -> dict[str, Any]:
    work_path = anim_dir / "work_meta.json" if (anim_dir / "work_meta.json").is_file() else anim_dir / "meta.json"
    work = _read_json(work_path)
    timings = work.get("timings", {})
    flow = timings.get("flow")
    if timings.get("mode") != "flow" or not isinstance(flow, list) or not flow:
        raise AdapterError("final 时间轴门禁：timings.flow 缺失；preview/legacy 时间轴不能 ready")
    if any(not isinstance(item, (int, float)) or not math.isfinite(item) for item in flow):
        raise AdapterError("final 时间轴门禁：flow 含非有限数")
    if any(b < a for a, b in zip(flow, flow[1:])):
        raise AdapterError("final 时间轴门禁：源时间回退，违反 source_time_monotonic")
    pieces = timings.get("pieces")
    if not isinstance(pieces, list) or not pieces:
        raise AdapterError("final 时间轴门禁：timings.pieces 缺失")
    segments = []
    for part in fr.flow_parts(pieces):
        out_duration = max(0.0, part["o1"] - part["o0"])
        mean_speed = (part["v0"] + part["v1"]) / 2.0
        segments.append({"beat": part["p"].get("beat", "flow"), "mode": part["mode"],
                         "out_t0": part["o0"], "out_t1": part["o1"],
                         "src_t0": part["s0"], "src_t1": part["s0"] + mean_speed * out_duration,
                         "speed": mean_speed})
    tail_start = float(pieces[-1]["o1"])
    duration = float(timings.get("dur", tail_start))
    if duration > tail_start:
        segments.append({"beat": "tail", "mode": "hold", "out_t0": tail_start, "out_t1": duration,
                         "src_t0": pieces[-1]["s1"], "src_t1": pieces[-1]["s1"], "speed": 0.0})
    beats = _read_json(anim_dir / "beats.json")
    _validate_json_contract(beats, "beats.schema.json")
    if beats.get("crux_id") != crux_id or beats.get("style") != "three":
        raise AdapterError("final 身份门禁：beats 的 crux_id/style 与三维段不一致")
    data_meta = _data_meta(anim_dir)
    citation = data_meta.get("citation") or work.get("citation")
    if not citation:
        raise AdapterError("final 原理来源门禁：data.meta.citation 为空")
    meta = {
        "schema": "climbing_explain_segment_v1", "crux_id": crux_id,
        "branch": "three", "style": "three", "timing": "flow",
        "video": _probe_media(anim_dir / "final.mp4"), "beats": "beats.json",
        "tokens": {"schema": "climbing_design_tokens_v1", "tiles": beats.get("tiles", "top-right")},
        "hyperframes": {"version": _hf_version(anim_dir)},
        "source_time_monotonic": True, "n_frames": len(flow), "segments": segments,
        "citation": citation,
        "three": {"scene": "scene.json", "glb_manifest": "glb_manifest.json",
                  "camera_mode": scene.get("camera", {}).get("mode"),
                  "verification": "verification.json", "prebuilt_glb": True},
    }
    _validate_json_contract(meta, "segment.schema.json")
    return meta


def mux(args: argparse.Namespace) -> None:
    anim_dir = args.anim_dir.resolve()
    delivery_path = anim_dir / DELIVERY_FILE
    if not delivery_path.is_file():
        raise AdapterError(f"final 门禁失败：缺少 {DELIVERY_FILE}；必须经 build-data/build-three --mode final")
    delivery = _read_json(delivery_path)
    if delivery.get("mode") != "final" or not delivery.get("narration_enriched"):
        raise AdapterError("final 门禁失败：preview 或缺少 narration_timed 口播链")
    if delivery.get("prebuilt_renderer_verified") is not True:
        raise AdapterError("final 人物门禁：缺少已验证的 prebuilt GLB Three.js 渲染链")
    scene_path = Path(delivery.get("scene_path", ""))
    if not scene_path.is_file():
        raise AdapterError(f"final 门禁失败：缺少 staged scene.json：{scene_path}")
    scene = _load_scene(scene_path, "final")
    _validate_json_contract(scene, "scene.schema.json")
    _verify_prebuilt_renderer(anim_dir)
    _verify_glb_manifest(anim_dir)
    _verify_browser_evidence(anim_dir)
    _run_internal("mux_narration.py", [str(anim_dir)])
    meta = _ready_segment_meta(anim_dir, str(delivery.get("crux_id") or ""), scene)
    _write_json(anim_dir / "meta.json", meta)
    print(f"三维 ready 段：{anim_dir} · final.mp4 + meta.json + scene.json + glb_manifest.json")


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="climbing-explain-render 的可选 Three.js 三维分支")
    sub = parser.add_subparsers(dest="command", required=True)
    data = sub.add_parser("build-data", help="biomech/holds/contacts/narration_timed → data.js")
    data.add_argument("analysis", type=Path, help="climbing-pose-tracking biomech.json")
    data.add_argument("--route", required=True, type=Path, help="climbing-grip-contact holds.json")
    data.add_argument("--contacts", type=Path, help="climbing-grip-contact contacts.jsonl")
    data.add_argument("--crux", required=True, type=Path)
    data.add_argument("--principle", required=True, type=Path)
    data.add_argument("--narration", type=Path, help="climbing-narration narration_timed.json；final 必填")
    data.add_argument("--scene", required=True, type=Path)
    data.add_argument("--flow-beats", type=Path, default=None)
    data.add_argument("--out-dir", required=True, type=Path)
    data.add_argument("--speed", type=float, default=0.45)
    data.add_argument("--hold", type=float, default=1.4)
    data.add_argument("--pad", type=float, default=0.8)
    data.add_argument("--mode", choices=("preview", "final"), default="preview")
    three = sub.add_parser("build-three", help="data.js + scene.json → Three.js 与分资产 GLB 清单")
    three.add_argument("--data", required=True, type=Path)
    three.add_argument("--scene", required=True, type=Path)
    three.add_argument("--out-dir", required=True, type=Path)
    three.add_argument("--character-assets", type=Path, default=None,
                       help="人物基础资产包；缺省回退 CLIMBING_CHARACTER_ASSETS")
    three.add_argument("--mode", choices=("preview", "final"), default="preview")
    mux_parser = sub.add_parser("mux", help="完整 final 链 → segments/<crux_id>/final.mp4 + meta.json")
    mux_parser.add_argument("anim_dir", type=Path)
    return parser


def gen_main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print("usage: run.py gen <%s> ..." % "|".join(GEN_STEPS))
        return 0
    step, rest = argv[0], argv[1:]
    if step not in GEN_STEPS:
        print("unknown gen step %r; expected %s" % (step, ", ".join(GEN_STEPS)), file=sys.stderr)
        return 2
    script = SKILL_ROOT / "scripts" / GEN_STEPS[step]
    return subprocess.call([sys.executable, str(script), *rest])


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw[:1] == ["gen"]:
        return gen_main(raw[1:])
    if raw[:1] == ["scene"]:
        return scene_main(raw[1:])
    args = make_parser().parse_args(raw)
    try:
        if args.command == "build-data":
            build_data(args)
        elif args.command == "build-three":
            build_three(args)
        elif args.command == "mux":
            mux(args)
        return 0
    except (AdapterError, OSError, SceneContractError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
