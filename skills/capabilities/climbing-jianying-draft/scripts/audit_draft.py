# -*- coding: utf-8 -*-
"""audit_draft.py — 剪映草稿装配的唯一一份审计。

建（build_draft.py）与装（install_draft.py）都调用这里的检查，自己不另写一套。

  1. plan 校验 validate_plan()：先按 contracts/chapter_plan_v1.schema.json 查形状，
     再查跨字段规则——引用与 id 唯一、章节覆盖、保留角色的引用与顺序、入出点
     落在媒体时长内、字幕与气口、叠加图层、媒体文件存在。
  2. 草稿审计 audit_draft()：查装配产物（见下文各审计函数）。

CLI：
    python audit_draft.py --plan draft/plan.json [--project DIR]
    python audit_draft.py <草稿目录> [--plan ...] [--skip-media] [--json]
退出码：0 通过；1 有不合规；2 输入读不了。
"""
import argparse
import ctypes
import hashlib
import json
import os
import sys
from pathlib import Path

import jianying_writer

# 草稿画布与时间线：竖屏 1080×1920、30 fps；入出点按秒写，落到帧上再交给剪映。
FPS = 30
WIDTH, HEIGHT = 1080, 1920
# 字幕的纵向位置（相对默认底位的像素偏移，y 向上）：源片与读线口播在 72% 线，
# 其它讲解段口播在 88% 线；默认底位在距画布顶 1728 px 处。
SUBTITLE_BASE_PX = 1728.0
SUBTITLE_LINE = {"source": 345.6, "explain": 38.4}
SUBTITLE_MAX_LINES = 2
# 一段时间线段在源片上至少这么长（12 帧）。
MIN_SEGMENT_SECONDS = 0.4

SCHEMA_PATH = (Path(__file__).resolve().parents[1] / "contracts"
               / "chapter_plan_v1.schema.json")
MEDIA_SCHEMA_PATH = (SCHEMA_PATH.parents[2] / "climbing-media-prep" / "contracts"
                     / "media_description.schema.json")
# 保留角色：这些时间线段只能引用源片原片（hook 与 replay 的窗口在气口吸附时只向外扩）。
ROLES_ON_SOURCE = ("hook", "main", "replay")
# 这些保留角色只能引用讲解段：review 是教练点评段。
ROLES_ON_EXPLAIN = ("review", "explain")

if os.name == "nt":
    _get_attributes = ctypes.windll.kernel32.GetFileAttributesW
    _get_attributes.restype = ctypes.c_uint32
    _get_attributes.argtypes = [ctypes.c_wchar_p]


def file_exists(path) -> bool:
    """只读目录元数据判断文件存在，不开打它。

    映射盘上的字节范围锁（索引器、缩略图、还没写完的渲染）会让 stat/open
    报 WinError 33「另一个程序已锁定文件的一部分」，而剪映照常能读；
    GetFileAttributesW 只读目录元数据，不受锁影响。
    """
    path = str(path)
    if os.name == "nt":
        attributes = _get_attributes(path)      # 0x10 = 目录位
        return attributes != 0xFFFFFFFF and not attributes & 0x10
    return Path(path).is_file()


