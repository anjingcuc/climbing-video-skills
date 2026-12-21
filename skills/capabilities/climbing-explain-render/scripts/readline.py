# -*- coding: utf-8 -*-
"""Render a grey read-the-route segment with geometry-graded reveal highlights.

Pixels/bbox holds keep source colour; confirmed region/center holds get fixed
outlines only and keep a grey interior.

Inputs are the climbing-grip-contact holds/reveal contracts, an optional
climbing_readline_events_v1 display-event document, and one media description
from climbing-media-prep. The three outputs are the MP4, its measured
``.meta.json`` and an ``.audit.json``. Validation precedes decoding;
failures leave none of those outputs behind.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess

import cv2
import jsonschema
import numpy as np
from referencing import Registry, Resource

from climber_occlusion import probe_video_meta
import stage_cache


META_SCHEMA = "climbing_readline_meta_v1"
AUDIT_SCHEMA = "climbing_readline_audit_v1"

GEOMETRY_POLICY = {
    "pixels": {"restore": True, "weak": False, "outline": "mask", "center_fields": ()},
    "bbox": {"restore": True, "weak": False, "outline": "mask", "center_fields": ()},
    "region": {"restore": False, "weak": True, "outline": "region", "center_fields": ()},
    "center": {"restore": False, "weak": True, "outline": "center",
               "center_fields": ("center_radius", "center_radius_source")},
}


def geometry_policy(geometry_type):
    """One policy for colour restoration, weak geometry, outlines and center provenance."""
    try:
        return GEOMETRY_POLICY[geometry_type]
    except KeyError as exc:
        raise ValueError("未知岩点几何类型: %s" % geometry_type) from exc


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def external_refs(document):
    if isinstance(document, dict):
        for key, value in document.items():
            if key == "$ref" and isinstance(value, str) and not value.startswith("#"):
                yield value
            else:
                yield from external_refs(value)
    elif isinstance(document, list):
        for value in document:
            yield from external_refs(value)


def validate_contract(document, producer, schema_name, label):
    """Consume a producer schema in a checkout or an installed skill set."""
    script = Path(__file__).resolve()
    candidates = [
        script.parents[3] / "capabilities" / producer / "contracts" / schema_name,
        script.parents[2] / producer / "contracts" / schema_name,
    ]
    schema_path = next((path for path in candidates if path.is_file()), None)
    if schema_path is None:
        raise ValueError("找不到 %s 的契约 schema %s" % (producer, schema_name))
    schema = load_json(schema_path)
    resources = []
    seen = set()

    def register(path, document):
        for ref in external_refs(document):
            dependency = (path.parent / ref).resolve()
            if dependency in seen:
                continue
            seen.add(dependency)
            child = load_json(dependency)
            resources.append((child["$id"], Resource.from_contents(child)))
            register(dependency, child)

    register(schema_path, schema)
    registry = Registry().with_resources(resources)
    errors = sorted(jsonschema.Draft202012Validator(schema, registry=registry).iter_errors(document),
                    key=lambda error: list(error.absolute_path))
    if errors:
        error = errors[0]
        raise ValueError("%s 不符合 %s：%s %s" % (
            label, schema_path.stem, error.json_path, error.message))


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path, document):
    Path(path).write_text(
        json.dumps(document, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8", newline="\n")


def validate_reveal(holds, reveal, media, start, end, width):
    """Check identities and every event before allocating a mask or output."""
    if holds.get("schema") != "climbing_holds_v1":
        raise ValueError("holds 不是 climbing_holds_v1")
    if reveal.get("schema") not in ("climbing_reveal_v1", "climbing_reveal_v2"):
        raise ValueError("reveal 不是 climbing_reveal_v1 或 climbing_reveal_v2")
    if not math.isfinite(start) or start < 0 or not math.isfinite(end) or end <= start:
        raise ValueError("读线入出点必须是有限数，且 end 大于 start")
    if width < 2 or width % 2:
        raise ValueError("--width 必须是正偶数")
    if end > float(media["duration"]) + 1.0 / float(media["fps"]):
        raise ValueError("读线出点超出媒体时长")
    size = [int(media["width"]), int(media["height"])]
    if [int(holds["width"]), int(holds["height"])] != size:
        raise ValueError("岩点与源片的显示尺寸不一致")
    if [int(value) for value in reveal["image_size"]] != size:
        raise ValueError("reveal 与源片的显示尺寸不一致")

    allowed = {int(value) for value in reveal["reveal_hold_ids"]}
    if not allowed:
        raise ValueError("颜色候选与接触的交集为空，停止读线")
    hold_map = {int(item["id"]): item for item in holds["holds"]}
    missing = sorted(allowed - set(hold_map))
    if missing:
        raise ValueError("reveal 岩点不在 holds 中: %s" % missing)
    events = reveal["events"]
    if not events:
        raise ValueError("读线没有 reveal 事件")
    seen = set()
    previous_t = None
    for expected_order, event in enumerate(events, 1):
        hold_id = int(event["hold_id"])
        if hold_id not in allowed:
            raise ValueError("读线事件在颜色候选与接触的交集之外: %s" % hold_id)
        if hold_id in seen:
            raise ValueError("读线事件重复: %s" % hold_id)
        seen.add(hold_id)
        if int(event["order"]) != expected_order:
            raise ValueError("读线事件 order 必须从 1 连续编号")
        t = float(event["t"])
        if not math.isfinite(t) or t < 0 or t >= float(media["duration"]):
            raise ValueError("读线事件落在源片时长之外: %s" % hold_id)
        if previous_t is not None and t < previous_t:
            raise ValueError("读线事件必须按首次接触时间排序")
        previous_t = t
    return allowed, hold_map, events


def validate_v2_event_geometry(hold_map, events):
    """The still and video consumers share exactly the same confirmed geometry gate."""
    for event in events:
        hold_id = int(event["hold_id"])
        hold = hold_map[hold_id]
        if event["geometry_type"] != hold["outline_source"]:
            raise ValueError("reveal 事件 hold_id=%s 的 geometry_type 与 holds 不一致" % hold_id)
        for field in ("x", "y", "bbox"):
            if event[field] != hold[field]:
                raise ValueError("reveal 事件 hold_id=%s 的 %s 与 holds 确认几何不一致；"
                                 "不得用腕踝位置替代确认中心" % (hold_id, field))
        if event["geometry_type"] == "center":
            for field in geometry_policy(event["geometry_type"])["center_fields"]:
                if event[field] != hold[field]:
                    raise ValueError("reveal 事件 hold_id=%s 的 %s 与 holds 不一致" % (hold_id, field))


def reveal_input_path(reveal_path, written):
    """Resolve project-relative producer paths without guessing a project root."""
    path = Path(written)
    if path.is_absolute():
        return path
    reveal_path = Path(reveal_path).resolve()
    for base in (reveal_path.parent, *reveal_path.parents):
        candidate = base / path
        if candidate.is_file():
            return candidate
    return reveal_path.parent / path


def validate_v2_upstream(reveal_path, holds_path, media, reveal, hold_map):
    """Bind a v2 render to the current bytes of every declared producer input."""
    if reveal["media"] != media or reveal["identity"]["media_sha256"] != media["sha256"]:
        raise ValueError("reveal 的媒体身份与输入媒体描述不一致：用同一份媒体描述重出 reveal")
    paths = {}
    for key in ("holds", "contacts", "phases", "contact_reviews", "supplements"):
        written = reveal["source"].get(key)
        if written is None:
            continue
        path = reveal_input_path(reveal_path, written)
        if not path.is_file():
            raise ValueError("reveal 的当前输入 %s 不存在：%s；请重跑 reveal v2" % (key, path))
        identity_key = key + "_sha256"
        if sha256_file(path) != reveal["identity"][identity_key]:
            raise ValueError("reveal 的 identity.%s 与当前 %s 文件不一致：旧 reveal 已失效"
                             % (identity_key, key))
        paths[key] = path
    if os.path.normcase(os.path.normpath(str(paths["holds"].resolve()))) != \
            os.path.normcase(os.path.normpath(str(Path(holds_path).resolve()))):
        raise ValueError("reveal.source.holds 与本次 --holds 不是同一份文件")
    if reveal["identity"]["holds_sha256"] != sha256_file(holds_path):
        raise ValueError("reveal 的 holds_sha256 与当前 holds.json 不一致：旧 reveal 已失效")
    with paths["contacts"].open("r", encoding="utf-8") as handle:
        first = handle.readline()
    try:
        contacts = json.loads(first)
    except json.JSONDecodeError as exc:
        raise ValueError("当前 contacts 没有可读的 meta 记录") from exc
    if contacts.get("schema") != "climbing_contacts_v1":
        raise ValueError("当前 contacts 不是 climbing_contacts_v1")
    if (contacts.get("width"), contacts.get("height")) != (media["width"], media["height"]) \
            or not math.isclose(float(contacts.get("fps", 0)), float(media["fps"]),
                                rel_tol=0.01, abs_tol=1e-6):
        raise ValueError("当前 contacts 与 reveal 媒体尺寸或帧率不一致")
    phases = load_json(paths["phases"])
    validate_contract(phases, "climbing-grip-contact", "phases.schema.json", "phases")
    if phases.get("media") != media:
        raise ValueError("当前 phases 的媒体身份与 reveal 不一致")
    approved = [item for item in phases["intervals"]
                if item["kind"] == "climbing" and item["agent_review"]["status"] == "approved"]
    reference = phases.get("reference")
    if reference is not None:
        selected = [item for item in approved if item["id"] == reference["interval_id"]]
    elif len(approved) == 1:
        selected = approved
    else:
        selected = []
    if len(selected) != 1 or reveal["phase_scope"]["intervals"] != selected:
        raise ValueError("当前 phases 的参考攀爬区间与 reveal phase_scope 不一致")
    if reveal.get("reference") != phases.get("reference"):
        raise ValueError("当前 phases 的 reference 与 reveal 快照不一致")
    if "contact_reviews" in paths:
        reviews = load_json(paths["contact_reviews"])
        validate_contract(reviews, "climbing-grip-contact", "contact-reviews.schema.json", "contact reviews")
        expected = {"contacts_sha256": reveal["identity"]["contacts_sha256"],
                    "phases_sha256": reveal["identity"]["phases_sha256"]}
        if reviews.get("media") != media or reviews.get("identity") != expected:
            raise ValueError("当前 contact reviews 的媒体或 contacts/phases 身份与 reveal 不一致")
    if "supplements" in paths:
        supplements = load_json(paths["supplements"])
        validate_contract(supplements, "climbing-grip-contact", "supplement-apply.schema.json", "supplements")
        expected = {"holds_sha256": reveal["identity"]["holds_sha256"],
                    "phases_sha256": reveal["identity"]["phases_sha256"]}
        if supplements.get("media") != media \
                or any(supplements["identity"].get(key) != value for key, value in expected.items()):
            raise ValueError("当前 supplements 的媒体或 holds/phases 身份与 reveal 不一致")
    validate_v2_event_geometry(hold_map, reveal["events"])


def prepare_display_events(document, reveal_events, start, end, all_reveal_events=None):
    contact_by_hold = {int(event["hold_id"]): event
                       for event in (all_reveal_events if all_reveal_events is not None else reveal_events)}
    if document is None:
        return "numbered", [{
            "hold_id": int(event["hold_id"]),
            "contact_order": int(event["order"]),
            "display_t": float(event["t"]),
            "x": float(event["x"]), "y": float(event["y"]),
            "source": "legacy_reveal",
            "evidence": {"reveal_order": int(event["order"]),
                         "contact_t": float(event["t"])},
        } for event in reveal_events], [], None

    events = []
    seen = set()
    previous_t = None
    for raw in document["events"]:
        hold_id = int(raw["hold_id"])
        contact = contact_by_hold.get(hold_id)
        if contact is None:
            raise ValueError("展示事件不在正式 reveal 中: %s" % hold_id)
        if hold_id in seen:
            raise ValueError("展示事件重复: %s" % hold_id)
        seen.add(hold_id)
        if int(raw["contact_order"]) != int(contact["order"]):
            raise ValueError("展示事件 contact_order 与 reveal 不一致: %s" % hold_id)
        display_t = float(raw["display_t"])
        if not math.isfinite(display_t) or display_t < start or display_t >= end:
            raise ValueError("展示事件 display_t 落在入出点之外: %s" % hold_id)
        if previous_t is not None and display_t < previous_t:
            raise ValueError("展示事件必须按 display_t 不减排序")
        previous_t = display_t
        x, y = float(raw["x"]), float(raw["y"])
        if not math.isfinite(x) or not math.isfinite(y):
            raise ValueError("展示事件坐标必须是有限数: %s" % hold_id)
        events.append({
            "hold_id": hold_id, "contact_order": int(contact["order"]),
            "display_t": display_t, "x": x, "y": y,
            "source": raw["source"], "evidence": dict(raw["evidence"]),
        })
    missing = [{"hold_id": int(event["hold_id"]),
                "contact_order": int(event["order"]),
                "reason": "no_laser_event"}
               for event in reveal_events if int(event["hold_id"]) not in seen]
    if not events:
        if not reveal_events:
            raise ValueError("读线窗口没有首次接触事件；请提供实测读线展示事件，或选择包含首次接触的窗口")
        reason = "no_usable_laser_events"
        return "numbered", [{
            "hold_id": int(event["hold_id"]),
            "contact_order": int(event["order"]),
            "display_t": float(event["t"]),
            "x": float(event["x"]), "y": float(event["y"]),
            "source": "contact_order",
            "evidence": {"reason": reason, "reveal_order": int(event["order"]),
                         "contact_t": float(event["t"])},
        } for event in reveal_events], [], reason
    return "laser", events, missing, None


def hold_asset(hold, source_size, output_size):
    """Make one hold's output-sized asset; weak geometry has no colour mask."""
    src_w, src_h = source_size
    out_w, out_h = output_size
    x0, y0, x1, y1 = [float(value) for value in hold["bbox"]]
    x0, y0 = max(0.0, x0), max(0.0, y0)
    x1, y1 = min(float(src_w), x1), min(float(src_h), y1)
    ox0 = max(0, int(math.floor(x0 * out_w / src_w)))
    oy0 = max(0, int(math.floor(y0 * out_h / src_h)))
    ox1 = min(out_w, int(math.ceil(x1 * out_w / src_w)))
    oy1 = min(out_h, int(math.ceil(y1 * out_h / src_h)))
    if ox1 <= ox0 or oy1 <= oy0:
        raise ValueError("岩点 bbox 超出画面: %s" % hold["id"])
    mask = np.zeros((oy1 - oy0, ox1 - ox0), dtype=np.uint8)
    geometry_type = hold.get("outline_source")
    policy = geometry_policy(geometry_type)
    if geometry_type == "pixels" and hold.get("contours"):
        for contour in hold["contours"]:
            points = np.asarray(contour, dtype=np.float32)
            points[:, 0] = (points[:, 0] - x0) * out_w / src_w + ox0 - ox0
            points[:, 1] = (points[:, 1] - y0) * out_h / src_h + oy0 - oy0
            # x0/y0 need not map exactly onto ox0/oy0 after floor rounding.
            points[:, 0] += x0 * out_w / src_w - ox0
            points[:, 1] += y0 * out_h / src_h - oy0
            cv2.fillPoly(mask, [np.rint(points).astype(np.int32)], 255)
    elif geometry_type == "bbox":
        mask[:] = 255
    soft = cv2.GaussianBlur(mask, (0, 0), 0.65)
    glow = cv2.GaussianBlur(mask, (0, 0), 7.0).astype(np.float32) / 255.0
    center = ((int(round(float(hold["x"]) * out_w / src_w)),
               int(round(float(hold["y"]) * out_h / src_h)))
               if policy["outline"] == "center" else None)
    center_radius = (float(hold["center_radius"]) * out_w / src_w
                     if policy["outline"] == "center" else None)
    return {"bbox": (ox0, oy0, ox1, oy1), "mask": mask, "soft": soft, "glow": glow,
            "geometry_type": geometry_type, "center": center, "center_radius": center_radius}


