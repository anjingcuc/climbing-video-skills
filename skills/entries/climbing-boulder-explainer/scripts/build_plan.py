# -*- coding: utf-8 -*-
"""抱石草稿清单 → chapter_plan_v1。

用法：python build_plan.py <项目>/draft/boulder.json [--project DIR] [--output plan.json]

只读 climbing-media-prep 的身份记录与媒体描述、climbing-transcribe 的字幕产物、
climbing-explain-render 的叠加图层计划、ready meta 与 Guard 派生媒体；不探测媒体、不 import 其它技能。
退出码：0 写出；1 清单或引用不合规（什么都不写）；2 输入读不了。
"""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

PLAN_SCHEMA = "climbing_chapter_plan_v1"
OVERLAY_TRACK = "boulder-annotations"


class PlanError(ValueError):
    """清单不合规或上游引用彼此矛盾。"""


class UpstreamReadError(OSError):
    """上游产物或安装契约读取失败。"""


def resolve(path, project):
    path = Path(path)
    if not path.is_absolute():
        path = Path(project) / path
    return Path(os.path.abspath(str(path)))


def load_json(path, what, upstream=False):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        error = UpstreamReadError if upstream else PlanError
        raise error("%s 读不了 %s：%s" % (what, path, exc))


def validate_schema(doc, name):
    import jsonschema
    schema_path = Path(__file__).resolve().parents[1] / "contracts" / name
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc),
                    key=lambda e: list(e.absolute_path))
    if errors:
        raise PlanError("; ".join("%s: %s" % (e.json_path, e.message) for e in errors[:8]))


def repeated(values):
    return sorted({v for v in values if values.count(v) > 1})


def validate_document(doc):
    validate_schema(doc, "boulder_draft.schema.json")
    errors = []
    source_ids = [s["id"] for s in doc["sources"]]
    chapter_ids = [c["id"] for c in doc["chapters"]]
    explain_ids = [e["id"] for e in doc.get("explains", [])]
    for label, values in (("sources", source_ids), ("chapters", chapter_ids), ("explains", explain_ids)):
        if repeated(values):
            errors.append("%s id 重复：%s" % (label, "、".join(repeated(values))))
    if set(source_ids) & set(explain_ids):
        errors.append("讲解段 id 与源片 id 重名")
    known = set(source_ids)
    for chapter in doc["chapters"]:
        for cut in chapter["cuts"]:
            if cut["source"] not in known:
                errors.append("%s 引用了未声明源片 %s" % (chapter["id"], cut["source"]))
            if cut.get("out") is not None and cut["out"] <= cut["in"]:
                errors.append("%s 的出点不大于入点" % chapter["id"])
    for explain in doc.get("explains", []):
        if explain["after"] not in chapter_ids:
            errors.append("讲解段 %s 的 after 不是原始章节 id" % explain["id"])
    if errors:
        raise PlanError("; ".join(errors))


def identity_records(project):
    path = project / "assets" / "identity.json"
    records = load_json(path, "身份记录")
    if not isinstance(records, list):
        raise PlanError("assets/identity.json 不是身份记录数组")
    return records


def identity_for(records, media, project):
    wanted = os.path.normcase(os.path.normpath(str(resolve(media, project))))
    for record in records:
        local = os.path.normcase(os.path.normpath(str(record.get("local_copy", ""))))
        if local == wanted:
            if record.get("match") is not True:
                raise PlanError("%s 的身份记录 match 不为 true" % media)
            return record
    raise PlanError("%s 没有身份记录；先调 climbing-media-prep copy" % media)


def producer_schema_path(producer, schema_name):
    script = Path(__file__).resolve()
    candidates = [
        script.parents[3] / "capabilities" / producer / "contracts" / schema_name,
        script.parents[2] / producer / "contracts" / schema_name,
    ]
    path = next((candidate for candidate in candidates if candidate.is_file()), None)
    if path is None:
        raise UpstreamReadError("找不到 %s 的契约 schema %s" % (producer, schema_name))
    return path


