# -*- coding: utf-8 -*-
"""Assemble difficulty_direction_v1 into chapter_plan_v1 and blueprint HUD PNGs.

The script consumes contract artifacts only: it neither probes media nor imports
another skill. A direction names the original local copy or a Guard-derived
media-description JSON, plus media-description JSON files for rendered
readline/explainer segments. All outputs are staged
in a temporary draft directory and published only after every check passes.

Exit codes: 0 written; 1 invalid direction/plan (nothing written); 2 unreadable
input, upstream artifact, font, or output.
"""
import argparse
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import sys

import blueprint_hud as hud
import contract_utils as contracts


SKILL_ROOT = Path(__file__).resolve().parents[1]
DIRECTION_SCHEMA = SKILL_ROOT / "contracts" / "difficulty_direction.schema.json"
PLAN_SCHEMA = "climbing_chapter_plan_v1"
READLINE_ID = "readline"
OVERLAY_TRACK = "boulder-annotations"
FONT_ENV = "CLIMBING_BLUEPRINT_FONT"
FONT_CANDIDATES = (
    "msyhbd.ttc", "msyh.ttc", "simhei.ttf", "NotoSansCJK-Bold.ttc",
    "NotoSansCJK-Regular.ttc", "wqy-microhei.ttc", "DroidSansFallbackFull.ttf",
    "PingFang.ttc", "Hiragino Sans GB.ttc",
)


class DirectionError(ValueError):
    """The direction is well-shaped but cannot become a valid chapter plan."""


UpstreamError = contracts.ContractError
load_json = contracts.load_json


def producer_schema(producer, schema_name):
    return contracts.producer_schema(Path(__file__), producer, schema_name)


def schema_errors(document, schema):
    media_schema = producer_schema("climbing-media-prep", "media_description.schema.json")
    return contracts.schema_errors(document, schema, media_schema)


def validate_contract(document, producer, schema_name, label):
    errors = schema_errors(document, producer_schema(producer, schema_name))
    if errors:
        raise UpstreamError("%s 不符合 %s：%s" % (label, schema_name, errors[0]))


def ready_occlusion_audit(path, mode, actual_sha256, segment=None):
    audit = load_json(path)
    validate_contract(audit, "climbing-explain-render", "occlusion_audit.schema.json",
                      "Guard 防遮挡实测审计")
    if audit.get("mode") != mode:
        raise UpstreamError("Guard 审计的 mode 不是 %s：%s" % (mode, path))
    if segment is not None and audit.get("segment") != segment:
        raise UpstreamError("Guard 难点审计的 segment 与清单 id 不一致：%s" % path)
    if audit.get("passed") is not True:
        raise UpstreamError("Guard 防遮挡实测审计未通过：%s" % path)
    if audit["decode"]["complete"] is not True:
        raise UpstreamError("Guard 派生媒体没有完整解码记录：%s" % path)
    if audit.get("video_sha256") != actual_sha256:
        raise UpstreamError("Guard 防遮挡实测审计的 video_sha256 与实际媒体不一致：%s" % path)
    return audit


def resolve(path, project):
    path = Path(path)
    if not path.is_absolute():
        path = Path(project) / path
    return Path(os.path.abspath(str(path)))


def require_file(path, label):
    if not Path(path).is_file():
        raise UpstreamError("%s 不存在：%s" % (label, path))
    return str(Path(path).resolve())


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def repeated(values):
    return sorted({value for value in values if values.count(value) > 1})


