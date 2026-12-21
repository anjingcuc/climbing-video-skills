"""测试辅助：按仓库内相对路径取生产者的 schema、搭一个像真产物的临时项目、跑 scripts/ 下的脚本。

技能目录里不许留缓存（套件校验 R7）：子进程一律 -B，加载脚本前关掉字节码写入；
跑测试仍建议带 PYTHONDONTWRITEBYTECODE=1：
    python -B -m unittest discover -s skills/entries/climbing-collection/tests
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import jsonschema
from referencing import Registry, Resource
from PIL import Image, ImageDraw

sys.dont_write_bytecode = True

SKILL = Path(__file__).resolve().parents[1]
REPO = SKILL.parents[2]
CAPABILITIES = REPO / "skills" / "capabilities"
SCRIPTS = SKILL / "scripts"
CONTRACTS = SKILL / "contracts"
FIXTURES = Path(__file__).resolve().parent / "fixtures"

# 两段夹具视频的媒体描述实测值（取自运行工作区 smoke/t15/assets/identity.json 的两条身份记录）。
BOULDER_MEDIA = {"duration": 90.001333, "width": 2160, "height": 3840,
                 "fps": 30.035024193954623}
DIFFICULTY_MEDIA = {"duration": 85.054167, "width": 2160, "height": 3840,
                    "fps": 30.03495145631068}


def schema(skill: str, name: str):
    """生产者技能的 schema：按仓库内相对路径引用，不调真实生产者。"""
    return read_json(CAPABILITIES / skill / "contracts" / name)


def validate(instance, schema_doc):
    """合规就静默返回，不合规抛 jsonschema.ValidationError。"""
    media = schema("climbing-media-prep", "media_description.schema.json")
    registry = Registry().with_resource(media["$id"], Resource.from_contents(media))
    jsonschema.Draft202012Validator(schema_doc, registry=registry).validate(instance)


def load_script(name: str):
    """按文件路径加载 scripts/<name>.py（技能不是包，不走包机制）。"""
    spec = importlib.util.spec_from_file_location(
        "climbing_collection_%s" % name, SCRIPTS / ("%s.py" % name))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_python(script: Path, *args, cwd=None, env: dict | None = None) -> subprocess.CompletedProcess:
    """子进程一律 -B、不写字节码、按 UTF-8 解码输出；env 是要额外设置的环境变量。"""
    merged = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    if env:
        merged.update(env)
    return subprocess.run(
        [sys.executable, "-B", str(script), *map(str, args)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=merged, cwd=cwd)


def run_cli(name: str, *args, cwd=None, env: dict | None = None) -> subprocess.CompletedProcess:
    """跑 scripts/<name>.py，返回完成结果（文本按 UTF-8 解码）；env 是要额外设置的环境变量。

    只跑本技能自己的脚本：消费者的测试不跑生产者的 CLI（skills/capabilities/README 契约约定 4），
    产出的 plan 只按生产者的 schema 校验（见 schema 与 validate）。
    """
    return _run_python(SCRIPTS / ("%s.py" % name), *args, cwd=cwd, env=env)


def read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def norm(path) -> str:
    """比较两条路径是否同一个文件：大小写与斜杠方向不敏感。"""
    return os.path.normcase(os.path.normpath(str(path)))


def write_json(path: Path, doc) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n",
                    encoding="utf-8", newline="\n")
    return path


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def identity_record(source: Path, local_copy: Path, data: bytes, media: dict) -> dict:
    """一条身份记录：副本是本地真实存在的文件，媒体描述取夹具视频的实测值。"""
    digest = sha256_bytes(data)
    return {
        "source": str(source),
        "local_copy": str(local_copy),
        "bytes": len(data),
        "source_sha256": digest,
        "local_sha256": digest,
        "match": True,
        "copy_tool": "reused",
        "verified_at": "2026-12-07T21:14:15+08:00",
        "source_mtime": "2026-12-01T10:56:27+08:00",
        "media": dict(media, path=str(local_copy), sha256=digest),
    }


def make_project(root: Path) -> dict:
    """搭一个两条线路的项目目录：本地副本、身份记录、每条线路自己的字幕目录。

    返回各路径：project、list_path（draft/collection.json，内容是合规夹具）、
    plan_path、assets_dir、identity_path。
    """
    root = Path(root)
    assets = root / "assets"
    assets.mkdir(parents=True)
    records = []
    for stem, data, media in (
            ("route-boulder", b"boulder-bytes" * 300, BOULDER_MEDIA),
            ("route-difficulty", b"difficulty-bytes" * 300, DIFFICULTY_MEDIA)):
        (assets / ("%s.mp4" % stem)).write_bytes(data)
        records.append(identity_record(
            assets / ("%s.source.mp4" % stem), assets / ("%s.mp4" % stem),
            data, media))
    # 抱石那条用真字幕条（运行工作区夹具的原样副本）；难度那条是手写的小样例。
    for subs, cues in (("boulder", "boulder-mellow-black-v3.cues.json"),
                       ("difficulty", "cues.sample.json")):
        folder = root / "subs" / subs
        folder.mkdir(parents=True)
        (folder / "cues.json").write_bytes((FIXTURES / cues).read_bytes())
        (folder / "transcript.json").write_bytes(
            (FIXTURES / "transcript.sample.json").read_bytes())
    return {
        "project": root,
        "identity_path": write_json(assets / "identity.json", records),
        "list_path": write_json(root / "draft" / "collection.json",
                                read_json(FIXTURES / "collection_list.valid.json")),
        "plan_path": root / "draft" / "plan.json",
        "assets_dir": root / "draft" / "assets",
    }


def single_route_list():
    """只有一条线路、一个保留区间、没有开场的最小清单。"""
    return {
        "schema": "climbing_collection_list_v1",
        "collection_id": "mellow-new-1207",
        "series": "MELLOW · 新线",
        "sources": [{"id": "boulder", "media": "assets/route-boulder.mp4",
                     "subs": "subs/boulder"}],
        "routes": [{"id": "black-v3", "title": "黑 V3", "short": "黑 V3",
                    "color": "#1F1F1F",
                    "cuts": [{"source": "boulder", "in": 5.55, "out": 28.38}]}],
    }


# 加 hud 之前，single_route_list() 出的 plan（LF、临时目录换成 <PROJECT>）：之后必须逐字节不变
GOLDEN_SINGLE = r"""{
 "schema": "climbing_chapter_plan_v1",
 "route_id": "mellow-new-1207",
 "sources": [
  {
   "id": "boulder",
   "kind": "source",
   "media": {
    "duration": 90.001333,
    "width": 2160,
    "height": 3840,
    "fps": 30.035024193954623,
    "path": "<PROJECT>\\assets\\route-boulder.mp4",
    "sha256": "8306c043226aa4c173e4862b974003053048c20cf0ec7859c097dc57daa59508"
   }
  }
 ],
 "segments": [
  {
   "id": "black-v3_c01",
   "src": "boulder",
   "in": 5.55,
   "out": 28.38,
   "role": "main"
  }
 ],
 "chapters": [
  {
   "id": "black-v3",
   "title": "黑 V3",
   "segment_ids": [
    "black-v3_c01"
   ],
   "short": "黑 V3"
  }
 ],
 "captions": [
  {
   "src": "boulder",
   "file": "<PROJECT>\\subs\\boulder\\cues.json"
  }
 ],
 "breaths": {
  "boulder": "<PROJECT>\\subs\\boulder\\transcript.json"
 },
 "series": "MELLOW · 新线"
}
"""


def normalized_plan_text(project) -> str:
    """plan.json 的字节：换行统一成 LF，临时目录换成 <PROJECT>——用来与加功能前的 plan 逐字节比。"""
    raw = project["plan_path"].read_bytes().decode("utf-8").replace("\r\n", "\n")
    root = json.dumps(str(project["project"]))[1:-1]
    assert root in raw
    return raw.replace(root, "<PROJECT>")


def write_card(path: Path, size=(1080, 1920), colour=(31, 31, 31)) -> Path:
    """写一张线路图卡（默认全画布 1080×1920 的 PNG），返回路径。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, colour).save(path, format="PNG")
    return path