def validate_producer(document, producer, schema_name, label):
    import jsonschema

    schema = load_json(producer_schema_path(producer, schema_name), "生产者契约", upstream=True)
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(document),
                    key=lambda e: list(e.absolute_path))
    if errors:
        raise PlanError("%s 不符合 %s：%s" % (label, schema_name, errors[0].message))


def optional_json_document(path, what):
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise UpstreamReadError("%s 读不了 %s：%s" % (what, path, exc))
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not text.lstrip().startswith(("{", "[")):
        return None
    return load_json(path, what, upstream=True)


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ready_occlusion_audit(path, mode, actual_sha256, segment=None):
    audit = load_json(path, "Guard 防遮挡实测审计", upstream=True)
    validate_producer(audit, "climbing-explain-render", "occlusion_audit.schema.json",
                      "Guard 防遮挡实测审计")
    if audit.get("mode") != mode:
        raise PlanError("Guard 审计的 mode 不是 %s：%s" % (mode, path))
    if segment is not None and audit.get("segment") != segment:
        raise PlanError("Guard 难点审计的 segment 与清单 id 不一致：%s" % path)
    if audit.get("passed") is not True:
        raise PlanError("Guard 防遮挡实测审计未通过：%s" % path)
    if audit["decode"]["complete"] is not True:
        raise PlanError("Guard 派生媒体没有完整解码记录：%s" % path)
    if audit.get("video_sha256") != actual_sha256:
        raise PlanError("Guard 防遮挡实测审计的 video_sha256 与实际媒体不一致：%s" % path)
    return audit


def derived_media(path, descriptor=None):
    import jsonschema

    descriptor = descriptor if descriptor is not None else load_json(
        path, "Guard 派生媒体描述", upstream=True)
    schema_path = producer_schema_path("climbing-media-prep", "media_description.schema.json")
    schema = load_json(schema_path, "媒体描述契约")
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(descriptor),
                    key=lambda e: list(e.absolute_path))
    if errors:
        raise PlanError("%s 不符合媒体描述契约：%s" % (path, errors[0].message))
    media_path = Path(descriptor["path"])
    if not media_path.is_file():
        raise UpstreamReadError("Guard 派生主片不存在：%s" % media_path)
    actual_sha256 = file_sha256(media_path)
    if descriptor["sha256"] != actual_sha256:
        raise PlanError("Guard 派生主片的 sha256 与媒体描述不一致：%s" % media_path)
    ready_occlusion_audit(path.parent / "occlusion_audit.json", "main", actual_sha256)
    return descriptor


def source_entries(doc, records, project):
    entries = []
    for source in doc["sources"]:
        media_path = resolve(source["media"], project)
        described = optional_json_document(media_path, "源片媒体描述")
        if described is not None:
            media = derived_media(media_path, described)
        else:
            try:
                record = identity_for(records, source["media"], project)
            except PlanError:
                if not media_path.exists():
                    raise UpstreamReadError("源片媒体或媒体描述读不了：%s" % media_path)
                raise
            media = dict(record["media"])
        subs = resolve(source["subs"], project)
        for name in ("cues.json", "transcript.json"):
            if not (subs / name).is_file():
                raise PlanError("%s 缺少 %s；先调 climbing-transcribe" % (subs, name))
        entries.append({"id": source["id"], "kind": "source", "media": media,
                        "cues": str(subs / "cues.json"),
                        "transcript": str(subs / "transcript.json")})
    return entries


