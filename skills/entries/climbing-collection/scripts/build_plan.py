# -*- coding: utf-8 -*-
"""build_plan.py — 合集清单（collection_list_v1）→ 章节计划（chapter_plan_v1）。

入口只做拼装：清单说线路的顺序与保留区间，这里的脚本把每个源换成身份记录里的媒体描述、
把每条线路写成一章，交给 climbing-jianying-draft 装配。不探测媒体、不转写、不装草稿，
也不 import 别的技能。

用法：
    python build_plan.py <项目>/draft/collection.json [--project DIR] [--out plan.json]
                         [--cards [--assets-dir DIR] [--font 字库] [--font-light 字库]]

项目目录默认取清单所在目录的上一级（清单放在项目的 draft/ 里时）；写出
<项目>/draft/plan.json。加 --cards 时一并出章节卡（gen_cards.py）并铺成叠加图层，
片头标题卡成为一段静帧；不加时 plan 里没有章节卡，只用来给出图定几何。

退出码：0 写出 plan；1 清单不合规（逐条列出，什么都不写）；2 清单或上游产物读不了。
"""
import argparse
import json
import os
import sys
from pathlib import Path

SCHEMA_PATH = Path(__file__).resolve().parents[1] / "contracts" / "collection_list.schema.json"
PLAN_SCHEMA = "climbing_chapter_plan_v1"
OPENING_CHAPTER_ID = "opening"
OPENING_CHAPTER_TITLE = "开场"
TITLE_CARD_ID = "title_card"
TITLE_CARD_SECONDS = 2.8
CUES_FILE = "cues.json"
TRANSCRIPT_FILE = "transcript.json"
# 叠加图层自底向上：底图铺满全片，其余按章铺设；填充条带进度条左缘，装配写成原生关键帧
BAR_LAYERS = ("bar-base", "bar-cum", "bar-fill", "bar-chip")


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


# ---------------------------------------------------------------- 清单校验

def shape_error_lines(error):
    """一条形状错误 → 说明行，带 JSON 路径。

    多出的键逐个点名：jsonschema 把它们报在父对象上（「Additional properties are
    not allowed」），照着路径改时还得自己找是哪个键。
    """
    if error.validator == "additionalProperties" and isinstance(error.instance, dict):
        known = error.schema.get("properties", {})
        return ["schema: %s.%s：多出的键，清单里没有这个字段"
                % (error.json_path, key)
                for key in sorted(set(error.instance) - set(known))]
    return ["schema: %s：%s" % (error.json_path, error.message)]


def schema_errors(collection, limit=20):
    """按 contracts/collection_list.schema.json 查形状；错误带 JSON 路径。"""
    try:
        import jsonschema
    except ImportError:
        raise SystemExit(
            "清单校验需要 jsonschema：请用带 jsonschema 的 Python 运行"
            "（base Python 3.13 自带），或先 pip install jsonschema")
    validator = jsonschema.Draft202012Validator(
        json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))
    errors = [line for error in validator.iter_errors(collection)
              for line in shape_error_lines(error)]
    if len(errors) > limit:
        errors = errors[:limit] + ["schema: ……另有 %d 条形状错误" % (len(errors) - limit)]
    return errors


def repeated_ids(items):
    ids = [item["id"] for item in items]
    return sorted({value for value in ids if ids.count(value) > 1})


def validate_list(collection):
    """清单合规返回空表；形状不对时只报形状错误，跨字段规则在残缺的清单上无从查起。"""
    errors = schema_errors(collection)
    if errors:
        return errors
    sources = collection["sources"]
    routes = collection["routes"]
    source_ids = {source["id"] for source in sources}
    hooks = collection.get("opening", {}).get("hooks", [])

    # id 唯一；两个名字留给脚本自己生成的东西
    for label, items in (("sources", sources), ("routes", routes)):
        duplicated = repeated_ids(items)
        if duplicated:
            errors.append("%s: id 重复：%s" % (label, "、".join(duplicated)))
    for index, source in enumerate(sources):
        if source["id"] == TITLE_CARD_ID:
            errors.append("sources[%d] (%s): id 留给片头标题卡，换一个"
                          % (index, TITLE_CARD_ID))
    for index, route in enumerate(routes):
        if route["id"] == OPENING_CHAPTER_ID:
            errors.append("routes[%d] (%s): id 留给开场这一章，换一个"
                          % (index, OPENING_CHAPTER_ID))

    # 保留区间引用的源必须已声明；出点必须大于入点；用到源尾之后不能再有同一源的区间
    used = set()
    ended = {}
    for index, hook in enumerate(hooks):
        used.add(hook["source"])
        if hook["source"] not in source_ids:
            errors.append("opening.hooks[%d]: source 未在 sources 声明：%s"
                          % (index, hook["source"]))
    for r, route in enumerate(routes):
        for c, cut in enumerate(route["cuts"]):
            where = "routes[%d] (%s).cuts[%d]" % (r, route["id"], c)
            used.add(cut["source"])
            if cut["source"] not in source_ids:
                errors.append("%s: source 未在 sources 声明：%s" % (where, cut["source"]))
                continue
            if cut["out"] is not None and cut["out"] <= cut["in"]:
                errors.append("%s: 出点 %s 必须大于入点 %s"
                              % (where, cut["out"], cut["in"]))
            if cut["source"] in ended:
                errors.append("%s: %s 已经用到源尾（%s），后面不能再有它的保留区间"
                              % (where, cut["source"], ended[cut["source"]]))
            elif cut["out"] is None:
                ended[cut["source"]] = where
    for index, source in enumerate(sources):
        if source["id"] not in used:
            errors.append("sources[%d] (%s): 没有被任何保留区间引用——用不到的源片不要列"
                          % (index, source["id"]))
    return errors