def validate_direction(direction):
    errors = schema_errors(direction, load_json(DIRECTION_SCHEMA))
    if errors:
        raise DirectionError("\n".join(errors))
    source_id = direction["source"]["id"]
    explain_ids = [item["id"] for item in direction.get("explains", [])]
    source_ids = [source_id] + explain_ids
    chapter_ids = [chapter["id"] for chapter in direction["chapters"]]
    segments = [segment for chapter in direction["chapters"] for segment in chapter["segments"]]
    segment_ids = [segment["id"] for segment in segments]
    for label, values in (("源", source_ids), ("章", chapter_ids), ("时间线段", segment_ids)):
        duplicates = repeated(values)
        if duplicates:
            raise DirectionError("%s id 重复：%s" % (label, "、".join(duplicates)))
    if READLINE_ID in source_ids + chapter_ids + segment_ids:
        raise DirectionError("readline 是读线源、首章与首段的保留 id")
    declared = set(source_ids)
    used_explains = set()
    for segment in segments:
        if segment["src"] not in declared:
            raise DirectionError("时间线段 %s 引用了未声明的源 %s" % (segment["id"], segment["src"]))
        if segment["out"] is not None and segment["out"] <= segment["in"]:
            raise DirectionError("时间线段 %s 的出点必须大于入点" % segment["id"])
        if segment["src"] in explain_ids:
            used_explains.add(segment["src"])
        if segment["role"] in {"hook", "main", "replay"} and segment["src"] != source_id:
            raise DirectionError("%s 角色只能引用原始源片：%s" % (segment["role"], segment["id"]))
        if segment["role"] in {"explain", "review"} and segment["src"] not in explain_ids:
            raise DirectionError("%s 角色只能引用讲解段：%s" % (segment["role"], segment["id"]))
    unused = sorted(set(explain_ids) - used_explains)
    if unused:
        raise DirectionError("未被任何时间线段使用的讲解段：%s" % "、".join(unused))
    readline = direction["readline"]
    if readline["out"] is not None and readline["out"] <= readline["in"]:
        raise DirectionError("读线出点必须大于入点")


def read_overlay_clips(direction, project):
    if not direction.get("overlay_plan"):
        return []
    path = resolve(direction["overlay_plan"], project)
    overlay = load_json(path)
    validate_contract(overlay, "climbing-boulder-explainer",
                      "overlay_plan.schema.json", "实攀标注叠加计划")
    if overlay["route_id"] != direction["route_id"]:
        raise DirectionError("实攀标注叠加计划的 route_id 与难度清单不一致")
    if overlay["src"] != direction["source"]["id"]:
        raise DirectionError("实攀标注叠加计划的 src 与难度源片 id 不一致")
    return overlay["clips"]


def expand_segment(raw, clips, compacted, duration):
    segment = dict(raw)
    segment.setdefault("speed", 1)
    if raw["role"] != "main":
        return [segment]
    tail = raw["out"] is None
    limit = float(duration) if tail else raw["out"]
    points = {float(raw["in"]), float(limit)}
    points.update(float(t) for clip in clips if clip["src"] == raw["src"]
                  for t in (clip["t0"], clip["t1"])
                  if raw["in"] < t < limit)
    points = sorted(points)
    while len(points) > 2:
        intervals = list(zip(points, points[1:]))
        short = next((index for index, (t0, t1) in enumerate(intervals)
                      if t1 - t0 < 0.4 - 1e-6), None)
        if short is None:
            break
        if short == 0:
            boundary = 1
        elif short == len(intervals) - 1:
            boundary = len(points) - 2
        else:
            left = points[short] - points[short - 1]
            right = points[short + 2] - points[short + 1]
            boundary = short + 1 if right <= left else short
        removed = points.pop(boundary)
        compacted.append({"segment": raw["id"], "t": round(removed, 3)})
    intervals = list(zip(points, points[1:]))
    if not intervals:
        return [segment]
    if tail:
        intervals[-1] = (intervals[-1][0], None)
    if len(intervals) == 1:
        return [segment]
    expanded = []
    for index, (t0, t1) in enumerate(intervals, 1):
        part = dict(segment)
        part["id"] = "%s_%02d" % (raw["id"], index)
        part["in"] = round(t0, 3)
        part["out"] = None if t1 is None else round(t1, 3)
        expanded.append(part)
    return expanded


