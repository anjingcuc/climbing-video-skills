# -*- coding: utf-8 -*-
"""build_draft.py — 章节计划（chapter_plan_v1）→ 暂存草稿（staging）。

零转码：源片与讲解段成片按绝对路径链接进草稿，裁剪只落在片段的入出点上。
装配只信 plan 里内嵌的媒体描述，不开打、不探测媒体；口播字幕落在剪映的
原生文本轨上，逐句可改。

用法：
    python build_draft.py --plan <项目>/draft/plan.json [--out 暂存目录]
                          [--name 草稿名] [--project 项目目录]
写出 <out>/draft_content.json、draft_info.json、draft_meta_info.json
（交给 install_draft.py 装进草稿库）与 timeline.json（装配结果：成片上的
时间线段、章节窗口、气口吸附记录）。plan 里的相对路径相对项目目录解析，
项目目录默认取 plan 所在目录的上一级；默认 <out> 是 <项目>/draft/staging，
默认草稿名是 route_id。

退出码：0 装好；1 plan 不合规（逐条列出，什么都不写）；2 输入读不了。
"""
import argparse
import json
import sys
import uuid
from pathlib import Path

import audit_draft
import jianying_writer

FPS = audit_draft.FPS
WIDTH = audit_draft.WIDTH
HEIGHT = audit_draft.HEIGHT
# 一条字幕落在某段时间线段里的部分不足这么长就丢弃（切点附近的半句）。
MIN_CAPTION_SECONDS = 0.3
TIMELINE_NAME = "timeline.json"
# 气口吸附：在计划切点前后 1.2 s 内找词界，吸附后留 0.04 s 余量。
BREATH_WINDOW_SECONDS = 1.2
BREATH_PAD_SECONDS = 0.04
# 这些角色的窗口在气口吸附时只向外扩：钩子与回放不能吃掉动作。
ROLES_THAT_ONLY_WIDEN = ("hook", "replay")


class BuildInputError(Exception):
    """plan 引用的字幕或词账本读不了、或不是约定的形状。"""


def frames(seconds):
    return int(round(seconds * FPS))


def read_json_file(path, what):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BuildInputError("%s读不了：%s（%s）" % (what, path, exc))


def load_cues(path, what):
    """字幕文件 → [{start, end, text, lines?}]：顶层数组或带 cues 的对象。

    producer 给出 lines 时，它是必须保留的显式布局；这里校验文本与行数契约，
    宽度、两行上限和保护原子由 writer 用实际字体继续验收。
    """
    document = read_json_file(path, what)
    cues = document.get("cues") if isinstance(document, dict) else document
    if not isinstance(cues, list):
        raise BuildInputError(
            "%s不是字幕数组，也不是带 cues 数组的对象：%s" % (what, path))
    parsed = []
    for index, cue in enumerate(cues):
        try:
            start, end = float(cue["start"]), float(cue["end"])
            text = str(cue["text"])
        except (KeyError, TypeError, ValueError):
            raise BuildInputError("%s第 %d 条缺 start / end / text，或不是数：%s"
                                  % (what, index, path))
        item = {"start": start, "end": end, "text": text}
        if "lines" in cue:
            lines = cue["lines"]
            if not isinstance(lines, list) or not lines \
                    or any(not isinstance(line, str) or not line
                           or "\n" in line or "\r" in line for line in lines):
                raise BuildInputError(
                    "%s第 %d 条 lines 必须是非空单行字符串数组：%s"
                    % (what, index, path))
            if "".join(lines) != text:
                raise BuildInputError(
                    "%s第 %d 条 lines 拼接后与 text 不一致：%s"
                    % (what, index, path))
            line_count = cue.get("line_count", len(lines))
            if not isinstance(line_count, int) or isinstance(line_count, bool) \
                    or line_count != len(lines):
                raise BuildInputError(
                    "%s第 %d 条 line_count 必须等于 len(lines)：%s"
                    % (what, index, path))
            item["lines"] = list(lines)
        parsed.append(item)
    return parsed


def load_words(path, what):
    """词级账本 → [(词首, 词尾), ...]，按时间排序。

    只认 climbing-transcribe 的 transcript.json 形状：顶层 words 数组，
    每项带 start、end。旧转写引擎的嵌套 words.json 已退役。
    """
    document = read_json_file(path, what)
    if not isinstance(document, dict) or not isinstance(
            document.get("words"), list):
        if isinstance(document, dict) and "segments" in document:
            raise BuildInputError(
                "%s是旧转写引擎的 words.json（segments[].words 嵌套），该格式"
                "已退役；请改用 climbing-transcribe 的 subs/transcript.json"
                "（顶层 words 数组）：%s" % (what, path))
        raise BuildInputError("%s不是词级账本（要有顶层 words 数组）：%s"
                              % (what, path))
    words = []
    for word in document["words"]:
        if word.get("start") is None or word.get("end") is None:
            continue
        words.append((float(word["start"]), float(word["end"])))
    words.sort()
    return words