# 接触进度牌夹具的线路颜色：reveal 里黑簇的 hex（小写）。清单里大小写都行，进度条按它画。
BLACK_HEX = "#2e2e34"


def write_reveal(path: Path, events, clusters=None, image_size=(2160, 3840), media=None,
                 project_root=None) -> dict:
    """climbing-grip-contact 的 reveal.json（climbing_reveal_v2）。

    events 是 (hold_id, t, t_end[, color_hex])，按首次接触给、order 从 1 起；
    clusters 默认一个黑簇。坐标随意给（合集不读坐标，只读 order、hold_id、t、color_hex）。
    """
    items = []
    for order, (hold_id, t, t_end, *colour) in enumerate(events, 1):
        items.append({
            "order": order, "hold_id": hold_id, "t": t, "t_end": t_end,
            "confirmed_t": min(t + 0.1, t_end), "confirmation": {"method": "automatic", "limb": "lh"},
            "contact_source": "contacts", "hold_source": "grip", "geometry_type": "pixels",
            "phase_id": "climb", "limbs": ["lh"], "n_frames": 12,
            "x": 100.0 * order, "y": 200.0 * order,
            "bbox": [90.0 * order, 190.0 * order, 110.0 * order, 210.0 * order],
            "color_hex": colour[0] if colour else BLACK_HEX})
    path = Path(path)
    root = Path(project_root) if project_root is not None else path.parent.parent
    if media is None:
        media_path = root / "assets" / "route-boulder.mp4"
        media = dict(BOULDER_MEDIA, path=str(media_path), sha256=sha256_file(media_path))
    else:
        media = dict(media)
    frame = empty_wall_frame(root, media)
    holds_path = path.parent / "holds.json"
    if not holds_path.exists():
        write_json(holds_path, {"source": {"image": frame["path"],
                                           "image_sha256": frame["sha256"]}})
    interval = {"id": "climb", "kind": "climbing", "t0": 0.0, "t1": media["duration"],
                "source": "reviewed-evidence-frames",
                "evidence_frames": [{"i": 0, "t": 0.0, "path": "work/review/climb.png",
                                     "sha256": "e" * 64}],
                "agent_review": {"status": "approved", "reviewer": "agent:test",
                                 "reviewed_at": "2026-12-20T00:00:00Z", "note": "reviewed interval"}}
    contacts_path = path.parent / "contacts.jsonl"
    if not contacts_path.exists():
        contacts_path.write_bytes(b'{"schema":"climbing_contacts_v1"}\n')
    phases_path = path.parent / "phases.json"
    if not phases_path.exists():
        write_json(phases_path, {"schema": "climbing_climb_phases_v1", "media": media,
                                "intervals": [interval]})
    doc = {
        "schema": "climbing_reveal_v2",
        "selection": {"by": "color", "value": "黑"},
        "clusters": clusters if clusters is not None else [
            {"id": 2, "name": "黑 black", "n_holds": len(events)}],
        "source": {key: source.relative_to(root).as_posix() for key, source in (
            ("holds", holds_path), ("contacts", contacts_path), ("phases", phases_path))},
        "image_size": list(image_size),
        "params": {"min_frames": 4},
        "counts": {"candidates": len(events), "contacted": len(events),
                   "reveal": len(events)},
        "reveal_hold_ids": sorted(hold_id for hold_id, *_ in events),
        "events": items,
        "unconfirmed_hold_ids": [],
        "contacted_other_color": [],
        "contact_review_candidates": [],
        "filter_audit": {
            "contacts_before": 12 * len(events), "contacts_after": 12 * len(events),
            "unique_hold_frames_before": 12 * len(events), "unique_hold_frames_after": 12 * len(events),
            "excluded_by_phase": [], "excluded_by_reason": [], "excluded_holds": [],
        },
        "media": media,
        "identity": {"media_sha256": media["sha256"], "holds_sha256": sha256_file(holds_path),
                     "contacts_sha256": sha256_file(contacts_path),
                     "phases_sha256": sha256_file(phases_path)},
        "phase_scope": {"interval_ids": ["climb"], "intervals": [interval]}}
    write_json(path, doc)
    return doc