def annotation_overlay(segments, clips, source_map):
    overlay_clips = []
    for segment in segments:
        if segment["role"] != "main":
            continue
        media = source_map[segment["src"]]["media"]
        end = media["duration"] if segment["out"] is None else segment["out"]
        mid = (segment["in"] + end) / 2
        hits = [clip for clip in clips if clip["src"] == segment["src"]
                and clip["t0"] <= mid < clip["t1"]]
        if len(hits) > 1:
            raise DirectionError("实攀标注在 %.3fs 有重叠片段" % mid)
        if hits:
            overlay_clips.append({
                "id": "overlay_%s_%s" % (segment["id"], hits[0]["id"]),
                "segment": segment["id"],
                "image": dict(hits[0]["hud_image"] if "hud_image" in hits[0] else hits[0]["image"]),
            })
    if clips and not overlay_clips:
        raise DirectionError("实攀标注叠加计划没有落入任何 main 时间线段")
    return {"name": OVERLAY_TRACK, "clips": overlay_clips} if overlay_clips else None


def identity_source(direction, project):
    media_reference = resolve(direction["source"]["media"], project)
    if contracts.optional_json_document(media_reference) is not None:
        source = described_source(
            {"id": direction["source"]["id"], "media": direction["source"]["media"]},
            "source", project)
        media_path = require_file(source["media"]["path"], "Guard 派生主片")
        actual_sha256 = file_sha256(media_path)
        if source["media"]["sha256"] != actual_sha256:
            raise UpstreamError("Guard 派生主片的 sha256 与媒体描述不一致")
        ready_occlusion_audit(media_reference.parent / "occlusion_audit.json",
                              "main", actual_sha256)
        return source
    records = load_json(project / "assets" / "identity.json")
    if not isinstance(records, list):
        raise UpstreamError("assets/identity.json 不是身份记录数组")
    wanted = os.path.normcase(os.path.normpath(str(resolve(direction["source"]["media"], project))))
    for record in records:
        if not isinstance(record, dict):
            continue
        local = os.path.normcase(os.path.normpath(str(record.get("local_copy", ""))))
        if local == wanted:
            validate_contract(record, "climbing-media-prep", "identity.schema.json", "身份记录")
            if record.get("match") is not True:
                raise UpstreamError("源片身份记录没有核对通过")
            return {"id": direction["source"]["id"], "kind": "source", "media": dict(record["media"])}
    raise UpstreamError("源片没有身份记录：先调用 climbing-media-prep 的 copy")


def described_source(entry, kind, project):
    descriptor = load_json(resolve(entry["media"], project))
    validate_contract(descriptor, "climbing-media-prep", "media_description.schema.json", "媒体描述")
    require_file(descriptor["path"], "讲解段媒体")
    return {"id": entry["id"], "kind": kind, "media": descriptor}


def readline_source(readline, project):
    source = described_source({"id": READLINE_ID, "media": readline["media"]},
                              "explain", project)
    media_path = Path(source["media"]["path"]).resolve()
    if media_path.name != "final.mp4":
        raise UpstreamError("读线媒体描述必须指向 final.mp4：%s" % media_path)
    actual_sha256 = file_sha256(media_path)
    if source["media"]["sha256"] != actual_sha256:
        raise UpstreamError("读线 final.mp4 的 sha256 与媒体描述不一致：%s" % media_path)
    meta_path = media_path.with_suffix(".meta.json")
    meta = load_json(meta_path)
    validate_contract(meta, "climbing-explain-render", "readline_meta.schema.json", "读线 meta")
    meta_media = dict(meta["media"])
    meta_media["path"] = str(Path(meta_media["path"]).resolve())
    if meta_media != source["media"]:
        raise UpstreamError("读线 final.meta.json 与媒体描述不一致：%s" % meta_path)
    audit_path = media_path.with_suffix(".audit.json")
    audit = load_json(audit_path)
    validate_contract(audit, "climbing-explain-render", "readline_audit.schema.json", "读线审计")
    if audit.get("mode") != meta.get("mode"):
        raise UpstreamError("读线 meta 与 audit 的 mode 不一致：%s" % audit_path)
    return source, meta["mode"]


