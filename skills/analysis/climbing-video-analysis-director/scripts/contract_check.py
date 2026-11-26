#!/usr/bin/env python3
"""Offline contract checks for director artifacts; never probes or renders media."""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path

LIMBS = ("lh", "rh", "lf", "rf")
STATUSES = {"on", "off", "unknown"}
ROLES = {"hook", "hook_anim", "title", "main", "anim", "replay", "review"}   # review = 教练点评段


def _number(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def _drive_to_unc(path: str) -> str:
    """Mapped-drive path -> UNC path WITHOUT opening the file (Windows).

    On an SMB share Path.resolve() opens the file and fails with
    "[WinError 33] 另一个程序已锁定文件的一部分" whenever another handle
    (indexer, thumbnailer, a render that is still closing) holds a byte-range
    lock; an 8-minute analysis once could not be identity-checked at all.
    WNetGetUniversalName only consults the redirector's drive mapping.
    """
    if os.name != "nt" or not path[:1].isalpha() or path[1:2] != ":" or len(path) < 3 or path[2] != "\\":
        return path
    try:
        import ctypes
        from ctypes import wintypes

        mpr = ctypes.WinDLL("mpr")
        mpr.WNetGetUniversalNameW.argtypes = [ctypes.c_wchar_p, wintypes.DWORD,
                                              ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
        mpr.WNetGetUniversalNameW.restype = wintypes.DWORD
        buf = ctypes.create_string_buffer(2048)
        size = wintypes.DWORD(len(buf))
        if mpr.WNetGetUniversalNameW(path, 1, buf, ctypes.byref(size)) == 0:   # UNIVERSAL_NAME_INFO_LEVEL
            ptr = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
            universal = ctypes.wstring_at(ptr)
            if universal:
                return universal
    except (OSError, AttributeError, ValueError, TypeError):
        pass
    return path


def _resolve_path(p: Path) -> str:
    """Canonical absolute path; falls back to the drive mapping on a locked share."""
    try:
        return str(p.resolve())
    except OSError:
        return _drive_to_unc(os.path.abspath(str(p)))


def path_kind(path) -> str | None:
    """'file' | 'dir' | None, read from directory metadata only.

    os.stat / Path.resolve() open the file with an exclusive share mode and
    fail on a busy SMB share ("[WinError 33] 另一个程序已锁定文件的一部分")
    although shared readers (ffprobe, ffmpeg, .NET) keep working;
    GetFileAttributesW never opens the file.
    """
    try:
        import ctypes
        attrs = ctypes.windll.kernel32.GetFileAttributesW(str(path))
        if attrs == 0xFFFFFFFF:
            return None
        return "dir" if attrs & 0x10 else "file"
    except (AttributeError, OSError, ValueError):
        try:
            return "dir" if os.path.isdir(path) else ("file" if os.path.isfile(path) else None)
        except OSError:
            return None


def _is_file(p: Path) -> bool:
    """Existence check that survives a busy SMB share (see path_kind)."""
    kind = path_kind(p)
    if kind is not None:
        return kind == "file"
    import time
    last = None
    for _ in range(8):
        try:
            return p.is_file()
        except OSError as exc:
            last = exc
            time.sleep(0.4)
    try:
        return any(entry.name == p.name and path_kind(entry.path) == "file"
                   for entry in os.scandir(p.parent))
    except OSError:
        raise last


def _path_key(path, base):
    p = Path(path)
    if not p.is_absolute():
        p = Path(base) / p
    return os.path.normcase(os.path.normpath(_resolve_path(p)))


def _parts(path):
    return [p for p in str(path).replace("\\", "/").split("/") if p]


def is_anim3d_final(path):
    """Allow anim3d/<id>/final or an MP4 directly inside that final folder."""
    parts = _parts(path)
    directory = (len(parts) >= 3 and parts[-1] == "final"
                 and parts[-3] == "anim3d")
    movie = (len(parts) >= 4 and parts[-2] == "final"
             and parts[-4] == "anim3d" and parts[-1].lower().endswith(".mp4"))
    return directory or movie


def is_anim3d_narration(path):
    parts = _parts(path)
    return (len(parts) >= 3 and parts[-1] == "narration.json"
            and parts[-3] == "anim3d")


def _hold_errors(hold, prefix):
    errs = []
    if not isinstance(hold, dict):
        return [f"{prefix}: 必须是 object"]
    for key in ("id", "cluster", "n_contact_frames"):
        if not isinstance(hold.get(key), int) or isinstance(hold.get(key), bool):
            errs.append(f"{prefix}.{key}: 必须是整数")
    for key in ("x", "y", "r", "area"):
        if not _number(hold.get(key)):
            errs.append(f"{prefix}.{key}: 必须是有限数值")
    bbox = hold.get("bbox")
    if not (isinstance(bbox, list) and len(bbox) == 4
            and all(_number(v) for v in bbox)):
        errs.append(f"{prefix}.bbox: 必须是四个有限数值")
    if not _nonempty(hold.get("kind")):
        errs.append(f"{prefix}.kind: 必须是非空字符串")
    if not isinstance(hold.get("on_route"), bool):
        errs.append(f"{prefix}.on_route: 必须是 boolean")
    expected = "confirmed" if hold.get("on_route") else "unconfirmed"
    if hold.get("status") != expected:
        errs.append(f"{prefix}.status: 应为 {expected}")
    limbs = hold.get("limbs")
    if not (isinstance(limbs, list) and all(x in LIMBS for x in limbs)):
        errs.append(f"{prefix}.limbs: 只能包含 lh/rh/lf/rf")
    if isinstance(hold.get("n_contact_frames"), int) and hold["n_contact_frames"] < 0:
        errs.append(f"{prefix}.n_contact_frames: 不能为负数")
    return errs


def validate_route(route):
    errs = []
    if not isinstance(route, dict):
        return ["route: 根节点必须是 object"]
    if route.get("schema") != "grip_route_v2":
        errs.append("route.schema: 必须为 grip_route_v2")
    if not _nonempty(route.get("color")):
        errs.append("route.color: 必须声明线路颜色")
    if not isinstance(route.get("cluster"), int):
        errs.append("route.cluster: 必须是整数")
    size = route.get("image_size")
    if not (isinstance(size, list) and len(size) == 2
            and all(_number(v) and v > 0 for v in size)):
        errs.append("route.image_size: 必须为 [宽, 高]")
    candidates, holds = route.get("candidate_holds"), route.get("holds")
    if not isinstance(candidates, list) or not candidates:
        errs.append("route.candidate_holds: 全线颜色候选不能为空")
        candidates = []
    if not isinstance(holds, list) or not holds:
        errs.append("route.holds: 至少保留一个接触确认点，否则应停线复核")
        holds = []
    for i, hold in enumerate(candidates):
        errs.extend(_hold_errors(hold, f"candidate_holds[{i}]"))
    for i, hold in enumerate(holds):
        errs.extend(_hold_errors(hold, f"holds[{i}]"))
        if isinstance(hold, dict) and not hold.get("on_route"):
            errs.append(f"holds[{i}]: 确认点必须 on_route=true")
    candidate_ids = {
        h.get("id") for h in candidates
        if isinstance(h, dict) and isinstance(h.get("id"), int)
        and not isinstance(h.get("id"), bool)
    }
    if len(candidate_ids) != len(candidates):
        errs.append("route.candidate_holds: id 必须唯一且为整数")
    for i, hold in enumerate(holds):
        if (isinstance(hold, dict) and isinstance(hold.get("id"), int)
                and not isinstance(hold.get("id"), bool)
                and hold["id"] not in candidate_ids):
            errs.append(f"holds[{i}].id: 不在 candidate_holds 中")
    if route.get("n") != len(holds):
        errs.append("route.n: 必须等于 holds 数量")
    if route.get("n_grip_color_holds") != len(candidates):
        errs.append("route.n_grip_color_holds: 必须等于 candidate_holds 数量")
    summary = route.get("contact_summary")
    if not isinstance(summary, dict):
        errs.append("route.contact_summary: 必须是 object")
    else:
        for key in ("on_frames", "unknown_frames", "velocity_on_frames",
                    "recovered_on_frames"):
            value = summary.get(key)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                errs.append(f"route.contact_summary.{key}: 必须是非负整数")
    return errs


def validate_analysis(analysis):
    errs = []
    if not isinstance(analysis, dict):
        return ["analysis: 根节点必须是 object"]
    stats = analysis.get("stats")
    if not isinstance(stats, dict) or not _number(stats.get("fps")) or stats["fps"] <= 0:
        errs.append("analysis.stats.fps: 必须是正数")
    model = (analysis.get("meta") or {}).get("contact_model", "")
    if "grip_route" not in str(model):
        errs.append("analysis.meta.contact_model: 必须标识 grip_route 派生结果")
    frames = analysis.get("frames")
    if not isinstance(frames, list) or not frames:
        return errs + ["analysis.frames: 不能为空"]
    for i, frame in enumerate(frames):
        if not isinstance(frame, dict):
            errs.append(f"analysis.frames[{i}]: 必须是 object")
            continue
        evidence, contacts = frame.get("contact_evidence"), frame.get("contacts")
        if not isinstance(evidence, dict) or not isinstance(contacts, dict):
            errs.append(f"analysis.frames[{i}]: 需要 contact_evidence 与 contacts")
            continue
        for limb in LIMBS:
            item = evidence.get(limb)
            if not isinstance(item, dict) or item.get("status") not in STATUSES:
                errs.append(f"analysis.frames[{i}].{limb}: 缺少 on/off/unknown")
                continue
            status = item["status"]
            if contacts.get(limb) is not (status == "on"):
                errs.append(
                    f"analysis.frames[{i}].contacts.{limb}: 必须与三态证据一致")
            if status == "on" and item.get("hold_id") is None:
                errs.append(f"analysis.frames[{i}].{limb}: on 必须有 hold_id")
        if "n" in frame and frame["n"] != sum(bool(contacts.get(k)) for k in LIMBS):
            errs.append(f"analysis.frames[{i}].n: 与 contacts 数量不一致")
    return errs


def both_feet_off_evidence(analysis, t0, t1):
    """Recompute positive flight evidence; unknown/false alone never counts."""
    fps = analysis["stats"]["fps"]
    off = unknown = evidenced = 0
    for frame in analysis.get("frames", []):
        if not isinstance(frame, dict):
            continue
        t = frame.get("i", 0) / fps
        if not (t0 <= t <= t1):
            continue
        evidence = frame.get("contact_evidence") or {}
        feet = [evidence.get(k) or {} for k in ("lf", "rf")]
        if not all(item.get("status") in STATUSES for item in feet):
            continue
        evidenced += 1
        states = [item["status"] for item in feet]
        if states == ["off", "off"]:
            off += 1
        elif "unknown" in states:
            unknown += 1
    return {
        "evidenced_frames": evidenced,
        "both_off_frames": off,
        "unknown_foot_frames": unknown,
        "both_feet_off_s": off / fps,
        "sufficient": bool(evidenced and off > 0 and off / fps >= 0.20),
    }


def validate_crux_manifest(manifest, analysis=None):
    errs = []
    if not isinstance(manifest, dict):
        return ["crux: 根节点必须是 object"]
    if manifest.get("schema") != "climbing_crux_manifest_v1":
        errs.append("crux.schema: 必须为 climbing_crux_manifest_v1")
    for key in ("video", "route_color", "route_file", "candidates_file"):
        if not _nonempty(manifest.get(key)):
            errs.append(f"crux.{key}: 必须是非空字符串")
    directives = manifest.get("user_directed")
    selected = manifest.get("selected")
    if not isinstance(directives, list):
        errs.append("crux.user_directed: 必须是数组（无用户指定时为空）")
        directives = []
    if not isinstance(selected, list) or not 1 <= len(selected) <= 3:
        errs.append("crux.selected: 确认后必须选择 1–3 个难点")
        selected = []
    directive_ids = set()
    for i, item in enumerate(directives):
        if not isinstance(item, dict) or not _nonempty(item.get("id")):
            errs.append(f"user_directed[{i}].id: 必须是非空字符串")
            continue
        if item["id"] in directive_ids:
            errs.append(f"user_directed[{i}].id: 不能重复")
        directive_ids.add(item["id"])
    selected_ids = []
    matched_directives = set()
    user_positions, candidate_positions = [], []
    for i, item in enumerate(selected):
        prefix = f"selected[{i}]"
        if not isinstance(item, dict):
            errs.append(f"{prefix}: 必须是 object")
            continue
        for key in ("id", "tech", "origin"):
            if not _nonempty(item.get(key)):
                errs.append(f"{prefix}.{key}: 必须是非空字符串")
        selected_ids.append(item.get("id"))
        valid_window = (_number(item.get("t0")) and _number(item.get("t1"))
                        and item["t0"] >= 0 and item["t1"] > item["t0"])
        if not valid_window:
            errs.append(f"{prefix}: 需要 0 <= t0 < t1")
        if item.get("t_peak") is not None and not (
                valid_window and _number(item.get("t_peak"))
                and item["t0"] <= item["t_peak"] <= item["t1"]):
            errs.append(f"{prefix}.t_peak: 必须位于难点窗口内")
        evidence = item.get("evidence")
        if not isinstance(evidence, dict) or not _nonempty(evidence.get("vision_check")) \
                or not _nonempty(evidence.get("pose_note")):
            errs.append(f"{prefix}.evidence: 需要 vision_check 与 pose_note")
        origin = item.get("origin")
        if origin not in ("user", "candidate"):
            errs.append(f"{prefix}.origin: 只能为 user 或 candidate")
        if origin == "user":
            user_positions.append(i)
            directive = item.get("directive_id")
            if directive not in directive_ids:
                errs.append(f"{prefix}.directive_id: 必须引用 user_directed")
            else:
                matched_directives.add(directive)
        elif origin == "candidate":
            candidate_positions.append(i)
            if not isinstance(item.get("refine"), dict):
                errs.append(f"{prefix}.refine: 技术候选必须经过几何复核")
        if str(item.get("tech", "")).lower() == "dyno":
            refine = item.get("refine")
            if not isinstance(refine, dict) or not all((
                    refine.get("dyno_evidence_sufficient") is True,
                    isinstance(refine.get("both_off_frames"), int)
                    and refine["both_off_frames"] > 0,
                    _number(refine.get("both_feet_off_s"))
                    and refine["both_feet_off_s"] >= 0.20)):
                errs.append(f"{prefix}: dyno 的 refine 必须记录双脚明确 off >=0.20s")
            if analysis is None:
                errs.append(f"{prefix}: dyno 必须用 --analysis 逐帧重算双脚 off")
            elif isinstance(analysis, dict) and isinstance(analysis.get("stats"), dict) \
                    and _number(analysis["stats"].get("fps")) \
                    and analysis["stats"]["fps"] > 0 \
                    and _number(item.get("t0")) and _number(item.get("t1")):
                flight = both_feet_off_evidence(analysis, item["t0"], item["t1"])
                if not flight["sufficient"]:
                    errs.append(
                        f"{prefix}: 逐帧证据不足，dyno 需要双脚同时明确 off "
                        f">=0.20s（实测 {flight['both_feet_off_s']:.2f}s，"
                        f"unknown={flight['unknown_foot_frames']}）")
    missing = directive_ids - matched_directives
    if missing:
        errs.append(f"crux.selected: 用户指定难点未全部优先纳入：{sorted(missing)}")
    if user_positions and candidate_positions \
            and min(candidate_positions) < max(user_positions):
        errs.append("crux.selected: 用户指定难点必须排在自动候选之前")
    confirmation = manifest.get("confirmation")
    if not isinstance(confirmation, dict) or confirmation.get("status") != "confirmed":
        errs.append("crux.confirmation.status: 进入 plan 前必须为 confirmed")
    elif confirmation.get("selected_ids") != selected_ids:
        errs.append("crux.confirmation.selected_ids: 必须按顺序等于全部 selected.id")
    if analysis is not None:
        errs.extend(validate_analysis(analysis))
    return errs


def validate_plan(plan, project_dir=None, analysis=None, require_assets=False):
    errs = []
    if not isinstance(plan, dict):
        return ["plan: 根节点必须是 object"]
    base = Path(project_dir) if project_dir is not None else Path.cwd()
    sources = plan.get("sources")
    segments = plan.get("segments")
    if not isinstance(sources, list) or not sources:
        return ["plan.sources: 不能为空"]
    if not isinstance(segments, list) or not segments:
        return ["plan.segments: 不能为空"]
    by_id = {}
    for i, source in enumerate(sources):
        if not isinstance(source, dict) or not _nonempty(source.get("id")):
            errs.append(f"sources[{i}].id: 必须是非空字符串")
            continue
        sid = source["id"]
        if sid in by_id:
            errs.append(f"sources[{i}].id: 重复 {sid}")
        by_id[sid] = source
        if source.get("kind") not in ("source", "anim"):
            errs.append(f"sources[{i}].kind: 只能为 source 或 anim")
        if not _nonempty(source.get("path")):
            errs.append(f"sources[{i}].path: 必须是非空字符串")
        elif source.get("kind") == "anim" and not is_anim3d_final(source["path"]):
            errs.append(f"sources[{i}].path: 动画只能引用 anim3d/<id>/final")
    real_sources = [s for s in sources if isinstance(s, dict) and s.get("kind") == "source"]
    anim_sources = [s for s in sources if isinstance(s, dict) and s.get("kind") == "anim"]
    if len(real_sources) != 1:
        errs.append("plan.sources: 固定机位单线路计划必须恰好一个 source 原片")
    if not anim_sources:
        errs.append("plan.sources: 至少需要一个 anim3d final 动画源")
    segment_ids = set()
    for i, segment in enumerate(segments):
        prefix = f"segments[{i}]"
        if not isinstance(segment, dict):
            errs.append(f"{prefix}: 必须是 object")
            continue
        sid = segment.get("id")
        if not _nonempty(sid):
            errs.append(f"{prefix}.id: 必须非空且唯一")
        elif sid in segment_ids:
            errs.append(f"{prefix}.id: 必须非空且唯一")
        else:
            segment_ids.add(sid)
        role = segment.get("role")
        if role not in ROLES:
            errs.append(f"{prefix}.role: 非法角色 {role!r}")
        if role == "title":
            if not _number(segment.get("dur")) or segment["dur"] <= 0 \
                    or not _nonempty(segment.get("png")):
                errs.append(f"{prefix}: 标题卡需要正数 dur 与 png")
            continue
        src_id = segment.get("src")
        source = by_id.get(src_id) if _nonempty(src_id) else None
        if source is None:
            errs.append(f"{prefix}.src: 未在 sources 声明")
            continue
        kind = source.get("kind")
        expected = "anim" if role in ("anim", "hook_anim", "review") else "source"
        if kind != expected:
            errs.append(f"{prefix}.role={role}: 应引用 kind={expected}")
        if not _number(segment.get("in")) or segment["in"] < 0:
            errs.append(f"{prefix}.in: 必须是非负秒数")
        if segment.get("out") is not None and (
                not _number(segment["out"]) or segment["out"] <= segment.get("in", 0)):
            errs.append(f"{prefix}.out: 必须为 null 或大于 in")
    if (len(segments) < 2 or not isinstance(segments[0], dict)
            or not isinstance(segments[1], dict)
            or segments[0].get("role") != "hook"
            or segments[1].get("role") != "hook_anim"):
        errs.append("plan.segments: 开头必须 hook_real -> hook_anim")
    for i, segment in enumerate(segments):
        if not isinstance(segment, dict):
            continue
        next_role = (segments[i + 1].get("role")
                     if i + 1 < len(segments) and isinstance(segments[i + 1], dict)
                     else None)
        if segment.get("role") == "anim" and next_role != "replay":
            errs.append(f"segments[{i}]: 每个完整 anim 后必须立即 replay 真实难点")
        prev_role = segments[i - 1].get("role") if i > 0 and isinstance(segments[i - 1], dict) else None
        # 教练点评段（讲解片的姊妹片）放在难点回放之后、回到真实片之前：观众先看
        # 慢动作原理，再看真实速度的一遍，然后听点评；点评之后不需要再回放
        if segment.get("role") == "review" and prev_role != "replay":
            errs.append(f"segments[{i}]: 教练点评段 review 必须紧跟在 replay 之后")
        if segment.get("role") == "review" and next_role not in ("main", None):
            errs.append(f"segments[{i}]: review 之后必须回到 main 或结束")
    for role in ("main", "anim", "replay"):
        if not any(isinstance(s, dict) and s.get("role") == role for s in segments):
            errs.append(f"plan.segments: 缺少 {role} 教学闭环")
    captions = plan.get("captions", [])
    if not isinstance(captions, list):
        errs.append("plan.captions: 必须是数组")
        captions = []
    captioned = set()
    for i, cap in enumerate(captions):
        src_id = cap.get("src") if isinstance(cap, dict) else None
        if not _nonempty(src_id) or src_id not in by_id:
            errs.append(f"captions[{i}].src: 未在 sources 声明")
            continue
        captioned.add(src_id)
        if not _nonempty(cap.get("file")):
            errs.append(f"captions[{i}].file: 必须是非空字符串")
        elif by_id[cap["src"]].get("kind") == "anim" \
                and not is_anim3d_narration(cap["file"]):
            errs.append(f"captions[{i}].file: 动画字幕只能引用 anim3d/<id>/narration.json")
    for source in anim_sources:
        if source.get("id") not in captioned:
            errs.append(f"plan.captions: 动画 {source.get('id')} 缺少 narration.json")
    breaths = plan.get("breaths", {})
    if not isinstance(breaths, dict):
        errs.append("plan.breaths: 必须是 object")
        breaths = {}
    for sid, file in breaths.items():
        if sid not in by_id or by_id[sid].get("kind") != "source":
            errs.append(f"plan.breaths.{sid}: 只能引用 source 原片")
        if not _nonempty(file):
            errs.append(f"plan.breaths.{sid}: 需要词级 words JSON")
    for source in real_sources:
        sid = source.get("id")
        if sid in captioned and sid not in breaths:
            errs.append(f"plan.breaths: 有口播字幕的 {sid} 必须提供词级 words JSON")
    if analysis is not None and len(real_sources) == 1:
        original = (analysis.get("meta") or {}).get("video")
        if not _nonempty(original):
            errs.append("plan/analysis: analysis.meta.video 缺失，无法证明源片身份")
        elif _path_key(original, base) != _path_key(real_sources[0]["path"], base):
            errs.append("plan.sources: source 必须与 analysis.meta.video 为同一源片")
    if require_assets:
        for source in sources:
            if not isinstance(source, dict) or not _nonempty(source.get("path")):
                continue
            path = Path(source["path"])
            if not path.is_absolute():
                path = base / path
            if source.get("kind") == "anim" and path.suffix == "":
                if not path.is_dir() or not list(path.glob("*.mp4")):
                    errs.append(f"素材缺失：{source['id']} 的 final 目录没有 MP4：{path}")
            elif not _is_file(path):
                errs.append(f"素材缺失：{source['id']}：{path}")
        for cap in captions:
            if not isinstance(cap, dict):
                continue
            path = Path(cap.get("file", ""))
            if not path.is_absolute():
                path = base / path
            if not _is_file(path):
                errs.append(f"字幕缺失：{path}")
        for sid, file in breaths.items():
            path = Path(file)
            if not path.is_absolute():
                path = base / path
            if not _is_file(path):
                errs.append(f"气口 words 缺失：{path}")
        for segment in segments:
            if (isinstance(segment, dict) and segment.get("role") == "title"
                    and _nonempty(segment.get("png"))):
                path = Path(segment["png"])
                if not path.is_absolute():
                    path = base / path
                if not _is_file(path):
                    errs.append(f"标题卡缺失：{path}")
    return errs


def validate_staging(staging_dir, check_media=False):
    root = Path(staging_dir)
    errs = []
    documents = {}
    for name in ("draft_content.json", "draft_info.json", "draft_meta_info.json"):
        path = root / name
        try:
            documents[name] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errs.append(f"staging/{name}: 无法读取 JSON：{exc}")
    content = documents.get("draft_content.json")
    if not isinstance(content, dict):
        if content is not None:
            errs.append("staging/draft_content.json: 根节点必须是 object")
        return errs
    fps, duration = content.get("fps"), content.get("duration")
    if not _number(fps) or fps <= 0 or not _number(duration) or duration <= 0:
        errs.append("staging: fps 与 duration 必须为正数")
    tracks = content.get("tracks")
    if not isinstance(tracks, list) or not tracks:
        return errs + ["staging.tracks: 不能为空"]
    if not any(t.get("name") == "footage" and t.get("type") == "video"
               for t in tracks if isinstance(t, dict)):
        errs.append("staging.tracks: 缺少 footage 视频轨")
    if not any(t.get("name") == "Subtitles" and t.get("type") == "text"
               for t in tracks if isinstance(t, dict)):
        errs.append("staging.tracks: 缺少 Subtitles 原生字幕轨")
    for ti, track in enumerate(tracks):
        if not isinstance(track, dict):
            errs.append(f"tracks[{ti}]: 必须是 object")
            continue
        segments = track.get("segments")
        if not isinstance(segments, list):
            errs.append(f"tracks[{ti}].segments: 必须是数组")
            continue
        ordered = sorted(
            segments,
            key=lambda s: ((s.get("target_timerange") or {}).get("start", 0)
                           if isinstance(s, dict) else 0))
        cursor = 0
        for si, segment in enumerate(ordered):
            if not isinstance(segment, dict):
                errs.append(f"tracks[{ti}].segments[{si}]: 必须是 object")
                continue
            span = segment.get("target_timerange") or {}
            start, dur = span.get("start"), span.get("duration")
            if not isinstance(start, int) or not isinstance(dur, int) or start < 0 or dur <= 0:
                errs.append(f"tracks[{ti}].segments[{si}]: target_timerange 非法")
                continue
            if track.get("type") == "video" and start != cursor:
                errs.append(f"tracks[{ti}].segments[{si}]: 视频轨存在间隙或重叠")
            elif track.get("type") == "text" and start < cursor:
                errs.append(f"tracks[{ti}].segments[{si}]: 同轨字幕重叠")
            cursor = start + dur
        if track.get("type") == "video" and _number(duration) and cursor != duration:
            errs.append(f"tracks[{ti}]: 视频轨末端与 draft duration 不一致")
    info = documents.get("draft_info.json") or {}
    meta = documents.get("draft_meta_info.json") or {}
    if not isinstance(info, dict) or not isinstance(meta, dict):
        return errs + ["staging: draft_info/draft_meta_info 根节点必须是 object"]
    if info.get("name") != content.get("name") or meta.get("draft_name") != content.get("name"):
        errs.append("staging: 三份 JSON 的草稿名不一致")
    for group in meta.get("draft_materials", []):
        if not isinstance(group, dict):
            errs.append("staging.draft_materials: 分组必须是 object")
            continue
        for material in group.get("value", []):
            if not isinstance(material, dict):
                errs.append("staging.draft_materials: 素材必须是 object")
                continue
            path = material.get("file_Path")
            if not _nonempty(path) or not Path(path).is_absolute():
                errs.append(f"staging: 媒体必须使用绝对路径：{path!r}")
            elif check_media and not _is_file(Path(path)):
                errs.append(f"staging: 媒体文件不存在：{path}")
    return errs


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv=None):
    parser = argparse.ArgumentParser(description="离线检查攀岩导演数据契约")
    parser.add_argument("kind", choices=("route", "analysis", "crux", "plan", "staging"))
    parser.add_argument("path")
    parser.add_argument("--analysis", help="crux 的逐帧接触证据；plan 的源片身份依据")
    parser.add_argument("--project", help="plan 相对路径解析根目录（默认 plan.json 所在目录）")
    parser.add_argument("--check-media", action="store_true",
                        help="plan/staging 同时检查引用文件存在；不探测、不渲染")
    args = parser.parse_args(argv)
    try:
        analysis = _load(args.analysis) if args.analysis else None
        if args.kind == "staging":
            errs = validate_staging(args.path, args.check_media)
        else:
            data = _load(args.path)
            if args.kind == "route":
                errs = validate_route(data)
            elif args.kind == "analysis":
                errs = validate_analysis(data)
            elif args.kind == "crux":
                errs = validate_crux_manifest(data, analysis)
            else:
                project = args.project or str(Path(args.path).resolve().parent)
                errs = validate_plan(data, project, analysis, args.check_media)
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        print(f"FAIL: 无法执行契约检查：{exc}")
        return 2
    if errs:
        for err in errs:
            print(f"FAIL: {err}")
        return 1
    print(f"OK {args.kind}: {args.path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
