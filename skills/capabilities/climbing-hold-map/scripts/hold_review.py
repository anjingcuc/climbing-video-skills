"""review: the review packet a vision agent (or a person) looks at; apply: what it decided.

Behind `run.py review` and `run.py apply`:

    python scripts/run.py review --hold-map <项目>/holds/hold_map.json --out-dir <项目>/work/hold-map/review
    python scripts/run.py apply --hold-map … --holds <项目>/holds/holds.json --decision <复核目录>/review_decision.json

The packet is self-contained: overview.png (every hold boxed and numbered on the
reference frame, triggers marked), tiles cut from the reference frame with the
candidate boxes redrawn, clusters.png (the holds of every colour cluster side by
side, suspected lighting splits named), review_task.json (the same facts for a
program: tiles, holds, clusters, triggers, questions) and REVIEW_PROMPT.md (the
whole prompt for the vision agent). A decision quotes the packet's review_id and
the sha256 of review_task.json, so it can only be applied to the packet it was
made for. Every added box is handed to GRIP (`edit --add`) on a frame where it is
unoccluded: the agent proposes, GRIP cuts the mask and reads the colour. Every
change is written to the map's history with who made it and under which review.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

import hold_common as common
import hold_dense
import hold_map as core

TILE_LONG = 1024
OVERVIEW_LONG = 1600
TILE_OVERLAP = 0.10


# ---------------- drawing helpers ----------------

def font_path():
    """A CJK font for labels: CLIMBING_BOLD_FONT, else the usual system fonts, else None (ASCII only)."""
    for candidate in (os.environ.get("CLIMBING_BOLD_FONT"), "C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/simhei.ttf",
                      "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


class Painter:
    """Text on an OpenCV image: PIL with a CJK font when one is found, Hershey (ASCII) otherwise."""

    def __init__(self):
        self.path = font_path()

    def text(self, image, xy, text, size=20, color=(255, 255, 255), thickness=1):
        import cv2
        import numpy as np
        if self.path:
            try:
                from PIL import Image, ImageDraw, ImageFont
                pil = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
                ImageDraw.Draw(pil).text(xy, text, font=ImageFont.truetype(self.path, size),
                                         fill=(color[2], color[1], color[0]))
                image[:] = cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR)
                return
            except Exception:  # pragma: no cover - a broken font falls back to Hershey
                self.path = None
        ascii_text = "".join(ch if ord(ch) < 128 else "?" for ch in text)
        cv2.putText(image, ascii_text, (int(xy[0]), int(xy[1]) + size), cv2.FONT_HERSHEY_SIMPLEX, size / 28.0,
                    color, thickness, cv2.LINE_AA)


def box_color(cluster_hex, state):
    """BGR of a hold's box: its cluster colour, grey when it is out of every line."""
    if state != "kept":
        return (140, 140, 140)
    try:
        return (int(cluster_hex[5:7], 16), int(cluster_hex[3:5], 16), int(cluster_hex[1:3], 16))
    except (TypeError, ValueError):
        return (255, 255, 255)


def draw_holds(image, rows, clusters, scale, offset, painter, flag_ids=()):
    """Boxes and ids of `rows` on a crop: scale maps reference px to image px, offset is the crop origin."""
    import cv2
    by_cluster = {c["id"]: c for c in clusters}
    for row in rows:
        x0, y0, x1, y1 = row["bbox"]
        a = (int((x0 - offset[0]) * scale), int((y0 - offset[1]) * scale))
        b = (int((x1 - offset[0]) * scale), int((y1 - offset[1]) * scale))
        color = (0, 140, 255) if row["id"] in flag_ids else \
            box_color(by_cluster.get(row["cluster"], {}).get("color_hex"), row["state"])
        cv2.rectangle(image, a, b, color, 2 if row["id"] in flag_ids else 1)
        painter.text(image, (a[0] + 2, max(0, a[1] - 20)), str(row["id"]), 16, color, 1)


def tile_grid(width, height):
    """(rows, cols) with the fewest tiles whose long edge is at most TILE_LONG."""
    best = None
    for cols in range(1, 8):
        for rows in range(1, 9):
            if max(width / cols, height / rows) <= TILE_LONG and (best is None or rows * cols < best[0] * best[1]):
                best = (rows, cols)
    return best or (1, 1)