def read_explain(explain, project):
    directory = resolve(explain["directory"], project)
    meta_path = directory / "meta.json"
    meta = load_json(meta_path, "讲解段 meta")
    validate_producer(meta, "climbing-explain-render", "segment.schema.json", "讲解段 meta")
    if meta.get("schema") != "climbing_explain_segment_v1":
        raise PlanError("%s 不是 ready 的 climbing_explain_segment_v1" % meta_path)
    if meta.get("crux_id") != explain["id"]:
        raise PlanError("%s 的 crux_id 与清单 id 不一致" % meta_path)
    role = explain.get("role", "explain")
    if role == "explain" and meta.get("style") != "boulder":
        raise PlanError("难点精讲段 %s 必须使用 climbing-explain-render 的 boulder 样式" % explain["id"])
    video = dict(meta.get("video") or {})
    if video.get("path") != "final.mp4":
        raise PlanError("%s 的 video.path 不是 final.mp4" % meta_path)
    final_path = directory / "final.mp4"
    if not final_path.is_file():
        raise UpstreamReadError("讲解段 final.mp4 不存在：%s" % final_path)
    actual_sha256 = file_sha256(final_path)
    if video.get("sha256") != actual_sha256:
        raise PlanError("讲解段 meta 的 sha256 与 final.mp4 不一致：%s" % meta_path)
    ready_occlusion_audit(directory / "occlusion_audit.json", "crux", actual_sha256,
                          segment=explain["id"])
    video["path"] = str(final_path)
    captions = resolve(explain["captions"], project)
    if not captions.is_file():
        raise PlanError("讲解段字幕不存在：%s" % captions)
    return {"id": explain["id"], "kind": "explain", "media": video,
            "cues": str(captions), "role": role}


def overlay_for_clip(clips, cut, t0, t1):
    mid = (t0 + t1) / 2
    hits = [c for c in clips if c["src"] == cut["source"] and c["t0"] <= mid < c["t1"]]
    if len(hits) > 1:
        raise PlanError("叠加图层计划在 %.3fs 有重叠片段" % mid)
    return hits[0] if hits else None


def cut_intervals(cut, clips):
    points = {float(cut["in"])}
    tail = cut.get("out") is None
    if not tail:
        points.add(float(cut["out"]))
    if cut.get("role", "main") == "main":
        points.update(float(t) for clip in clips if clip["src"] == cut["source"]
                      for t in (clip["t0"], clip["t1"])
                      if cut["in"] < t < (cut.get("out") if not tail else float("inf")))
    points = sorted(points)
    intervals = list(zip(points, points[1:]))
    if any(t1 - t0 < 0.4 - 1e-6 for t0, t1 in intervals):
        raise PlanError("%s 有短于 0.4 s 的切段；调整标注窗口，装配不允许不足 12 帧" %
                        cut["source"])
    if tail:
        intervals.append((points[-1], None))
    return intervals


