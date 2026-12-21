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

线路图卡：清单里声明 card 的线路，章首多一段静帧源（in 0、out 停留秒数）。静帧邻居会让
装配器放弃气口吸附，所以这里的 presnap 先用各源片的词级账本把图卡两侧的切点吸附到词界。

派生主片：sources[].media 按内容识别是 JSON 文档时，它是主片 Guard 的媒体描述（media.json）——
按 climbing-media-prep 的契约查形状，所指的派生主片要存在且 sha256 与描述一致，旁边的
occlusion_audit.json 按 climbing-explain-render 的契约查形状，再核对 mode=main、passed、
decode.complete 与 video_sha256；计划里原样内嵌这份描述，不拿源片身份记录冒充。读不了退出码 2，
对不上退出码 1。

接触进度牌：清单里声明 hud.progress 的线路，先按生产者的契约核对 reveal v2（climbing-grip-contact）
与图层集（climbing-explain-render）——只读它们的 contracts/，不 import——再把它的保留区间按
接触窗切成不短于 0.4 s 的子段（<线路id>_c01_w01…），每枚牌按时间线段铺成一轨 progress-badges；
线路章不拆，进度条照旧按线路章铺；钩子不切也不铺。只要声明图卡，card.manifest 就指向
route_card.json；与进度牌同用时三方核对 reveal/holds/空墙帧/媒体身份与顺序/来源/几何。这条线路的 color 必须等于 reveal 被选中
颜色簇的 hex（events[].color_hex 里出现最多的那个，不区分大小写），不一致按清单不合规退出；
推导出的 hex 与簇名写进 plan 的 notes（装配不读）。

箭头 / 力量流动标注：清单里声明 hud.annotations 的线路，先按 climbing-explain-render 的契约核对叠加图层
计划与生成它的抱石标注清单（只读 contracts/，不 import）——计划说的是这条线路、它的源是这条线路
cuts 所用的派生主片、窗口只画箭头 / 力量流动 / 岩点高亮（技术卡与原理条拒绝）、不超过 6 条、每条不短于
1.2 s、每窗的 hud_image 是全画布 PNG。再把它的保留区间按标注窗的 t0/t1（与牌的边界取并集）切成不短于
0.4 s 的子段（<线路id>_c01_a01…；同时有牌仍用 _w），每窗的 hud_image 按时间线段铺成一轨 annotations
（片段 id 是 annotation_<时间线段 id>，在 progress-badges 之下）；钩子不切也不铺。

术语药丸：清单里声明 hud.pills 的线路，先按生产者的契约核对术语高亮与字幕条（climbing-transcribe）、
生物力学摘要（climbing-pose-tracking）——只读它们的 contracts/，不 import——再核对字幕条是这条线路某一刀所用
源片的字幕目录、术语高亮与它同一目录同一批。只取 section 为「术语」的命中、同一术语只出首次、每条线路不超过
8 枚、窗口 [词首, 所在字幕条的止) 不短于 1.2 s（不超过下一枚的词首与保留区间的出点）；药丸由入口画成全画布
透明 PNG，先放章节牌之下靠左，躯干在窗口里过半时间经过那里就退到字幕带之上靠右，仍被占就不铺。保留区间按
药丸窗（与牌、标注的边界取并集）切成不短于 0.4 s 的子段（<线路id>_c01_p01…），每枚药丸铺成一轨 term-pills
（片段 id 是 pill_<时间线段 id>，在最底下）；钩子不切也不铺。