def build_tiles(frame, width, height, rows, cols, out_dir, painter, holds, clusters):
    import cv2
    tiles = []
    for r in range(rows):
        for c in range(cols):
            x0, x1, y0, y1 = width * c / cols, width * (c + 1) / cols, height * r / rows, height * (r + 1) / rows
            ov = TILE_OVERLAP * max(x1 - x0, y1 - y0)
            bx0, by0 = max(0, int(x0 - ov)), max(0, int(y0 - ov))
            bx1, by1 = min(width, int(x1 + ov)), min(height, int(y1 + ov))
            crop = frame[by0:by1, bx0:bx1].copy()
            inside = [h for h in holds if h["bbox"][2] > bx0 and h["bbox"][0] < bx1 and h["bbox"][3] > by0 and h["bbox"][1] < by1]
            draw_holds(crop, inside, clusters, 1.0, (bx0, by0), painter)
            cv2.rectangle(crop, (0, 0), (crop.shape[1] - 1, crop.shape[0] - 1), (255, 255, 255), 3)
            painter.text(crop, (8, 6), f"r{r}c{c}  x{bx0}-{bx1} y{by0}-{by1}", 22, (255, 255, 255), 2)
            name = f"tile_r{r}c{c}.png"
            if not cv2.imwrite(str(out_dir / name), crop):
                raise common.ToolError(f"cannot write {out_dir / name}")
            tiles.append({"id": f"r{r}c{c}", "bbox": [bx0, by0, bx1, by1], "path": name,
                          "hold_ids": sorted(h["id"] for h in holds if bx0 <= h["x"] < bx1 and by0 <= h["y"] < by1)})
    return tiles


def build_cluster_sheet(frame, clusters, rows, out_dir, painter, suspects):
    """clusters.png: one row per cluster with its colour, name and up to 12 hold crops."""
    import cv2
    import numpy as np
    listed = [c for c in clusters if c["n_holds"] > 0]
    cell, per_row, row_h = 96, 12, 118
    sheet = np.full((max(1, len(listed)) * row_h + 48, 1500, 3), 28, dtype=np.uint8)
    painter.text(sheet, (12, 8), "colour clusters: swatch, name, holds (id under each crop)", 24, (255, 255, 255), 1)
    if suspects:
        painter.text(sheet, (12, 32), "suspected one colour split by lighting: " + "; ".join(suspects), 20, (0, 200, 255), 1)
    for index, c in enumerate(listed):
        y = 48 + index * row_h
        cv2.rectangle(sheet, (12, y + 12), (52, y + 92), box_color(c["color_hex"], "kept"), -1)
        painter.text(sheet, (62, y + 8), f"[{c['id']}] {c['name']}  n={c['n_holds']}  area {c['area_frac']}%", 22, (255, 255, 255), 1)
        members = sorted((h for h in rows if h["state"] == "kept" and h["cluster"] == c["id"]), key=lambda h: h["y"])[:per_row]
        for k, h in enumerate(members):
            x0, y0, x1, y1 = h["bbox"]
            pad = 0.25 * max(x1 - x0, y1 - y0)
            a = (max(0, int(x0 - pad)), max(0, int(y0 - pad)))
            b = (min(frame.shape[1], int(x1 + pad)), min(frame.shape[0], int(y1 + pad)))
            if b[0] <= a[0] or b[1] <= a[1]:
                continue
            crop = cv2.resize(frame[a[1]:b[1], a[0]:b[0]], (cell, cell), interpolation=cv2.INTER_AREA)
            tx = 62 + k * (cell + 6)
            sheet[y + 12:y + 12 + cell, tx:tx + cell] = crop
            painter.text(sheet, (tx, y + 12 + cell), str(h["id"]), 16, (200, 200, 200), 1)
    path = out_dir / "clusters.png"
    if not cv2.imwrite(str(path), sheet):
        raise common.ToolError(f"cannot write {path}")
    return path


QUESTIONS = [
    "Are there climbing holds on the wall that the map does not list? Look at every tile, especially empty regions next to dense ones. Give each as a box inside one tile.",
    "Are any listed holds not holds at all (a stain, a bolt, a logo, clothing, a bystander, the mat)? Give their ids to erase.",
    "Do any listed holds carry the wrong colour cluster? Give the id and the cluster it belongs to.",
    "Are two colour clusters really one route colour split by lighting (same hue, different brightness)? Name the pair to merge; otherwise say so explicitly.",
    "Holds the detector rarely finds while visible: are they real holds? Keep or erase them.",
]