def assemble(plan, project):
    """纯装配：plan → (writer 的时间线, 装配报告)。不读媒体，只读字幕与词账本。"""
    project = Path(project)
    source_of = {source["id"]: source for source in plan["sources"]}
    cuts = [dict(segment, kind=source_of[segment["src"]]["kind"])
            for segment in plan["segments"]]
    breath_snaps = []
    if plan.get("breaths"):
        words_of = {
            source_id: load_words(audit_draft.resolve(written, project),
                                  "气口词账本（%s）" % source_id)
            for source_id, written in plan["breaths"].items()
            if source_id in source_of}
        breath_snaps = snap_breaths(cuts, words_of)

    files = []
    clips = []
    at = 0
    for index, segment in enumerate(cuts):
        source = source_of[segment["src"]]
        media = source["media"]
        still = source["kind"] == "still"
        start = float(segment["in"])
        end = (float(media["duration"]) if segment["out"] is None
               else float(segment["out"]))
        if not still:
            end = min(end, float(media["duration"]))
        if end - start < audit_draft.MIN_SEGMENT_SECONDS - 1e-9:
            raise BuildInputError(
                "气口吸附后 segments[%d] (%s) 在源片上只剩 %.2fs（入点 %s，出点 %s），"
                "不足 %ss：把 plan 的切点挪到词界附近，或检查词账本"
                % (index, segment["id"], end - start, start, end,
                   audit_draft.MIN_SEGMENT_SECONDS))
        speed = float(segment.get("speed", 1.0))
        # 入出点先落到帧上，成片上的长度由帧数除以倍速得到：倍速为 1 时
        # 源片上取多少帧、成片上就占多少帧，不留一帧的黑场或重叠。
        in_frame = frames(start)
        out_frame = max(in_frame + 1, frames(end))
        length = max(1, frames((out_frame - in_frame) / FPS / speed))
        files.append({
            "id": source["id"],
            "path": str(audit_draft.resolve(media["path"], project)),
            "duration_frames": frames(end - start if still else media["duration"]),
            "video": {"w": media["width"], "h": media["height"], "still": still},
        })
        clips.append({
            "id": segment["id"], "name": source["id"], "file_id": source["id"],
            "role": segment["role"], "kind": source["kind"],
            "start": at, "end": at + length,
            "in": in_frame, "out": out_frame,
            "enabled": True, "volume": 0 if still else 1, "speed": speed,
            "transform": fill_transform(media, source.get("fit")),
        })
        at += length

    texts = place_captions(plan, project, clips, source_of)
    chapters = resolve_chapters(plan["chapters"], clips)
    layers = overlay_tracks(plan.get("overlays", []), project, chapters, clips, at)
    for layer in layers:
        files.extend(layer["files"])
    timeline = {"fps": FPS, "width": WIDTH, "height": HEIGHT,
                "duration_frames": at, "files": files,
                "video": [{"name": "footage", "enabled": True, "clips": clips}]
                + [layer["track"] for layer in layers],
                "audio": [], "texts": texts, "chapters": chapters,
                "breath_snaps": breath_snaps}
    report = {"clips": len(clips), "duration_frames": at, "texts": len(texts),
              "chapters": len(chapters), "breath_snaps": breath_snaps,
              "sweeps": [layer["sweeps"] for layer in layers]}
    return timeline, report


def fill_transform(media, fit):
    """源的画面适配 → 片段变换（画布像素；writer 再换成剪映的半画布单位）。

    没有 fit 就是恒等变换（contain）。fit.mode=fill：先按 contain 倍率 k 求出
    片段在画布上的大小，再放大到两轴都盖住画布——
        s = max(画布宽 / (源宽·k), 画布高 / (源高·k))
    然后平移。片段的位移以它自己的中心为基准，锚点离源片中心多远，片段就往
    反方向挪多远，锚点才落在画布中心：
        位移 = (源宽/2 − 锚点x)·k·s，(源高/2 − 锚点y)·k·s
    锚点是图像坐标（y 向下），时间线的 transform 与 writer 同口径（画布像素、
    y 向上为正），所以纵向再取反；writer 再除以半画布写成剪映单位。
    """
    if not fit:
        return {"x": 0.0, "y": 0.0, "scale": 1.0}
    width, height = float(media["width"]), float(media["height"])
    k = min(WIDTH / width, HEIGHT / height)
    scale = max(WIDTH / (width * k), HEIGHT / (height * k))
    anchor_x, anchor_y = fit.get("anchor", [width / 2, height / 2])
    return {
        "x": (width / 2 - float(anchor_x)) * k * scale,
        "y": -(height / 2 - float(anchor_y)) * k * scale,
        "scale": scale,
    }