def empty_wall_frame(root: Path, media: dict) -> dict:
    """空墙帧夹具：真实字节与 holds.source / 两份静帧清单共享同一 SHA。"""
    path = Path(root) / "work" / "frames" / "frame.png"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"synthetic-empty-wall-frame")
    return {"path": str(path), "sha256": sha256_file(path),
            "width": media["width"], "height": media["height"]}


def canvas_geometry(event: dict, reveal: dict) -> dict:
    """按静帧生产者的公开几何口径，从 reveal 源像素推导画布 bbox 与牌位置。"""
    src_w, src_h = reveal["image_size"]
    x0, y0, x1, y1 = event["bbox"]
    bbox = [max(0, int(math.floor(max(0.0, x0) * 1080 / src_w))),
            max(0, int(math.floor(max(0.0, y0) * 1920 / src_h))),
            min(1080, int(math.ceil(min(float(src_w), x1) * 1080 / src_w))),
            min(1920, int(math.ceil(min(float(src_h), y1) * 1920 / src_h)))]
    x0, y0, x1, _y1 = bbox
    tx = x1 + 6 if x1 + 40 <= 1080 else max(4, x0 - 40)
    ty = min(1920 - 26, max(4, 110, y0))
    geometry = {"bbox": bbox, "badge": [tx, ty, tx + 34, ty + 22]}
    if event["geometry_type"] == "center":
        geometry.update(center=[int(round(event["x"] * 1080 / src_w)),
                                int(round(event["y"] * 1920 / src_h))],
                        center_radius=event["center_radius"] * 1080 / src_w,
                        center_radius_source=event["center_radius_source"])
    return geometry


