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
from pathlib import Path

import audit_draft
import jianying_writer

FPS = audit_draft.FPS
WIDTH = audit_draft.WIDTH
HEIGHT = audit_draft.HEIGHT
# 一条字幕落在某段时间线段里的部分不足这么长就丢弃（切点附近的半句）。
MIN_CAPTION_SECONDS = 0.3
TIMELINE_NAME = "timeline.json"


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
    """字幕文件 → [{start, end, text}]：顶层数组，或带 cues 数组的对象。"""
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
        parsed.append({"start": start, "end": end, "text": text})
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
    files = []
    clips = []
    at = 0
    for segment in plan["segments"]:
        source = source_of[segment["src"]]
        media = source["media"]
        still = source["kind"] == "still"
        start = float(segment["in"])
        end = (float(media["duration"]) if segment["out"] is None
               else float(segment["out"]))
        if not still:
            end = min(end, float(media["duration"]))
        speed = float(segment.get("speed", 1.0))
        files.append({
            "id": source["id"],
            "path": str(audit_draft.resolve(media["path"], project)),
            "duration_frames": frames(end - start if still else media["duration"]),
            "video": {"w": media["width"], "h": media["height"], "still": still},
        })
        length = frames((end - start) / speed)
        clips.append({
            "id": segment["id"], "name": source["id"], "file_id": source["id"],
            "role": segment["role"], "kind": source["kind"],
            "start": at, "end": at + length,
            "in": frames(start), "out": frames(end),
            "enabled": True, "volume": 0 if still else 1, "speed": speed,
            "transform": {"x": 0.0, "y": 0.0, "scale": 1.0},
        })
        at += length

    texts = place_captions(plan, project, clips, source_of)
    timeline = {"fps": FPS, "width": WIDTH, "height": HEIGHT,
                "duration_frames": at, "files": files,
                "video": [{"name": "footage", "enabled": True, "clips": clips}],
                "audio": [], "texts": texts}
    report = {"clips": len(clips), "duration_frames": at, "texts": len(texts)}
    return timeline, report


def place_captions(plan, project, clips, source_of):
    """字幕从源片本地时间映射到成片时间，裁到所在段的边界；源片口播在
    72% 线，讲解段口播在 explain_subtitle_y（默认 88% 线）。"""
    texts = []
    for index, caption in enumerate(plan.get("captions", [])):
        kind = source_of[caption["src"]]["kind"]
        y = (audit_draft.SUBTITLE_LINE["source"] if kind == "source" else
             float(plan.get("explain_subtitle_y",
                            audit_draft.SUBTITLE_LINE["explain"])))
        what = "字幕（%s）" % caption["src"]
        for cue in load_cues(audit_draft.resolve(caption["file"], project), what):
            for clip in clips:
                if clip["file_id"] != caption["src"]:
                    continue
                source_in, source_out = clip["in"] / FPS, clip["out"] / FPS
                start = max(cue["start"], source_in)
                end = min(cue["end"], source_out)
                if end - start < MIN_CAPTION_SECONDS:
                    continue
                speed = clip["speed"]
                film_start = clip["start"] + frames((start - source_in) / speed)
                film_end = clip["start"] + frames((end - source_in) / speed)
                if film_end <= film_start:
                    film_end = film_start + 1
                texts.append({"text": cue["text"], "start": film_start,
                              "end": film_end,
                              "transform": {"x": 0.0, "y": y}})
    texts.sort(key=lambda text: (text["start"], text["end"]))
    return texts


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
    timeline.update({"plan": str(args.plan.resolve()), "draft_name": name})
    (staging / TIMELINE_NAME).write_text(
        json.dumps(timeline, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8")

    print("staging: %s" % staging)
    print("clips=%d total=%.1fs texts=%d"
          % (report["clips"], report["duration_frames"] / FPS,
             report["texts"]))
    print("tracks: %s" % " > ".join(
        track["name"] for track in timeline["video"]
        + ([{"name": "Subtitles"}] if timeline["texts"] else [])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