def resolve_chapters(chapter_plan, clips):
    """章节落到成片时间：各章的 segment_ids 按播放顺序连续覆盖全部时间线段
    （装配前已校验），所以章的窗口就是它第一段的开头到最后一段的结尾。"""
    clip_of = {clip["id"]: clip for clip in clips}
    chapters = []
    for index, chapter in enumerate(chapter_plan):
        members = [clip_of[segment_id] for segment_id in chapter["segment_ids"]]
        start, end = members[0]["start"], members[-1]["end"]
        title = chapter["title"]
        chapters.append({
            "id": chapter["id"], "index": index + 1, "title": title,
            "short": chapter.get("short", title),
            "segment_ids": list(chapter["segment_ids"]),
            "start": start, "end": end, "duration_frames": end - start,
            "start_s": round(start / FPS, 3), "end_s": round(end / FPS, 3)})
    return chapters


def overlay_tracks(overlay_plan, project, chapters, footage, total):
    """叠加图层 → footage 之上的静帧轨。

    每个片段是一张全画布透明 PNG（恒等变换落位）：segment 与 chapter 分别
    铺满对应时间线段与章节，span=all 铺满整条时间线。带 sweep_left 的片段
    记下来，.writer 写完后再注入进度条关键帧。
    """
    window_of = {chapter["id"]: chapter for chapter in chapters}
    window_of.update({clip["id"]: clip for clip in footage})
    layers = []
    serial = 0
    for overlay in overlay_plan:
        files = []
        clips = []
        lefts = []
        for clip in overlay["clips"]:
            image = clip["image"]
            serial += 1
            file_id = "overlay%02d" % serial
            start, end = 0, total
            if "chapter" in clip or "segment" in clip:
                key = "chapter" if "chapter" in clip else "segment"
                window = window_of[clip[key]]
                start, end = window["start"], window["end"]
            files.append({
                "id": file_id,
                "path": str(audit_draft.resolve(image["path"], project)),
                "duration_frames": total,
                "video": {"w": image["width"], "h": image["height"],
                          "still": True},
            })
            clips.append({
                "id": clip["id"], "name": overlay["name"], "file_id": file_id,
                "start": start, "end": end, "in": 0, "out": end - start,
                "enabled": True, "volume": 0, "speed": 1.0,
                "transform": {"x": 0.0, "y": 0.0, "scale": 1.0},
            })
            lefts.append(clip.get("sweep_left"))
        layers.append({
            "files": files,
            "sweeps": {"track": overlay["name"], "lefts": lefts},
            "track": {"name": overlay["name"], "enabled": True,
                      "clips": clips}})
    return layers


def keyframe_group(property_type, points):
    """一组关键帧：points 是 (段内微秒, 值) 的列表，两帧之间线性。"""
    return {
        "id": uuid.uuid4().hex, "material_id": "", "property_type": property_type,
        "keyframe_list": [{
            "curveType": "Line", "graphID": "",
            "left_control": {"x": 0.0, "y": 0.0},
            "right_control": {"x": 0.0, "y": 0.0},
            "id": uuid.uuid4().hex, "time_offset": int(offset),
            "values": [round(float(value), 6)],
        } for offset, value in points],
    }


def jianying_draft_content(staging):
    """writer 刚写出的 draft_content.json（注入关键帧前的原件）。"""
    return json.loads((Path(staging) / "draft_content.json").read_text(
        encoding="utf-8"))