def write_badges(root: Path, events, media: dict, reserved_top=110, folder="hud/badges",
                 reveal_path=None) -> dict:
    """climbing-explain-render 的 progress_badges.json（climbing_progress_badges_v1）。

    events 是 (hold_id, t, t_end[, color_hex])，与 reveal 同序同长（多出来的颜色元素不看）；window = [t_i, t_{i+1})，
    最后一个到媒体时长。每个事件一张 1080×1920 透明 PNG，只有序号牌（35×23）处不透明，
    文件名带序号与内容哈希前 8 位；写在 <root>/<folder>/（默认 hud/badges/），path 记绝对路径。
    """
    folder = Path(root) / folder
    folder.mkdir(parents=True, exist_ok=True)
    reveal_path = Path(reveal_path) if reveal_path is not None else Path(root) / "holds" / "reveal.json"
    reveal = read_json(reveal_path)
    items = []
    for order, (hold_id, t, t_end, *_colour) in enumerate(events, 1):
        end = events[order][1] if order < len(events) else media["duration"]
        geometry = canvas_geometry(reveal["events"][order - 1], reveal)
        badge = geometry["badge"]
        image = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
        ImageDraw.Draw(image).rectangle(badge, fill=(9, 30, 44, 255))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        data = buffer.getvalue()
        path = folder / ("badge_%02d_%s.png" % (order, sha256_bytes(data)[:8]))
        path.write_bytes(data)
        items.append({"order": order, "hold_id": hold_id, "phase_id": "climb",
                      "contact_source": "contacts", "hold_source": "grip", "geometry_type": "pixels", "t": t, "t_end": t_end,
                      "window": [t, end], "badge": badge,
                      "image": {"path": str(path), "sha256": sha256_bytes(data),
                                "width": 1080, "height": 1920}})
    holds_path = reveal_path.parent / "holds.json"
    doc = {
        "schema": "climbing_progress_badges_v1",
        "source_frame": empty_wall_frame(root, media),
        "reveal": {"path": str(reveal_path), "sha256": sha256_file(reveal_path)},
        "holds": {"path": str(holds_path), "sha256": sha256_file(holds_path)},
        "media": dict(media),
        "reserved_top": reserved_top, "events": items}
    write_json(folder / "progress_badges.json", doc)
    return doc