def grey_lut():
    """Lift near-black neutral grey so a few code values cannot saturate dark masks."""
    gamma = 24.0 + np.power(np.arange(256, dtype=np.float32) / 255.0, 1.16) * 201.0
    return np.clip(gamma, 0, 255).astype(np.uint8)


def grey_base(source, lut):
    """Return neutral grey: reserve the audit saturation budget for encoding noise."""
    gray = cv2.LUT(cv2.cvtColor(source, cv2.COLOR_BGR2GRAY), lut)
    return cv2.merge([gray, gray, gray])


def laser_position(t, events):
    """Follow display events without changing their contact numbering."""
    first_t = float(events[0]["display_t"])
    last_t = float(events[-1]["display_t"])
    if t < first_t - 0.25 or t > last_t + 0.65:
        return None
    if t <= first_t:
        return float(events[0]["x"]), float(events[0]["y"])
    for left, right in zip(events, events[1:]):
        t0, t1 = float(left["display_t"]), float(right["display_t"])
        if t <= t1:
            ratio = 0.0 if t1 == t0 else (t - t0) / (t1 - t0)
            ratio = min(1.0, max(0.0, ratio))
            return (
                float(left["x"]) + ratio * (float(right["x"]) - float(left["x"])),
                float(left["y"]) + ratio * (float(right["y"]) - float(left["y"])),
            )
    return float(events[-1]["x"]), float(events[-1]["y"])