# ---------------------------------------------------------------- 拼装

class UpstreamError(Exception):
    """上游产物没备齐：身份记录缺失或没核对通过、字幕目录里缺文件。"""


def load_identity(identity):
    """读 assets/identity.json：必须是身份记录的数组（climbing-media-prep 的产物）。"""
    try:
        records = json.loads(Path(identity).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise UpstreamError("身份记录读不了 %s：%s" % (identity, exc))
    if not isinstance(records, list) or not all(
            isinstance(record, dict) for record in records):
        raise UpstreamError("身份记录读不了 %s：不是身份记录的数组" % identity)
    return records


def identity_record(records, media_path, project):
    """按本地副本的路径找身份记录；找不到返回 None。"""
    wanted = os.path.normcase(os.path.normpath(str(resolve(media_path, project))))
    for record in records:
        local = os.path.normcase(os.path.normpath(str(record.get("local_copy", ""))))
        if local == wanted:
            return record
    return None


def source_plan(collection, records, project):
    """每个源 → (源片条目, 字幕条路径, 词级账本路径)。

    身份记录存在即代表核对通过：这里原样内嵌记录里的媒体描述，不自己探测。
    """
    entries = []
    for index, source in enumerate(collection["sources"]):
        where = "sources[%d] (%s)" % (index, source["id"])
        record = identity_record(records, source["media"], project)
        if record is None:
            raise UpstreamError(
                "%s: %s 没有身份记录——先用 climbing-media-prep 的 copy "
                "把源片复制进 assets/ 并核对" % (where, source["media"]))
        if record.get("match") is not True:
            raise UpstreamError(
                "%s: 身份记录没有核对通过（match 不为 true）——重做 "
                "climbing-media-prep 的 copy" % where)
        subs = resolve(source["subs"], project)
        for name in (CUES_FILE, TRANSCRIPT_FILE):
            if not (subs / name).is_file():
                raise UpstreamError(
                    "%s: 字幕目录 %s 里没有 %s——先用 climbing-transcribe 转写"
                    % (where, source["subs"], name))
        entry = {"id": source["id"], "kind": "source", "media": dict(record["media"])}
        if "fit" in source:
            entry["fit"] = source["fit"]            # 横屏源填满画布：原样透传，装配写片段变换
        entries.append((entry, str(subs / CUES_FILE), str(subs / TRANSCRIPT_FILE)))
    return entries


def assemble(collection, entries, title=None):
    """清单 → 章节计划。

    title 是片头标题卡的静帧源与停留秒数（{"media", "duration"}）：给了就在钩子之后、
    线路之前插一段 role=title。叠加图层不在这里加（见 add_overlays）。
    """
    sources = [entry[0] for entry in entries]
    # 字幕条与词级账本：每个源各一份，时间是该源自己的本地时间
    captions = [{"src": entry[0]["id"], "file": entry[1]} for entry in entries]
    breaths = {entry[0]["id"]: entry[2] for entry in entries}

    segments, chapters = [], []
    opening = collection.get("opening")
    opening_ids = []
    for index, hook in enumerate(opening.get("hooks", []) if opening else [], 1):
        segment_id = "hook_%02d" % index
        segments.append({"id": segment_id, "src": hook["source"],
                         "in": hook["in"], "out": hook["out"], "role": "hook"})
        opening_ids.append(segment_id)
    if title is not None:
        sources.append({"id": TITLE_CARD_ID, "kind": "still",
                        "media": dict(title["media"])})
        segments.append({"id": TITLE_CARD_ID, "src": TITLE_CARD_ID, "in": 0,
                         "out": title["duration"], "role": "title"})
        opening_ids.append(TITLE_CARD_ID)
    if opening_ids:
        chapters.append({"id": OPENING_CHAPTER_ID,
                         "title": (opening or {}).get("title", OPENING_CHAPTER_TITLE),
                         "segment_ids": opening_ids})
    for route in collection["routes"]:
        ids = []
        for index, cut in enumerate(route["cuts"], 1):
            segment_id = "%s_c%02d" % (route["id"], index)
            segments.append({"id": segment_id, "src": cut["source"],
                             "in": cut["in"], "out": cut["out"], "role": "main"})
            ids.append(segment_id)
        chapter = {"id": route["id"], "title": route["title"], "segment_ids": ids}
        if "short" in route:
            chapter["short"] = route["short"]
        chapters.append(chapter)

    plan = {"schema": PLAN_SCHEMA, "route_id": collection["collection_id"],
            "sources": sources, "segments": segments, "chapters": chapters,
            "captions": captions, "breaths": breaths}
    if "series" in collection:
        plan["series"] = collection["series"]
    return plan


def add_overlays(plan, collection, rendered):
    """章节卡 → 叠加图层（自底向上）：底图铺满全片；已播层、填充条、章节牌按章铺设。

    填充条带 sweep_left（这一章在进度条上的左缘），装配据此写成进度条关键帧。
    """
    routes = [route["id"] for route in collection["routes"]]
    cards, lefts = rendered["cards"], rendered["lefts"]

    def image(name):
        return {key: cards[name][key] for key in ("path", "sha256", "width", "height")}

    plan["overlays"] = [
        {"name": BAR_LAYERS[0],
         "clips": [{"id": "bar_base", "span": "all", "image": image("bar_base")}]},
        {"name": BAR_LAYERS[1],
         "clips": [{"id": "bar_cum_" + route_id, "chapter": route_id,
                    "image": image("bar_cum_" + route_id)} for route_id in routes[1:]]},
        {"name": BAR_LAYERS[2],
         "clips": [{"id": "bar_fill_" + route_id, "chapter": route_id,
                    "sweep_left": lefts[route_id],
                    "image": image("bar_fill_" + route_id)} for route_id in routes]},
        {"name": BAR_LAYERS[3],
         "clips": [{"id": "bar_chip_" + route_id, "chapter": route_id,
                    "image": image("bar_chip_" + route_id)} for route_id in routes]},
    ]


def with_cards(plan, collection, args, project, entries):
    """出章节卡，再把标题卡与叠加图层并进 plan。"""
    try:
        import gen_cards
    except ImportError as exc:
        print("--cards 出章节卡需要 Pillow：%s" % exc)
        return None, 2
    try:
        fonts = gen_cards.Fonts(*gen_cards.resolve_fonts(args.font, args.font_light))
    except gen_cards.InputError as exc:
        print(exc)
        return None, 2
    assets = (args.assets_dir if args.assets_dir is not None
              else Path(project) / "draft" / "assets")
    assets = resolve(assets, project)
    rendered = gen_cards.render_cards(collection, plan, assets, fonts)
    title = None
    if "title_card" in rendered["cards"]:
        title = {"media": rendered["cards"]["title_card"],
                 "duration": (collection.get("opening", {}).get("title_card", {})
                              .get("duration", TITLE_CARD_SECONDS))}
    plan = assemble(collection, entries, title)
    add_overlays(plan, collection, rendered)
    return plan, 0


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
    parser.add_argument("--cards", action="store_true",
                        help="一并出章节卡并铺成叠加图层（要 Pillow 与一个中文字体）")
    parser.add_argument("--assets-dir", type=Path,
                        help="章节卡的输出目录，默认 <项目>/draft/assets")
    parser.add_argument("--font", type=Path, help="章节卡的粗体字库；回退环境变量 CLIMBING_CARD_FONT")
    parser.add_argument("--font-light", type=Path,
                        help="章节卡的细体字库；回退环境变量 CLIMBING_CARD_FONT_LIGHT")
    args = parser.parse_args(argv)

    try:
        collection = json.loads(args.list.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print("合集清单读不了 %s：%s" % (args.list, exc))
        return 2
    errors = validate_list(collection)
    if errors:
        for error in errors:
            print(error)
        print("合集清单不合规，未写计划")
        return 1

    project = Path(os.path.abspath(str(
        args.project if args.project is not None else default_project(args.list))))
    try:
        records = load_identity(project / "assets" / "identity.json")
        entries = source_plan(collection, records, project)
    except UpstreamError as exc:
        print(exc)
        return 2

    plan = assemble(collection, entries)
    if args.cards:
        plan, code = with_cards(plan, collection, args, project, entries)
        if plan is None:
            return code
    else:
        print("未加 --cards：这份 plan 没有章节卡（叠加图层与片头标题卡），"
              "只用来给出图定几何，别拿去装配")

    out = args.out if args.out is not None else project / "draft" / "plan.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(plan, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    print("plan: %s" % out)
    print("segments=%d chapters=%d" % (len(plan["segments"]), len(plan["chapters"])))
    if "overlays" in plan:
        print("overlays: %s" % " > ".join(overlay["name"] for overlay in plan["overlays"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