def inject_sweeps(content, sweeps):
    """进度条填充写成剪映原生关键帧：每章两帧线性——ScaleX 0.001→1，
    PositionX dx0→0。横向缩放以中心为锚，左缘要钉在 sweep_left 就得用
    位置 dx = (x0 − cx) × (1 − s) 补偿。绝不写 KFTypeAlpha。"""
    half = WIDTH / 2
    for sweep in sweeps:
        if all(left is None for left in sweep["lefts"]):
            continue
        track = next(item for item in content["tracks"]
                     if item.get("name") == sweep["track"])
        for segment, left in zip(track["segments"], sweep["lefts"]):
            if left is None:
                continue
            duration = int(segment["target_timerange"]["duration"])
            dx0 = round((float(left) - half) / half, 6)
            segment["common_keyframes"] = segment["common_keyframes"] + [
                keyframe_group("KFTypeScaleX", [(0, 0.001), (duration, 1.0)]),
                keyframe_group("KFTypePositionX", [(0, dx0), (duration, 0.0)])]
            segment["uniform_scale"]["on"] = False


def snap_breaths(segments, words_of):
    """气口吸附：实拍与讲解段互切时，语句完整性优先于机械时间点。

    就地改各时间线段的入出点，返回吸附记录。搜索窗是计划切点 ±1.2 s，
    吸附后在词界外留 0.04 s。只在相邻段换了源片时才吸附（同源连续段、
    前后是静帧的段都不动）：
      - 切出到讲解段：出点吸附到最近的词尾之后，观众听完这句再进讲解段；
      - 切回源片：入点吸附到最近的词首之前，新句起音时画面回来；
      - 词界取离计划切点最近的那个，且不早于同一源片上一段的出点——
        否则动画前刚说完的词会再响一遍；
      - hook 与 replay 的窗口只向外扩，不吃掉动作。
    """
    adjustments = []

    def nearest(values, low, high, reference):
        candidates = [value for value in values if low <= value <= high]
        if not candidates:
            return None
        return min(candidates, key=lambda value: (abs(value - reference), value))

    def last_out_before(index, source_id):
        for previous in reversed(segments[:index]):
            if previous["src"] == source_id and previous.get("out") is not None:
                return previous["out"]
        return None

    def cut_to(neighbour, source_id):
        return (neighbour is not None and neighbour["kind"] != "still"
                and neighbour["src"] != source_id)

    for index, segment in enumerate(segments):
        words = words_of.get(segment["src"])
        if not words or segment["out"] is None:
            continue                     # out=null 表示用到源尾，这里没有切点
        following = segments[index + 1] if index + 1 < len(segments) else None
        previous = segments[index - 1] if index else None
        only_widens = segment.get("role") in ROLES_THAT_ONLY_WIDEN

        # 入点：切回源片时吸附到新词词首之前（按时间顺序先记入点，再记出点）
        low, high = segment["in"] - BREATH_WINDOW_SECONDS, segment["in"] + BREATH_WINDOW_SECONDS
        if previous is not None and previous["src"] == segment["src"]:
            low = max(low, previous["out"] + 0.1)
        if only_widens:
            high = segment["in"]
        if cut_to(previous, segment["src"]):
            planned = segment["in"]
            seen_out = last_out_before(index, segment["src"])
            if seen_out is not None:
                low = max(low, seen_out)
            value = nearest([start for start, _ in words], low, high, planned)
            if value is not None and abs(value - planned) > 0.05:
                segment["in"] = round(value - BREATH_PAD_SECONDS, 3)
                adjustments.append(
                    {"segment": segment["id"], "edge": "in",
                     "from": planned, "to": segment["in"]})

        # 出点：切出到讲解段时吸附到词尾之后
        low, high = segment["out"] - BREATH_WINDOW_SECONDS, segment["out"] + BREATH_WINDOW_SECONDS
        if following is not None and following["src"] == segment["src"]:
            high = min(high, following["in"] - 0.1)
        if only_widens:
            low = segment["out"]
        if cut_to(following, segment["src"]):
            planned = segment["out"]
            value = nearest([end for _, end in words], low, high, planned)
            if value is not None and abs(value - planned) > 0.05:
                segment["out"] = round(value + BREATH_PAD_SECONDS, 3)
                adjustments.append(
                    {"segment": segment["id"], "edge": "out",
                     "from": planned, "to": segment["out"]})
    return adjustments