def restore_colour(frame, source, asset):
    if not geometry_policy(asset.get("geometry_type"))["restore"]:
        return
    x0, y0, x1, y1 = asset["bbox"]
    roi = frame[y0:y1, x0:x1].astype(np.float32)
    original = source[y0:y1, x0:x1].astype(np.float32)
    blend = (asset["soft"].astype(np.float32) / 255.0)[..., None]
    roi[:] = roi * (1.0 - blend) + original * blend
    frame[y0:y1, x0:x1] = np.clip(roi, 0, 255).astype(np.uint8)


def sequence_label_rect(asset, output_size, reserved_top=0):
    """34x22 badge beside the hold: 6 px right of the bbox (or 40 px left of it
    when the right side has no room), top edge kept below ``reserved_top``."""
    x0, y0, x1, _ = asset["bbox"]
    tx = x1 + 6 if x1 + 40 <= output_size[0] else max(4, x0 - 40)
    ty = min(output_size[1] - 26, max(max(4, int(reserved_top)), y0))
    return tx, ty, tx + 34, ty + 22


BADGE_TEXT_SCALES = {1: 0.43, 2: 0.43, 3: 0.34, 4: 0.28}  # Hershey scale by text length
BADGE_TEXT_X = 4  # the text's left anchor inside the 35 px badge