def prompt_text(task, map_doc):
    triggers = "\n".join(f"- {t['kind']}: {t['detail']}" for t in task["triggers"]) or "- none (the pipeline found nothing wrong; still look once)"
    tiles = "\n".join(f"- {t['id']}: x {t['bbox'][0]}-{t['bbox'][2]}, y {t['bbox'][1]}-{t['bbox'][3]}  ({t['path']})" for t in task["tiles"])
    clusters = "\n".join(f"- [{c['id']}] {c['name']} {c['color_hex']} n={c['n_holds']}" for c in task["clusters"])
    questions = "\n".join(f"{i + 1}. {q}" for i, q in enumerate(task["questions"]))
    return f"""# 复核任务 · 攀岩视频岩点图（review_id {task['review_id']}）

你是带视觉能力的攀岩岩点复核员。一张固定机位攀岩视频的参考帧已经由 GRIP 引擎识别并融合成岩点图；下面是自动检查发现的可疑之处。你的工作是**看图裁决**，不是重新检测。

## 看什么
- `overview.png`：参考帧全图，每个岩点一个框和一个 id（框色 = 颜色簇；橙色 = 被标记可疑；灰色 = 已移出线路；黄色格 = 空墙）。
- 瓦片图（原分辨率裁切，框与 id 已重绘）：
{tiles}
- `clusters.png`：每个颜色簇一行：色块、名称、岩点裁剪（下方是 id）。

## 颜色簇
{clusters}

## 自动触发的可疑点
{triggers}

## 要回答的问题
{questions}

## 规则
1. 只根据你在这张图里**看到**的东西做判断；不确定的点不要删，留在 notes 里说明。
2. 补点只给**瓦片内 0–1 归一化框** `bbox: [x0, y0, x1, y1]`，并写明瓦片 id；GRIP 会据此切出真实掩码，框不必精确但要包住整个岩点。
3. 同一个岩点只出现一次；已列出的 id 不要再补。拿不准是不是同一个点时，不补，在 notes 写。
4. `erase`（不是岩点）与 `remove`（是岩点但颜色不属于这条线）要分清。
5. 颜色簇合并只针对「同一颜色被灯光拆成两簇」；两条线路颜色相近但不相同时**不要**合并。
6. 整份回答必须是一个 JSON 对象，符合下面的结构；不要输出其它文字。

## 输出 JSON（schema climbing_hold_review_v1）
```json
{{
  "schema": "climbing_hold_review_v1",
  "review_id": "{task['review_id']}",
  "packet_sha256": "<review_task.sha256 里的值>",
  "by": {{"kind": "agent", "agent": "<你的模型名>"}},
  "no_change": false,
  "decisions": {{
    "erase": [{{"hold_id": 0, "reason": "..."}}],
    "remove": [{{"hold_id": 0, "reason": "..."}}],
    "restore": [],
    "add": [{{"tile": "r1c2", "bbox": [0.12, 0.30, 0.28, 0.42], "cluster": null, "reason": "..."}}],
    "reassign": [{{"hold_id": 0, "cluster": 0, "reason": "..."}}],
    "merge_clusters": [[0, 1]]
  }},
  "triggers_addressed": ["cluster_split_suspect"],
  "notes": "..."
}}
```
没有需要改的地方时：`no_change` 为 true，六个决策列表全空。

## 这张图的事实
- 参考帧 {task['image_size'][0]}x{task['image_size'][1]} px；机位 {map_doc['camera']['kind']}（最大位移 {map_doc['camera']['max_shift_px']} px）。
- `visible` = 该岩点未被遮挡的密集帧数，`seen` = 快速检测器命中的帧数。
- 文件都在本目录；`review_task.json` 是机器可读的全部候选，`review_task.sha256` 是它的哈希。
"""


