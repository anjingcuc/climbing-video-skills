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

# 草稿画布与时间线：竖屏 1080×1920、30 fps；入出点按秒写，落到帧上再交给剪映。
FPS = 30
WIDTH, HEIGHT = 1080, 1920
# 字幕的纵向位置（相对默认底位的像素偏移，y 向上）：源片口播在 72% 线，
# 讲解段口播在 88% 线；默认底位在距画布顶 1728 px 处。
SUBTITLE_BASE_PX = 1728.0
SUBTITLE_LINE = {"source": 345.6, "explain": 38.4}
# 一段时间线段在源片上至少这么长（12 帧）。
MIN_SEGMENT_SECONDS = 0.4

SCHEMA_PATH = (Path(__file__).resolve().parents[1] / "contracts"
               / "chapter_plan_v1.schema.json")
# 保留角色：这些时间线段只能引用源片原片（hook 与 replay 的窗口在气口吸附时只向外扩）。
ROLES_ON_SOURCE = ("hook", "main", "replay")
# 这些保留角色只能引用讲解段：review 是教练点评段。
ROLES_ON_EXPLAIN = ("review", "explain")
RESERVED_ROLES = ROLES_ON_SOURCE + ROLES_ON_EXPLAIN + ("title",)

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
    except ImportError:
        raise SystemExit(
            "plan 校验需要 jsonschema：请用带 jsonschema 的 Python 运行"
            "（base Python 3.13 自带），或先 pip install jsonschema")
    validator = jsonschema.Draft202012Validator(load_schema())
    errors = ["schema: %s：%s" % (error.json_path, error.message)
              for error in validator.iter_errors(plan)]
    if len(errors) > limit:
        errors = errors[:limit] + ["schema: ……另有 %d 条形状错误"
                                   % (len(errors) - limit)]
    return errors


def validate_plan(plan, project=None, check_media=True, verify_sha256=False):
    """装配前把 plan 查透，返回不合规说明（空表 = 通过）。

    形状不对时只报形状错误——跨字段规则在残缺的 plan 上无从查起。
    check_media 查媒体、字幕、词账本文件是否存在；verify_sha256 再核对
    媒体描述里的哈希（装配自己不核对，它只信 plan）。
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
    return errors


def overlay_errors(plan, segments):
    """叠加图层：图层名不重复；片段 id 与时间线段共用一个 id 空间；
    图片必须全画布；进度条填充必须属于某一章、左缘在画布内。"""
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
    for index, overlay in enumerate(plan.get("overlays", [])):
        for position, clip in enumerate(overlay["clips"]):
            where = "overlays[%d] (%s).clips[%d] (%s)" % (
                index, overlay["name"], position, clip["id"])
            if "chapter" in clip and clip["chapter"] not in chapter_ids:
                errors.append("%s: chapter 未在 chapters 声明：%s"
                              % (where, clip["chapter"]))
            image = clip["image"]
            if (image["width"], image["height"]) != (WIDTH, HEIGHT):
                errors.append("%s: 叠加图层必须是全画布 %d×%d 的图片，现在是 %d×%d"
                              % (where, WIDTH, HEIGHT, image["width"],
                                 image["height"]))
            if "sweep_left" not in clip:
                continue
            if "chapter" not in clip:
                errors.append("%s: sweep_left 只对按章铺设的片段有意义"
                              "（span=all 的片段请去掉它）" % where)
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


def _report(errors, label, as_json):
    if as_json:
        print(json.dumps({"ok": not errors, "errors": errors},
                         ensure_ascii=False, indent=1))
    else:
        for error in errors:
            print(error)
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
                        help="章节计划 chapter_plan_v1 的路径")
    parser.add_argument("--project", type=Path,
                        help="plan 里相对路径的基准目录（项目目录）；"
                             "默认取 plan 所在目录的上一级")
    parser.add_argument("--skip-media", action="store_true",
                        help="不查媒体文件是否存在")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出")
    args = parser.parse_args(argv)
    if args.draft_dir is None and args.plan is None:
        parser.error("要么给草稿目录，要么给 --plan")

    if args.draft_dir is None:
        try:
            plan = json.loads(args.plan.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print("plan: 读不了 %s：%s" % (args.plan, exc))
            return 2
        project = args.project if args.project is not None \
            else args.plan.resolve().parent.parent
        errors = validate_plan(plan, project, check_media=not args.skip_media)
        return _report(errors, "plan %s" % args.plan, args.json)

    parser.error("草稿审计尚未接入")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