def badge_text_scale(text):
    """Hershey simplex scale that keeps ``text`` inside the 34 px badge.

    Up to four characters take the fixed scales; anything longer shrinks by
    measurement until it fits (getTextSize is an upper bound of the painted
    width), so the badge never paints outside its rect whatever the label.
    """
    scale = BADGE_TEXT_SCALES.get(len(text), 0.28)
    while BADGE_TEXT_X + cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)[0][0] > 33:
        scale = round(scale * 0.85, 3)
    return scale


def draw_badge(frame, rect, order):
    """Paint one sequence badge: the one badge shared by the video and stills.

    ``order`` is an int, drawn as two digits ("%02d"), or the str label drawn
    as is (a line number from the hold-map numbering). Labels longer than two
    characters use a smaller Hershey scale so the text stays inside the badge,
    at the same left anchor.
    Only the pixels inside ``rect`` change, so an overlay can paste the badge
    from a rect-sized tile.
    """
    tx, ty, _, _ = rect
    cv2.rectangle(frame, (tx, ty), (tx + 34, ty + 22), (9, 30, 44), -1)
    cv2.rectangle(frame, (tx, ty), (tx + 34, ty + 22), (220, 210, 112), 1)
    text = order if isinstance(order, str) else "%02d" % int(order)
    cv2.putText(frame, text, (tx + BADGE_TEXT_X, ty + 16), cv2.FONT_HERSHEY_SIMPLEX,
                badge_text_scale(text), (240, 248, 250), 1, cv2.LINE_AA)