def write_route_card_manifest(root: Path, events, media: dict, reveal_path: Path,
                              image="draft/cards/card_black-v3.png",
                              manifest="draft/cards/route_card.json") -> dict:
    """A route_card.json matching write_reveal/write_badges, plus its full-canvas PNG."""
    root = Path(root)
    reveal_path = Path(reveal_path)
    card_path = write_card(root / image)
    holds_path = reveal_path.parent / "holds.json"
    reveal = read_json(reveal_path)
    entries = []
    for order, (hold_id, _t, _t_end, *_colour) in enumerate(events, 1):
        entries.append(dict({"order": order, "hold_id": hold_id, "phase_id": "climb",
                             "contact_source": "contacts", "hold_source": "grip", "geometry_type": "pixels"},
                            **canvas_geometry(reveal["events"][order - 1], reveal)))
    doc = {
        "schema": "climbing_route_card_v1",
        "card": {"path": str(card_path), "sha256": sha256_file(card_path), "width": 1080, "height": 1920},
        "source_frame": empty_wall_frame(root, media),
        "reveal": {"path": str(reveal_path), "sha256": sha256_file(reveal_path)},
        "holds": {"path": str(holds_path), "sha256": sha256_file(holds_path)},
        "media": dict(media), "events": entries, "reserved_top": 110, "holds_in_reserved": []}
    write_json(root / manifest, doc)
    return doc


def write_words(subs: Path, spans) -> Path:
    """把字幕目录的词级账本换成这些 (词首, 词尾)：climbing-transcribe 的 transcript.json 形状。"""
    return write_json(Path(subs) / "transcript.json", {
        "engine": "test",
        "words": [{"gid": index, "text": "词", "start": start, "end": end}
                  for index, (start, end) in enumerate(spans)]})


def bar_mid_row() -> int:
    """进度条在画布顶部 y=34..51，取正中一行看各段的左右边界。"""
    return 42


def opaque_span(image, y=None):
    """这一行里不透明像素的 (最左, 最右)；一行全透明返回 None。"""
    y = bar_mid_row() if y is None else y
    xs = [x for x in range(image.width) if image.getpixel((x, y))[3] > 0]
    return (xs[0], xs[-1]) if xs else None


def bright_pixels(image, box, at_least=200) -> int:
    """矩形区域里三个通道都不低于 at_least 的像素数：有白字的地方它大于 0。"""
    red, green, blue = image.crop(box).split()[:3]
    return sum(1 for pixel in zip(red.getdata(), green.getdata(), blue.getdata())
               if min(pixel) >= at_least)


# ---------------------------------------------------------------- 派生主片与箭头标注夹具

# 主片 Guard 派生主片的画幅与帧率：与抱石那条本地副本同一画幅（2160×3840），时长取整方便切窗。
DERIVED_MEDIA = {"duration": 90.0, "width": 2160, "height": 3840, "fps": 30.0}
AUDIT_FIXTURE = CAPABILITIES / "climbing-explain-render" / "tests" / "fixtures" / "occlusion_audit.valid.json"
OVERLAY_FIXTURE = CAPABILITIES / "climbing-explain-render" / "tests" / "fixtures" / "overlay_plan.valid.json"


def occlusion_audit(derived: Path, media: dict, source_sha256: str) -> dict:
    """main 模式的 occlusion_audit.json：拿 climbing-explain-render 的合规夹具改写——去掉 crux 专属字段，
    补上 main 专属的派生链，video_sha256 记派生主片的实际字节。"""
    audit = read_json(AUDIT_FIXTURE)
    for key in ("segment", "camera_mode", "rendered_sha256"):
        del audit[key]
    digest = sha256_file(derived)
    audit.update({
        "mode": "main", "passed": True, "video_sha256": digest, "source_sha256": source_sha256,
        "derived_from": {"path": str(derived) + ".source.mp4", "sha256": source_sha256},
        "derivative": {"path": str(derived), "sha256": digest},
        "wall_frame_sha256": "4" * 64, "seg_weights_sha256": "5" * 64,
    })
    audit["decode"].update({"width": media["width"], "height": media["height"], "fps": media["fps"]})
    return audit


def write_derived(root: Path, name="main", media=None, data=b"guarded-main" * 100) -> dict:
    """主片 Guard（climbing-explain-render 的 climber_occlusion.py main）的产物目录 <root>/derived/<name>/：
    main.mp4（小而真实的字节）、media.json（六字段媒体描述，path 绝对）、occlusion_audit.json（main 模式、
    passed、完整解码、video_sha256 等于实际字节）。返回各路径与文档：dir、media_path、descriptor_path、
    descriptor、audit_path、audit。"""
    folder = Path(root) / "derived" / name
    folder.mkdir(parents=True, exist_ok=True)
    media_path = folder / "main.mp4"
    media_path.write_bytes(data)
    shape = dict(DERIVED_MEDIA if media is None else media)
    descriptor = dict(shape, path=str(media_path.resolve()), sha256=sha256_bytes(data))
    descriptor_path = write_json(folder / "media.json", descriptor)
    audit = occlusion_audit(media_path, shape, "a" * 64)
    audit_path = write_json(folder / "occlusion_audit.json", audit)
    return {"dir": folder, "media_path": media_path, "descriptor_path": descriptor_path,
            "descriptor": descriptor, "audit_path": audit_path, "audit": audit, "shape": shape}