def place_captions(plan, project, clips, source_of):
    """字幕从源片本地时间映射到成片时间，裁到所在段的边界；源片与读线口播在
    72% 线，其它讲解段口播在 explain_subtitle_y（默认 88% 线）。

    字幕条自己在源片时间上就重叠的，同一条轨上放不下，报输入错误。"""
    placed = []
    for caption in plan.get("captions", []):
        path = audit_draft.resolve(caption["file"], project)
        what = "字幕（%s，%s）" % (caption["src"], caption["file"])
        for cue in load_cues(path, what):
            for clip in clips:
                if clip["file_id"] != caption["src"]:
                    continue
                y = (audit_draft.SUBTITLE_LINE["source"]
                     if clip["kind"] == "source" or clip["role"].endswith("_readline")
                     else float(plan.get("explain_subtitle_y",
                                        audit_draft.SUBTITLE_LINE["explain"])))
                source_in, source_out = clip["in"] / FPS, clip["out"] / FPS
                start = max(cue["start"], source_in)
                end = min(cue["end"], source_out)
                if end - start < MIN_CAPTION_SECONDS:
                    continue
                speed = clip["speed"]
                film_start = clip["start"] + frames((start - source_in) / speed)
                film_end = clip["start"] + frames((end - source_in) / speed)
                # 被切点裁断的半句正好结束在这一段的最后一帧，不压到下一段上
                film_end = min(max(film_end, film_start + 1), clip["end"])
                placed_text = {"text": cue["text"], "start": film_start,
                               "end": film_end,
                               "transform": {"x": 0.0, "y": y}}
                if "lines" in cue:
                    placed_text["lines"] = list(cue["lines"])
                placed.append((placed_text, cue, what))
    placed.sort(key=lambda item: (item[0]["start"], item[0]["end"]))
    for (earlier, earlier_cue, what), (text, later_cue, _) in zip(
            placed, placed[1:]):
        if text["start"] < earlier["end"]:
            raise BuildInputError(
                "%s自身重叠：「%s」（%.2f–%.2f s）还没结束，「%s」（%.2f–%.2f s）"
                "就开始了；同一条字幕轨上不能同时显示两条，回 climbing-transcribe "
                "修字幕条"
                % (what, earlier_cue["text"], float(earlier_cue["start"]),
                   float(earlier_cue["end"]), later_cue["text"],
                   float(later_cue["start"]), float(later_cue["end"])))
    return [text for text, _, _ in placed]


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(
        description="把章节计划装配成零转码的剪映暂存草稿。")
    parser.add_argument("--plan", type=Path, required=True,
                        help="章节计划 chapter_plan_v1 的路径")
    parser.add_argument("--out", type=Path,
                        help="暂存草稿目录，默认 <项目>/draft/staging")
    parser.add_argument("--name", help="草稿名，默认 plan 的 route_id")
    parser.add_argument("--project", type=Path,
                        help="plan 里相对路径的基准目录（项目目录），"
                             "默认取 plan 所在目录的上一级")
    args = parser.parse_args(argv)

    try:
        plan = json.loads(args.plan.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print("plan 读不了 %s：%s" % (args.plan, exc))
        return 2
    project = (args.project if args.project is not None
               else args.plan.resolve().parent.parent)
    errors = audit_draft.validate_plan(plan, project)
    if errors:
        for error in errors:
            print(error)
        print("plan 不合规，未装配")
        return 1

    staging = args.out if args.out is not None else project / "draft" / "staging"
    name = args.name or plan["route_id"]
    try:
        timeline, report = assemble(plan, project)
    except BuildInputError as exc:
        print(exc)
        return 2

    staging.mkdir(parents=True, exist_ok=True)
    jianying_writer.write_jianying_draft(timeline, name, staging, staging)
    if report["sweeps"]:
        # 关键帧在 writer 写完之后才注入，两份草稿 JSON 都要重写
        content = jianying_draft_content(staging)
        inject_sweeps(content, report["sweeps"])
        for filename in ("draft_content.json", "draft_info.json"):
            jianying_writer.write_json(staging / filename, content)
    timeline.update({"plan": str(args.plan.resolve()), "draft_name": name})
    (staging / TIMELINE_NAME).write_text(
        json.dumps(timeline, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8")

    # 建完就审：带 plan 回源 cue，保护原子跨行也不能交付。
    # 媒体存在性已在装配前查过，这里不重复打开媒体或核对哈希。
    audit_errors, _summary = audit_draft.audit_draft(
        staging, plan, project, check_media=False)
    if audit_errors:
        for error in audit_errors:
            print(error)
        print("装配产物未通过审计，不交付：%s" % staging)
        return 1
    print("audit: 通过")

    print("staging: %s" % staging)
    print("clips=%d total=%.1fs texts=%d chapters=%d"
          % (report["clips"], report["duration_frames"] / FPS,
             report["texts"], report["chapters"]))
    print("tracks: %s" % " > ".join(
        track["name"] for track in timeline["video"]
        + ([{"name": "Subtitles"}] if timeline["texts"] else [])))
    for snap in report["breath_snaps"]:
        print("breath: %s:%s %s->%s" % (snap["segment"], snap["edge"],
                                        snap["from"], snap["to"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