def screen_layout_check(entry_id, meta, audit):
    reserved = meta.get("screen_reserved")
    if meta.get("style") != "boulder":
        return {"segment": entry_id, "screen_reserved": reserved or [], "hud_windows": 0}
    band = next((region for region in reserved or [] if region.get("id") == "chapter_hud"), None)
    rect = band.get("rect") if band else None
    if (not isinstance(rect, list) or len(rect) != 4 or rect[0] > 0 or rect[1] > 0
            or rect[2] < hud.W or rect[3] < hud.BAND_H):
        raise UpstreamError(
            "难点 %s 缺少难度章节条的屏幕占用区：用 --hud-top %d 重渲染，再执行 crux Guard"
            % (entry_id, hud.BAND_H))
    windows = audit["construction"]["hud_windows"]
    conflicts = []
    for window in windows:
        x0, y0, x1, y1 = window["rect"]
        if min(x1, rect[2]) > max(x0, rect[0]) and min(y1, rect[3]) > max(y0, rect[1]):
            conflicts.append(window["clip_id"])
    if conflicts:
        raise UpstreamError("难点 %s 的 HUD 与章节条相交：%s" % (entry_id, "、".join(conflicts)))
    return {"segment": entry_id, "screen_reserved": reserved,
            "hud_windows": len(windows), "chapter_band": [0, 0, hud.W, hud.BAND_H]}


def crux_source(entry, project):
    source = described_source(entry, "explain", project)
    media_path = Path(source["media"]["path"]).resolve()
    segment = resolve(Path("segments") / entry["id"], project)
    expected_media = segment / "final.mp4"
    if os.path.normcase(os.path.normpath(str(media_path))) != os.path.normcase(
            os.path.normpath(str(expected_media))):
        raise UpstreamError("难点精讲段必须引用 segments/%s/final.mp4：%s" % (entry["id"], media_path))
    actual_sha256 = file_sha256(media_path)
    if source["media"]["sha256"] != actual_sha256:
        raise UpstreamError("难点精讲段的 sha256 与媒体描述不一致：%s" % media_path)
    meta_path = segment / "meta.json"
    meta = load_json(meta_path)
    validate_contract(meta, "climbing-explain-render", "segment.schema.json", "难点精讲段 meta")
    if meta.get("crux_id") != entry["id"] or meta["video"].get("path") != "final.mp4":
        raise UpstreamError("难点精讲段 meta 的 crux_id/video.path 与清单不一致：%s" % meta_path)
    if dict(meta["video"], path=str(media_path)) != source["media"]:
        raise UpstreamError("难点精讲段 meta 与媒体描述不一致：%s" % meta_path)
    audit = ready_occlusion_audit(segment / "occlusion_audit.json", "crux", actual_sha256,
                                  segment=entry["id"])
    return source, screen_layout_check(entry["id"], meta, audit)