def sha256_file(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def resolve(path, project) -> Path:
    """plan 里的路径 → 绝对路径；相对路径相对项目目录。

    故意不调 Path.resolve()：在映射盘上它会把用户写的盘符路径改写成 UNC
    路径（\\\\server\\share\\...），剪映未必打得开；本地路径上两者等价。
    """
    path = Path(path)
    if not path.is_absolute():
        path = Path(project) / path
    return Path(os.path.abspath(str(path)))


# ---------------------------------------------------------------- plan 校验

def load_schema():
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def schema_errors(plan, limit=20):
    """按契约 schema 查形状；错误带 JSON 路径，最多列 limit 条。"""
    try:
        import jsonschema
        from referencing import Registry, Resource
    except ImportError:
        raise SystemExit(
            "plan 校验需要 jsonschema：请用带 jsonschema 的 Python 运行"
            "（base Python 3.13 自带），或先 pip install jsonschema")
    media_schema = json.loads(MEDIA_SCHEMA_PATH.read_text(encoding="utf-8"))
    registry = Registry().with_resource(
        media_schema["$id"], Resource.from_contents(media_schema))
    validator = jsonschema.Draft202012Validator(load_schema(), registry=registry)
    errors = ["schema: %s：%s" % (error.json_path, error.message)
              for error in validator.iter_errors(plan)]
    if len(errors) > limit:
        errors = errors[:limit] + ["schema: ……另有 %d 条形状错误"
                                   % (len(errors) - limit)]
    return errors


def validate_plan(plan, project=None, check_media=True, verify_sha256=False):
    """装配前把 plan 查透，返回不合规说明（空表 = 通过）。

    形状不对时只报形状错误——跨字段规则在残缺的 plan 上无从查起。
    check_media 查媒体、字幕、词账本与 evidence 文件是否存在，并核对 evidence 当前哈希；
    verify_sha256 再核对媒体描述里的哈希（装配自己不核对媒体哈希，它只信 plan）。
    """
    errors = schema_errors(plan)
    if errors:
        return errors
    project = Path(project) if project is not None else Path.cwd()
    errors = []
    sources = plan["sources"]
    segments = plan["segments"]
    chapters = plan["chapters"]
    source_of = {}
    for source in sources:
        source_of.setdefault(source["id"], source)

    # id 唯一
    for label, items in (("sources", sources), ("segments", segments),
                         ("chapters", chapters)):
        ids = [item["id"] for item in items]
        duplicated = sorted({value for value in ids if ids.count(value) > 1})
        if duplicated:
            errors.append("%s: id 重复：%s" % (label, "、".join(duplicated)))

    # 时间线段引用的源必须已声明；源必须被用到
    for index, segment in enumerate(segments):
        if segment["src"] not in source_of:
            errors.append("segments[%d] (%s): src 未在 sources 声明：%s"
                          % (index, segment["id"], segment["src"]))
    played = {segment["src"] for segment in segments}
    for source in sources:
        if source["id"] not in played:
            errors.append("sources: %s 没有被任何时间线段引用" % source["id"])

    # 保留角色只能引用对应的源
    for index, segment in enumerate(segments):
        kind = kind_of(source_of, segment)
        role = segment["role"]
        if kind is None:
            continue
        if role in ROLES_ON_SOURCE and kind != "source":
            errors.append("%s: 角色 %s 只能引用源片原片（kind=source），"
                          "现在引用的是 %s 源 %s"
                          % (where_segment(index, segment), role, kind,
                             segment["src"]))
        if role in ROLES_ON_EXPLAIN and kind != "explain":
            errors.append("%s: 角色 %s 必须引用讲解段（kind=explain），"
                          "现在引用的是 %s 源 %s"
                          % (where_segment(index, segment), role, kind,
                             segment["src"]))
        if role == "title" and kind != "still":
            errors.append("%s: 标题卡 title 必须引用静帧（kind=still），"
                          "现在引用的是 %s 源 %s"
                          % (where_segment(index, segment), kind,
                             segment["src"]))

    # 教练点评段：先看慢动作原理、再看真实速度的一遍、然后听点评；之后不回放
    for index, segment in enumerate(segments):
        if segment["role"] != "review":
            continue
        previous = segments[index - 1]["role"] if index else None
        following = (segments[index + 1]["role"]
                     if index + 1 < len(segments) else None)
        if previous != "replay":
            errors.append("%s: 教练点评段 review 必须紧跟在 replay 之后，"
                          "现在前面是 %s"
                          % (where_segment(index, segment), previous or "开头"))
        if following not in (None, "main"):
            errors.append("%s: 教练点评段 review 之后必须回到 main 或结束，"
                          "现在后面是 %s"
                          % (where_segment(index, segment), following))

    errors.extend(cut_point_errors(segments, source_of))
    errors.extend(caption_errors(plan, source_of, played))
    line = subtitle_line_error(plan)
    if line:
        errors.append(line)
    errors.extend(overlay_errors(plan, segments))

    coverage = chapter_coverage_error(segments, chapters)
    if coverage:
        errors.append(coverage)
    if check_media:
        errors.extend(media_existence_errors(plan, project))
    if verify_sha256:
        errors.extend(media_hash_errors(plan, project))
    errors.extend(evidence_errors(plan, project, check_media=check_media))
    return errors


def overlay_errors(plan, segments):
    """叠加图层：图层名不重复；片段 id 与时间线段共用一个 id 空间；
    segment/chapter 引用必须存在；图片必须全画布；进度条填充只按章铺设。"""
    errors = []
    names = []
    ids = [segment["id"] for segment in segments]
    for index, overlay in enumerate(plan.get("overlays", [])):
        name = overlay["name"]
        if name in names:
            errors.append("overlays[%d]: 图层名重复：%s" % (index, name))
        names.append(name)
        for clip in overlay["clips"]:
            ids.append(clip["id"])
    repeated = sorted({value for value in ids if ids.count(value) > 1})
    if repeated:
        errors.append("overlays: id 重复：%s" % "、".join(repeated))

    chapter_ids = {chapter["id"] for chapter in plan["chapters"]}
    segment_ids = {segment["id"] for segment in segments}
    for index, overlay in enumerate(plan.get("overlays", [])):
        for position, clip in enumerate(overlay["clips"]):
            where = "overlays[%d] (%s).clips[%d] (%s)" % (
                index, overlay["name"], position, clip["id"])
            if "chapter" in clip and clip["chapter"] not in chapter_ids:
                errors.append("%s: chapter 未在 chapters 声明：%s"
                              % (where, clip["chapter"]))
            if "segment" in clip and clip["segment"] not in segment_ids:
                errors.append("%s: segment 未在 segments 声明：%s"
                              % (where, clip["segment"]))
            image = clip["image"]
            if (image["width"], image["height"]) != (WIDTH, HEIGHT):
                errors.append("%s: 叠加图层必须是全画布 %d×%d 的图片，现在是 %d×%d"
                              % (where, WIDTH, HEIGHT, image["width"],
                                 image["height"]))
            if "sweep_left" not in clip:
                continue
            if "chapter" not in clip:
                errors.append("%s: sweep_left 只对按章铺设的片段有意义"
                              "（segment 或 span=all 的片段请去掉它）" % where)
            elif not 0 <= clip["sweep_left"] < WIDTH:
                errors.append("%s: sweep_left %s 必须在 0 到画布宽 %d 之间"
                              % (where, clip["sweep_left"], WIDTH))
    return errors


def media_descriptors(plan):
    """plan 里每个媒体/图片描述：(定位说明, 描述对象)。"""
    descriptors = [("sources (%s)" % source["id"], source["media"])
                   for source in plan["sources"]]
    for overlay in plan.get("overlays", []):
        descriptors.extend(
            ("overlays (%s) %s" % (overlay["name"], clip["id"]), clip["image"])
            for clip in overlay["clips"])
    return descriptors


def media_existence_errors(plan, project):
    """媒体、字幕、词账本必须真实存在；消息里原样报出 plan 写的路径。"""
    references = [(where, descriptor["path"])
                  for where, descriptor in media_descriptors(plan)]
    references.extend(("captions[%d]" % index, caption["file"])
                      for index, caption in enumerate(plan.get("captions", [])))
    references.extend(("breaths (%s)" % source_id, written)
                      for source_id, written in plan.get("breaths", {}).items())
    errors = []
    for where, written in references:
        if not file_exists(resolve(written, project)):
            errors.append("%s: 文件不存在：%s" % (where, written))
    return errors


def media_hash_errors(plan, project):
    """媒体描述里的 sha256 必须与文件一致：plan 写成之后媒体变过就要重写 plan。"""
    errors = []
    for where, descriptor in media_descriptors(plan):
        absolute = resolve(descriptor["path"], project)
        if not file_exists(absolute):
            continue
        actual = sha256_file(absolute)
        if actual != descriptor["sha256"].lower():
            errors.append(
                "%s: sha256 与媒体描述不符（%s）：plan 写 %s，文件实为 %s"
                "——媒体在 plan 写成后变过，重做源片准备或重写 plan"
                % (where, descriptor["path"], descriptor["sha256"], actual))
    return errors


def evidence_errors(plan, project, check_media=True):
    """非媒体证据也绑定当前字节；--skip-media 与既有媒体门一样跳过文件读取。"""
    errors = []
    chapters = {chapter["id"] for chapter in plan["chapters"]}
    for index, evidence in enumerate(plan.get("evidence", [])):
        where = "evidence[%d] (%s %s)" % (index, evidence["route"], evidence["kind"])
        if evidence["route"] not in chapters:
            errors.append("%s: route 未在 chapters 声明：%s" % (where, evidence["route"]))
        if not check_media:
            continue
        path = resolve(evidence["path"], project)
        if not file_exists(path):
            errors.append("%s: 证据文件不存在：%s——旧章节计划已失效" % (where, path))
            continue
        actual = sha256_file(path)
        if actual != evidence["sha256"].lower():
            errors.append("%s: sha256 与当前证据文件不符（plan 写 %s，文件实为 %s）"
                          "——旧章节计划已失效，重跑合集 build_plan 并重建草稿"
                          % (where, evidence["sha256"], actual))
    return errors


def cut_point_errors(segments, source_of):
    """入出点以媒体描述里的时长为准（装配不探测）：静帧必须写明长度、从 0 起；
    视频的出点最多容一帧；每段在源片上至少 12 帧。"""
    errors = []
    for index, segment in enumerate(segments):
        kind = kind_of(source_of, segment)
        if kind is None:
            continue
        where = where_segment(index, segment)
        source_id = segment["src"]
        start = float(segment["in"])
        end = segment["out"]
        if kind == "still":
            if end is None:
                errors.append("%s: 静帧 %s 没有时长，out 必须写明"
                              % (where, source_id))
                continue
            if start != 0:
                errors.append("%s: 静帧的入点必须是 0，现在是 %s"
                              % (where, start))
        else:
            media = source_of[source_id]["media"]
            duration, fps = float(media["duration"]), float(media["fps"])
            if start >= duration:
                errors.append("%s: 入点 %s 已到或超出 %s 的时长 %s"
                              % (where, start, source_id, duration))
            if end is not None and end > duration + 1.0 / fps:
                errors.append("%s: 出点 %s 超出 %s 的时长 %s（容差一帧）"
                              % (where, end, source_id, duration))
            if end is None:
                end = duration
        if end <= start:
            errors.append("%s: 出点必须大于入点（in=%s, out=%s）"
                          % (where, start, segment["out"]))
        elif end - start < MIN_SEGMENT_SECONDS - 1e-9:
            errors.append("%s: 在源片上的长度 %.2fs 不足 %ss（12 帧）"
                          % (where, end - start, MIN_SEGMENT_SECONDS))
    return errors


def caption_errors(plan, source_of, played):
    """字幕与气口：只指向已声明的源；讲解段必须自带口播字幕；
    有字幕的源片必须给词级账本。"""
    errors = []
    captioned = set()
    for index, caption in enumerate(plan.get("captions", [])):
        source = source_of.get(caption["src"])
        if source is None:
            errors.append("captions[%d]: src 未在 sources 声明：%s"
                          % (index, caption["src"]))
        elif source["kind"] == "still":
            errors.append("captions[%d]: 静帧 %s 没有时间轴，不能挂字幕"
                          % (index, caption["src"]))
        else:
            captioned.add(caption["src"])
    for source_id in plan.get("breaths", {}):
        source = source_of.get(source_id)
        if source is None:
            errors.append("breaths: %s 未在 sources 声明" % source_id)
        elif source["kind"] != "source":
            errors.append("breaths: %s 不是源片原片，气口只对源片口播有意义"
                          % source_id)
    for source in source_of.values():
        source_id = source["id"]
        if source_id not in played:
            continue
        if source["kind"] == "explain" and source_id not in captioned:
            errors.append("captions: 讲解段 %s 没有字幕文件；"
                          "讲解段的口播必须进原生字幕轨" % source_id)
        if (source["kind"] == "source" and source_id in captioned
                and source_id not in plan.get("breaths", {})):
            errors.append("breaths: 有字幕的源片 %s 必须提供词级转写账本，"
                          "否则切点无法按气口吸附" % source_id)
    return errors


def subtitle_line_error(plan):
    """讲解段字幕线必须留在画布内。"""
    if "explain_subtitle_y" not in plan:
        return None
    value = plan["explain_subtitle_y"]
    line = SUBTITLE_BASE_PX - float(value)
    if 0 < line < HEIGHT:
        return None
    return ("explain_subtitle_y: %s 把讲解段字幕放到了画布外"
            "（字幕行中心在距画布顶 %.0f px 处，应在 0–%d 之间）"
            % (value, line, HEIGHT))


def kind_of(source_of, segment):
    source = source_of.get(segment["src"])
    return None if source is None else source["kind"]


def where_segment(index, segment):
    return "segments[%d] (%s)" % (index, segment["id"])


def chapter_coverage_error(segments, chapters):
    """章节必须按播放顺序连续覆盖全部时间线段，各一次；合规返回 None。"""
    clip_ids = [segment["id"] for segment in segments]
    flattened = [sid for chapter in chapters for sid in chapter["segment_ids"]]
    if flattened == clip_ids:
        return None
    missing = [sid for sid in clip_ids if sid not in flattened]
    unknown = [sid for sid in flattened if sid not in clip_ids]
    repeated = sorted({sid for sid in flattened if flattened.count(sid) > 1})
    details = []
    if missing:
        details.append("漏了 %s" % "、".join(missing))
    if unknown:
        details.append("多出未声明的时间线段 %s" % "、".join(unknown))
    if repeated:
        details.append("重复 %s" % "、".join(repeated))
    if not details:
        details.append("顺序与播放顺序不一致")
    return ("chapters: segment_ids 必须按播放顺序连续覆盖全部时间线段，"
            "各一次、不重不漏——" + "；".join(details))


DRAFT_FILES = ("draft_content.json", "draft_info.json", "draft_meta_info.json")
FOOTAGE_TRACK = "footage"
# 草稿里允许出现的关键帧类型（白名单）。没在实机验证过的类型一律不放行，
# 要用先加进这张表。
ALLOWED_KEYFRAME_TYPES = ("KFTypePositionX", "KFTypePositionY", "KFTypeScaleX",
                          "KFTypeScaleY", "KFTypeRotation", "UNIFORM_SCALE")
FORBIDDEN_KEYFRAME_NOTES = {
    "KFTypeAlpha": "禁用的关键帧类型 KFTypeAlpha：剪映实机上它让不透明的视频段"
                   "整段黑场，淡入淡出请烘焙进素材或改成硬切",
}


def _is_frames(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _positive(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and value > 0)


def _normal(path):
    """比较两条路径是否同一个文件：大小写与斜杠方向不敏感。"""
    return os.path.normcase(os.path.normpath(str(path)))


def audit_draft(draft_dir, plan=None, project=None, check_media=True):
    """审计一份草稿（暂存草稿，或刚装进草稿库、还没在剪映里打开过的草稿）。

    查的是装配能保证的东西：三份 JSON 可解析且草稿名一致；footage 轨首尾相接
    并铺满整条时间线，其它视频轨与字幕轨同轨不重叠、不出时间线；字幕线留在
    画布内；关键帧只用了放行的类型、帧点落在片段内；媒体用绝对路径且存在。
    给了 plan 再对一遍：草稿引用的媒体正是 plan 描述的那些（含 sha256）、
    footage 的段数等于 plan 的时间线段数。返回 (不合规说明, 摘要)。

    剪映一旦打开过草稿就会把它改写成自己的格式，那份草稿归用户，不再审。
    """
    root = Path(draft_dir)
    errors = []
    documents = {}
    for name in DRAFT_FILES:
        try:
            documents[name] = json.loads((root / name).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errors.append("%s：读不了（%s）" % (name, exc))
    content = documents.get("draft_content.json")
    if not isinstance(content, dict):
        return errors, {}
    summary = {"tracks": [], "keyframes": {}, "media": 0,
               "protected_atoms": "not_verified", "protected_atom_segments": 0}
    errors.extend(document_errors(documents))
    materials = content.get("materials")
    if not isinstance(materials, dict):
        materials = {}
    errors.extend(track_errors(content, materials, summary))
    errors.extend(keyframe_type_errors(content, "$"))
    errors.extend(media_errors(content, documents.get("draft_meta_info.json"),
                               check_media, summary))
    if isinstance(plan, dict):
        plan_errors = validate_plan(plan, project, check_media=check_media,
                                    verify_sha256=check_media)
        errors.extend(plan_errors)
        if not plan_errors:
            errors.extend(plan_cross_errors(plan, project, content))
            errors.extend(fill_transform_errors(plan, project, content))
            errors.extend(protected_atom_source_errors(
                plan, project, content, summary))
    return errors, summary


def fill_transform_errors(plan, project, content):
    """声明了 fit=fill 的源，它的片段 scale 与 transform 必须等于独立复算的结果。

    这里不调用装配的函数，从几何重新推一遍——装配算错时审计不能再跟着错：
      contain 倍率 k = min(画布宽/源宽, 画布高/源高)
      填充倍率 s = max(画布宽/(源宽·k), 画布高/(源高·k))
      片段以自己的中心为基准平移，锚点（源像素，缺省画面中心）离源片中心多远，
      片段就往反方向挪多远；剪映单位是半画布、y 向上为正：
        transform.x = (源宽/2 − 锚点x)·k·s / (画布宽/2)
        transform.y = −(源高/2 − 锚点y)·k·s / (画布高/2)
    没声明 fit 的源不查（恒等变换，由其余审计兜底）。
    """
    canvas = content.get("canvas_config") or {}
    if not _positive(canvas.get("width")) or not _positive(canvas.get("height")):
        return []
    canvas_w, canvas_h = canvas["width"], canvas["height"]
    # 媒体路径 → 声明了 fit 的源
    wanted = {}
    for source in plan["sources"]:
        if "fit" in source:
            wanted[_normal(resolve(source["media"]["path"], project))] = source
    if not wanted:
        return []
    materials = {item.get("id"): item
                 for item in (content.get("materials") or {}).get("videos") or []
                 if isinstance(item, dict)}
    footage = [track for track in content.get("tracks") or []
               if isinstance(track, dict) and track.get("name") == FOOTAGE_TRACK
               and track.get("type") == "video"]
    errors = []
    for position, segment in enumerate(footage[0].get("segments") or []) \
            if len(footage) == 1 else []:
        material = materials.get(segment.get("material_id"))
        if not isinstance(material, dict):
            continue
        source = wanted.get(_normal(material.get("path", "")))
        if source is None:
            continue
        media, fit = source["media"], source["fit"]
        where = "tracks[0] (footage).segments[%d]" % position
        if fit.get("mode") != "fill":
            continue
        w, h = float(media["width"]), float(media["height"])
        k = min(canvas_w / w, canvas_h / h)
        s = max(canvas_w / (w * k), canvas_h / (h * k))
        anchor = fit.get("anchor", [w / 2, h / 2])
        expect_x = (w / 2 - float(anchor[0])) * k * s / (canvas_w / 2)
        expect_y = -(h / 2 - float(anchor[1])) * k * s / (canvas_h / 2)
        clip = segment.get("clip") or {}
        scale, transform = clip.get("scale") or {}, clip.get("transform") or {}
        uniform = segment.get("uniform_scale") or {}
        for label, actual, expected in (
                ("scale.x", scale.get("x"), s), ("scale.y", scale.get("y"), s),
                ("transform.x", transform.get("x"), expect_x),
                ("transform.y", transform.get("y"), expect_y),
                ("uniform_scale.value", uniform.get("value"), s)):
            if (not isinstance(actual, (int, float)) or isinstance(actual, bool)
                    or abs(actual - expected) > 1e-4):
                errors.append(
                    "%s: 源 %s 声明了 fit=fill，clip.%s 应为 %.6f，现在是 %r"
                    "——缩放与位移写错了，横屏源盖不住画布或锚点不在画布中心"
                    % (where, source["id"], label, expected, actual))
        if uniform.get("on") is not True:
            errors.append("%s: 源 %s 声明了 fit=fill，uniform_scale.on 必须为 true，"
                          "否则剪映界面会把两轴缩放拆开" % (where, source["id"]))
    return errors


def document_errors(documents):
    """fps、duration 为正；三份 JSON 的草稿名一致。"""
    errors = []
    content = documents["draft_content.json"]
    if not _positive(content.get("fps")) or not _positive(content.get("duration")):
        errors.append("draft_content.json: fps 与 duration 必须为正数")
    for name, other, key in (("draft_info.json", "draft_info.json", "name"),
                             ("draft_meta_info.json", "draft_meta_info.json",
                              "draft_name")):
        document = documents.get(other)
        if isinstance(document, dict) and document.get(key) != content.get("name"):
            errors.append("%s: 草稿名（%s）与 draft_content.json（%s）不一致"
                          % (name, document.get(key), content.get("name")))
    return errors


def track_errors(content, materials, summary):
    """footage 轨首尾相接、铺满时间线；其它轨同轨不重叠、不出时间线；
    倍速与变速素材一致；关键帧落在片段内；字幕线留在画布内。"""
    tracks = content.get("tracks")
    if not isinstance(tracks, list) or not tracks:
        return ["draft_content.json: tracks 不能为空"]
    duration = content.get("duration") if _positive(content.get("duration")) \
        else None
    canvas = content.get("canvas_config") or {}
    canvas_width = canvas.get("width") if _positive(canvas.get("width")) else WIDTH
    canvas_height = canvas.get("height") if _positive(canvas.get("height")) else HEIGHT
    speeds = {item.get("id"): item.get("speed")
              for item in (materials.get("speeds") or [])
              if isinstance(item, dict)}
    texts = {item.get("id"): item for item in (materials.get("texts") or [])
             if isinstance(item, dict)}
    footage = [track for track in tracks if isinstance(track, dict)
               and track.get("name") == FOOTAGE_TRACK
               and track.get("type") == "video"]
    if len(footage) != 1:
        missing = ["tracks: 必须有且只有一条 footage 视频轨，现在 %d 条"
                   % len(footage)]
    else:
        missing = []
    videos = [track for track in tracks if isinstance(track, dict)
              and track.get("type") == "video"]
    if videos and videos[0].get("name") != FOOTAGE_TRACK:
        missing.append("tracks: footage 必须排在第一条视频轨（最底层）")

    errors = []
    for index, track in enumerate(tracks):
        if not isinstance(track, dict):
            errors.append("tracks[%d]: 必须是 object" % index)
            continue
        name, kind = str(track.get("name")), track.get("type")
        is_footage = kind == "video" and name == FOOTAGE_TRACK
        segments = track.get("segments")
        if not isinstance(segments, list):
            errors.append("tracks[%d] (%s): segments 必须是数组" % (index, name))
            continue
        label = "字幕轨" if kind == "text" else "叠加图层轨"
        summary["tracks"].append("%s(%s,%d)" % (name, kind, len(segments)))
        cursor = 0
        for position, segment in enumerate(segments):
            where = "tracks[%d] (%s).segments[%d]" % (index, name, position)
            if not isinstance(segment, dict):
                errors.append("%s: 必须是 object" % where)
                continue
            span = segment.get("target_timerange") or {}
            start, length = span.get("start"), span.get("duration")
            if (not _is_frames(start) or not _is_frames(length)
                    or start < 0 or length <= 0):
                errors.append("%s: target_timerange 非法（start=%s, duration=%s）"
                              % (where, start, length))
                continue
            end = start + length
            if is_footage and start != cursor:
                errors.append("%s: footage 轨存在间隙或重叠（上一段结束于 %d，"
                              "这段从 %d 开始）" % (where, cursor, start))
            elif start < cursor:
                errors.append("%s: %s重叠（上一段结束于 %d，这段从 %d 开始）"
                              % (where, label, cursor, start))
            cursor = end
            if duration is not None and end > duration:
                errors.append("%s: 超出草稿时长（结束于 %d，duration=%d）"
                              % (where, end, duration))
            if kind == "video":
                for reference in segment.get("extra_material_refs") or []:
                    if reference in speeds and speeds[reference] != segment.get("speed"):
                        errors.append("%s: 片段倍速 %s 与变速素材不一致（素材是 %s）"
                                      % (where, segment.get("speed"),
                                         speeds[reference]))
                if is_footage:
                    errors.extend(source_length_error(
                        segment, length, content.get("fps"), where))
            errors.extend(keyframe_errors(
                segment.get("common_keyframes"), length, where, summary))
            if kind == "text":
                errors.extend(subtitle_errors(
                    segment, texts.get(segment.get("material_id")), where,
                    canvas_width, canvas_height))
        if is_footage and duration is not None and segments and cursor != duration:
            errors.append("tracks[%d] (%s): footage 末端 %d 必须等于草稿时长"
                          "（duration=%d）" % (index, name, cursor, duration))
    return missing + errors


def source_length_error(segment, length, fps, where):
    """源片上取的时长除以倍速，就是成片上应占的时长。

    倍速为 1 时两边按帧算必须严格相等（只容微秒取整的 1–2 µs）——旧装配曾让
    它们差一帧；倍速不为 1 时成片长度要取整到帧，容一帧。
    """
    source = (segment.get("source_timerange") or {}).get("duration")
    speed = segment.get("speed", 1.0)
    if not _is_frames(source) or not _positive(speed) or not _positive(fps):
        return []
    expected = source / speed
    tolerance = 2 if speed == 1 else 1_000_000 / fps + 1
    if abs(length - expected) <= tolerance:
        return []
    return ["%s: 源片上取 %.3fs、倍速 %s，成片上应占 %.3fs，现在是 %.3fs"
            "——倍速为 1 的片段两边必须一样长，差出来的就是黑场或重叠"
            % (where, source / 1e6, speed, expected / 1e6, length / 1e6)]


def keyframe_errors(groups, length, where, summary):
    """每组关键帧至少一个帧点，time_offset 落在片段时长内且递增，values 是数值。"""
    errors = []
    for group in groups or []:
        if not isinstance(group, dict):
            errors.append("%s: 关键帧组必须是 object" % where)
            continue
        property_type = str(group.get("property_type"))
        summary["keyframes"][property_type] = summary["keyframes"].get(
            property_type, 0) + 1
        points = group.get("keyframe_list")
        if not isinstance(points, list) or not points:
            errors.append("%s: 关键帧组 %s 没有帧点" % (where, property_type))
            continue
        offsets = []
        for frame in points:
            offset = frame.get("time_offset") if isinstance(frame, dict) else None
            if not _is_frames(offset) or offset > length:
                errors.append("%s: 关键帧 %s 的 time_offset=%s 超出片段时长 %d"
                              % (where, property_type, offset, length))
            else:
                offsets.append(offset)
            values = frame.get("values") if isinstance(frame, dict) else None
            if (not isinstance(values, list) or not values
                    or not all(_positive_or_zero(v) for v in values)):
                errors.append("%s: 关键帧 %s 的 values 必须是数值数组"
                              % (where, property_type))
        if offsets != sorted(offsets):
            errors.append("%s: 关键帧 %s 的时间必须递增" % (where, property_type))
    return errors


def _positive_or_zero(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def keyframe_type_errors(value, path):
    """整份草稿递归查 property_type：只放行白名单，KFTypeAlpha 点名说明原因。"""
    errors = []
    if isinstance(value, dict):
        property_type = value.get("property_type")
        if isinstance(property_type, str) and property_type not in ALLOWED_KEYFRAME_TYPES:
            note = FORBIDDEN_KEYFRAME_NOTES.get(
                property_type, "未放行的关键帧类型 %s：没在实机验证过，"
                "要用先加进 audit_draft 的白名单" % property_type)
            errors.append("%s.%s: %s" % (path, property_type, note))
        for key, child in value.items():
            errors.extend(keyframe_type_errors(child, "%s.%s" % (path, key)))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            errors.extend(keyframe_type_errors(child, "%s[%d]" % (path, index)))
    return errors


def subtitle_errors(segment, material, where, canvas_width=WIDTH,
                    canvas_height=HEIGHT):
    """字幕线留在画布内；字体字号、真实折行、底框与文案一致。"""
    errors = []
    text, styles = "", []
    if not isinstance(material, dict):
        errors.append("%s: 字幕素材不存在（material_id=%s）"
                      % (where, segment.get("material_id")))
    else:
        try:
            data = json.loads(material.get("content") or "{}")
        except (ValueError, AttributeError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        text = str(data.get("text", ""))
        lines = text.split("\n")
        if len(lines) > SUBTITLE_MAX_LINES:
            errors.append(
                "%s: 原生字幕单条最多 %d 行，实际 %d 行；文本=%r"
                % (where, SUBTITLE_MAX_LINES, len(lines), text))
        styles = data.get("styles") if isinstance(data.get("styles"), list) else []
        if not text.strip():
            errors.append("%s: 字幕文案为空" % where)
        if material.get("recognize_text") != text:
            errors.append("%s: recognize_text 与换行后的字幕文案不一致" % where)
        if not styles:
            errors.append("%s: 字幕样式缺失" % where)
        for index, style in enumerate(styles):
            if not isinstance(style, dict):
                errors.append("%s: styles[%d] 不是 object" % (where, index))
                continue
            if style.get("size") != jianying_writer.SUBTITLE_FONT_SIZE:
                errors.append("%s: 字幕字号必须为 10，现在是 %r"
                              % (where, style.get("size")))
            font = style.get("font")
            if not isinstance(font, dict):
                font = {}
            if font.get("id") != jianying_writer.SUBTITLE_FONT_ID:
                errors.append("%s: 字幕字体必须为%s（id=%s）"
                              % (where, jianying_writer.SUBTITLE_FONT_NAME,
                                 jianying_writer.SUBTITLE_FONT_ID))
        if styles and isinstance(styles[0], dict):
            if styles[0].get("range") != [0, len(text)]:
                errors.append("%s: 字幕样式范围必须覆盖真实换行文本" % where)

            font = styles[0].get("font")
            font_path = font.get("path") if isinstance(font, dict) else None
            if not isinstance(font_path, str) or not font_path.strip():
                errors.append("%s: 字幕字体路径 path 必须是非空字符串" % where)
                font_path = None
            font_px = jianying_writer.subtitle_font_px(canvas_height)
            measure = jianying_writer._measure_font(font_px, font_path)
            content_max = jianying_writer.subtitle_content_width_px(canvas_width)
            widths = [jianying_writer._cue_text_width(line, measure, font_px)
                      for line in lines]
            for index, (line, width) in enumerate(zip(lines, widths)):
                if width > content_max + 0.5:
                    errors.append("%s: 字幕第 %d 文本行超宽（%.0fpx > %.0fpx）：%r"
                                  % (where, index + 1, width, content_max,
                                     line[:24]))

            actual_w = material.get("background_width")
            required_w = max(widths, default=0.0) \
                + 2 * jianying_writer.SUBTITLE_CSS["padding_x"]
            max_w = jianying_writer.subtitle_max_width_px(canvas_width)
            if not _positive_or_zero(actual_w) \
                    or actual_w * canvas_width + 1 < required_w:
                errors.append("%s: 字幕底框宽度容不下换行文本（需要 %.0fpx）"
                              % (where, required_w))
            elif actual_w * canvas_width > max_w + 1:
                errors.append("%s: 字幕底框宽度超出画布安全边距（%.0fpx > %.0fpx）"
                              % (where, actual_w * canvas_width, max_w))
            actual_h = material.get("background_height")
            required_h = len(lines) * font_px * jianying_writer.SUBTITLE_CSS["line_height"] \
                + 2 * jianying_writer.SUBTITLE_CSS["padding_y"]
            if not _positive_or_zero(actual_h) \
                    or actual_h * canvas_height + 2 < required_h:
                errors.append("%s: 字幕底框高度容不下 %d 个文本行（需要 %.0fpx）"
                              % (where, len(lines), required_h))
            expected_max = round(
                jianying_writer.subtitle_max_width_px(canvas_width) / canvas_width, 4)
            actual_max = material.get("line_max_width")
            if not _positive_or_zero(actual_max) \
                    or abs(actual_max - expected_max) > 0.0002:
                errors.append("%s: 字幕折行宽度应为 %.4f，现在是 %r"
                              % (where, expected_max, actual_max))
    transform = (segment.get("clip") or {}).get("transform") or {}
    for axis in ("x", "y"):
        value = transform.get(axis, 0)
        if not isinstance(value, (int, float)) or isinstance(value, bool) \
                or not -1 < value < 1:
            errors.append("%s: 字幕线超出画布（transform.%s=%s，"
                          "取值应在 -1 到 1 之间）" % (where, axis, value))
    return errors


def media_errors(content, meta, check_media, summary):
    """草稿引用的媒体必须用绝对路径（剪映不解析相对路径），且文件存在。"""
    references = []
    videos = ((content.get("materials") or {}).get("videos") or [])
    for material in videos:
        if isinstance(material, dict):
            references.append(("materials.videos (%s)" % material.get(
                "material_name") or material.get("path"), material.get("path")))
    if isinstance(meta, dict):
        for group in meta.get("draft_materials") or []:
            if isinstance(group, dict):
                references.extend(
                    ("draft_materials", item.get("file_Path"))
                    for item in group.get("value") or []
                    if isinstance(item, dict))
    summary["media"] = len({path for _, path in references if isinstance(path, str)})
    errors = []
    for where, path in references:
        if not isinstance(path, str) or not path:
            errors.append("%s: 媒体缺路径" % where)
        elif not Path(path).is_absolute():
            errors.append("%s: 媒体必须使用绝对路径（剪映不解析相对路径，"
                          "会显示素材丢失）：%s" % (where, path))
        elif check_media and not file_exists(path):
            errors.append("%s: 媒体文件不存在：%s" % (where, path))
    return errors


def plan_cross_errors(plan, project, content):
    """草稿与 plan 对得上：媒体正是 plan 描述的那些，footage 段数等于时间线段数，
    视频轨名与 plan 的叠加图层一致。调用前 plan 必须已通过校验。"""
    project = Path(project) if project is not None else Path.cwd()
    errors = []
    expected = {_normal(resolve(descriptor["path"], project))
                for _, descriptor in media_descriptors(plan)}
    actual = set()
    for material in ((content.get("materials") or {}).get("videos") or []):
        if isinstance(material, dict) and isinstance(material.get("path"), str):
            actual.add(_normal(material["path"]))
    for path in sorted(expected - actual):
        errors.append("草稿里没有 plan 的媒体：%s" % path)
    for path in sorted(actual - expected):
        errors.append("草稿引用了 plan 之外的媒体：%s" % path)
    footage = [track for track in content.get("tracks") or []
               if isinstance(track, dict) and track.get("name") == FOOTAGE_TRACK
               and track.get("type") == "video"]
    count = len(footage[0].get("segments") or []) if len(footage) == 1 else 0
    if count != len(plan["segments"]):
        errors.append("footage 轨有 %d 段，plan 有 %d 条时间线段："
                      "这份草稿不是这份 plan 装出来的" % (count, len(plan["segments"])))
    wanted = [FOOTAGE_TRACK] + [overlay["name"] for overlay in plan.get("overlays", [])]
    found = [str(track.get("name")) for track in content.get("tracks") or []
             if isinstance(track, dict) and track.get("type") == "video"]
    if found != wanted:
        errors.append("视频轨与 plan 不符：草稿是 %s，plan 应为 %s"
                      % (" > ".join(found), " > ".join(wanted)))
    return errors


def _newline_offsets(text):
    """每个换行在「去掉全部换行后的文本」中的字符偏移。"""
    offsets = []
    position = 0
    for line in text.split("\n")[:-1]:
        position += len(line)
        offsets.append(position)
    return offsets


def protected_atom_source_errors(plan, project, content, summary):
    """用 plan 的真实装配映射回源 cue，查 writer 新增换行是否截断保护原子。

    不能只在草稿里删掉换行再匹配：源 cue 本来就可能写成 ``5.10c\n10c``，
    那两个相邻原子都合法。这里复用 build_draft.assemble 的源时间→成片时间
    映射，并排除源 cue 已有的换行，只检查实际新增的布局断点。
    """
    try:
        # 延迟导入避免模块初始化环；assemble 是纯装配，不写草稿或媒体。
        from build_draft import BuildInputError, assemble
        timeline, _report = assemble(plan, project)
    except (BuildInputError, OSError, ValueError, TypeError, KeyError) as exc:
        return ["保护原子审计 not_verified：无法按 plan 回源字幕（%s）" % exc]

    expected = [cue for cue in timeline["texts"] if cue["text"].strip()]
    tracks = [(index, track) for index, track in enumerate(content.get("tracks") or [])
              if isinstance(track, dict) and track.get("type") == "text"
              and track.get("name") == "Subtitles"]
    if not expected and not tracks:
        summary["protected_atoms"] = "verified"
        return []
    if len(tracks) != 1:
        return ["保护原子审计 not_verified：需要且只能有一条 Subtitles 原生文本轨，"
                "现在 %d 条" % len(tracks)]

    track_index, track = tracks[0]
    segments = track.get("segments")
    if not isinstance(segments, list) or len(segments) != len(expected):
        count = len(segments) if isinstance(segments, list) else "非法"
        return ["保护原子审计 not_verified：Subtitles 有 %s 段，plan 回源得到 %d 段"
                % (count, len(expected))]

    materials = {item.get("id"): item
                 for item in (content.get("materials") or {}).get("texts") or []
                 if isinstance(item, dict)}
    errors = []
    complete = True
    checked = 0
    for position, (cue, segment) in enumerate(zip(expected, segments)):
        where = "tracks[%d] (Subtitles).segments[%d]" % (track_index, position)
        if not isinstance(segment, dict):
            complete = False
            continue
        span = segment.get("target_timerange") or {}
        expected_start = round(cue["start"] * 1_000_000 / FPS)
        expected_duration = round(cue["end"] * 1_000_000 / FPS) - expected_start
        if span.get("start") != expected_start \
                or span.get("duration") != expected_duration:
            errors.append(
                "%s: 保护原子审计 not_verified：字幕时间与 plan 源 cue 对不上"
                % where)
            complete = False
            continue
        material = materials.get(segment.get("material_id"))
        try:
            data = json.loads(material.get("content") or "{}")
            actual = str(data["text"])
        except (AttributeError, TypeError, ValueError, KeyError):
            complete = False
            continue

        # writer 先 strip，再统一 CRLF/CR；除此之外只允许布局换行差异。
        source = cue["text"].strip().replace("\r\n", "\n").replace("\r", "\n")
        if actual.replace("\n", "") != source.replace("\n", ""):
            errors.append("%s: 字幕文本与 plan 源 cue 不一致，只允许布局换行差异；"
                          "源 cue=%r，草稿=%r" % (where, source, actual))
            complete = False
            continue

        source_breaks = set(_newline_offsets(source))
        actual_breaks = _newline_offsets(actual)
        added_breaks = set(actual_breaks) - source_breaks
        compact = source.replace("\n", "")
        for match in jianying_writer.PROTECTED_ATOM_RE.finditer(compact):
            crossed = sorted(offset for offset in added_breaks
                             if match.start() < offset < match.end())
            if crossed:
                lines = [actual_breaks.index(offset) + 1 for offset in crossed]
                errors.append(
                    "%s: 保护原子被布局换行截断：%r（在第 %s 行后；源 cue=%r）"
                    % (where, match.group(0),
                       "、".join(str(line) for line in lines), source))
        checked += 1

    summary["protected_atom_segments"] = checked
    if complete:
        # verified 表示每个字幕段都已回源检查；是否有违规仍看 errors。
        summary["protected_atoms"] = "verified"
    return errors


def _report(errors, label, as_json, summary=None):
    if as_json:
        print(json.dumps({"ok": not errors, "errors": errors,
                          "summary": summary or {}}, ensure_ascii=False,
                         indent=1))
    else:
        for error in errors:
            print(error)
        if summary is not None:
            print("tracks: %s" % " ".join(summary.get("tracks", [])))
            keyframes = " ".join("%s×%d" % item for item in
                                 sorted(summary.get("keyframes", {}).items()))
            print("keyframes: %s" % (keyframes or "无"))
            print("media: %d 个素材" % summary.get("media", 0))
            print("protected_atoms: %s（source_segments=%d）"
                  % (summary.get("protected_atoms", "not_verified"),
                     summary.get("protected_atom_segments", 0)))
        print("%s：%s" % (label, "通过" if not errors
                          else "%d 处不合规" % len(errors)))
    return 1 if errors else 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(
        description="剪映草稿装配的审计：章节计划校验与草稿审计。")
    parser.add_argument("draft_dir", nargs="?",
                        help="草稿目录（暂存草稿或已安装的草稿）；不给则只校验 --plan")
    parser.add_argument("--plan", type=Path,
                        help="章节计划 chapter_plan_v1 的路径；配草稿目录时逐项核对")
    parser.add_argument("--project", type=Path,
                        help="plan 里相对路径的基准目录（项目目录）；"
                             "默认取 plan 所在目录的上一级")
    parser.add_argument("--skip-media", action="store_true",
                        help="不查媒体文件是否存在")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出")
    args = parser.parse_args(argv)
    if args.draft_dir is None and args.plan is None:
        parser.error("要么给草稿目录，要么给 --plan")

    plan, project = None, None
    if args.plan is not None:
        try:
            plan = json.loads(args.plan.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print("plan: 读不了 %s：%s" % (args.plan, exc))
            return 2
        project = (args.project if args.project is not None
                   else args.plan.resolve().parent.parent)

    if args.draft_dir is None:
        errors = validate_plan(plan, project, check_media=not args.skip_media)
        return _report(errors, "plan %s" % args.plan, args.json)

    errors, summary = audit_draft(args.draft_dir, plan, project,
                                  check_media=not args.skip_media)
    return _report(errors, "草稿 %s" % args.draft_dir, args.json, summary)


if __name__ == "__main__":
    raise SystemExit(main())