def highlight(frame, source, asset, event, dt, output_size, reserved_top=0):
    x0, y0, x1, y1 = asset["bbox"]
    geometry_type = asset.get("geometry_type")
    policy = geometry_policy(geometry_type)
    if policy["restore"]:
        alpha = min(1.0, max(0.0, dt / 0.30))
        roi = frame[y0:y1, x0:x1].astype(np.float32)
        original = source[y0:y1, x0:x1].astype(np.float32)
        blend = (asset["soft"].astype(np.float32) / 255.0 * alpha * 0.35)[..., None]
        roi[:] = roi * (1.0 - blend) + np.clip(original + 12.0, 0, 255) * blend
        frame[y0:y1, x0:x1] = np.clip(roi, 0, 255).astype(np.uint8)
        contours, _ = cv2.findContours(asset["mask"], cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(frame[y0:y1, x0:x1], contours, -1, (245, 235, 180), 2, cv2.LINE_AA)
    elif policy["outline"] == "region":
        dash, gap = 12, 8
        for start in range(x0, x1, dash + gap):
            end = min(start + dash, x1)
            cv2.line(frame, (start, y0), (end, y0), (245, 235, 180), 2, cv2.LINE_AA)
            cv2.line(frame, (start, y1 - 1), (end, y1 - 1), (245, 235, 180), 2, cv2.LINE_AA)
        for start in range(y0, y1, dash + gap):
            end = min(start + dash, y1)
            cv2.line(frame, (x0, start), (x0, end), (245, 235, 180), 2, cv2.LINE_AA)
            cv2.line(frame, (x1 - 1, start), (x1 - 1, end), (245, 235, 180), 2, cv2.LINE_AA)
    elif policy["outline"] == "center":
        cv2.circle(frame, asset["center"], int(round(asset["center_radius"])),
                   (245, 235, 180), 2, cv2.LINE_AA)
    if policy["outline"] == "mask" and 0 <= dt <= 0.55:
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        cv2.circle(frame, (cx, cy), int(8 + dt * 60), (240, 225, 140), 1, cv2.LINE_AA)
    if dt >= 0.18:
        draw_badge(frame, sequence_label_rect(asset, output_size, reserved_top),
                   event["label"] if event.get("label") is not None else event["contact_order"])


def audit_encoded_pixels(encoded_path, source_path, start, start_frame, frame_count, fps,
                         output_size, hold_map, allowed, assets, events, mode):
    """Actually decode encoded/source frames and measure colour inside hold masks."""
    first_event_t = float(events[0]["display_t"])
    after_event = int(math.ceil((first_event_t - start + 0.70) * fps))
    if after_event >= frame_count:
        raise RuntimeError("编码后像素审计需要至少一个展示事件后帧")
    sample_indices = [0, after_event]
    samples = [{"frame": index, "t": round(start + index / fps, 6), "after_event": bool(index)}
               for index in sample_indices]
    encoded = cv2.VideoCapture(str(encoded_path))
    source = cv2.VideoCapture(str(source_path))
    off_route_results, reveal_results, weak_geometry_results = [], [], []
    try:
        for index in sample_indices:
            encoded.set(cv2.CAP_PROP_POS_FRAMES, index)
            source.set(cv2.CAP_PROP_POS_FRAMES, start_frame + index)
            ok_encoded, encoded_frame = encoded.read()
            ok_source, source_frame = source.read()
            if not (ok_encoded and ok_source):
                raise RuntimeError("编码后像素审计抽帧失败: %s" % index)
            source_size = (source_frame.shape[1], source_frame.shape[0])
            laser = laser_position(start + index / fps, events) if mode == "laser" else None

            def core_for(asset, x0, y0):
                if geometry_policy(asset.get("geometry_type"))["weak"]:
                    core = np.full(asset["mask"].shape, 255, dtype=np.uint8)
                    core = cv2.erode(core, np.ones((3, 3), dtype=np.uint8), iterations=2)
                else:
                    core = cv2.erode(asset["mask"], np.ones((3, 3), dtype=np.uint8))
                    if not np.any(core):
                        core = asset["mask"].copy()
                if laser is not None:
                    lx = laser[0] * output_size[0] / source_size[0] - x0
                    ly = laser[1] * output_size[1] / source_size[1] - y0
                    yy, xx = np.indices(core.shape)
                    core[(xx - lx) ** 2 + (yy - ly) ** 2 <= 12.0 ** 2] = 0
                for event in events:
                    if start + index / fps - float(event["display_t"]) < 0.18:
                        continue
                    lx0, ly0, lx1, ly1 = sequence_label_rect(
                        assets[int(event["hold_id"])], output_size)
                    xa, ya = max(x0, lx0), max(y0, ly0)
                    xb, yb = min(x0 + core.shape[1], lx1), min(y0 + core.shape[0], ly1)
                    if xb > xa and yb > ya:
                        core[ya - y0:yb - y0, xa - x0:xb - x0] = 0
                if not np.any(core):
                    raise RuntimeError("编码后像素审计的岩点 mask 被叠加物完全覆盖")
                return core

            source_frame = cv2.resize(source_frame, output_size, interpolation=cv2.INTER_AREA)
            for hold_id in sorted(set(hold_map) - allowed):
                asset = hold_asset(hold_map[hold_id], source_size, output_size)
                x0, y0, x1, y1 = asset["bbox"]
                core = core_for(asset, x0, y0)
                pixels = cv2.cvtColor(encoded_frame[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)[..., 1]
                saturation = float(np.mean(pixels[core > 0]))
                off_route_results.append({"frame": index, "hold_id": hold_id,
                                          "mean_saturation": round(saturation, 3)})
            for hold_id in sorted(allowed):
                asset = assets[hold_id]
                x0, y0, x1, y1 = asset["bbox"]
                core = core_for(asset, x0, y0)
                if geometry_policy(asset.get("geometry_type"))["weak"]:
                    pixels = cv2.cvtColor(encoded_frame[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)[..., 1]
                    saturation = float(np.mean(pixels[core > 0]))
                    weak_geometry_results.append({"frame": index, "hold_id": hold_id,
                                                  "mean_saturation": round(saturation, 3)})
                    continue
                encoded_pixels = encoded_frame[y0:y1, x0:x1][core > 0].astype(np.float32)
                source_pixels = source_frame[y0:y1, x0:x1][core > 0].astype(np.float32)
                error = float(np.max(np.median(np.abs(encoded_pixels - source_pixels), axis=0)))
                reveal_results.append({"frame": index, "hold_id": hold_id,
                                       "median_abs_channel_error": round(error, 3)})
    finally:
        encoded.release()
        source.release()
    bad_grey = [row for row in off_route_results if row["mean_saturation"] > 36.0]
    bad_colour = [row for row in reveal_results if row["median_abs_channel_error"] > 28.0]
    bad_weak = [row for row in weak_geometry_results if row["mean_saturation"] > 36.0]
    if bad_grey or bad_colour or bad_weak:
        raise RuntimeError("编码后像素审计失败: 旁线灰度=%s, reveal保色=%s, 弱几何内部灰度=%s" % (
            bad_grey[:3], bad_colour[:3], bad_weak[:3]))
    overlay_exclusion = ("excluding the active laser disk and persistent sequence labels"
                         if mode == "laser" else "excluding persistent sequence labels")
    method = ("encoded MP4 decode + source decode; first frame and first-display-event +0.70s frame; "
              "eroded GRIP masks %s; off-route mean HSV saturation <= 36; "
              "reveal median per-channel absolute error <= 28; region/center interior mean HSV "
              "saturation <= 36 (outline only, no colour restore)" % overlay_exclusion)
    return {"sample_frames": samples, "method": method,
            "off_route_results": off_route_results, "reveal_results": reveal_results,
            "weak_geometry_results": weak_geometry_results}


def cached_render(out, fingerprint):
    cache_path = out.with_suffix(".cache.json")
    if stage_cache.load_valid(cache_path, fingerprint) is None:
        return None
    try:
        meta = load_json(out.with_suffix(".meta.json"))
        audit = load_json(out.with_suffix(".audit.json"))
        validate_contract(meta, "climbing-explain-render", "readline_meta.schema.json", "读线 meta")
        validate_contract(audit, "climbing-explain-render", "readline_audit.schema.json", "读线审计")
        if audit.get("passed") is not True or audit.get("mode") != meta.get("mode"):
            return None
        if meta["media"]["path"] != str(out) or meta["media"]["sha256"] != sha256_file(out):
            return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return {"out": str(out), "meta": str(out.with_suffix(".meta.json")),
            "audit": str(out.with_suffix(".audit.json")),
            "frames": meta["frames"], "fps": meta["fps"],
            "reveal": len(meta["reveal_hold_ids"]), "events": len(meta["events"]),
            "reused": True}


def render(args):
    media = load_json(args.media)
    holds = load_json(args.holds)
    reveal = load_json(args.reveal)
    validate_contract(media, "climbing-media-prep", "media_description.schema.json", "媒体描述")
    validate_contract(holds, "climbing-grip-contact", "holds.schema.json", "holds")
    validate_contract(reveal, "climbing-grip-contact", "reveal.schema.json", "reveal")
    allowed, hold_map, all_contact_events = validate_reveal(
        holds, reveal, media, args.start, args.end, args.width)
    if reveal["schema"] == "climbing_reveal_v2":
        validate_v2_upstream(args.reveal, args.holds, media, reveal, hold_map)
    contact_events = [event for event in all_contact_events
                      if args.start <= float(event["t"]) < args.end]
    display_document = load_json(args.events) if args.events is not None else None
    if display_document is not None:
        validate_contract(display_document, "climbing-explain-render",
                          "readline_events.schema.json", "读线展示事件")
    mode, events, missing_events, fallback_reason = prepare_display_events(
        display_document, contact_events, args.start, args.end,
        all_reveal_events=all_contact_events)
    source_path = Path(media["path"])
    if not source_path.is_file():
        raise ValueError("媒体描述指向的源片不存在: %s" % source_path)
    if sha256_file(source_path) != media["sha256"]:
        raise ValueError("源片 sha256 与媒体描述不符")
    out = args.out.resolve()
    inputs = {"holds": args.holds, "reveal": args.reveal, "media": args.media}
    if args.events is not None:
        inputs["events"] = args.events
    identity = stage_cache.fingerprint(
        inputs, {"start": args.start, "end": args.end, "width": args.width,
                 "output": str(out)},
        {"readline": __file__, "media": Path(__file__).with_name("climber_occlusion.py"),
         "cache": stage_cache.__file__})
    if not args.no_resume:
        cached = cached_render(out, identity)
        if cached is not None:
            return cached

    capture = cv2.VideoCapture(str(source_path))
    process = None
    temporary = []
    temp_video = out.with_name(".%s.%s.tmp.mp4" % (out.stem, os.getpid()))
    try:
        src_w = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        src_h = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = float(capture.get(cv2.CAP_PROP_FPS))
        if (src_w, src_h) != (int(media["width"]), int(media["height"])):
            raise ValueError("解码画面与媒体描述的显示尺寸不一致")
        if not math.isfinite(fps) or fps <= 0 or not math.isclose(
                fps, float(media["fps"]), rel_tol=0.0, abs_tol=0.05):
            raise ValueError("解码帧率与媒体描述不一致")
        if not capture.isOpened():
            raise ValueError("无法打开源片")
        out_w = args.width
        out_h = int(round(src_h * out_w / src_w))
        if out_h % 2:
            out_h += 1
        output_size = (out_w, out_h)
        assets = {hold_id: hold_asset(hold_map[hold_id], (src_w, src_h), output_size)
                  for hold_id in sorted(allowed)}
        start_frame = int(round(args.start * fps))
        frame_count = int(math.ceil((args.end - args.start) * fps - 1e-9))
        if start_frame:
            capture.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
        out.parent.mkdir(parents=True, exist_ok=True)
        command = [
            args.ffmpeg, "-hide_banner", "-loglevel", "warning", "-y",
            "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "%dx%d" % output_size,
            "-r", "%.8f" % fps, "-i", "-",
        ]
        if args.start:
            command += ["-ss", "%.8f" % args.start]
        command += [
            "-i", str(source_path), "-map", "0:v:0", "-map", "1:a:0?",
            "-frames:v", str(frame_count), "-t", "%.8f" % (frame_count / fps),
            "-c:v", "libx264", "-preset", "fast", "-crf", "12",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", str(temp_video),
        ]
        process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE)
        temporary.append(temp_video)
        lut = grey_lut()
        for index in range(frame_count):
            ok, decoded = capture.read()
            if not ok:
                raise RuntimeError("源片在第 %d/%d 帧解码结束" % (index + 1, frame_count))
            source = cv2.resize(decoded, output_size, interpolation=cv2.INTER_AREA)
            frame = grey_base(source, lut)
            for hold_id in sorted(allowed):
                restore_colour(frame, source, assets[hold_id])
            t = args.start + index / fps
            for event in events:
                dt = t - float(event["display_t"])
                if dt >= 0:
                    highlight(frame, source, assets[int(event["hold_id"])], event, dt, output_size)
            point = laser_position(t, events) if mode == "laser" else None
            if point is not None:
                lx = int(round(point[0] * out_w / src_w))
                ly = int(round(point[1] * out_h / src_h))
                if 0 <= lx < out_w and 0 <= ly < out_h:
                    cv2.circle(frame, (lx, ly), 10, (80, 240, 130), 2, cv2.LINE_AA)
                    cv2.circle(frame, (lx, ly), 3, (170, 255, 190), -1, cv2.LINE_AA)
            process.stdin.write(frame.tobytes())
        process.stdin.close()
        error = process.stderr.read().decode("utf-8", errors="replace")
        return_code = process.wait()
        if return_code:
            raise RuntimeError("ffmpeg 退出码 %s: %s" % (return_code, error.strip()))
        process = None

        check = cv2.VideoCapture(str(temp_video))
        actual_frames = int(check.get(cv2.CAP_PROP_FRAME_COUNT))
        actual_fps = float(check.get(cv2.CAP_PROP_FPS))
        check.release()
        if actual_frames != frame_count or not math.isclose(
                actual_fps, fps, rel_tol=0.0, abs_tol=0.01):
            raise RuntimeError("编码帧数或帧率与实测渲染不一致: %s/%s" % (actual_frames, actual_fps))
        pixel_audit = audit_encoded_pixels(
            temp_video, source_path, args.start, start_frame, actual_frames, actual_fps,
            output_size, hold_map, allowed, assets, events, mode)
        duration = actual_frames / actual_fps
        weak_geometry = sorted(hold_id for hold_id in allowed
                               if geometry_policy(hold_map[hold_id]["outline_source"])["weak"])
        colour_geometry = sorted(set(allowed) - set(weak_geometry))
        try:
            output_media = probe_video_meta(temp_video, ffprobe=args.ffprobe)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            raise RuntimeError("ffprobe 读取读线媒体描述失败：%s" % exc) from exc
        output_media["path"] = str(out)
        meta = {
            "schema": META_SCHEMA,
            "source": dict(media), "media": output_media,
            "start": args.start, "end": args.end,
            "frames": actual_frames, "fps": actual_fps, "duration_s": duration,
            "size": [out_w, out_h],
            "reveal_hold_ids": sorted(allowed),
            "baseline_hold_ids": sorted(allowed),
            "mode": mode,
            "events": events,
            "missing_events": missing_events,
            "fallback_reason": fallback_reason,
            "baseline_policy": "pixels/bbox 从首帧保留源片本色；region/center 只显示固定圈注、内部保持灰底；"
                               "编号来自 contact_order，激光与高亮只跟随 display_t。",
        }
        off_route = sorted(set(hold_map) - allowed)
        audit = {
            "schema": AUDIT_SCHEMA, "status": "ok", "passed": True,
            "mode": mode, "missing_events": missing_events,
            "fallback_reason": fallback_reason,
            "reveal_count": len(allowed), "render_event_count": len(events),
            "off_route_hold_ids": off_route,
            "checks": [
                {"gate": "baseline_equals_reveal_set", "status": "pass"},
                {"gate": "events_within_reveal_set", "status": "pass"},
                {"gate": "encoded_frames_and_fps_measured", "status": "pass",
                 "frames": actual_frames, "fps": actual_fps},
                {"gate": "off_route_kept_grey", "status": "pass",
                 "hold_ids": off_route, "sample_frames": pixel_audit["sample_frames"],
                 "method": pixel_audit["method"], "results": pixel_audit["off_route_results"]},
                {"gate": "reveal_kept_source_colour", "status": "pass",
                 "hold_ids": colour_geometry, "sample_frames": pixel_audit["sample_frames"],
                 "method": pixel_audit["method"], "results": pixel_audit["reveal_results"]},
            ] + ([{"gate": "weak_geometry_kept_grey_interior", "status": "pass",
                   "hold_ids": weak_geometry, "sample_frames": pixel_audit["sample_frames"],
                   "method": pixel_audit["method"], "results": pixel_audit["weak_geometry_results"]}]
                 if weak_geometry else []),
        }
        temp_meta = out.with_suffix(".meta.json.tmp")
        temp_audit = out.with_suffix(".audit.json.tmp")
        temporary += [temp_meta, temp_audit]
        write_json(temp_meta, meta)
        write_json(temp_audit, audit)
        os.replace(temp_video, out)
        os.replace(temp_meta, out.with_suffix(".meta.json"))
        os.replace(temp_audit, out.with_suffix(".audit.json"))
        stage_cache.write(out.with_suffix(".cache.json"), identity,
                          [out, out.with_suffix(".meta.json"), out.with_suffix(".audit.json")])
        return {"out": str(out), "meta": str(out.with_suffix(".meta.json")),
                "audit": str(out.with_suffix(".audit.json")),
                "frames": actual_frames, "fps": actual_fps,
                "reveal": len(allowed), "events": len(events)}
    finally:
        capture.release()
        if process is not None and process.poll() is None:
            process.kill()
            process.wait()
        for path in temporary:
            try:
                path.unlink()
            except FileNotFoundError:
                pass


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--holds", required=True, type=Path)
    parser.add_argument("--reveal", required=True, type=Path)
    parser.add_argument("--events", type=Path,
                        help="climbing_readline_events_v1；省略时按 legacy_reveal 证据使用 numbered 模式")
    parser.add_argument("--media", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--start", type=float, default=0.0)
    parser.add_argument("--end", required=True, type=float)
    parser.add_argument("--width", type=int, default=1080)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--ffprobe", default="ffprobe")
    parser.add_argument("--no-resume", action="store_true", help="忽略匹配的内容缓存，重新渲染")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = render(args)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError,
            subprocess.SubprocessError, cv2.error, json.JSONDecodeError) as exc:
        parser.exit(2, "readline: error: %s\n" % exc)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