# ---------------------------------------------------------------- 箭头标注夹具

def write_layer(folder: Path, stem: str, colour) -> dict:
    """一张全画布透明 PNG，只有左上一个小色块不透明；返回叠加图层计划里的图片描述（path 绝对，带内容哈希的文件名）。"""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle((60, 60, 360, 140), fill=colour)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    data = buffer.getvalue()
    path = folder / ("%s_%s.png" % (stem, sha256_bytes(data)[:8]))
    path.write_bytes(data)
    return {"path": str(path.resolve()), "sha256": sha256_bytes(data), "width": 1080, "height": 1920}


def write_overlay_plan(root: Path, route_id: str, src: str, windows, folder="hud/annotations") -> dict:
    """climbing-explain-render 的叠加图层计划 overlay_plan.json（climbing_boulder_overlay_plan_v1）：
    形状照它的合规夹具——每窗 boulder_NNN，带 wall_image、hud_image 与兼容 image（Guard 输出的 image 指向 hud_image）。
    windows 是 (t0, t1, annotation_ids[, arrows])，按时间给；写在 <root>/<folder>/，返回文档。"""
    folder = Path(root) / folder
    clips = []
    for index, (t0, t1, ids, *arrows) in enumerate(windows):
        stem = "boulder_%03d" % index
        hud = write_layer(folder, stem + ".hud", (9, 30, 44, 255))
        clips.append({
            "id": stem, "src": src, "t0": t0, "t1": t1,
            "image": dict(hud), "wall_image": write_layer(folder, stem + ".wall", (255, 154, 60, 255)),
            "hud_image": hud, "annotation_ids": list(ids), "arrows": arrows[0] if arrows else []})
    doc = {"schema": "climbing_boulder_overlay_plan_v1", "route_id": route_id, "src": src,
           "clips": clips, "warnings": []}
    write_json(folder / "overlay_plan.json", doc)
    return doc


# 抱石标注清单每一组的最小合规体：合集只关心组与 id，坐标与证据随意给（它不画图）。
DECLARATION_BODIES = {
    "prompts": lambda: {"label": "稳住"},
    "highlights": lambda: {"holds": [[1, "target"]]},
    "arrows": lambda: {"force": {"from_hold": 1, "vector": [120, 0]}},
    "facing": lambda: {"hold": 3, "angle": 90, "mode": "pull", "limb": "lh", "evidence_frame": 10},
    "tension": lambda: {"limbs": ["lh", "rf"]},
    "flow": lambda: {},
    "contact": lambda: {},
    "principle": lambda: {"text": "重心贴墙", "citation": "The Climbing Bible p.10"},
}


def write_declaration(path: Path, route_id: str, src: str, **groups) -> dict:
    """抱石标注清单 annotations.json（climbing_boulder_annotations_v1），按 align_narration.py 对齐后的形状：
    每条已带源片秒 t0/t1。groups 的键是组名（prompts、highlights、arrows、facing、tension、flow、contact、
    principle），值是 [(id, t0, t1), ...]（contact 可省 id，写 (t0, t1)）。"""
    doc = {"schema": "climbing_boulder_annotations_v1", "route_id": route_id, "src": src,
           "flow": {}}
    for group, items in groups.items():
        entries = []
        for item in items:
            entry = dict(DECLARATION_BODIES[group]())
            if group == "contact" and len(item) == 2:
                entry.update({"t0": item[0], "t1": item[1]})
            else:
                entry.update({"id": item[0], "t0": item[1], "t1": item[2]})
            entries.append(entry)
        if group in ("facing", "tension", "flow", "contact", "principle"):
            doc["flow"][group] = entries
        else:
            doc[group] = entries
    write_json(Path(path), doc)
    return doc


# ---------------------------------------------------------------- 术语药丸夹具