def assemble(direction, project):
    source = identity_source(direction, project)
    clips = read_overlay_clips(direction, project)
    readline = direction["readline"]
    readline_ready, readline_mode = readline_source(readline, project)
    declared_mode = readline.get("mode")
    if declared_mode is not None and declared_mode != readline_mode:
        raise DirectionError("读线清单 mode=%s 与 final.meta.json 的 mode=%s 冲突" %
                             (declared_mode, readline_mode))
    explain_results = [crux_source(entry, project)
                       for entry in direction.get("explains", [])]
    explain_sources = [result[0] for result in explain_results]
    sources = [source, readline_ready] + explain_sources
    source_map = {entry["id"]: entry for entry in sources}

    readline_segment = {"id": READLINE_ID, "src": READLINE_ID,
                        "in": readline["in"], "out": readline["out"],
                        "role": "%s_readline" % readline_mode,
                        "speed": readline.get("speed", 1)}
    body_segments = []
    body_chapters = []
    compacted = []
    for chapter in direction["chapters"]:
        ids = []
        for raw in chapter["segments"]:
            for segment in expand_segment(
                    raw, clips, compacted, source_map[raw["src"]]["media"]["duration"]):
                body_segments.append(segment)
                ids.append(segment["id"])
        body_chapters.append({"id": chapter["id"], "title": chapter["title"],
                              "short": chapter.get("short", chapter["title"]),
                              "segment_ids": ids})
    default_readline_title = "编号读线" if readline_mode == "numbered" else "激光读线"
    declared_title = readline.get("title")
    if declared_title in {"激光读线", "编号读线"} and declared_title != default_readline_title:
        raise DirectionError("读线标题「%s」与 final.meta.json 的 mode=%s 冲突" %
                             (declared_title, readline_mode))
    readline_chapter = {"id": READLINE_ID, "title": readline.get("title", default_readline_title),
                        "short": readline.get("short", "读线"), "segment_ids": [READLINE_ID]}
    segments = [readline_segment] + body_segments
    chapters = [readline_chapter] + body_chapters
    captions = [{"src": source["id"],
                 "file": require_file(resolve(direction["source"]["captions"], project), "源片字幕")},
                {"src": READLINE_ID,
                 "file": require_file(resolve(readline["captions"], project), "读线字幕")}]
    captions += [{"src": entry["id"],
                  "file": require_file(resolve(entry["captions"], project), "讲解段字幕")}
                 for entry in direction.get("explains", [])]
    plan = {
        "schema": PLAN_SCHEMA, "route_id": direction["route_id"],
        "sources": sources, "segments": segments, "chapters": chapters,
        "captions": captions,
        "breaths": {source["id"]: require_file(
            resolve(direction["source"]["breaths"], project), "词级账本")},
    }
    if "series" in direction:
        plan["series"] = direction["series"]
    if "explain_subtitle_y" in direction:
        plan["explain_subtitle_y"] = direction["explain_subtitle_y"]
    if explain_results:
        plan["notes"] = {"screen_layout": [result[1] for result in explain_results]}
    annotations = annotation_overlay(body_segments, clips, source_map)
    if annotations:
        plan["overlays"] = [annotations]
    if compacted:
        plan.setdefault("notes", {})["compacted_overlay_boundaries"] = compacted

    errors = schema_errors(plan, producer_schema(
        "climbing-jianying-draft", "chapter_plan_v1.schema.json"))
    if errors:
        raise DirectionError("章节计划不合规：\n" + "\n".join(errors))
    # Check every window against its embedded media before using it for HUD geometry.
    for segment in segments:
        media = source_map[segment["src"]]["media"]
        out = media["duration"] if segment["out"] is None else segment["out"]
        if out <= segment["in"] or out > media["duration"] + 1.0 / media["fps"]:
            raise DirectionError("时间线段 %s 的入出点超出媒体时长" % segment["id"])
        if (out - segment["in"]) / segment["speed"] < 0.4 - 1e-6:
            raise DirectionError("时间线段 %s 短于 0.4 秒" % segment["id"])
    return plan


def chapter_durations(plan):
    source_map = {source["id"]: source for source in plan["sources"]}
    durations = []
    for chapter in plan["chapters"]:
        total = 0.0
        for segment_id in chapter["segment_ids"]:
            segment = next(item for item in plan["segments"] if item["id"] == segment_id)
            media = source_map[segment["src"]]["media"]
            out = media["duration"] if segment["out"] is None else segment["out"]
            total += (out - segment["in"]) / segment.get("speed", 1)
        durations.append({**chapter, "duration": total})
    return durations


def font_dirs():
    folders = []
    for variable in ("WINDIR", "SystemRoot"):
        if os.environ.get(variable):
            folders.append(Path(os.environ[variable]) / "Fonts")
            break
    folders.extend(Path(folder) for folder in (
        "/usr/share/fonts", "/usr/share/fonts/opentype/noto",
        "/usr/share/fonts/truetype/wqy", "/usr/share/fonts/truetype/droid",
        "/System/Library/Fonts", "/Library/Fonts"))
    return folders


def resolve_font(explicit):
    if explicit is not None:
        return Path(require_file(explicit, "字体"))
    configured = os.environ.get(FONT_ENV, "").strip()
    if configured:
        return Path(require_file(configured, FONT_ENV))
    for folder in font_dirs():
        for name in FONT_CANDIDATES:
            if (folder / name).is_file():
                return folder / name
    raise UpstreamError("找不到中文字体：用 --font 指定，或设环境变量 " + FONT_ENV)


def save_png(image, stem, temp_assets, final_assets):
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    data = buffer.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    path = temp_assets / ("%s_%s.png" % (stem, digest[:8]))
    path.write_bytes(data)
    return {"path": str((final_assets / path.name).resolve()), "sha256": digest,
            "width": hud.W, "height": hud.H}