def review(hold_map_path, out_dir):
    """Write the packet; return the task document."""
    import cv2
    map_doc = common.read_json(hold_map_path)
    if map_doc.get("schema") != common.HOLD_MAP_SCHEMA:
        raise common.InputError(f"{hold_map_path} is not a {common.HOLD_MAP_SCHEMA} product")
    errors = common.schema_errors(common.load_schema("hold_map.schema.json"), map_doc)
    if errors:
        raise common.InputError(f"{hold_map_path} fails its contract: {errors[0]}")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    width, height = int(map_doc["width"]), int(map_doc["height"])
    reference = Path(map_doc["source"]["reference"]["path"])
    if not reference.is_file():
        raise common.InputError(f"the reference frame is missing: {reference}")
    frame = cv2.imread(str(reference))
    if frame is None or frame.shape[1] != width or frame.shape[0] != height:
        raise common.InputError(f"the reference frame {reference} is not the {width}x{height} picture the map was built on")
    digest = common.sha256_file(hold_map_path)
    review_id = f"rv-{digest[:8]}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    painter = Painter()
    clusters = map_doc["clusters"]
    rows = [h for h in map_doc["holds"] if h["state"] != "erased"]
    flag_ids = sorted({i for t in map_doc["triggers"] if t["kind"] in ("seen_once", "low_consistency") for i in t["hold_ids"]})
    overview = frame.copy()
    cols, n_rows = map_doc["coverage"]["grid"]
    for gap in [t for t in map_doc["triggers"] if t["kind"] == "coverage_gap"]:
        for c, r in gap["cells"]:
            cv2.rectangle(overview, (int(c * width / cols), int(r * height / n_rows)),
                          (int((c + 1) * width / cols), int((r + 1) * height / n_rows)), (0, 220, 255), 3)
    draw_holds(overview, rows, clusters, 1.0, (0, 0), painter, flag_ids=flag_ids)
    painter.text(overview, (16, 12), f"{review_id}: {len(rows)} holds, {len(flag_ids)} flagged orange, yellow = empty wall cells",
                 34, (255, 255, 255), 2)
    scale = min(1.0, OVERVIEW_LONG / float(max(width, height)))
    if scale < 1.0:
        overview = cv2.resize(overview, (int(width * scale), int(height * scale)), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(out_dir / "overview.png"), overview)
    tiles = build_tiles(frame, width, height, *tile_grid(width, height), out_dir, painter, rows, clusters)
    suspects = []
    for t in map_doc["triggers"]:
        if t["kind"] == "cluster_split_suspect" and len(t["cluster_ids"]) >= 2:
            pair = [next((c for c in clusters if c["id"] == cid), None) for cid in t["cluster_ids"][:2]]
            if all(pair):
                suspects.append(f"[{pair[0]['id']}] {pair[0]['name']} + [{pair[1]['id']}] {pair[1]['name']}")
    build_cluster_sheet(frame, clusters, rows, out_dir, painter, suspects)
    task = {
        "schema": common.REVIEW_TASK_SCHEMA, "review_id": review_id, "created_at": common.now_iso(),
        "hold_map": {"path": str(Path(hold_map_path).resolve()), "sha256": digest},
        "image_size": [width, height], "reference_frame": str(reference),
        "images": {"overview": "overview.png", "clusters": "clusters.png"},
        "tiles": tiles,
        "holds": [{"id": h["id"], "bbox": h["bbox"], "cluster": h["cluster"], "state": h["state"],
                   "cluster_name": next((c["name"] for c in clusters if c["id"] == h["cluster"]), None),
                   "seen": h["seen"], "visible": h["visible"]} for h in rows],
        "clusters": [{"id": c["id"], "name": c["name"], "color_hex": c["color_hex"], "n_holds": c["n_holds"]} for c in clusters],
        "triggers": map_doc["triggers"], "questions": QUESTIONS,
        "output_schema": common.REVIEW_DECISION_SCHEMA, "prompt": "REVIEW_PROMPT.md",
    }
    errors = common.schema_errors(common.load_schema("review_task.schema.json"), task)
    if errors:
        raise common.ToolError("the review task does not conform to its contract: " + errors[0])
    common.write_json(out_dir / "review_task.json", task, indent=1)
    (out_dir / "REVIEW_PROMPT.md").write_text(prompt_text(task, map_doc), encoding="utf-8", newline="\n")
    common.write_json(out_dir / "review_task.sha256", {"sha256": common.sha256_file(out_dir / "review_task.json")}, indent=1)
    return task


# ---------------- apply ----------------