BIO_FIXTURE = CAPABILITIES / "climbing-pose-tracking" / "tests" / "fixtures" / "biomech.good.json"
# 躯干默认待的地方：源片（2160×3840）左下角，缩到画布后在 y 1200–1350，离两个药丸槽位都远
AWAY_TORSO = (300.0, 2400.0, 500.0, 2700.0)


def write_pill_cues(subs: Path, *cues) -> list:
    """把字幕目录的 cues.json 换成这些字幕条（climbing-transcribe 的 cues.json 形状）：
    每条 (起, 止, 词…)，词等分这一条；gid 全局连续。返回文档。"""
    doc, gid = [], 0
    for index, (start, end, *texts) in enumerate(cues, 1):
        step = (end - start) / len(texts)
        words = [{"gid": gid + offset, "text": text, "punct_after": "",
                  "start": round(start + offset * step, 3), "end": round(start + (offset + 1) * step, 3)}
                 for offset, text in enumerate(texts)]
        gid += len(texts)
        doc.append({"id": index, "start": start, "end": end, "reason": "start" if index == 1 else "cut_punct",
                    "text": "".join(texts), "words": words})
    return write_json(Path(subs) / "cues.json", doc)


def write_terms(subs: Path, hits) -> dict:
    """climbing-transcribe 的 terms.json（术语高亮）：hits 是 (term, gid, start, end, cue[, section])；
    section 为 None 或省略的命中不带这个键——旧项目（glossary 旁边没有 sections.json）的产物就是这样。"""
    terms = []
    for hit in hits:
        term, gid, start, end, cue, *section = hit
        entry = {"term": term, "gid": gid, "gid_end": gid, "start": start, "end": end, "cue": cue}
        if section and section[0] is not None:
            entry["section"] = section[0]
        terms.append(entry)
    doc = {"n_glossary": 20, "n_kept": 30, "terms": terms}
    return write_json(Path(subs) / "terms.json", doc)


def write_biomech(path: Path, duration: float, spans=(), default=AWAY_TORSO, fps: float = 10.0) -> dict:
    """climbing-pose-tracking 的 biomech.json（climbing_biomech_v1）：每 1/fps 秒一帧，帧的躯干是肩、髋四角
    (x0, y0, x1, y1)（源片显示像素），默认在 default；spans 是 (t0, t1, (x0, y0, x1, y1))，窗口内的帧用那个框，
    框给 None 表示那几帧没有姿态。形状照 pose-tracking 的合规夹具 biomech.good.json 改写。"""
    def frame(index, box):
        pose = box is not None
        x0, y0, x1, y1 = box if pose else (0.0, 0.0, 0.0, 0.0)
        kpts = [None] * 17
        if pose:
            kpts[5], kpts[6], kpts[11], kpts[12] = [x0, y0], [x1, y0], [x0, y1], [x1, y1]
        limbs = ("lh", "rh", "lf", "rf")
        return {"i": index, "t": round(index / fps, 3), "kpts": kpts if pose else None, "angles": {},
                "leg_ext": {"l": None, "r": None},
                "com": [(x0 + x1) / 2, (y0 + y1) / 2] if pose else None,
                "com_speed": 0.0 if pose else None,
                "limbs": {limb: {"xy": None, "speed": None} for limb in limbs},
                "support": {limb: False for limb in limbs}, "n_support": 0,
                "climbing": pose, "state": "three_point" if pose else None,
                "state_since": 0.0 if pose else None, "support_poly": None,
                "com_in_support": None, "support_margin": None, "barn_door": None}

    def torso_at(t):
        return next((box for start, end, box in spans if start <= t < end), default)

    frames = [frame(index, torso_at(round(index / fps, 3))) for index in range(int(duration * fps))]
    posed = sum(frame["com"] is not None for frame in frames)
    doc = read_json(BIO_FIXTURE)
    doc.update({"fps": fps, "n_frames": len(frames), "frames": frames, "events": []})
    doc["stats"].update({"fps": fps, "n_frames": len(frames), "duration_s": duration,
                         "pose_frames": posed, "pose_rate": posed / len(frames), "climbing_s": duration})
    doc["stats"]["state_s"].update({"three_point": duration, "idle": 0.0, "no_support": 0.0})
    return write_json(Path(path), doc)
