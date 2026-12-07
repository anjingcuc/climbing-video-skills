# -*- coding: utf-8 -*-
"""build_plan.py — 合集清单（collection_list_v1）→ 章节计划（chapter_plan_v1）。

入口只做拼装：清单说线路的顺序与保留区间，这里的脚本把每个源换成身份记录里的媒体描述、
把每条线路写成一章，交给 climbing-jianying-draft 装配。不探测媒体、不转写、不装草稿，
也不 import 别的技能。

用法：
    python build_plan.py <项目>/draft/collection.json [--project DIR] [--out plan.json]

项目目录默认取清单所在目录的上一级（清单放在项目的 draft/ 里时）；写出
<项目>/draft/plan.json。

退出码：0 写出 plan；1 清单不合规（逐条列出，什么都不写）；2 上游产物读不了。
"""
import argparse
import json
import os
import sys
from pathlib import Path

PLAN_SCHEMA = "climbing_chapter_plan_v1"


def resolve(path, project) -> Path:
    """清单里的路径 → 绝对路径；相对路径相对项目目录。

    与装配同一口径：用 os.path.abspath 而不是 Path.resolve()——映射盘上 resolve
    会把盘符路径改写成 UNC 路径。
    """
    path = Path(path)
    if not path.is_absolute():
        path = Path(project) / path
    return Path(os.path.abspath(str(path)))


def default_project(list_path: Path) -> Path:
    """清单在项目的 draft/ 里时，项目目录是它的上一级；否则就是清单所在的目录。"""
    folder = list_path.resolve().parent
    return folder.parent if folder.name == "draft" else folder


def load_json(path, what):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit("%s读不了：%s（%s）" % (what, path, exc))


OPENING_CHAPTER_ID = "opening"
OPENING_CHAPTER_TITLE = "开场"
CUES_FILE = "cues.json"
TRANSCRIPT_FILE = "transcript.json"


def identity_record(records, media_path, project):
    """按本地副本的路径找身份记录。"""
    wanted = os.path.normcase(os.path.normpath(str(resolve(media_path, project))))
    for record in records:
        local = os.path.normcase(os.path.normpath(str(record.get("local_copy", ""))))
        if local == wanted:
            return record
    return None


def assemble(collection, records, project):
    """清单 → 章节计划（还不带叠加图层与片头标题卡）。"""
    sources = []
    subs_of = {}
    for source in collection["sources"]:
        record = identity_record(records, source["media"], project)
        sources.append({"id": source["id"], "kind": "source",
                        "media": dict(record["media"])})
        subs_of[source["id"]] = source["subs"]

    segments, chapters = [], []
    opening = collection.get("opening")
    hooks = opening.get("hooks", []) if opening else []
    if hooks:
        ids = []
        for index, hook in enumerate(hooks, 1):
            segment_id = "hook_%02d" % index
            segments.append({"id": segment_id, "src": hook["source"],
                             "in": hook["in"], "out": hook["out"],
                             "role": "hook"})
            ids.append(segment_id)
        chapters.append({"id": OPENING_CHAPTER_ID,
                         "title": opening.get("title", OPENING_CHAPTER_TITLE),
                         "segment_ids": ids})
    for route in collection["routes"]:
        ids = []
        for index, cut in enumerate(route["cuts"], 1):
            segment_id = "%s_c%02d" % (route["id"], index)
            segments.append({"id": segment_id, "src": cut["source"],
                             "in": cut["in"], "out": cut["out"], "role": "main"})
            ids.append(segment_id)
        chapter = {"id": route["id"], "title": route["title"],
                   "segment_ids": ids}
        if "short" in route:
            chapter["short"] = route["short"]
        chapters.append(chapter)

    # 字幕条与词级账本：每个源各一份，时间是该源自己的本地时间
    captions = [{"src": source["id"],
                 "file": str(resolve(Path(subs_of[source["id"]]) / CUES_FILE, project))}
                for source in sources]
    breaths = {source["id"]: str(resolve(
        Path(subs_of[source["id"]]) / TRANSCRIPT_FILE, project)) for source in sources}

    plan = {"schema": PLAN_SCHEMA, "route_id": collection["collection_id"],
            "sources": sources, "segments": segments, "chapters": chapters,
            "captions": captions, "breaths": breaths}
    if "series" in collection:
        plan["series"] = collection["series"]
    return plan


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(
        description="把合集清单写成章节计划（chapter_plan_v1）。")
    parser.add_argument("list", type=Path, help="合集清单 collection_list_v1 的路径")
    parser.add_argument("--project", type=Path,
                        help="清单里相对路径的基准目录（项目目录）；默认取清单所在目录的上一级")
    parser.add_argument("--out", type=Path, help="章节计划的路径，默认 <项目>/draft/plan.json")
    args = parser.parse_args(argv)

    collection = load_json(args.list, "合集清单")
    project = args.project if args.project is not None else default_project(args.list)
    project = Path(os.path.abspath(str(project)))
    identity = project / "assets" / "identity.json"
    records = load_json(identity, "身份记录")
    plan = assemble(collection, records, project)

    out = args.out if args.out is not None else project / "draft" / "plan.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(plan, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    print("plan: %s" % out)
    print("segments=%d chapters=%d" % (len(plan["segments"]), len(plan["chapters"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