def holds_doc_from_map(map_doc, work_dir):
    """climbing_holds_v1 from a hold map: the kept holds and the clusters that have any."""
    kept = [h for h in map_doc["holds"] if h["state"] == "kept"]
    reference = next((f for f in map_doc["frames"] if f["role"] == "reference"), {})
    analysis, grip_params, selected = [map_doc["width"], map_doc["height"]], {}, None
    session = reference.get("grip_session")
    if session and (Path(session) / "state.json").is_file():
        state = common.read_json(Path(session) / "state.json")
        analysis = [int(state["aw"]), int(state["ah"])]
        grip_params = state.get("params") or {}
        selected = state.get("selected") if isinstance(state.get("selected"), int) else None
    return {
        "schema": common.HOLDS_SCHEMA,
        "source": {"image": reference.get("path") or map_doc["source"]["reference"]["path"],
                   "image_sha256": reference.get("sha256") or map_doc["source"]["reference"]["sha256"],
                   "session": str(work_dir),
                   "size": {"full": [map_doc["width"], map_doc["height"]], "analysis": analysis},
                   "params": {"max_dim": map_doc["params"]["max_dim"], "min_area": map_doc["params"]["min_area"]},
                   "grip_params": grip_params, "selected_cluster": selected,
                   "n_excluded": sum(1 for h in map_doc["holds"] if h["state"] == "removed")},
        "width": map_doc["width"], "height": map_doc["height"], "n_holds": len(kept),
        "clusters": [{k: c[k] for k in ("id", "name", "kind", "rgb", "color_hex", "n_holds", "area_frac")}
                     for c in map_doc["clusters"] if c["n_holds"] > 0],
        "holds": [{k: h[k] for k in ("id", "cluster", "kind", "x", "y", "bbox", "area", "usable", "color_hex", "contours", "outline_source")}
                  for h in kept],
    }


def recount_clusters(map_doc):
    kept = [h for h in map_doc["holds"] if h["state"] == "kept" and h["cluster"] is not None]
    total = sum(h["area"] for h in kept) or 1.0
    for c in map_doc["clusters"]:
        members = [h for h in kept if h["cluster"] == c["id"]]
        c["n_holds"] = len(members)
        c["area_frac"] = round(100.0 * sum(h["area"] for h in members) / total, 1)
    hex_by = {c["id"]: c["color_hex"] for c in map_doc["clusters"]}
    for h in map_doc["holds"]:
        h["color_hex"] = None if h["state"] == "erased" else hex_by.get(h["cluster"])


def cluster_for_new(map_doc, obs):
    """The map cluster a freshly cut hold belongs to (nearest by Lab chroma within GRIP's
    tolerance), or a new cluster named after the one GRIP gave it on its own frame."""
    clusters = map_doc["clusters"]
    ci = hold_dense.nearest_cluster(clusters, obs["cluster"], core.COLOR_TOL_AB)
    if ci is not None:
        return clusters[ci]["id"]
    new_id = max([c["id"] for c in clusters] + [-1]) + 1
    clusters.append({"id": new_id, "name": obs["cluster"]["name"], "kind": obs["cluster"]["kind"], "rgb": obs["cluster"]["rgb"],
                     "hue": obs["cluster"]["hue"], "ab": obs["cluster"]["ab"], "n_holds": 0, "area_frac": 0.0,
                     "merged_from": [], "color_hex": common.hex_color(obs["cluster"]["rgb"]) or "#000000"})
    clusters.sort(key=lambda c: c["id"])
    return new_id


def load_motion_frames(map_doc):
    path = map_doc["source"].get("motion")
    return common.read_jsonl(path)[1:] if path and Path(path).is_file() else []


def cut_out_addition(grip_cli, map_doc, motion, box_px):
    """Hand one proposed box to GRIP on the first keyframe where it is unoccluded; return (observations, how)."""
    width, height = int(map_doc["width"]), int(map_doc["height"])
    keyframes = [f for f in motion if f.get("role") in ("reference", "keyframe") and f.get("ok")]
    frame, local = hold_dense.unoccluded_frame(box_px, keyframes, width, height)
    if frame is None:
        return [], "no keyframe shows this box unoccluded"
    session = Path(map_doc["source"]["work_dir"]) / "grip" / f"f{frame['i']:06d}"
    if not (session / "state.json").is_file():
        return [], f"the GRIP session of frame {frame['i']} is gone; run map again first"
    before = {h["id"] for h in common.read_json(session / "state.json").get("holds") or []}
    w, h, pad = local[2] - local[0], local[3] - local[1], 0.15
    spec = ",".join("%.4f" % v for v in (max(0.0, (local[0] - pad * w) / width), max(0.0, (local[1] - pad * h) / height),
                                        min(1.0, (local[2] + pad * w) / width), min(1.0, (local[3] + pad * h) / height)))
    summary = common.run_grip(grip_cli, ["edit", "--session", str(session), "--add", spec])
    state = common.read_json(session / "state.json")
    fresh = [o for o in core.observations_from_session(frame, summary, state, frame["M"])
             if o["grip_id"] not in before and box_px[0] - pad * w <= o["center"][0] <= box_px[2] + pad * w
             and box_px[1] - pad * h <= o["center"][1] <= box_px[3] + pad * h]
    return fresh, f"cut out on frame {frame['i']}"