def make_overlays(plan, temp_assets, final_assets, font_path):
    chapters = chapter_durations(plan)
    images = hud.render_images(chapters, plan.get("series", ""), font_path)
    base = save_png(images["base"], "hud_base", temp_assets, final_assets)
    fills, chips, cumulative = {}, {}, {}
    for index, chapter in enumerate(chapters):
        number = "%02d" % (index + 1)
        chapter_id = chapter["id"]
        fills[chapter_id] = save_png(images["fill"][chapter_id], "hud_fill_" + number,
                                     temp_assets, final_assets)
        chips[chapter_id] = save_png(images["chip"][chapter_id], "hud_chip_" + number,
                                     temp_assets, final_assets)
        if index:
            cumulative[chapter_id] = save_png(images["cum"][chapter_id], "hud_cum_" + number,
                                              temp_assets, final_assets)
    plan["overlays"] = plan.get("overlays", []) + [
        {"name": "hud-base", "clips": [{"id": "hud_base", "span": "all", "image": base}]},
        {"name": "hud-cum", "clips": [
            {"id": "hud_cum_" + chapter["id"], "chapter": chapter["id"],
             "image": cumulative[chapter["id"]]} for chapter in chapters[1:]]},
        {"name": "hud-fill", "clips": [
            {"id": "hud_fill_" + chapter["id"], "chapter": chapter["id"],
             "sweep_left": chapter["x0"], "image": fills[chapter["id"]]}
            for chapter in chapters]},
        {"name": "hud-chip", "clips": [
            {"id": "hud_chip_" + chapter["id"], "chapter": chapter["id"],
             "image": chips[chapter["id"]]} for chapter in chapters]},
    ]
    errors = schema_errors(plan, producer_schema(
        "climbing-jianying-draft", "chapter_plan_v1.schema.json"))
    if errors:
        raise DirectionError("叠加图层不合规：\n" + "\n".join(errors))


def build(direction_path, project, out, font):
    direction = load_json(direction_path)
    validate_direction(direction)
    plan = assemble(direction, project)
    final_assets = project / "draft" / "assets"
    temp_root = project / "draft" / (".t19-%s" % os.getpid())
    temp_assets = temp_root / "assets"
    temporary_plan = temp_root / "plan.json"
    try:
        temp_assets.mkdir(parents=True, exist_ok=False)
        make_overlays(plan, temp_assets, final_assets, resolve_font(font))
        temporary_plan.write_text(json.dumps(plan, ensure_ascii=False, indent=1) + "\n",
                                  encoding="utf-8")
        final_assets.mkdir(parents=True, exist_ok=True)
        for image in sorted(temp_assets.iterdir()):
            os.replace(image, final_assets / image.name)
        out.parent.mkdir(parents=True, exist_ok=True)
        os.replace(temporary_plan, out)
    finally:
        if temp_root.exists():
            for path in sorted(temp_root.rglob("*"), reverse=True):
                if path.is_file():
                    path.unlink()
                elif path.is_dir():
                    path.rmdir()
            temp_root.rmdir()
    return plan


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("direction", type=Path, help="难度讲解清单 difficulty_direction_v1")
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--out", type=Path, help="默认 <项目>/draft/plan.json")
    parser.add_argument("--font", type=Path, help="蓝图 HUD 中文字体；回退环境变量 " + FONT_ENV)
    args = parser.parse_args(argv)
    project = Path(os.path.abspath(str(args.project)))
    out = args.out if args.out is not None else project / "draft" / "plan.json"
    try:
        plan = build(args.direction, project, out, args.font)
    except DirectionError as exc:
        print(exc)
        print("难度讲解清单不合规，未写计划")
        return 1
    except (UpstreamError, OSError, ValueError) as exc:
        print(exc)
        return 2
    print("plan: %s" % out)
    print("segments=%d chapters=%d" % (len(plan["segments"]), len(plan["chapters"])))
    print("overlays: %s" % " > ".join(overlay["name"] for overlay in plan["overlays"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