退出码：0 写出 plan；1 清单不合规（逐条列出，什么都不写）；2 清单或上游产物读不了（含字体）。
"""
import argparse
import hashlib
import json
import math
import os
import sys
from pathlib import Path
from typing import Any, NamedTuple

SCHEMA_PATH = Path(__file__).resolve().parents[1] / "contracts" / "collection_list.schema.json"
PLAN_SCHEMA = "climbing_chapter_plan_v1"
OPENING_CHAPTER_ID = "opening"
OPENING_CHAPTER_TITLE = "开场"
TITLE_CARD_ID = "title_card"
TITLE_CARD_SECONDS = 2.8
CUES_FILE = "cues.json"
TRANSCRIPT_FILE = "transcript.json"
# 线路图卡：静帧 id 是 card_<线路id>；必须是全画布 1080×1920 的 PNG，停留默认 1.5 s
CARD_ID_PREFIX = "card_"
CARD_ROLE = "card"
CARD_SECONDS = 1.5
CARD_SIZE = (1080, 1920)
# 切点预吸附：与装配器的气口吸附同一口径——搜索窗 1.2 s，吸附后在词界外留 0.04 s，
# 离词界不到 0.05 s 就不算动
BREATH_WINDOW_SECONDS = 1.2
BREATH_PAD_SECONDS = 0.04
BREATH_MIN_MOVE_SECONDS = 0.05
# 叠加图层自底向上：底图铺满全片，其余按章铺设；填充条带进度条左缘，装配写成原生关键帧
BAR_LAYERS = ("bar-base", "bar-cum", "bar-fill", "bar-chip")
# 接触进度牌：一轨，片段按时间线段铺设（segment），线路章不拆——进度条仍按线路章铺。片段 id 是
# badge_<时间线段 id>，与时间线段共用一个 id 空间；子段在源片上不短于装配器的 12 帧。
BADGE_TRACK = "progress-badges"
BADGE_CLIP_PREFIX = "badge_"
MIN_SUB_SECONDS = 0.4
# 箭头 / 力量流动标注：一轨 annotations，每窗的 hud_image 按子段铺设（segment）；片段 id 是
# annotation_<时间线段 id>。每条线路不超过 6 条标注，每条不短于 1.2 s（观众来得及看清发力方向）。
ANNOTATION_TRACK = "annotations"
ANNOTATION_CLIP_PREFIX = "annotation_"
MAX_ANNOTATIONS = 6
MIN_ANNOTATION_SECONDS = 1.2
# 术语药丸：一轨 term-pills，每枚药丸画在全画布透明 PNG 里、按子段铺设（segment）；片段 id 是 pill_<时间线段 id>。
# 只取术语高亮里 section 为「术语」的命中（线路名、人名、项目词不出药丸），同一术语只出首次，每条线路不超过 8 枚，
# 从词首显示到所在字幕条结束、不短于 1.2 s（观众来得及看清写法）。
PILL_TRACK = "term-pills"
PILL_CLIP_PREFIX = "pill_"
PILL_SECTION = "术语"
MAX_PILLS = 8
MIN_PILL_SECONDS = 1.2
OCCLUSION_AUDIT = "occlusion_audit.json"
# 三类 HUD 的片段前缀与说明行里的名词：线路不能占这些前缀加另一条有 HUD 的线路 id，否则 plan 里重名
HUD_CLIPS = (("progress", BADGE_CLIP_PREFIX, "接触进度牌片段"),
             ("annotations", ANNOTATION_CLIP_PREFIX, "箭头标注片段"),
             ("pills", PILL_CLIP_PREFIX, "术语药丸片段"))
DERIVED_HINT = ("——重跑 climbing-explain-render 的 climber_occlusion.py main，"
                "让 media.json、main.mp4 与 occlusion_audit.json 一起出")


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
        if "degradation" in route:
            if "card" in route:
                errors.append("routes[%d] (%s): 降级线路不能再声明 card；旧图卡不得继续消费"
                              % (index, route["id"]))
            for key in ("progress", "pills"):
                if key in route.get("hud", {}):
                    errors.append("routes[%d] (%s): 降级线路不能再声明 hud.%s；旧证据不得继续消费"
                                  % (index, route["id"], key))
    # 线路图卡的静帧源叫 card_<线路id>：源片不能占这个名字
    for index, source in enumerate(sources):
        for route in routes:
            if "card" in route and source["id"] == card_id(route["id"]):
                errors.append("sources[%d] (%s): id 留给 %s 的线路图卡静帧，换一个"
                              % (index, source["id"], route["id"]))
    # 进度牌片段叫 badge_<时间线段 id>、标注片段叫 annotation_<时间线段 id>、药丸片段叫 pill_<时间线段 id>：
    # 线路不能占这些前缀加另一条有 HUD 的线路 id，否则 plan 里重名
    for index, route in enumerate(routes):
        for other in routes:
            for key, prefix, noun in HUD_CLIPS:
                if key in other.get("hud", {}) and route["id"] == prefix + other["id"]:
                    errors.append("routes[%d] (%s): id 留给 %s 的%s，换一个"
                                  % (index, route["id"], other["id"], noun))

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


class ListError(Exception):
    """清单引用的产物彼此对不上（哈希、模式、语义）：清单不合规，什么都不写。"""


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


def json_document(path, where, written):
    """sources[].media 按内容识别：是 JSON 文档就返回它（主片 Guard 的媒体描述），不是就返回 None。

    文件不存在按本地副本走身份记录（由那边报「没有身份记录」）；视频字节解码不出文本也返回 None；
    看着是 JSON 却解析不了是上游产物读不了。
    """
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise UpstreamError("%s: %s 读不了：%s" % (where, written, exc))
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not text.lstrip().startswith(("{", "[")):
        return None
    try:
        return json.loads(text)
    except ValueError as exc:
        raise UpstreamError("%s: %s 是 JSON 文档却读不了：%s——它是主片 Guard 的派生媒体描述%s"
                            % (where, written, exc, DERIVED_HINT))


def derived_media(descriptor_path, descriptor, where, project):
    """主片 Guard 的媒体描述 → 说明行（空表即合格）；计划里原样内嵌这份描述。

    按 climbing-media-prep 的契约查形状；描述所指的派生主片必须存在且 sha256 与描述一致；
    同一目录的 occlusion_audit.json 按 climbing-explain-render 的契约查形状，再核对它是主片模式的
    实测审计：mode 为 main、passed 为 true、decode.complete 为 true、video_sha256 等于实际字节
    （ADR 0006：ready 必须来自实测审计）。读不了抛 UpstreamError；对不上是清单不合规。
    """
    media_schema = producer_schema(*MEDIA_CONTRACT[:2], where)
    problems = product_errors(descriptor, media_schema, where,
                              "派生媒体描述", descriptor_path.name, MEDIA_CONTRACT[1])
    if problems:
        return problems
    media_path = resolve(descriptor["path"], project)
    if not media_path.is_file():
        raise UpstreamError("%s: 派生媒体描述 %s 所指的派生主片不存在：%s%s"
                            % (where, descriptor_path.name, descriptor["path"], DERIVED_HINT))
    actual = sha256_file(media_path)
    if descriptor["sha256"] != actual:
        problems.append("%s: 派生主片 %s 的 sha256 与媒体描述 %s 不一致（描述 %s，实际 %s）"
                        "——派生主片重出过就重出描述与审计%s"
                        % (where, media_path, descriptor_path.name, descriptor["sha256"],
                           actual, DERIVED_HINT))
    audit_path = descriptor_path.parent / OCCLUSION_AUDIT
    if not audit_path.is_file():
        raise UpstreamError("%s: 派生媒体描述 %s 旁边没有遮挡审计 %s%s"
                            % (where, descriptor_path.name, OCCLUSION_AUDIT, DERIVED_HINT))
    try:
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise UpstreamError("%s: 遮挡审计 %s 读不了：%s%s" % (where, audit_path, exc, DERIVED_HINT))
    if not isinstance(audit, dict):
        raise UpstreamError("%s: 遮挡审计 %s 不是 JSON 对象%s"
                            % (where, audit_path, DERIVED_HINT))
    problems += product_errors(audit, producer_schema(*OCCLUSION_CONTRACT[:2], where),
                               where, "遮挡审计", OCCLUSION_AUDIT, OCCLUSION_CONTRACT[2])
    if problems:
        return problems
    if audit.get("mode") != "main":
        problems.append("%s: 遮挡审计 %s 的 mode 是 %s，不是 main——合集只收主片 Guard 的派生主片，"
                        "难点段的审计不能拿来当源" % (where, OCCLUSION_AUDIT, audit.get("mode")))
    if audit.get("passed") is not True:
        problems.append("%s: 派生主片 %s 的防遮挡实测审计未通过（passed 不为 true），不能当源"
                        % (where, media_path))
    if (audit.get("decode") or {}).get("complete") is not True:
        problems.append("%s: 派生主片 %s 没有完整解码记录（decode.complete 不为 true）"
                        % (where, media_path))
    if audit.get("video_sha256") != actual:
        problems.append("%s: 遮挡审计 %s 的 video_sha256 与派生主片实际字节不一致（审计 %s，实际 %s）"
                        "——审计不是这份媒体出的%s"
                        % (where, OCCLUSION_AUDIT, audit.get("video_sha256"), actual, DERIVED_HINT))
    return problems


def source_plan(collection, records, project):
    """每个源 → ((源片条目, 字幕条路径, 词级账本路径), …) 与哪些源是派生主片。

    本地副本：身份记录存在即代表核对通过，这里原样内嵌记录里的媒体描述，不自己探测。
    派生主片：sources[].media 按内容识别是主片 Guard 的媒体描述时按 derived_media 核对，计划里
    原样内嵌这份描述——不把源片身份记录冒充派生媒体身份（ADR 0007）。
    """
    entries = []
    derived, problems = set(), []
    for index, source in enumerate(collection["sources"]):
        where = "sources[%d] (%s)" % (index, source["id"])
        media_path = resolve(source["media"], project)
        descriptor = json_document(media_path, where, source["media"])
        if descriptor is not None:
            problems += derived_media(media_path, descriptor, where, project)
            media = descriptor
            derived.add(source["id"])
        else:
            record = identity_record(records, source["media"], project)
            if record is None:
                raise UpstreamError(
                    "%s: %s 没有身份记录——先用 climbing-media-prep 的 copy "
                    "把源片复制进 assets/ 并核对" % (where, source["media"]))
            if record.get("match") is not True:
                raise UpstreamError(
                    "%s: 身份记录没有核对通过（match 不为 true）——重做 "
                    "climbing-media-prep 的 copy" % where)
            media = dict(record["media"])
        subs = resolve(source["subs"], project)
        for name in (CUES_FILE, TRANSCRIPT_FILE):
            if not (subs / name).is_file():
                raise UpstreamError(
                    "%s: 字幕目录 %s 里没有 %s——先用 climbing-transcribe 转写"
                    % (where, source["subs"], name))
        entry = {"id": source["id"], "kind": "source", "media": media}
        if "fit" in source:
            entry["fit"] = source["fit"]            # 横屏源填满画布：原样透传，装配写片段变换
        entries.append((entry, str(subs / CUES_FILE), str(subs / TRANSCRIPT_FILE)))
    if problems:
        raise ListError("\n".join(problems))
    return entries, derived


def sha256_file(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def card_id(route_id):
    return CARD_ID_PREFIX + route_id


def sub_suffix(route):
    """有子段的线路的子段后缀：进度牌 _w、只有箭头标注 _a、只有术语药丸 _p；不切子段的线路返回 None。"""
    hud = route.get("hud", {})
    if "progress" in hud:
        return "w"
    if "annotations" in hud:
        return "a"
    if "pills" in hud:
        return "p"
    return None


def cut_head_id(route, cut_index):
    """这一刀第一段时间线段的 id：切成子段的线路从 _w01 / _a01 数起；否则整刀一段。"""
    segment_id = "%s_c%02d" % (route["id"], cut_index)
    suffix = sub_suffix(route)
    return "%s_%s01" % (segment_id, suffix) if suffix else segment_id


class PngHints(NamedTuple):
    """核对一张全画布 PNG 时给人看的去向：what 是这类图的名词（Pillow 缺失时说），其余各是一句去向——
    文件不存在（missing）、不是全画布的 kind（redraw）、尺寸与记录对不上（recorded_in 说记录在哪份产物里、
    record 是去向）、sha256 与 sha_source 记录的对不上（sha 是去向）。"""
    what: str
    missing: str
    kind: str
    redraw: str
    recorded_in: str
    record: str
    sha_source: str
    sha: str


CARD_PNG = PngHints(what="图卡", kind="PNG", redraw="重出这条线路的线路图卡",
                    missing="先用 climbing-explain-render 的 readline_still.py route-card 出这条线路的线路图卡"
                            "（1080×1920 PNG）", recorded_in="", record="", sha_source="", sha="")
BADGE_PNG = PngHints(what="接触进度牌", kind="透明 PNG", redraw="重出这条线路的接触进度牌",
                     missing="牌重出过就重跑 progress-badges，别挪动或改名", recorded_in="图层集",
                     record="重跑 progress-badges，让图层集与图一致", sha_source="progress_badges",
                     sha="牌重出过就重跑 progress-badges")
HUD_PNG = PngHints(what="标注窗口", kind="透明 PNG", redraw="重出叠加图层计划",
                   missing="计划重出过就重出，别挪动或改名", recorded_in="计划",
                   record="重出计划，让计划与图一致", sha_source="叠加图层计划", sha="图重出过就重出计划")


def full_canvas_png(written, project, where, label, hints, read_errors):
    """一张全画布 1080×1920 PNG 的核对（图卡、进度牌、标注 HUD 共用）→ (尺寸, 说明行)。

    文件不存在、读不了记进 read_errors（上游产物读不了，退出码 2）；不是全画布的 PNG 返回说明行
    （对不上，退出码 1）；合格返回 ((宽, 高), [])，前两种情况尺寸是 None。
    """
    try:
        from PIL import Image
    except ImportError as exc:
        raise UpstreamError("校验%s需要 Pillow：%s" % (hints.what, exc))
    path = resolve(written, project)
    if not path.is_file():
        read_errors.append("%s: %s 不存在——%s" % (where, label, hints.missing))
        return None, []
    try:
        with Image.open(path) as opened:
            image_format, size = opened.format, opened.size
    except OSError as exc:
        read_errors.append("%s: %s 读不了，不是一张能打开的图片（%s）" % (where, label, exc))
        return None, []
    if image_format != "PNG" or size != CARD_SIZE:
        return size, ["%s: %s 是 %s %d×%d，必须是全画布 1080×1920 的%s——%s"
                      % (where, label, image_format, size[0], size[1], hints.kind, hints.redraw)]
    return size, []


def described_png(recorded, project, where, label, hints, read_errors):
    """产物里带图片描述（path、width、height、sha256）的全画布 PNG：文件合格后，再核对描述记的尺寸与
    sha256 与文件一致 → 说明行。"""
    size, problems = full_canvas_png(recorded["path"], project, where, label, hints, read_errors)
    if size is None or problems:
        return problems
    if (recorded["width"], recorded["height"]) != size:
        return ["%s: %s 在%s里记的是 %d×%d，文件实为 %d×%d——%s"
                % (where, label, hints.recorded_in, recorded["width"], recorded["height"],
                   size[0], size[1], hints.record)]
    if sha256_file(resolve(recorded["path"], project)) != str(recorded["sha256"]).lower():
        return ["%s: %s 的 sha256 与 %s 记录的不符——%s" % (where, label, hints.sha_source, hints.sha)]
    return []


def route_cards(collection, project, entries):
    """每条声明了 card 的线路 → {"media": 图片描述, "duration": 停留秒数}。

    图卡是读线能力（climbing-explain-render）的静帧产物：必须是全画布 1080×1920 的 PNG，
    且 route_card.json 指向当前 reveal v2 与同批输入。读不了退出 2，身份不合规退出 1，什么都不写。
    """
    declared = [(index, route) for index, route in enumerate(collection["routes"])
                if "card" in route]
    if not declared:
        return {}
    cards, errors, mismatches = {}, [], []
    media_of = {entry[0]["id"]: entry[0]["media"] for entry in entries}
    for index, route in declared:
        where = "routes[%d] (%s).card" % (index, route["id"])
        written = route["card"]["image"]
        size, problems = full_canvas_png(written, project, where, "图卡 %s" % written, CARD_PNG, errors)
        if size is None:
            continue
        if problems:
            errors += problems
            continue
        path = resolve(written, project)
        card = {
            "media": {"path": str(path), "sha256": sha256_file(path),
                      "width": size[0], "height": size[1]},
            "duration": route["card"].get("duration", CARD_SECONDS)}
        if "manifest" in route["card"]:
            manifest_path = resolve(route["card"]["manifest"], project)
            manifest = load_product(manifest_path, "route_card", route["card"]["manifest"], where,
                                    "先用 readline_still.py route-card 同批写出 PNG 与清单", errors)
            if manifest is None:
                continue
            contract = ROUTE_CARD_PRODUCT
            problems = product_errors(manifest, producer_schema(contract[0], contract[1], where),
                                      where, "route_card", route["card"]["manifest"], contract[2],
                                      producer_schema(MEDIA_CONTRACT[0], MEDIA_CONTRACT[1], where))
            recorded = manifest.get("card", {})
            same_path = (os.path.normcase(os.path.normpath(str(resolve(recorded.get("path", ""), project)))) ==
                         os.path.normcase(os.path.normpath(str(path))))
            if not same_path or recorded.get("sha256") != sha256_file(path):
                problems.append("%s: route_card.json 的 card 与清单引用的图卡 PNG 不是同一份产物" % where)
            if problems:
                errors += problems
                continue
            read_errors, identity_problems, found = card_reveal_errors(
                route, manifest, media_of, project, where)
            errors += read_errors
            mismatches += identity_problems
            if read_errors or identity_problems:
                continue
            card.update(manifest=manifest, manifest_path=str(manifest_path), **found)
        cards[route["id"]] = card
    if errors:
        raise UpstreamError("\n".join(errors + mismatches))
    if mismatches:
        raise ListError("\n".join(mismatches))
    return cards


# ---------------------------------------------------------------- 接触进度牌

# 进度牌消费的两份产物归别的技能：reveal 是 climbing-grip-contact 的事实源（编号、首次接触时刻、
# 线路岩点的颜色），图层集是 climbing-explain-render 的静帧产物。这里只按技能名读它们的契约来
# 核对，不 import；契约目录按顺序找三处——仓库里的 skills/capabilities/（权威源）、安装副本里的
# 兄弟技能、环境变量指的外部只读契约根（直接含 <生产者>/contracts，只作兜底，免得旧副本盖住权威源）。
CONTRACTS_ENV = "CLIMBING_SKILLS_ROOT"
REVEAL_PRODUCT = ("climbing-grip-contact", "reveal.schema.json", "climbing_reveal_v2")
BADGES_PRODUCT = ("climbing-explain-render", "progress_badges.schema.json",
                  "climbing_progress_badges_v1")
ROUTE_CARD_PRODUCT = ("climbing-explain-render", "route_card.schema.json", "climbing_route_card_v1")
MEDIA_CONTRACT = ("climbing-media-prep", "media_description.schema.json")
# 派生主片的遮挡审计也归 climbing-explain-render：主片 Guard 的实测证据（ADR 0006）
OCCLUSION_CONTRACT = ("climbing-explain-render", "occlusion_audit.schema.json",
                      "climbing_occlusion_audit_v1")
REVEAL_HINT = ("先用 climbing-grip-contact 的 reveal 出这条线路的 reveal.json"
               "（holds/reveal.json）")
BADGES_HINT = ("先用 climbing-explain-render 的 readline_still.py progress-badges 出这条线路"
               "的接触进度牌")


def contract_roots(skill):
    """生产者技能的 contracts/ 目录可能在哪里，按优先级列出来。"""
    here = Path(__file__).resolve().parents[1]
    roots = [here.parents[1] / "capabilities" / skill / "contracts",
             here.parent / skill / "contracts"]
    if os.environ.get(CONTRACTS_ENV, "").strip():
        roots.append(Path(os.environ[CONTRACTS_ENV].strip()) / skill / "contracts")
    return roots


def producer_schema(skill, name, where):
    """按技能名读生产者的契约 schema；三处都没有就停：上游产物核对不了。"""
    roots = contract_roots(skill)
    for root in roots:
        if (root / name).is_file():
            return json.loads((root / name).read_text(encoding="utf-8"))
    raise UpstreamError(
        "%s: 找不到 %s 的契约 %s（找过 %s）——攀岩技能要装在一起，或用环境变量 %s"
        " 指到直接含 <生产者>/contracts 的目录"
        % (where, skill, name, "、".join(str(root) for root in roots), CONTRACTS_ENV))


def load_product(path, label, written, where, hint, errors, array=False):
    """读一份上游产物：存在、读得了、是 JSON 对象（array=True 时是数组，如字幕条）；不合格记一条错误并返回 None。"""
    if not path.is_file():
        errors.append("%s: %s %s 不存在——%s" % (where, label, written, hint))
        return None
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        errors.append("%s: %s %s 读不了：%s" % (where, label, written, exc))
        return None
    shape, wanted = (list, "数组") if array else (dict, "对象")
    if not isinstance(document, shape):
        errors.append("%s: %s %s 不是 JSON %s——%s" % (where, label, written, wanted, hint))
        return None
    return document


def need_jsonschema(what):
    try:
        import jsonschema
        from referencing import Registry, Resource
    except ImportError:
        raise SystemExit(
            "校验 %s需要 jsonschema：请用带 jsonschema 的 Python 运行"
            "（base Python 3.13 自带），或先 pip install jsonschema" % what)
    return jsonschema, Registry, Resource


def shape_lines(document, schema_doc, where, label, written, contract, registry=None):
    """一份上游产物按生产者契约查形状 → 说明行（带 JSON 路径，最多 5 条）。"""
    jsonschema, _Registry, _Resource = need_jsonschema("上游产物")
    validator = (jsonschema.Draft202012Validator(schema_doc, registry=registry) if registry is not None
                 else jsonschema.Draft202012Validator(schema_doc))
    errors = ["%s: %s %s 不符合 %s：schema: %s：%s"
              % (where, label, written, contract, error.json_path, error.message)
              for error in validator.iter_errors(document)]
    if len(errors) > 5:
        errors = errors[:5] + ["%s: %s %s ……另有 %d 条形状错误"
                               % (where, label, written, len(errors) - 5)]
    return errors


def product_errors(document, schema_doc, where, label, written, contract, *referenced):
    """一份上游产物按生产者契约查形状 → 说明行（带 JSON 路径，最多 5 条）。

    referenced 是这份契约 $ref 到的别的契约（progress_badges 引媒体描述的 $id）：有就登记进 registry 让它解析得到，
    没有就直接查。"""
    registry = None
    if referenced:
        _jsonschema, Registry, Resource = need_jsonschema("reveal 与接触进度牌")
        registry = Registry().with_resources(
            [(doc["$id"], Resource.from_contents(doc)) for doc in referenced])
    return shape_lines(document, schema_doc, where, label, written, contract, registry)


def expected_canvas_center(event, reveal):
    """The center/radius a still manifest must mirror from one reveal event."""
    if event["geometry_type"] != "center":
        return None
    scale = 1080.0 / float(reveal["image_size"][0])
    return {"center": [int(round(float(event["x"]) * scale)),
                       int(round(float(event["y"]) * scale))],
            "center_radius": float(event["center_radius"]) * scale,
            "center_radius_source": event["center_radius_source"]}


def center_mismatch(shown, event, reveal):
    expected = expected_canvas_center(event, reveal)
    return expected is not None and any(shown.get(key) != value for key, value in expected.items())


def canvas_box_mismatch(shown, event, reveal, reserved_top):
    """源片 bbox → 1080×1920 画布 bbox → 固定序号牌位置；两种静帧都必须镜像同一几何。"""
    src_w, src_h = reveal["image_size"]
    x0, y0, x1, y1 = event["bbox"]
    bbox = [max(0, int(math.floor(max(0.0, x0) * 1080 / src_w))),
            max(0, int(math.floor(max(0.0, y0) * 1920 / src_h))),
            min(1080, int(math.ceil(min(float(src_w), x1) * 1080 / src_w))),
            min(1920, int(math.ceil(min(float(src_h), y1) * 1920 / src_h)))]
    if "bbox" in shown and list(shown["bbox"]) != bbox:
        return True
    x0, y0, x1, _y1 = bbox
    tx = x1 + 6 if x1 + 40 <= 1080 else max(4, x0 - 40)
    ty = min(1920 - 26, max(4, int(reserved_top), y0))
    return list(shown["badge"]) != [tx, ty, tx + 34, ty + 22]


def mismatch_errors(reveal, badges, where):
    """图层集的 events 必须与 reveal 的 events 一一对应、同序：order、hold_id 与首次接触时刻相同。"""
    hint = "——用同一份 reveal 重出接触进度牌（climbing-explain-render 的 readline_still.py progress-badges）"
    shown, source = badges["events"], reveal["events"]
    if len(shown) != len(source):
        return ["%s: progress_badges 与 reveal 对不上：events 有 %d 个，reveal 有 %d 个%s"
                % (where, len(shown), len(source), hint)]
    for index, (badge, event) in enumerate(zip(shown, source)):
        fields = lambda item: (item["order"], item["hold_id"], item["phase_id"], item["contact_source"],
                               item["hold_source"], item["geometry_type"])
        if (fields(badge) != fields(event)
                or abs(badge["t"] - event["t"]) > 1e-6 or abs(badge["t_end"] - event["t_end"]) > 1e-6):
            return ["%s: progress_badges 与 reveal 对不上：events[%d] 是 order=%s hold_id=%s t=%s，"
                    "reveal 是 order=%s hold_id=%s t=%s%s"
                    % (where, index, badge["order"], badge["hold_id"], badge["t"],
                       event["order"], event["hold_id"], event["t"], hint)]
        if center_mismatch(badge, event, reveal):
            return ["%s: progress_badges 的 center 几何、半径或来源与 reveal 不一致%s" % (where, hint)]
        if canvas_box_mismatch(badge, event, reveal, badges["reserved_top"]):
            return ["%s: progress_badges 的画布几何与 reveal 不一致%s" % (where, hint)]
    return []


def card_event_errors(manifest, reveal, where):
    """图卡事件必须与 reveal 同集合同序，并镜像全部已声明的画布几何。"""
    fields = lambda event: (event["order"], event["hold_id"], event["phase_id"], event["contact_source"],
                            event["hold_source"], event["geometry_type"])
    if ([fields(event) for event in manifest["events"]] !=
            [fields(event) for event in reveal["events"]]):
        return ["%s: 图卡与 reveal 的事件顺序、来源或几何不一致——旧图卡已失效" % where]
    problems = []
    for card_event, reveal_event in zip(manifest["events"], reveal["events"]):
        if center_mismatch(card_event, reveal_event, reveal):
            problems.append("%s: 图卡的 center 几何、半径或来源与 reveal 不一致——旧图卡已失效" % where)
        if canvas_box_mismatch(card_event, reveal_event, reveal, manifest["reserved_top"]):
            problems.append("%s: 图卡与 reveal 的画布几何不一致——旧图卡已失效" % where)
    return problems


def reveal_input_errors(reveal, project, where):
    """当前输入文件必须仍等于 reveal 记录的身份；只核对哈希，不在合集里重算接触。"""
    read_errors, problems = [], []
    for key in ("holds", "contacts", "phases", "contact_reviews", "supplements"):
        written = reveal["source"].get(key)
        if written is None:
            continue
        path = resolve(written, project)
        if not path.is_file():
            read_errors.append("%s: reveal 的当前输入 %s 不存在：%s——重跑 reveal v2 与同批静帧"
                               % (where, key, path))
            continue
        identity_key = key + "_sha256"
        if sha256_file(path) != reveal["identity"][identity_key]:
            problems.append("%s: reveal 的 identity.%s 与当前 %s 文件不一致——旧 reveal 已失效，"
                            "先重算 reveal，再重出图卡与进度牌" % (where, identity_key, key))
    return read_errors, problems


def source_frame_errors(reveal, badges, project, where, label="progress_badges"):
    """空墙帧必须是 holds 声明的当前分析帧，不能只是两份静帧清单字段相等。"""
    read_errors, problems = [], []
    frame = badges["source_frame"]
    path = resolve(frame["path"], project)
    holds_path = resolve(reveal["source"]["holds"], project)
    try:
        holds = json.loads(holds_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        read_errors.append("%s: 当前 holds 读不了：%s" % (where, exc))
        return read_errors, problems
    if not isinstance(holds, dict) or not isinstance(holds.get("source"), dict):
        read_errors.append("%s: 当前 holds 不是带 source 的 JSON 对象——重跑 GRIP 与 reveal" % where)
        return read_errors, problems
    if not path.is_file():
        read_errors.append("%s: 空墙帧 %s 不存在——重出图卡与进度牌" % (where, path))
        return read_errors, problems
    actual = sha256_file(path)
    if actual != frame["sha256"]:
        problems.append("%s: 空墙帧当前文件与 %s 记录不一致——旧图卡或进度牌已失效" % (where, label))
    source = holds.get("source", {})
    if source.get("image_sha256") != frame["sha256"]:
        problems.append("%s: 空墙帧与 holds.source.image_sha256 不一致——旧图卡或进度牌已失效" % where)
    same_image = (not source.get("image") or
                  os.path.normcase(os.path.normpath(str(resolve(source["image"], project)))) ==
                  os.path.normcase(os.path.normpath(str(path))))
    if not same_image:
        problems.append("%s: 空墙帧与 holds.source.image 不是同一路径——旧图卡或进度牌已失效" % where)
    if [frame["width"], frame["height"]] != [reveal["media"]["width"], reveal["media"]["height"]]:
        problems.append("%s: 空墙帧尺寸与 reveal 媒体显示尺寸不一致——重出图卡与进度牌" % where)
    return read_errors, problems


def numbering_errors(still, project, where):
    """可选沿线编号也按当前文件字节核对；未使用编号时不读任何额外文件。"""
    record = still.get("numbering")
    if not record:
        return [], []
    path = resolve(record["path"], project)
    if not path.is_file():
        return ["%s: numbering 文件不存在：%s——重出图卡与进度牌" % (where, path)], []
    if sha256_file(path) != record["sha256"]:
        return [], ["%s: numbering 当前文件与静帧清单不一致——旧图卡或进度牌已失效" % where]
    return [], []


def climbing_source(route, badges, reveal, media_of, where, errors, label="progress_badges"):
    """图层集的 media 与这条线路哪一刀的源片是同一份媒体 → 那份源的 id；对不上返回 None。

    进度牌的窗口是那份源片上的时间，牌的位置是那份源片的画面缩到画布：显示尺寸必须一致
    （reveal 的 image_size 也要一致）。无论同尺寸源有一份还是多份，都必须再按 sha256 确认。
    """
    media = badges["media"]
    size = (media["width"], media["height"])
    if media != reveal["media"]:
        errors.append("%s: %s 的 media 与 reveal 内嵌媒体身份不一致——用同一份媒体描述重出两者"
                      % (where, label))
    if reveal["identity"]["media_sha256"] != media["sha256"]:
        errors.append("%s: reveal 的 identity.media_sha256 与内嵌媒体身份不一致——旧 reveal 已失效" % where)
    used = list(dict.fromkeys(cut["source"] for cut in route["cuts"]))
    sizes = "、".join("%s %d×%d" % (source_id, media_of[source_id]["width"],
                                    media_of[source_id]["height"]) for source_id in used)
    same = [source_id for source_id in used
            if (media_of[source_id]["width"], media_of[source_id]["height"]) == size]
    if not same:
        errors.append("%s: %s 的 media 是 %d×%d，这条线路的源片是 %s"
                      "——用线路源片的媒体描述重出 reveal 与接触进度牌"
                      % (where, label, size[0], size[1], sizes))
    if list(reveal["image_size"]) != list(size):
        errors.append("%s: reveal 的 image_size 是 %d×%d，%s 的 media 是 %d×%d"
                      "——两份产物要用同一份媒体描述重出"
                      % (where, reveal["image_size"][0], reveal["image_size"][1],
                         label, size[0], size[1]))
    if errors:
        return None
    if len(same) == 1:
        source_id = same[0]
        if str(media_of[source_id]["sha256"]).lower() == str(media["sha256"]).lower():
            return source_id
        errors.append("%s: 这条线路唯一一份同尺寸源片 %s 的 sha256 与 %s 的 media 不一致"
                      "——按线路源片的当前媒体描述重出 reveal 与接触进度牌" % (where, source_id, label))
        return None
    by_hash = [source_id for source_id in same
               if str(media_of[source_id]["sha256"]).lower() == str(media["sha256"]).lower()]
    if len(by_hash) == 1:
        return by_hash[0]
    errors.append("%s: 这条线路有 %d 份 %d×%d 的源片（%s），%s 的 media 与其中任何"
                  "一份的 sha256 都对不上——按线路源片的媒体描述重出 reveal 与接触进度牌"
                  % (where, len(same), size[0], size[1], sizes, label))
    return None


def card_reveal_errors(route, manifest, media_of, project, where):
    """route_card.json 单独进入合集时也走完整的 reveal v2 当前身份门。"""
    read_errors, problems = [], []
    reveal_path = resolve(manifest["reveal"]["path"], project)
    reveal = load_product(reveal_path, "reveal", manifest["reveal"]["path"], where,
                          REVEAL_HINT, read_errors)
    if reveal is None:
        return read_errors, problems, None
    problems += product_errors(reveal, producer_schema(REVEAL_PRODUCT[0], REVEAL_PRODUCT[1], where),
                               where, "reveal", manifest["reveal"]["path"], REVEAL_PRODUCT[2])
    if problems:
        return read_errors, problems, None
    if reveal["schema"] != "climbing_reveal_v2":
        problems.append("%s: legacy climbing_reveal_v1 只能作为旧证据保留，不能生成新合集图卡；"
                        "请生成 climbing_reveal_v2" % where)
        return read_errors, problems, None
    if manifest["reveal"]["sha256"] != sha256_file(reveal_path):
        problems.append("%s: route_card 记录的 reveal sha256 与当前文件不一致——旧图卡已失效" % where)
    holds_path = resolve(reveal["source"]["holds"], project)
    same_holds = (os.path.normcase(os.path.normpath(str(resolve(manifest["holds"]["path"], project)))) ==
                  os.path.normcase(os.path.normpath(str(holds_path))))
    if not same_holds or manifest["holds"]["sha256"] != reveal["identity"]["holds_sha256"]:
        problems.append("%s: route_card 的 holds 身份与 reveal 不一致——旧图卡已失效" % where)
    input_read_errors, input_problems = reveal_input_errors(reveal, project, where)
    read_errors += input_read_errors
    problems += input_problems
    source = climbing_source(route, manifest, reveal, media_of, where, problems, label="route_card")
    frame_read_errors, frame_problems = source_frame_errors(
        reveal, manifest, project, where, label="route_card")
    read_errors += frame_read_errors
    problems += frame_problems
    numbering_read_errors, numbering_problems = numbering_errors(manifest, project, where)
    read_errors += numbering_read_errors
    problems += numbering_problems
    problems += card_event_errors(manifest, reveal, where)
    found = {"reveal": reveal, "reveal_path": str(reveal_path), "source": source}
    return read_errors, problems, found


def badge_image_errors(badges, project, where, read_errors):
    """每张牌：存在、是全画布 1080×1920 的 PNG、与图层集记录的尺寸和 sha256 一致。"""
    errors = []
    for index, event in enumerate(badges["events"]):
        image = event["image"]
        errors += described_png(image, project, where,
                                "events[%d] (order %s) 的进度牌 %s" % (index, event["order"], image["path"]),
                                BADGE_PNG, read_errors)
    return errors


def route_progress(index, route, schemas, media_of, project):
    """一条线路的 hud.progress → (依据, 读不了的错误, 对不上的错误)；有错时第一项是 None。"""
    where = "routes[%d] (%s).hud.progress" % (index, route["id"])
    progress = route["hud"]["progress"]
    read_errors, problems = [], []
    reveal_path = resolve(progress["reveal"], project)
    badges_path = resolve(progress["badges"], project)
    reveal = load_product(reveal_path, "reveal", progress["reveal"],
                          where, REVEAL_HINT, read_errors)
    badges = load_product(badges_path, "progress_badges", progress["badges"],
                          where, BADGES_HINT, read_errors)
    if read_errors:
        return None, read_errors, []
    media_schema = schemas[MEDIA_CONTRACT[1]]
    problems += product_errors(reveal, schemas[REVEAL_PRODUCT[1]], where, "reveal",
                               progress["reveal"], REVEAL_PRODUCT[2])
    problems += product_errors(badges, schemas[BADGES_PRODUCT[1]], where, "progress_badges",
                               progress["badges"], BADGES_PRODUCT[2], media_schema)
    if problems:
        return None, [], problems
    if reveal.get("schema") == "climbing_reveal_v1":
        return None, [], ["%s: legacy climbing_reveal_v1 只能作为旧证据保留；请生成 climbing_reveal_v2 与进度牌" % where]
    input_read_errors, input_problems = reveal_input_errors(reveal, project, where)
    if input_read_errors:
        return None, input_read_errors, []
    if input_problems:
        return None, [], input_problems
    if badges["reveal"]["sha256"] != sha256_file(reveal_path):
        return None, [], ["%s: progress_badges 记录的 reveal sha256 与当前 reveal 文件不一致——旧进度牌已失效，"
                          "用当前 reveal 重出图卡与进度牌" % where]
    if badges["holds"]["sha256"] != reveal["identity"]["holds_sha256"]:
        return None, [], ["%s: progress_badges 的 holds 身份与 reveal 不一致——旧进度牌已失效" % where]
    source = climbing_source(route, badges, reveal, media_of, where, problems)
    problems += mismatch_errors(reveal, badges, where)
    if problems:
        return None, [], problems
    frame_read_errors, frame_problems = source_frame_errors(reveal, badges, project, where)
    read_errors += frame_read_errors
    problems += frame_problems
    numbering_read_errors, numbering_problems = numbering_errors(badges, project, where)
    read_errors += numbering_read_errors
    problems += numbering_problems
    problems += badge_image_errors(badges, project, where, read_errors)
    if read_errors or problems:
        return None, read_errors, problems
    return {"where": where, "reveal": reveal, "badges": badges, "source": source,
            "reveal_path": str(reveal_path), "badges_path": str(badges_path)}, [], []


def hud_progress(collection, entries, project):
    """每条声明了 hud.progress 的线路 → {线路 id: {where, reveal, badges, source}}。

    reveal 按 climbing-grip-contact 的契约、图层集按 climbing-explain-render 的契约查形状，
    再核对图层集与 reveal 一一对应、媒体与线路源片同一尺寸、每张牌是全画布 PNG 且与记录一致
    （规则与退出码见 check_routes）。
    """
    media_of = {entry[0]["id"]: entry[0]["media"] for entry in entries}
    return check_routes(collection, "progress", route_progress, media_of, project)


def card_progress_errors(collection, cards, hud):
    """A route card and its badges must be two views of the same current reveal v2."""
    problems = []
    for index, route in enumerate(collection["routes"]):
        route_id = route["id"]
        if route_id not in cards or route_id not in hud:
            continue
        where = "routes[%d] (%s).card" % (index, route_id)
        if "manifest" not in cards[route_id]:
            problems.append("%s: 与 hud.progress 同用时必须引用 route_card.json（card.manifest），"
                            "不能只吃一张孤立 PNG" % where)
            continue
        manifest = cards[route_id]["manifest"]
        progress = hud[route_id]
        badges = progress["badges"]
        if (manifest["reveal"] != badges["reveal"] or
                manifest["reveal"]["sha256"] != sha256_file(progress["reveal_path"])):
            problems.append("%s: 图卡与进度牌的 reveal 身份不一致或已失效——用当前 reveal 重出两者" % where)
        if manifest["holds"] != badges["holds"]:
            problems.append("%s: 图卡与进度牌的 holds 身份不一致——旧图卡已失效" % where)
        if manifest["media"] != badges["media"]:
            problems.append("%s: 图卡与进度牌的媒体身份不一致——用同一份媒体描述重出两者" % where)
        if manifest["source_frame"] != badges["source_frame"]:
            problems.append("%s: 图卡与进度牌的空墙帧身份不一致——用 holds 的同一分析帧重出两者" % where)
        if manifest.get("numbering") != badges.get("numbering"):
            problems.append("%s: 图卡与进度牌的 numbering 身份或写法不一致——用同一份编号重出两者" % where)
    return problems


# ---------------------------------------------------------------- 箭头 / 力量流动标注

# 标注的两份产物都归 climbing-explain-render（ADR 0007）：叠加图层计划是标注引擎的输出，抱石标注清单是
# 生成它的声明——计划只带标注 id，要靠清单才知道每个窗口画的是哪一类。
OVERLAY_PRODUCT = ("climbing-explain-render", "overlay_plan.schema.json",
                   "climbing_boulder_overlay_plan_v1")
DECLARATION_PRODUCT = ("climbing-explain-render", "annotations.schema.json",
                       "climbing_boulder_annotations_v1")
ANNOTATION_HINT = ("——先用 climbing-explain-render 的 align_narration.py 对齐抱石标注清单，"
                   "再用 annotate.py 出叠加图层计划，交给 climber_occlusion.py main 出派生主片")
# 合集只收箭头、力量流动（facing / tension / flow / contact）与岩点高亮；技术卡与原理条是抱石讲解的深度
FLOW_GROUPS = ("facing", "tension", "flow", "contact", "principle")
DECLARATION_GROUPS = ("prompts", "highlights", "arrows") + FLOW_GROUPS
REFUSED_GROUPS = {"prompts": "技术卡", "principle": "原理条"}


def declaration_index(declaration):
    """抱石标注清单 → ({标注 id: (组, 条目)}, 重名且无法区分的 id)。id 规则与标注引擎相同：条目自带的 id，
    没有就用 <组>_<序号>；撞名时后到的加 <组>: 前缀，再加前缀还撞名就是重名且无法区分（引擎到这里
    也拒绝重出计划），逐个报出来，不悄悄按最后一条算。"""
    flow = declaration.get("flow") or {}
    index, used, duplicated = {}, set(), []
    for group in DECLARATION_GROUPS:
        items = flow.get(group, []) if group in FLOW_GROUPS else declaration.get(group, [])
        for position, item in enumerate(items):
            uid = item.get("id") or "%s_%d" % (group, position)
            if uid in used:
                uid = "%s:%s" % (group, uid)
            if uid in used:
                duplicated.append(uid)
                continue
            used.add(uid)
            index[uid] = (group, item)
    return index, duplicated


def annotation_errors(route, plan, declaration, derived, where):
    """叠加图层计划与这条线路、抱石标注清单对不上的地方 → (说明行, 窗口里出现的标注 id)。

    计划的 route_id 必须是这条线路的 id；src 与每窗的 src 必须是这条线路 cuts 所用的源，而这些源必须是
    派生主片——墙面层由主片 Guard 烘进派生主片，本地副本带不上。窗口引用的标注都要在清单里找得到，
    技术卡与原理条不收（点名）；标注不超过 6 条、每条不短于 1.2 s；窗口互不重叠；每窗要有 hud_image。
    """
    problems = []
    if plan["route_id"] != route["id"]:
        problems.append("%s: 叠加图层计划的 route_id 是 %s，不是这条线路的 id %s"
                        "——抱石标注清单的 route_id 写合集里这条线路的 id，重出计划"
                        % (where, plan["route_id"], route["id"]))
    used = list(dict.fromkeys(cut["source"] for cut in route["cuts"]))
    plain = [source_id for source_id in used if source_id not in derived]
    if plain:
        problems.append("%s: 这条线路的 cuts 取自 %s，是本地副本不是派生主片——箭头与力量流动画在墙面层，"
                        "只有主片 Guard 的派生主片带得上；先把这份源交给 climber_occlusion.py main，"
                        "sources 里的 media 改指它的 media.json" % (where, "、".join(plain)))
    clips = plan["clips"]
    for label, src in [("src", plan["src"])] + [
            ("clips[%d] (%s) 的 src" % (position, clip["id"]), clip["src"])
            for position, clip in enumerate(clips)]:
        if src not in used:
            problems.append("%s: 叠加图层计划的 %s 是 %s，不是这条线路 cuts 所用的源（%s）"
                            "——抱石标注清单的 src 写合集里这份源的 id"
                            % (where, label, src, "、".join(used)))
    index, duplicated = declaration_index(declaration)
    problems += ["%s: 抱石标注清单里的标注 id 重复且无法区分：%s——给同名的标注换 id，再用这份清单重出叠加图层计划"
                 % (where, uid) for uid in duplicated]
    referenced = {}
    for position, clip in enumerate(clips):
        if "hud_image" not in clip:
            problems.append("%s: clips[%d] (%s) 只有旧的单层 image，没有 hud_image"
                            "——用 annotate.py 重出分层计划，再交主片 Guard" % (where, position, clip["id"]))
        for uid in clip["annotation_ids"]:
            if uid not in index:
                problems.append("%s: clips[%d] (%s) 画的标注 %s 在抱石标注清单里找不到"
                                "——计划不是这份清单出的，用同一份清单重跑 annotate.py"
                                % (where, position, clip["id"], uid))
            else:
                referenced.setdefault(uid, index[uid])
    for uid, (group, item) in referenced.items():
        if group in REFUSED_GROUPS:
            problems.append("%s: 标注 %s 是%s——合集不做技术卡与原理条（那是抱石讲解的深度），"
                            "从抱石标注清单里删掉它再重出叠加图层计划"
                            % (where, uid, REFUSED_GROUPS[group]))
        if "t0" not in item or "t1" not in item:
            problems.append("%s: 抱石标注清单里的 %s 没有 t0/t1——declaration 要用 align_narration.py "
                            "对齐后的清单（annotations.aligned.json）" % (where, uid))
        elif float(item["t1"]) - float(item["t0"]) < MIN_ANNOTATION_SECONDS - 1e-9:
            problems.append("%s: 标注 %s 的窗口 %.2f–%.2f s 只有 %.2f s，不足 %.1f s"
                            "——拉长它的起止再重出计划"
                            % (where, uid, item["t0"], item["t1"],
                               float(item["t1"]) - float(item["t0"]), MIN_ANNOTATION_SECONDS))
    kept = [uid for uid, (group, _item) in referenced.items() if group not in REFUSED_GROUPS]
    if len(kept) > MAX_ANNOTATIONS:
        problems.append("%s: 这条线路有 %d 条标注（%s），超过 %d 条——挑关键动作留下，"
                        "其余从抱石标注清单里删掉"
                        % (where, len(kept), "、".join(kept), MAX_ANNOTATIONS))
    ordered = sorted(clips, key=lambda clip: clip["t0"])
    for earlier, later in zip(ordered, ordered[1:]):
        if later["t0"] < earlier["t1"] - 1e-9:
            problems.append("%s: 标注窗 %s（%.2f–%.2f s）与 %s（%.2f–%.2f s）重叠"
                            "——同一时刻只能铺一张 HUD"
                            % (where, earlier["id"], earlier["t0"], earlier["t1"],
                               later["id"], later["t0"], later["t1"]))
    return problems, kept


def hud_image_errors(plan, project, where, read_errors):
    """每窗的 hud_image：存在、读得了（否则记进 read_errors）、是全画布 1080×1920 的 PNG、
    与计划记录的尺寸和 sha256 一致（否则返回说明行）。"""
    errors = []
    for position, clip in enumerate(plan["clips"]):
        if "hud_image" in clip:
            image = clip["hud_image"]
            errors += described_png(image, project, where,
                                    "clips[%d] (%s) 的 hud_image %s" % (position, clip["id"], image["path"]),
                                    HUD_PNG, read_errors)
    return errors


def route_annotations(index, route, schemas, derived, project):
    """一条线路的 hud.annotations → (依据, 读不了的错误, 对不上的错误)；有错时第一项是 None。"""
    where = "routes[%d] (%s).hud.annotations" % (index, route["id"])
    declared = route["hud"]["annotations"]
    read_errors, problems = [], []
    plan_path = resolve(declared["overlay_plan"], project)
    declaration_path = resolve(declared["declaration"], project)
    plan = load_product(plan_path, "叠加图层计划", declared["overlay_plan"], where, ANNOTATION_HINT, read_errors)
    declaration = load_product(declaration_path, "抱石标注清单", declared["declaration"], where,
                               ANNOTATION_HINT, read_errors)
    if read_errors:
        return None, read_errors, []
    problems += product_errors(plan, schemas[OVERLAY_PRODUCT[1]], where, "叠加图层计划",
                               declared["overlay_plan"], OVERLAY_PRODUCT[2])
    problems += product_errors(declaration, schemas[DECLARATION_PRODUCT[1]], where,
                               "抱石标注清单", declared["declaration"], DECLARATION_PRODUCT[2])
    if problems:
        return None, [], problems
    problems, kept = annotation_errors(route, plan, declaration, derived, where)
    if problems:
        return None, [], problems
    problems += hud_image_errors(plan, project, where, read_errors)
    if read_errors or problems:
        return None, read_errors, problems
    return {"where": where, "plan": plan, "source": plan["src"], "kept": kept,
            "overlay_plan_path": str(plan_path), "declaration_path": str(declaration_path)}, [], []


def hud_annotations(collection, derived, project):
    """每条声明了 hud.annotations 的线路 → {线路 id: {where, plan, source, kept, 两份产物的路径}}。

    叠加图层计划与抱石标注清单各按 climbing-explain-render 的契约查形状，再核对计划说的是这条线路、
    它的源是这条线路 cuts 所用的派生主片，窗口只画箭头、力量流动与岩点高亮、不超过 6 条、每条不短于
    1.2 s，每窗的 hud_image 是全画布 PNG 且与记录一致（规则与退出码见 check_routes）。
    """
    return check_routes(collection, "annotations", route_annotations, derived, project)


def hook_overlap_notes(collection, annotations, derived):
    """从派生主片截取的钩子压着某条线路的标注窗 → 提示行（不拒绝，退出码不变）。

    墙面层已烘进派生主片，钩子从它截取时躲不开：压着标注窗的那几秒预告会带着箭头 / 岩点高亮播出。
    钩子按时间线段 id（hook_01…）点名，说清压的是哪条线路的哪个窗口、重叠多少。
    """
    lines = []
    for index, hook in enumerate((collection.get("opening") or {}).get("hooks", []), 1):
        if hook["source"] not in derived:
            continue
        for route_id, marked in annotations.items():
            for clip in marked["plan"]["clips"]:
                if clip["src"] != hook["source"]:
                    continue
                overlap_start, overlap_end = max(hook["in"], clip["t0"]), min(hook["out"], clip["t1"])
                if overlap_end - overlap_start > 1e-9:
                    lines.append("hooks: hook_%02d（%s %.2f–%.2f s）压着 %s 的标注窗 %s（%.2f–%.2f s），重叠 %.2f–%.2f s"
                                 " 共 %.2f s——钩子取自派生主片，墙面层已烘进画面，这段预告会带着箭头 / 岩点高亮播出；"
                                 "要干净的钩子，换一个不压标注窗的窗口"
                                 % (index, hook["source"], hook["in"], hook["out"], route_id, clip["id"],
                                    clip["t0"], clip["t1"], overlap_start, overlap_end, overlap_end - overlap_start))
    return lines


# ---------------------------------------------------------------- 术语药丸

# 术语高亮与字幕条归 climbing-transcribe（同一次 recut 出的），生物力学摘要归 climbing-pose-tracking：帧里的躯干
# （肩、髋、重心）用来判断药丸的槽位有没有被攀爬者占着。这里只按技能名读它们的契约来核对，不 import。
TERMS_PRODUCT = ("climbing-transcribe", "terms.schema.json", "climbing-transcribe 的 terms 契约")
CUES_PRODUCT = ("climbing-transcribe", "cues.schema.json", "climbing-transcribe 的 cues 契约")
BIOMECH_PRODUCT = ("climbing-pose-tracking", "biomech.schema.json", "climbing_biomech_v1")
PILLS_HINT = ("——先用 climbing-transcribe 转写这份源片（lexicon → run → recut 同批出 terms.json 与 cues.json），"
              "再用 climbing-pose-tracking 的 biomech.py 出它的 biomech.json")

# 三类 HUD 各核对哪些生产者契约（技能名、契约文件名）：进度牌查媒体描述、reveal 与图层集；标注查叠加图层
# 计划与抱石标注清单；药丸查术语高亮、字幕条与生物力学摘要
HUD_PRODUCTS = {
    "progress": (MEDIA_CONTRACT, REVEAL_PRODUCT, BADGES_PRODUCT),
    "annotations": (OVERLAY_PRODUCT, DECLARATION_PRODUCT),
    "pills": (TERMS_PRODUCT, CUES_PRODUCT, BIOMECH_PRODUCT),
}


def declared_routes(collection, key):
    """声明了 hud.<key> 的线路 → [(序号, 线路)]。"""
    return [(index, route) for index, route in enumerate(collection["routes"])
            if key in route.get("hud", {})]


def check_routes(collection, key, check, context, project):
    """三类 HUD 核对的共同骨架 → {线路 id: 依据}。

    没有线路声明时不读任何文件；有就先按技能名取生产者契约（按契约文件名查），再逐条核对：
    check(序号, 线路, 契约, context, 项目目录) → (依据, 读不了的错误, 对不上的错误)，有错时第一项是 None。
    读不了的逐条列出（退出码 2，压过对不上的），对不上是清单不合规（退出码 1）；都不写 plan。
    """
    declared = declared_routes(collection, key)
    if not declared:
        return {}
    first = "routes[%d] (%s).hud.%s" % (declared[0][0], declared[0][1]["id"], key)
    schemas = {product[1]: producer_schema(product[0], product[1], first) for product in HUD_PRODUCTS[key]}
    found, read_errors, problems = {}, [], []
    for index, route in declared:
        kept, unreadable, mismatches = check(index, route, schemas, context, project)
        read_errors += unreadable
        problems += mismatches
        if kept is not None:
            found[route["id"]] = kept
    if read_errors:
        raise UpstreamError("\n".join(read_errors + problems))
    if problems:
        raise ListError("\n".join(problems))
    return found


def pill_source_errors(route, subs_of, paths, where):
    """cues 必须是这条线路某一刀所用源片在清单里声明的字幕目录，terms 与 cues 同一目录 → (说明行, 源片 id)。

    药丸的时间（词首、字幕条的止）是那份源片上的秒：指到别的源片的字幕目录，时间就对不上画面。"""
    declared = route["hud"]["pills"]
    problems = []
    wanted = os.path.normcase(os.path.normpath(str(paths["cues"])))
    used = list(dict.fromkeys(cut["source"] for cut in route["cuts"]))
    same = [source_id for source_id in used
            if os.path.normcase(os.path.normpath(subs_of[source_id][1])) == wanted]
    if not same:
        problems.append(
            "%s: cues %s 不是这条线路任一刀所用源片的字幕目录（%s）——cues 写 cuts 所用源片在清单里声明的字幕目录"
            % (where, declared["cues"],
               "、".join("%s：%s" % (source_id, subs_of[source_id][0]) for source_id in used)))
    folders = [os.path.normcase(os.path.normpath(str(paths[key].parent))) for key in ("terms", "cues")]
    if folders[0] != folders[1]:
        problems.append("%s: 术语高亮 %s 与字幕条 %s 不在同一字幕目录——terms.json 是 recut 与 cues.json 同批写出的"
                        % (where, declared["terms"], declared["cues"]))
    return problems, (same[0] if same else None)


def batch_errors(terms, cues, where):
    """terms.json 的每处命中都要指回 cues.json 里的一条、时间落在那条之内：对不上就是两份不同批。"""
    cue_of = {cue["id"]: cue for cue in cues}
    problems = []
    for hit in terms["terms"]:
        cue = cue_of.get(hit["cue"])
        if cue is None:
            problems.append(
                "%s: terms.json 的命中「%s」%s——terms.json 与 cues.json 要是同一次 recut 出的，"
                "重跑 climbing-transcribe 的 recut（或 highlight）"
                % (where, hit["term"], "不在任何字幕条里（cue 为 null）" if hit["cue"] is None
                   else "指回 cue %s，cues.json 里没有这一条" % hit["cue"]))
        elif hit["start"] < cue["start"] - 0.01 or hit["end"] > cue["end"] + 0.01:
            problems.append(
                "%s: terms.json 的命中「%s」的时间 %.2f–%.2f s 落在它所指的 cue %d（%.2f–%.2f s）之外"
                "——两份不是同一次 recut 出的，重跑 climbing-transcribe 的 recut"
                % (where, hit["term"], hit["start"], hit["end"], cue["id"], cue["start"], cue["end"]))
    return problems


def route_pills(index, route, schemas, subs_of, project):
    """一条线路的 hud.pills → (依据, 读不了的错误, 对不上的错误)；有错时第一项是 None。"""
    where = "routes[%d] (%s).hud.pills" % (index, route["id"])
    declared = route["hud"]["pills"]
    read_errors, problems = [], []
    paths = {key: resolve(declared[key], project) for key in ("terms", "cues", "biomech")}
    terms = load_product(paths["terms"], "术语高亮", declared["terms"], where, PILLS_HINT, read_errors)
    cues = load_product(paths["cues"], "字幕条", declared["cues"], where, PILLS_HINT, read_errors, array=True)
    biomech = load_product(paths["biomech"], "生物力学摘要", declared["biomech"], where, PILLS_HINT, read_errors)
    if read_errors:
        return None, read_errors, []
    problems += shape_lines(terms, schemas[TERMS_PRODUCT[1]], where, "术语高亮", declared["terms"], TERMS_PRODUCT[2])
    problems += shape_lines(cues, schemas[CUES_PRODUCT[1]], where, "字幕条", declared["cues"], CUES_PRODUCT[2])
    problems += shape_lines(biomech, schemas[BIOMECH_PRODUCT[1]], where, "生物力学摘要", declared["biomech"],
                            BIOMECH_PRODUCT[2])
    if problems:
        return None, [], problems
    problems, source = pill_source_errors(route, subs_of, paths, where)
    problems += batch_errors(terms, cues, where)
    if problems:
        return None, [], problems
    return {"where": where, "terms": terms, "cues": cues, "biomech": biomech, "source": source,
            "terms_path": str(paths["terms"]), "cues_path": str(paths["cues"]),
            "biomech_path": str(paths["biomech"])}, [], []


def hud_pills(collection, entries, project):
    """每条声明了 hud.pills 的线路 → {线路 id: {where, terms, cues, biomech, source, 三份产物的路径}}。

    术语高亮与字幕条按 climbing-transcribe 的契约、生物力学摘要按 climbing-pose-tracking 的契约查形状；
    字幕条必须是这条线路某一刀所用源片的字幕目录，术语高亮与它同一目录、同一批（每处命中指回一条字幕条且时间落在
    那条之内）。规则与退出码见 check_routes。
    """
    resolved = {entry[0]["id"]: entry[1] for entry in entries}
    subs_of = {source["id"]: (source["subs"], resolved[source["id"]]) for source in collection["sources"]}
    return check_routes(collection, "pills", route_pills, subs_of, project)


def select_pills(route, products, duration_of):
    """一条线路的术语高亮命中 → (药丸, 丢掉的, 按分节的命中数)。

    只取 section 为「术语」的命中；同一术语只出首次（词首最早的）；词首要落在保留区间内；每条线路不超过
    MAX_PILLS 枚，多的丢掉；窗口是 [词首, 所在字幕条的止)，止于这条线路上下一枚药丸的词首与所在保留区间的
    出点之中最早的（同一条字幕条里连说两个术语，两枚药丸前后相接，不重叠）；不足 MIN_PILL_SECONDS 就向后拉长，
    但不超过这两处——还够不到就不铺它。丢掉的每条记 why（outside / cap / short，之后画图时还有 slot）与给人看的原因。"""
    where, cue_of = products["where"], {cue["id"]: cue for cue in products["cues"]}
    hits = products["terms"]["terms"]
    counted = {name: 0 for name in ("术语", "专名", "项目", "未分节")}
    for hit in hits:
        counted[hit.get("section", "未分节")] += 1
    first = {}
    for hit in hits:
        if hit.get("section") == PILL_SECTION:
            first.setdefault(hit["term"], hit)
    cuts = []       # 这条线路在药丸源片上的每一刀 (入点, 出点, cut)
    for cut in route["cuts"]:
        if cut["source"] == products["source"]:
            end = float(duration_of[cut["source"]]) if cut["out"] is None else cut["out"]
            cuts.append((cut["in"], end, cut))
    inside, dropped = [], []
    for hit in first.values():
        cut = next((item for item in cuts if item[0] <= hit["start"] < item[1]), None)
        if cut is None:
            dropped.append({"term": hit["term"], "start": hit["start"], "why": "outside",
                            "reason": "词首落在保留区间之外"})
        else:
            inside.append((hit, cut))
    dropped += [{"term": hit["term"], "start": hit["start"], "why": "cap",
                 "reason": "超出 %d 枚" % MAX_PILLS} for hit, _cut in inside[MAX_PILLS:]]
    kept, following = [], None       # following：这条线路上下一枚铺着的药丸（倒着走）
    for hit, (cut_in, cut_out, cut) in reversed(inside[:MAX_PILLS]):
        start = hit["start"]
        limit = cut_out if following is None else min(cut_out, following["start"])
        end = min(cue_of[hit["cue"]]["end"], limit)
        if end - start < MIN_PILL_SECONDS - 1e-9:
            end = min(round(start + MIN_PILL_SECONDS, 3), limit)
        if end - start < MIN_PILL_SECONDS - 1e-9:
            blocked = ("下一枚药丸「%s」%.2f s 就开始" % (following["term"], following["start"])
                       if following is not None and following["start"] < cut_out
                       else "保留区间 %.2f s 就结束" % cut_out)
            dropped.append({"term": hit["term"], "start": start, "why": "short",
                            "reason": "%s，够不到 %.1f s" % (blocked, MIN_PILL_SECONDS)})
            continue
        kept.append({"term": hit["term"], "start": start, "end": round(end, 3), "cut": cut})
        following = kept[-1]
    kept.reverse()
    dropped.sort(key=lambda item: item["start"])
    return kept, dropped, counted


# 躯干：COCO-17 的左右肩（5、6）与左右髋（11、12），重心（com）也算；药丸的槽位被躯干占着就不放那里
TORSO_JOINTS = (5, 6, 11, 12)
CANVAS_WIDTH, CANVAS_HEIGHT = 1080.0, 1920.0
PILL_CLEARANCE = 16         # 躯干离药丸盒子不到这么多画布像素也算占着（药丸不贴着人）
PILL_OCCUPIED = 0.5         # 窗口里超过这个比例的时间躯干在槽位里，槽位就算被占


def canvas_map(media, fit):
    """源片显示像素 → 画布像素，与装配器写片段变换同一口径：没有 fit 是 contain（等比缩放居中），
    fit=fill 先按 contain 倍率 k 再放大到盖住画布，锚点落到画布中心。

    算式的家在 climbing-jianying-draft 的 references/plan-contract.md（contain 倍率 k、填充倍率 s）：
    入口不得 import 能力的脚本，这里只能镜像一份——那边改了，这里要跟着改。
    """
    width, height = float(media["width"]), float(media["height"])
    k = min(CANVAS_WIDTH / width, CANVAS_HEIGHT / height)
    if not fit:
        return lambda x, y: (x * k + (CANVAS_WIDTH - width * k) / 2, y * k + (CANVAS_HEIGHT - height * k) / 2)
    scale = max(CANVAS_WIDTH / (width * k), CANVAS_HEIGHT / (height * k)) * k
    anchor_x, anchor_y = fit.get("anchor", [width / 2, height / 2])
    return lambda x, y: (CANVAS_WIDTH / 2 + (x - float(anchor_x)) * scale,
                         CANVAS_HEIGHT / 2 + (y - float(anchor_y)) * scale)


def convex_hull(points):
    """点的凸包（Andrew 单调链）；两点退化为线段，一点退化为点。"""
    points = sorted(set(points))
    if len(points) <= 2:
        return points

    def turn(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    lower, upper = [], []
    for point in points:
        while len(lower) >= 2 and turn(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)
    for point in reversed(points):
        while len(upper) >= 2 and turn(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)
    return lower[:-1] + upper[:-1]


def shape_meets_rect(points, rect):
    """凸多边形（或点、线段）与轴对齐矩形是否相交：分离轴——x 轴、y 轴与各边的法线。"""
    x0, y0, x1, y1 = rect
    corners = [(x0, y0), (x1, y0), (x0, y1), (x1, y1)]
    edges = list(zip(points, points[1:]))
    if len(points) > 2:
        edges.append((points[-1], points[0]))
    axes = [(1.0, 0.0), (0.0, 1.0)] + [
        (-(b[1] - a[1]), b[0] - a[0]) for a, b in edges if a != b]
    for ax, ay in axes:
        length = math.hypot(ax, ay)
        ax, ay = ax / length, ay / length
        mine = [px * ax + py * ay for px, py in points]
        theirs = [px * ax + py * ay for px, py in corners]
        if max(mine) < min(theirs) - 1e-9 or max(theirs) < min(mine) - 1e-9:
            return False
    return True


def slot_occupancy(biomech, to_canvas, start, end, rect):
    """药丸窗口 [start, end) 里躯干（外扩 PILL_CLEARANCE）与槽位盒子相交的时间占比、生物力学摘要覆盖到的占比。

    每帧代表从它的 t 到下一帧的 t（末帧到 t + 1/fps），裁到窗口内；没有姿态的帧不算占着，但算覆盖；
    窗口里没有帧的时刻（摘要没覆盖到）按没遮挡算，由调用方提示。"""
    frames, step = biomech["frames"], 1.0 / float(biomech["fps"])
    x0, y0, x1, y1 = rect
    padded = (x0 - PILL_CLEARANCE, y0 - PILL_CLEARANCE, x1 + PILL_CLEARANCE, y1 + PILL_CLEARANCE)
    covered = occupied = 0.0
    for index, frame in enumerate(frames):
        following = frames[index + 1]["t"] if index + 1 < len(frames) else frame["t"] + step
        overlap = min(following, end) - max(frame["t"], start)
        if overlap <= 0:
            continue
        covered += overlap
        if frame["com"] is None:
            continue
        shape = [to_canvas(*frame["kpts"][joint]) for joint in TORSO_JOINTS if frame["kpts"][joint] is not None]
        shape.append(to_canvas(*frame["com"]))
        if shape_meets_rect(convex_hull(shape), padded):
            occupied += overlap
    total = end - start
    return occupied / total, covered / total


def draw_pills(collection, pills, entries, args, project):
    """给每条线路选出的药丸定槽位、出图 → ({线路 id: {where, products, pills, dropped}}, 提示行)。

    药丸由入口自己画（gen_cards 的 Pillow 出图与字体，与章节卡同一套），写在 --assets-dir（默认
    <项目>/draft/assets）下，文件名带内容哈希。筛选规则见 select_pills。槽位：先章节牌之下靠左，躯干在窗口里
    过半时间经过那里就退到字幕带之上靠右，两处都被占就不铺它。躯干取自生物力学摘要的帧，按源片的 fit 映射到画布。
    """
    try:
        import gen_cards
    except ImportError as exc:
        raise UpstreamError("出术语药丸需要 Pillow：%s" % exc)
    try:
        fonts = gen_cards.Fonts(*gen_cards.resolve_fonts(args.font, args.font_light))
    except gen_cards.InputError as exc:
        raise UpstreamError(str(exc))
    assets = resolve(args.assets_dir if args.assets_dir is not None
                     else Path(project) / "draft" / "assets", project)
    assets.mkdir(parents=True, exist_ok=True)
    source_of = {entry[0]["id"]: entry[0] for entry in entries}
    duration_of = {entry[0]["id"]: entry[0]["media"]["duration"] for entry in entries}
    order = (gen_cards.SLOT_TOP_LEFT, gen_cards.SLOT_BOTTOM_RIGHT)     # 先章节牌之下，再字幕带之上
    drawn, notes = {}, []
    for route in collection["routes"]:
        products = pills.get(route["id"])
        if products is None:
            continue
        kept, dropped, counted = select_pills(route, products, duration_of)
        source = source_of[products["source"]]
        to_canvas = canvas_map(source["media"], source.get("fit"))
        shown = []
        for index, pill in enumerate(kept, 1):
            slots = gen_cards.pill_slots(pill["term"], fonts)
            occupied = {slot: slot_occupancy(products["biomech"], to_canvas, pill["start"], pill["end"], box)
                        for slot, box in slots.items()}
            free = [slot for slot in order if occupied[slot][0] <= PILL_OCCUPIED + 1e-9]
            if not free:
                dropped.append({"term": pill["term"], "start": pill["start"], "why": "slot",
                                "reason": "两个槽位都被躯干占着（章节牌之下 %d%%、字幕带之上 %d%%），没有地方放"
                                          % tuple(round(100 * occupied[slot][0]) for slot in order)})
                continue
            pill["slot"] = free[0]
            pill["occupied"] = {slot: round(occupied[slot][0], 2) for slot in order}
            uncovered = min(occupied[slot][1] for slot in order)
            if uncovered < 1.0 - 1e-9:
                notes.append("pills: %s 「%s」的窗口 %.2f–%.2f s 里生物力学摘要只覆盖 %.2f s，没覆盖的时刻按没遮挡算"
                             % (products["where"], pill["term"], pill["start"], pill["end"],
                                uncovered * (pill["end"] - pill["start"])))
            pill["image"] = gen_cards.save(gen_cards.term_pill(pill["term"], slots[pill["slot"]], fonts), assets,
                                           "%s%s_%02d" % (PILL_CLIP_PREFIX, route["id"], index))
            shown.append(pill)
        notes += pill_notes(products["where"], shown, dropped, counted)
        drawn[route["id"]] = {"where": products["where"], "products": products, "pills": shown,
                             "dropped": dropped}
    return drawn, notes


def pill_notes(where, kept, dropped, counted):
    """药丸的提示行：一条总览，丢掉的按原因点名（保留区间外、超出 8 枚各一行，够不到 1.2 s 与槽位被占的各一枚一行）。"""
    lines = ["pills: %s 命中 %d 处：术语 %d、专名 %d、项目 %d、未分节 %d；铺 %d 枚"
             % (where, sum(counted.values()), counted["术语"], counted["专名"], counted["项目"],
                counted["未分节"], len(kept))]
    for why, head in (("outside", "词首落在保留区间之外，不出药丸："),
                      ("cap", "超出 %d 枚，不铺：" % MAX_PILLS)):
        names = ["%s（%.2f s）" % (item["term"], item["start"]) for item in dropped if item["why"] == why]
        if names:
            lines.append("pills: %s %s%s" % (where, head, "、".join(names)))
    lines += ["pills: %s 「%s」%.2f s 起，%s，不铺它" % (where, item["term"], item["start"], item["reason"])
              for item in dropped if item["why"] not in ("outside", "cap")]
    return lines


def shown_events(reveal, badges, where, notes):
    """要显示的牌，按首次接触排序 → [{order, t, image}]。

    每枚牌的显示窗是它的首次接触时刻到下一个事件的首次接触时刻。自己的窗不足 MIN_SUB_SECONDS
    的牌不显示（两个新岩点不到 0.4 s 就先后碰到），它的窗并入前一段：前一张牌延到下一个显示的事件；
    开头就没有前一张时，入点到下一个显示的事件都没有牌。
    """
    ordered = sorted(zip(reveal["events"], badges["events"]), key=lambda pair: pair[0]["t"])
    shown = []
    for index, (event, badge) in enumerate(ordered):
        following = ordered[index + 1][0]["t"] if index + 1 < len(ordered) else None
        if following is not None and following - event["t"] < MIN_SUB_SECONDS - 1e-9:
            notes.append("progress: %s order %d 的显示窗 %.2f–%.2f s 不足 %.1f s，不显示它，"
                         "它的窗并入前一段（前一张牌延到下一个事件）"
                         % (where, event["order"], event["t"], following, MIN_SUB_SECONDS))
            continue
        shown.append({"order": event["order"], "t": event["t"], "image": dict(badge["image"])})
    return shown


class Piece(NamedTuple):
    """一刀里的一段子段：源片上的 [start, end) 与这段上显示的牌、标注窗的 HUD、药丸（没有就 None）。"""
    start: float
    end: float
    badge: Any
    clip: Any
    pill: Any


# 每一类 HUD：子段上的字段、提示用的家族名、说明行里的名词（「入点到」「里」用）与直接指它的写法（「从入点」「铺到」用）
PIECE_KINDS = (
    ("badge", "progress", " order %d", "order %d"),
    ("clip", "annotations", "标注窗 %s", "%s"),
    ("pill", "pills", "药丸「%s」", "「%s」"),
)


def cut_pieces(start, end, shown, clips, pills=()):
    """一刀内的子段 [入点, 各显示事件的首次接触时刻、各标注窗的 t0 / t1 与各药丸窗的起止（取并集）, …, 出点)，
    每段配显示窗盖住它的那张牌、标注窗盖住它的那一张 HUD 与药丸窗盖住它的那一枚药丸（没有就 None）。"""
    bounds = {start, end}
    bounds.update(event["t"] for event in shown if start < event["t"] < end)
    bounds.update(t for clip in clips for t in (clip["t0"], clip["t1"]) if start < t < end)
    bounds.update(t for pill in pills for t in (pill["start"], pill["end"]) if start < t < end)
    bounds = sorted(bounds)
    pieces = []
    for piece_start, piece_end in zip(bounds, bounds[1:]):
        covering = [event for event in shown if event["t"] <= piece_start]
        hit = [clip for clip in clips if clip["t0"] <= piece_start < clip["t1"]]
        # 药丸按时间先后给：窗有重叠时（select_pills 已不让它发生）这一段显示词首最晚的那一枚
        showing = [pill for pill in pills if pill["start"] <= piece_start < pill["end"]]
        pieces.append(Piece(piece_start, piece_end, covering[-1] if covering else None,
                            hit[0] if hit else None, showing[-1] if showing else None))
    return pieces


def merge_short(pieces, where, cut_index, notes, annotation_where=None, pill_where=None):
    """不足 MIN_SUB_SECONDS 的子段不单独成段（装配器不收）：并入前一段——前一张牌 / 前一个标注窗 / 前一枚药丸铺到它的
    末尾，这一段上与前一段不同的那张牌 / 标注 / 药丸就不显示了；它是这一刀的第一段时并入后一段——后一张牌 / 后一个
    标注窗 / 后一枚药丸从入点铺起。牌的提示用 where，标注窗的用 annotation_where，药丸的用 pill_where（没有的
    家族不传）。"""
    wheres = {"progress": where, "annotations": annotation_where, "pills": pill_where}
    kinds = [kind for kind in PIECE_KINDS if wheres[kind[1]] is not None]

    def name(item, family):
        """这张牌的 order、这个标注窗的 id、这枚药丸的词——各类 HUD 认人的那个名字。"""
        if family == "progress":
            return item["order"]
        return item["id"] if family == "annotations" else item["term"]

    merged, lead = [], None
    for piece in pieces:
        start = piece.start
        if lead is not None:
            start = lead.start
            for field, family, noun, short in kinds:
                item = getattr(piece, field)
                if item is not None:
                    notes.append("%s: %s cuts[%d] 入点到%s 只有 %.2f s，不足 %.1f s，%s 从入点 %.2f 铺起"
                                 % (family, wheres[family], cut_index, noun % name(item, family),
                                    piece.start - start, MIN_SUB_SECONDS, short % name(item, family), start))
            lead = None
        if piece.end - start < MIN_SUB_SECONDS - 1e-9:
            if merged:
                previous = merged[-1]
                # 零头上的牌 / 标注 / 药丸与前一段是同一个（边界来自别的家族的窗）时它并没被丢掉，不用报
                for field, family, noun, _short in kinds:
                    item = getattr(piece, field)
                    if item is None or item is getattr(previous, field):
                        continue
                    if family == "progress":
                        notes.append("progress: %s cuts[%d] 里%s 只剩 %.2f s，不足 %.1f s，这一刀不显示它，"
                                     "前一张牌铺到 %.2f"
                                     % (where, cut_index, noun % name(item, family), piece.end - start,
                                        MIN_SUB_SECONDS, piece.end))
                    else:
                        notes.append("%s: %s cuts[%d] 里%s 只剩 %.2f s，不足 %.1f s，这一刀不铺它"
                                     % (family, wheres[family], cut_index, noun % name(item, family),
                                        piece.end - start, MIN_SUB_SECONDS))
                # 牌延到下一事件是常态，不报；标注窗与药丸被拉长了要说
                for field, family, noun, short in kinds[1:]:
                    item = getattr(previous, field)
                    if item is not None and getattr(piece, field) is None:
                        notes.append("%s: %s cuts[%d] %s 之后只剩 %.2f s，不足 %.1f s，%s 铺到 %.2f"
                                     % (family, wheres[family], cut_index, noun % name(item, family),
                                        piece.end - start, MIN_SUB_SECONDS, short % name(item, family), piece.end))
                merged[-1] = previous._replace(end=piece.end)
            else:
                lead = piece
            continue
        merged.append(piece._replace(start=start))
    if lead is not None:
        merged.append(lead)      # 整刀都不足最小长度：是保留区间自己的事，留给审计去报
    return merged


def split_routes(collection, hud, annotations, entries, drawn=None):
    """声明了 hud.progress、hud.annotations 或 hud.pills 的线路 → ({线路 id: [(时间线段 id, cut, in, out, 牌, 标注窗, 药丸), …]}, 提示)。

    牌的显示窗、标注窗与药丸窗的边界取并集，切成同一批子段——三条轨绑的是同一批子段。只切攀爬源
    （图层集的媒体）、标注与药丸所在源上的那一刀，别的源上的刀原样一段；用到源尾的刀，末段的 out 仍是 null。
    时间线段 id 是 <线路id>_c<刀序号>_<w|a|p><子段序号>（有进度牌用 w，只有标注用 a，只有药丸用 p），
    没有任何窗的子段也照此编号。drawn 是 draw_pills 的返回（每条线路铺下的药丸）。
    """
    media_of = {entry[0]["id"]: entry[0]["media"] for entry in entries}
    pieces_of, notes = {}, []
    for route in collection["routes"]:
        progress, marked = hud.get(route["id"]), annotations.get(route["id"])
        pilled = (drawn or {}).get(route["id"])
        if progress is None and marked is None and pilled is None:
            continue
        where = (progress or marked or pilled)["where"]
        shown = (shown_events(progress["reveal"], progress["badges"], progress["where"], notes)
                 if progress else [])
        windows = marked["plan"]["clips"] if marked else []
        pills = pilled["pills"] if pilled else []
        suffix = sub_suffix(route)
        pieces = []
        for cut_index, cut in enumerate(route["cuts"], 1):
            end = float(media_of[cut["source"]]["duration"]) if cut["out"] is None else cut["out"]
            parts = cut_pieces(cut["in"], end,
                               shown if progress and cut["source"] == progress["source"] else [],
                               [clip for clip in windows if clip["src"] == cut["source"]],
                               [pill for pill in pills if pill["cut"] is cut])
            parts = merge_short(parts, where, cut_index - 1, notes,
                                marked["where"] if marked else None, pilled["where"] if pilled else None)
            for part_index, part in enumerate(parts, 1):
                pieces.append(("%s_c%02d_%s%02d" % (route["id"], cut_index, suffix, part_index), cut,
                               part.start, None if cut["out"] is None and part_index == len(parts)
                               else part.end, part.badge, part.clip, part.pill))
        pieces_of[route["id"]] = pieces
    return pieces_of, notes


def route_colours(hud):
    """每条有进度牌的线路 → reveal 事件里出现最多的 color_hex，能定时带上簇名 → ({线路 id: …}, 提示)。

    岩点的颜色在 reveal 的 events[].color_hex（每枚岩点取所在颜色簇的平均色），reveal.clusters
    只带 id/name/n_holds。事件跨几个簇时取事件最多的 hex（并列取先触碰的）并提示所有的颜色；
    这时 reveal 说不出哪个名字对应哪个 hex，簇名记 None。reveal 至少有一个事件（图层集要求，
    两者又一一对应），所以这里不会没有颜色。
    """
    colours, notes = {}, []
    for route_id, progress in hud.items():
        counts = {}
        for event in progress["reveal"]["events"]:
            counts.setdefault(str(event["color_hex"]).lower(), [0, event["order"]])[0] += 1
        ranked = sorted(counts, key=lambda hex_value: (-counts[hex_value][0], counts[hex_value][1]))
        names = [cluster["name"] for cluster in progress["reveal"]["clusters"]]
        if len(ranked) > 1:
            notes.append("progress: %s reveal 的事件跨 %d 个颜色簇（reveal 选中的簇：%s）：%s；"
                         "进度条取事件最多的 %s"
                         % (progress["where"], len(ranked), "、".join(names),
                            "、".join("%s ×%d" % (hex_value, counts[hex_value][0])
                                      for hex_value in ranked), ranked[0]))
        colours[route_id] = {"color_hex": ranked[0],
                             "cluster": names[0] if len(names) == 1 else None,
                             "clusters": names}
    return colours, notes


def colour_errors(collection, colours):
    """清单的 color 必须等于 reveal 被选中颜色簇的 hex（不区分大小写）：进度条的颜色就是岩点的颜色。"""
    return ["routes[%d] (%s).color: %s 与 reveal 被选中颜色簇的 %s 不一致——把清单的 color 改成 %s"
            % (index, route["id"], route["color"], colours[route["id"]]["color_hex"],
               colours[route["id"]]["color_hex"])
            for index, route in enumerate(collection["routes"])
            if route["id"] in colours
            and route["color"].lower() != colours[route["id"]]["color_hex"]]


def hud_notes(layout):
    """plan.notes：每条有进度牌的线路记下推导出的颜色与两份产物（路径、sha256），每条有标注的线路记下
    叠加图层计划与抱石标注清单（路径、sha256）、窗口里出现的标注，每条有药丸的线路记下三份产物（路径、sha256）、
    铺下的药丸（词、窗、槽位、图）与丢掉的（原因）；装配不读，只给人追溯。layout 是 assemble 收到的那一包。"""
    notes = {}
    if layout["badges"]:
        notes["progress"] = {}
        for route_id, found in layout["badges"].items():
            notes["progress"][route_id] = dict(
                layout["colours"][route_id], source=found["source"],
                reveal=found["reveal_path"], reveal_sha256=sha256_file(found["reveal_path"]),
                badges=found["badges_path"], badges_sha256=sha256_file(found["badges_path"]))
    if layout["annotations"]:
        notes["annotations"] = {}
        for route_id, found in layout["annotations"].items():
            notes["annotations"][route_id] = {
                "source": found["source"], "annotations": list(found["kept"]),
                "clips": len(found["plan"]["clips"]),
                "overlay_plan": found["overlay_plan_path"],
                "overlay_plan_sha256": sha256_file(found["overlay_plan_path"]),
                "declaration": found["declaration_path"],
                "declaration_sha256": sha256_file(found["declaration_path"])}
    if layout.get("pills"):
        notes["pills"] = {}
        for route_id, drawn in layout["pills"].items():
            products = drawn["products"]
            notes["pills"][route_id] = {
                "source": products["source"],
                "terms": products["terms_path"], "terms_sha256": sha256_file(products["terms_path"]),
                "cues": products["cues_path"], "cues_sha256": sha256_file(products["cues_path"]),
                "biomech": products["biomech_path"], "biomech_sha256": sha256_file(products["biomech_path"]),
                "kept": [{key: pill[key] for key in ("term", "start", "end", "slot", "occupied", "image")}
                         for pill in drawn["pills"]],
                "dropped": drawn["dropped"]}
    return notes


def collection_evidence(collection, cards, layout, project):
    """把 build_plan 已核对的 reveal 同批输入身份交给 plan，供草稿与安装前审计复核。"""
    records, seen = [], set()

    def add(route_id, kind, path, digest=None):
        absolute = resolve(path, project)
        key = (route_id, kind, os.path.normcase(os.path.normpath(str(absolute))))
        if key in seen:
            return
        seen.add(key)
        records.append({"route": route_id, "kind": kind, "path": str(absolute),
                        "sha256": digest or sha256_file(absolute)})

    badges = (layout or {}).get("badges", {})
    for route in collection["routes"]:
        route_id = route["id"]
        card = (cards or {}).get(route_id)
        progress = badges.get(route_id)
        found = progress or card
        if found is None:
            continue
        reveal = found["reveal"]
        add(route_id, "reveal", found["reveal_path"])
        for key in ("holds", "contacts", "phases", "contact_reviews", "supplements"):
            if key in reveal["source"]:
                add(route_id, key, reveal["source"][key], reveal["identity"][key + "_sha256"])
        if card is not None:
            add(route_id, "route_card", card["manifest_path"])
        if progress is not None:
            add(route_id, "progress_badges", progress["badges_path"])
        still = progress["badges"] if progress is not None else card["manifest"]
        add(route_id, "source_frame", still["source_frame"]["path"], still["source_frame"]["sha256"])
        numbering = still.get("numbering")
        if numbering:
            add(route_id, "numbering", numbering["path"], numbering["sha256"])
    return records


def load_words(path, where):
    """词级账本 → [(词首, 词尾), ...]，按时间排序。

    只认 climbing-transcribe 的 transcript.json 形状：顶层 words 数组，每项带 start、end
    （与装配器同一口径；入口不 import 别的技能，这里自己读）。
    """
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise UpstreamError("%s: 词级账本读不了 %s：%s——回 climbing-transcribe 重转"
                            % (where, path, exc))
    if not isinstance(document, dict) or not isinstance(document.get("words"), list):
        raise UpstreamError("%s: 词级账本不是词级账本（要有顶层 words 数组）：%s"
                            "——回 climbing-transcribe 重转" % (where, path))
    try:
        words = [(float(word["start"]), float(word["end"]))
                 for word in document["words"]
                 if word.get("start") is not None and word.get("end") is not None]
    except (AttributeError, KeyError, TypeError, ValueError):
        raise UpstreamError("%s: 词级账本里有词缺 start / end，或不是数：%s"
                            "——回 climbing-transcribe 重转" % (where, path))
    return sorted(words)


def presnap(collection, entries, cards):
    """切点预吸附：就地改各线路的首尾切点，返回 (吸附记录, 提示)。

    图卡是静帧，装配器遇到静帧邻居就不吸附相邻切点，所以这里先吸。只动被图卡关掉的那两处：
    声明了 card 的线路的首个入点，以及下一条线路声明了 card 时它的末个出点（out 为 null
    表示用到源尾，没有切点）。入点吸附到计划入点之前最近的词首、出点吸附到计划出点之后
    最近的词尾，各在 1.2 s 内，只向外扩、不吞计划内的内容。

    同一份源片上的保留区间不因吸附而重叠（中间隔了图卡也算）：入点不早于前一段当前的出点、
    出点不晚于后一段的入点，免得刚说完的词在图卡之后再响一遍。按播放顺序处理，所以前一段
    吸附后的出点才算数；钩子排在最前面播，它的出点同样算前一段——钩子播到 5.5 s，图卡之后线路的
    入点就不能吸回 4.5 s 的词首。出点已在计划入点之后的区间（源片时间倒着走）不是刚播过的，不挡。
    钩子自己不动（装配器照旧吸附它）。词级账本里没有词的源片保持计划切点，记一条提示。
    """
    routes = collection["routes"]
    transcript_of = {entry[0]["id"]: entry[2] for entry in entries}
    duration_of = {entry[0]["id"]: entry[0]["media"]["duration"] for entry in entries}
    where_of = {entry[0]["id"]: "sources[%d] (%s)" % (index, entry[0]["id"])
                for index, entry in enumerate(entries)}
    # 每条线路末个区间在同一份源片上后继的保留区间的入点（钩子不算）；它还没轮到吸附
    following_in, seen = {}, {}
    for route in reversed(routes):
        following_in[route["id"]] = seen.get(route["cuts"][-1]["source"])
        for cut in reversed(route["cuts"]):
            seen[cut["source"]] = cut["in"]

    words_of, snaps, unsnapped = {}, [], []
    # 每份源片上最近一个保留区间当前的出点（吸附过的算吸附后的）；钩子最先播，它的出点从这里起算
    last_out = {hook["source"]: hook["out"]
                for hook in (collection.get("opening") or {}).get("hooks", [])
                if hook["out"] is not None}

    def words(source_id):
        """这份源片的词级账本：只在做吸附时才读，没有图卡的清单一个都不读。"""
        if source_id not in words_of:
            words_of[source_id] = load_words(transcript_of[source_id], where_of[source_id])
        return words_of[source_id]

    def snap_in(index):
        route = routes[index]
        cut = route["cuts"][0]
        source_id, planned = cut["source"], cut["in"]
        ledger = words(source_id)
        if not ledger:
            unsnapped.append((source_id, index))
            return
        low = planned - BREATH_WINDOW_SECONDS
        earlier = last_out.get(source_id)
        if earlier is not None and earlier <= planned:
            low = max(low, earlier)
        starts = [start for start, _ in ledger if low <= start <= planned]
        if starts and planned - max(starts) > BREATH_MIN_MOVE_SECONDS:
            cut["in"] = round(max(0.0, max(starts) - BREATH_PAD_SECONDS), 3)
            snaps.append({"segment": cut_head_id(route, 1), "edge": "in",
                          "from": planned, "to": cut["in"]})

    def snap_out(index):
        route = routes[index]
        cut = route["cuts"][-1]
        source_id, planned = cut["source"], cut["out"]
        if planned is None:
            return
        ledger = words(source_id)
        if not ledger:
            unsnapped.append((source_id, index))
            return
        high = planned + BREATH_WINDOW_SECONDS
        if following_in[route["id"]] is not None:
            high = min(high, following_in[route["id"]])
        ends = [end for _, end in ledger if planned <= end <= high]
        if ends and min(ends) - planned > BREATH_MIN_MOVE_SECONDS:
            cut["out"] = round(min(min(ends) + BREATH_PAD_SECONDS,
                                   float(duration_of[source_id])), 3)
            snaps.append({"segment": cut_head_id(route, len(route["cuts"])), "edge": "out",
                          "from": planned, "to": cut["out"]})

    for index, route in enumerate(routes):
        if route["id"] in cards:
            snap_in(index)
        if index + 1 < len(routes) and routes[index + 1]["id"] in cards:
            snap_out(index)
        for cut in route["cuts"]:
            if cut["out"] is not None:
                last_out[cut["source"]] = cut["out"]
    notes = ["切点未吸附：%s 的词级账本里没有词，routes[%d] (%s) 保持计划切点"
             % (where_of[source_id], index, routes[index]["id"])
             for source_id, index in dict.fromkeys(unsnapped)]
    return snaps, notes


def assemble(collection, entries, title=None, cards=None, layout=None, project=None):
    """清单 → 章节计划。

    title 是片头标题卡的静帧源与停留秒数（{"media", "duration"}）：给了就在钩子之后、
    线路之前插一段 role=title。cards 是各线路的线路图卡（route_cards 的返回）：声明了
    的线路章首先铺一段静帧 role=card，再接它的保留区间。layout 是有子段的线路的拼装依据
    （main 里由 split_routes、hud_progress、hud_annotations、draw_pills、route_colours 凑成）：声明了 hud.progress、
    hud.annotations 或 hud.pills 的线路每个保留区间按接触窗、标注窗与药丸窗切成子段，每枚牌按时间线段铺成一轨
    progress-badges（片段 id 是 badge_<时间线段 id>），每张标注 HUD 铺成一轨 annotations
    （片段 id 是 annotation_<时间线段 id>，在进度牌之下），每枚药丸铺成一轨 term-pills
    （片段 id 是 pill_<时间线段 id>，在最底下），notes 记下推导出的颜色与产物。
    章节卡的叠加图层不在这里加（见 add_overlays）。
    """
    sources = [entry[0] for entry in entries]
    # 字幕条与词级账本：每个源各一份，时间是该源自己的本地时间
    captions = [{"src": entry[0]["id"], "file": entry[1]} for entry in entries]
    breaths = {entry[0]["id"]: entry[2] for entry in entries}

    segments, chapters = [], []
    pill_clips, annotation_clips, badge_clips = [], [], []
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
        card = (cards or {}).get(route["id"])
        if card is not None:
            still_id = card_id(route["id"])
            sources.append({"id": still_id, "kind": "still", "media": dict(card["media"])})
            segments.append({"id": still_id, "src": still_id, "in": 0,
                             "out": card["duration"], "role": CARD_ROLE})
            ids.append(still_id)
        pieces = (layout or {}).get("pieces", {}).get(route["id"])
        if pieces is not None:
            for segment_id, cut, start, end, badge, clip, pill in pieces:
                segments.append({"id": segment_id, "src": cut["source"],
                                 "in": start, "out": end, "role": "main"})
                ids.append(segment_id)
                if pill is not None:
                    pill_clips.append({"id": PILL_CLIP_PREFIX + segment_id,
                                       "segment": segment_id, "image": dict(pill["image"])})
                if clip is not None:
                    annotation_clips.append({"id": ANNOTATION_CLIP_PREFIX + segment_id,
                                             "segment": segment_id, "image": dict(clip["hud_image"])})
                if badge is not None:
                    badge_clips.append({"id": BADGE_CLIP_PREFIX + segment_id,
                                        "segment": segment_id, "image": badge["image"]})
        else:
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
    overlays = []
    # 自底向上：药丸在最底下，标注压着药丸，进度牌压着标注；章节卡的进度条再压在上面（add_overlays）
    if pill_clips:
        overlays.append({"name": PILL_TRACK, "clips": pill_clips})
    if annotation_clips:
        overlays.append({"name": ANNOTATION_TRACK, "clips": annotation_clips})
    if badge_clips:
        overlays.append({"name": BADGE_TRACK, "clips": badge_clips})
    if overlays:
        plan["overlays"] = overlays
    if layout is not None:
        plan["notes"] = hud_notes(layout)
    degraded = {route["id"]: dict(route["degradation"]) for route in collection["routes"]
                if "degradation" in route}
    if degraded:
        plan.setdefault("notes", {})["degradations"] = degraded
    if project is not None:
        evidence = collection_evidence(collection, cards, layout, project)
        if evidence:
            plan["evidence"] = evidence
    return plan


def add_overlays(plan, collection, rendered):
    """章节卡 → 叠加图层（自底向上）：底图铺满全片；已播层、填充条、章节牌按章铺设。

    填充条带 sweep_left（这一章在进度条上的左缘），装配据此写成进度条关键帧。
    已有的图层（接触进度牌）留在最底下，章节卡的进度条与章节牌压在它上面。
    """
    routes = [route["id"] for route in collection["routes"]]
    cards, lefts = rendered["cards"], rendered["lefts"]

    def image(name):
        return {key: cards[name][key] for key in ("path", "sha256", "width", "height")}

    plan["overlays"] = plan.get("overlays", []) + [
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


def with_cards(plan, collection, args, project, entries, cards=None, layout=None):
    """出章节卡，再把标题卡、线路图卡、进度牌与叠加图层并进 plan。"""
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
    plan = assemble(collection, entries, title, cards, layout, project=project)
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
    # 校验全部过了才动笔：plan、章节卡、药丸 PNG 都写在后面，被拒的清单一个文件都不留
    try:
        records = load_identity(project / "assets" / "identity.json")
        entries, derived = source_plan(collection, records, project)
        hud = hud_progress(collection, entries, project)
        cards = route_cards(collection, project, entries)
        problems = card_progress_errors(collection, cards, hud)
        if problems:
            raise ListError("\n".join(problems))
        colours, colour_notes = route_colours(hud)
        problems = colour_errors(collection, colours)
        if problems:
            raise ListError("\n".join(problems))
        annotations = hud_annotations(collection, derived, project)
        hook_notes = hook_overlap_notes(collection, annotations, derived)
        pills = hud_pills(collection, entries, project)
        snaps, notes = presnap(collection, entries, cards)
        # 药丸的窗口要落在预吸附之后的保留区间内，所以先吸附再选药丸
        drawn, pill_lines = draw_pills(collection, pills, entries, args, project) if pills else ({}, [])
        pieces, badge_notes = split_routes(collection, hud, annotations, entries, drawn)
    except UpstreamError as exc:
        print(exc)
        return 2
    except ListError as exc:
        for line in str(exc).splitlines():
            print(line)
        print("合集清单不合规，未写计划")
        return 1
    notes = notes + badge_notes + colour_notes + hook_notes
    # 三类 HUD 的拼装依据：子段、各家族核对过的产物与推导出的颜色；一样都没有就不给
    layout = (None if not hud and not annotations and not drawn
              else {"pieces": pieces, "badges": hud, "colours": colours, "annotations": annotations,
                    "pills": drawn})

    plan = assemble(collection, entries, cards=cards, layout=layout, project=project)
    if args.cards:
        plan, code = with_cards(plan, collection, args, project, entries, cards, layout)
        if plan is None:
            return code
    else:
        print("未加 --cards：这份 plan 没有章节卡（进度条叠加图层与片头标题卡），"
              "只用来给出图定几何，别拿去装配")

    out = args.out if args.out is not None else project / "draft" / "plan.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(plan, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    print("plan: %s" % out)
    print("segments=%d chapters=%d" % (len(plan["segments"]), len(plan["chapters"])))
    if "overlays" in plan:
        print("overlays: %s" % " > ".join(overlay["name"] for overlay in plan["overlays"]))
    for index, route in enumerate(collection["routes"]):
        if "degradation" in route:
            degradation = route["degradation"]
            print("degraded: routes[%d] (%s) %s——%s"
                  % (index, route["id"], degradation["reason"], degradation["note"]))
    for snap in snaps:
        print("presnap: %s:%s %s->%s" % (snap["segment"], snap["edge"],
                                         snap["from"], snap["to"]))
    for note in notes + pill_lines:
        print(note)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