def assemble(doc, sources, explains, overlay, project):
    source_by_id = {s["id"]: s for s in sources}
    explain_by_after = {}
    for explain in explains:
        explain_by_after.setdefault(explain["after"], []).append(explain)
    clips = overlay.get("clips", []) if overlay else []
    plan_sources = [{k: s[k] for k in ("id", "kind", "media")} for s in sources]
    segments, chapters, captions = [], [], []
    overlay_clips = []
    captions.extend({"src": s["id"], "file": s["cues"]} for s in sources)

    def append_explain(after):
        for item in explain_by_after.get(after, []):
            ready = item["_ready"]
            plan_sources.append({k: ready[k] for k in ("id", "kind", "media")})
            segment_id = "%s_segment" % ready["id"]
            segments.append({"id": segment_id, "src": ready["id"], "in": 0.0,
                             "out": ready["media"]["duration"], "role": ready["role"]})
            chapters.append({"id": ready["id"], "title": ready["id"],
                             "short": ready["id"], "segment_ids": [segment_id]})
            captions.append({"src": ready["id"], "file": ready["cues"]})

    for chapter in doc["chapters"]:
        expanded = []
        chapter_has_overlay = any(
            cut.get("role", "main") == "main" and any(
                clip["src"] == cut["source"] and clip["t0"] < (cut.get("out") or float("inf"))
                and clip["t1"] > cut["in"] for clip in clips)
            for cut in chapter["cuts"])
        for cut_index, cut in enumerate(chapter["cuts"], 1):
            intervals = cut_intervals(cut, clips)
            for part_index, (t0, t1) in enumerate(intervals, 1):
                segment_id = "%s_c%02d" % (chapter["id"], cut_index)
                if len(intervals) > 1:
                    segment_id += "_%02d" % part_index
                segment = {"id": segment_id, "src": cut["source"], "in": round(t0, 3),
                           "role": cut.get("role", "main")}
                if cut.get("out") is not None:
                    segment["out"] = round(t1, 3)
                else:
                    segment["out"] = None
                segments.append(segment)
                if chapter_has_overlay:
                    part_chapter = {"id": segment_id, "title": chapter["title"],
                                    "short": chapter.get("short", chapter["title"]),
                                    "segment_ids": [segment_id]}
                    chapters.append(part_chapter)
                    expanded.append(part_chapter)
                hit = (overlay_for_clip(clips, cut, t0, t1)
                       if segment["role"] == "main" and t1 is not None else None)
                if hit:
                    overlay_clips.append({"id": "overlay_%s_%s" % (segment_id, hit["id"]),
                                          "chapter": segment_id,
                                          "image": dict(hit["hud_image"] if "hud_image" in hit else hit["image"])})
            if not chapter_has_overlay:
                expanded.append(segment_id)
        if not chapter_has_overlay:
            original = {"id": chapter["id"], "title": chapter["title"],
                        "short": chapter.get("short", chapter["title"]),
                        "segment_ids": expanded}
            chapters.append(original)
        append_explain(chapter["id"])

    plan = {"schema": PLAN_SCHEMA, "route_id": doc["route_id"], "sources": plan_sources,
            "segments": segments, "chapters": chapters, "captions": captions,
            "breaths": {s["id"]: s["transcript"] for s in sources}}
    if "series" in doc:
        plan["series"] = doc["series"]
    if overlay_clips:
        plan["overlays"] = [{"name": OVERLAY_TRACK, "clips": overlay_clips}]
    return plan


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input")
    parser.add_argument("--project", default=None)
    parser.add_argument("--output", default=None)
    args = parser.parse_args(argv)
    input_path = Path(args.input)
    project = Path(args.project) if args.project else (
        input_path.parent.parent if input_path.parent.name == "draft" else input_path.parent)
    project = Path(os.path.abspath(str(project)))
    output = Path(args.output) if args.output else project / "draft" / "plan.json"
    try:
        doc = load_json(input_path, "抱石草稿清单")
        validate_document(doc)
        records = identity_records(project)
        sources = source_entries(doc, records, project)
        explains = []
        for item in doc.get("explains", []):
            ready = read_explain(item, project)
            explains.append(dict(item, _ready=ready))
        overlay = None
        if doc.get("overlay_plan"):
            overlay_path = resolve(doc["overlay_plan"], project)
            overlay = load_json(overlay_path, "叠加图层计划")
            validate_producer(overlay, "climbing-explain-render", "overlay_plan.schema.json",
                              "叠加图层计划")
            if overlay["route_id"] != doc["route_id"]:
                raise PlanError("叠加图层计划的 route_id 与草稿清单不一致")
        plan = assemble(doc, sources, explains, overlay, project)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except PlanError as exc:
        print("build_plan.py: %s" % exc, file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print("build_plan.py: %s" % exc, file=sys.stderr)
        return 2
    print("plan sources=%d segments=%d chapters=%d overlays=%d -> %s" %
          (len(plan["sources"]), len(plan["segments"]), len(plan["chapters"]),
           sum(len(o["clips"]) for o in plan.get("overlays", [])), output))
    return 0


if __name__ == "__main__":
    sys.exit(main())