def apply(hold_map_path, holds_path, decision_path, grip_cli=None, force=False):
    """Validate a decision against its packet, apply it, rewrite map and holds; return (map, decision, notes)."""
    map_doc = common.read_json(hold_map_path)
    decision = common.read_json(decision_path)
    errors = common.schema_errors(common.load_schema("review_decision.schema.json"), decision)
    if errors:
        raise common.InputError(f"{decision_path} fails {common.REVIEW_DECISION_SCHEMA}: {errors[0]}")
    task_path = Path(decision_path).parent / "review_task.json"
    if not task_path.is_file():
        raise common.InputError(f"the packet's review_task.json is not next to the decision: {task_path}")
    task = common.read_json(task_path)
    if common.sha256_file(task_path) != decision["packet_sha256"]:
        raise common.InputError("packet_sha256 does not match review_task.json: this decision was made for another packet")
    if decision["review_id"] != task["review_id"]:
        raise common.InputError("review_id does not match the packet")
    review_id = decision["review_id"]
    if any(h.get("review_id") == review_id for h in map_doc["history"]) and not force:
        raise common.InputError(f"review {review_id} was already applied (use --force to apply it again)")
    if common.sha256_file(hold_map_path) != task["hold_map"]["sha256"] and not force:
        raise common.InputError("the map changed since the packet was made: review again (or --force)")
    grip_cli = common.resolve_grip_cli(grip_cli)
    rows = {h["id"]: h for h in map_doc["holds"]}
    clusters = {c["id"]: c for c in map_doc["clusters"]}
    tiles = {t["id"]: t for t in task["tiles"]}
    by = "human" if decision["by"]["kind"] == "human" else "agent"
    who = decision["by"].get("agent") or decision["by"]["kind"]
    stamp, notes = common.now_iso(), []

    def record(row, action, detail):
        row["history"].append({"action": action, "by": by, "review_id": review_id, "at": stamp, "detail": detail})

    for action, state in (("erase", "erased"), ("remove", "removed"), ("restore", "kept")):
        for item in decision["decisions"][action]:
            row = rows.get(item["hold_id"])
            if row is None:
                notes.append(f"{action}: no hold {item['hold_id']}")
                continue
            row["state"] = state
            record(row, action, item["reason"])
    for item in decision["decisions"]["reassign"]:
        row = rows.get(item["hold_id"])
        if row is None or item["cluster"] not in clusters:
            notes.append(f"reassign: hold {item['hold_id']} or cluster {item['cluster']} unknown")
            continue
        row["cluster"] = item["cluster"]
        record(row, "reassign", f"cluster {item['cluster']}: {item['reason']}")
    for a, b in decision["decisions"]["merge_clusters"]:
        if a not in clusters or b not in clusters or a == b:
            notes.append(f"merge_clusters: {a}, {b} unknown")
            continue
        keep, drop = (clusters[a], clusters[b]) if a < b else (clusters[b], clusters[a])
        for row in map_doc["holds"]:
            if row["cluster"] == drop["id"]:
                row["cluster"] = keep["id"]
                record(row, "reassign", f"cluster {drop['id']} merged into {keep['id']}")
        keep["merged_from"] = sorted(set(keep["merged_from"]) | {drop["id"]} | set(drop.get("merged_from") or []))
        names = [n.strip() for n in keep["name"].split("/")]
        names += [n.strip() for n in drop["name"].split("/") if n.strip() not in names]
        keep["name"] = " / ".join(names)
        map_doc["clusters"] = [c for c in map_doc["clusters"] if c["id"] != drop["id"]]
        clusters = {c["id"]: c for c in map_doc["clusters"]}
        map_doc["history"].append({"action": "merge_clusters", "by": by, "review_id": review_id, "at": stamp,
                                   "detail": f"cluster {drop['id']} '{drop['name']}' merged into {keep['id']}: by {who}"})
    motion = load_motion_frames(map_doc)
    frame_t = {m["i"]: m["t"] for m in motion}
    for item in decision["decisions"]["add"]:
        tile = tiles.get(item["tile"])
        x0, y0, x1, y1 = item["bbox"]
        if tile is None or not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            notes.append(f"add: tile {item['tile']} unknown or bbox invalid {item['bbox']}")
            continue
        tx0, ty0, tx1, ty1 = tile["bbox"]
        box = [tx0 + x0 * (tx1 - tx0), ty0 + y0 * (ty1 - ty0), tx0 + x1 * (tx1 - tx0), ty0 + y1 * (ty1 - ty0)]
        dup = next((h for h in map_doc["holds"] if h["state"] != "erased" and core.same_hold(h["bbox"], box)), None)
        if dup is not None:
            notes.append(f"add: the box overlaps hold {dup['id']}; not added")
            continue
        fresh, how = cut_out_addition(grip_cli, map_doc, motion, box)
        fresh = [dict(o, source="grip_add") for o in fresh]
        if not fresh:
            notes.append(f"add: GRIP found no hold in the box ({how})")
            continue
        for f in core.fuse_observations(fresh):
            f["id"] = (max(rows) + 1) if rows else 0
            f["state"], f["color_hex"], f["cluster"] = "kept", None, None
            row = hold_dense.hold_record(f, map_doc["params"]["min_area"], frame_t)
            row["cluster"] = item["cluster"] if item["cluster"] in clusters else cluster_for_new(map_doc, f["observations"][0])
            row["history"] = [{"action": "add", "by": by, "review_id": review_id, "at": stamp,
                               "detail": f"{item['reason']} ({how}; tile {item['tile']}; by {who})"}]
            map_doc["holds"].append(row)
            rows[row["id"]] = row
    map_doc["holds"].sort(key=lambda h: h["id"])
    recount_clusters(map_doc)
    changed = sum(len(v) for v in decision["decisions"].values())
    map_doc["history"].append({"action": "review", "by": by, "review_id": review_id, "at": stamp,
                               "detail": f"{who}: {changed} decisions, {len(notes)} skipped"
                                          + (f"; {'; '.join(notes)}" if notes else "")
                                          + (f"; notes: {decision['notes']}" if decision.get("notes") else "")})
    holds_doc = holds_doc_from_map(map_doc, map_doc["source"]["work_dir"])
    common.write_json(hold_map_path, map_doc, indent=1)
    common.write_json(holds_path, holds_doc, indent=1)
    return map_doc, decision, notes


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="run.py review", description="复核包（review）与裁决（apply）")
    sub = parser.add_subparsers(dest="command", required=True)
    rev = sub.add_parser("review", help="生成给视觉智能体/人看的复核包")
    rev.add_argument("--hold-map", required=True)
    rev.add_argument("--out-dir", required=True, help="复核目录，如 <项目>/work/hold-map/review")
    app = sub.add_parser("apply", help="把 review_decision.json 应用到岩点图")
    app.add_argument("--hold-map", required=True)
    app.add_argument("--holds", required=True, help="随图更新的 holds.json")
    app.add_argument("--decision", required=True, help="复核目录里的 review_decision.json")
    app.add_argument("--grip-cli", default=None)
    app.add_argument("--force", action="store_true", help="允许重复应用同一 review_id 或地图已变")
    args = parser.parse_args(argv)
    try:
        if args.command == "review":
            task = review(args.hold_map, args.out_dir)
            print(f"review: {task['review_id']} -> {args.out_dir} ({len(task['tiles'])} tiles, {len(task['holds'])} holds, "
                  f"{len(task['triggers'])} triggers); prompt: {Path(args.out_dir) / 'REVIEW_PROMPT.md'}")
            return 0
        map_doc, decision, notes = apply(args.hold_map, args.holds, args.decision, args.grip_cli, args.force)
    except common.InputError as exc:
        print(f"run.py {args.command}: {exc}", file=sys.stderr)
        return 2
    except common.ToolError as exc:
        print(f"run.py {args.command}: {exc}", file=sys.stderr)
        return 3
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
        print(f"run.py {args.command}: malformed input ({exc!r})", file=sys.stderr)
        return 2
    kept = sum(1 for h in map_doc["holds"] if h["state"] == "kept")
    print(f"apply: review {decision['review_id']} by {decision['by']}: {len(map_doc['holds'])} holds on the map, {kept} kept -> {args.hold_map}")
    for note in notes:
        print(f"  skipped: {note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
