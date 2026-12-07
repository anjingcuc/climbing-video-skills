# -*- coding: utf-8 -*-
"""jianying_writer.py — 时间线 JSON → 剪映（JianYing）草稿三份 JSON。

Fork 来源：course-compose 技能的 scripts/jianying_writer.py，
fork 日期 2026-12-07，源文件 sha256
041531b410501050b01d3d6d5cea8cb5fc011b995da786d9b118d80e1cc204e0。
攀岩体系（climbing-jianying-draft）从此用这一份，不再引用 course-* 技能。

与源文件的差异（其余逐行保持）：
  1. 不再 import course-compose 的 motion_kf：三个常量内联在本文件顶部。
  2. 量字幕文本宽度不再依赖 course-compose 的 CourseSans 字体：改为可选的
     环境变量 CLIMBING_SUBTITLE_FONT（指向一个字体文件），不设时按字宽估算。
  3. 字幕底框宽度与折行宽度不超过画布：源的 1500px 上限是给横屏 1920 宽
     画布定的，在 1080 宽的竖屏画布上会把长字幕推出画面（旧抱石草稿构建器
     曾为此另写折行与封顶）。

零转码：媒体按绝对路径链接，裁剪只落在片段的入出点上；字幕进原生文本轨。
"""
import json
import os
import time
import uuid
from pathlib import Path

# 轨迹采样 → 段级 common_keyframes 的通道表（原 motion_kf 同名常量）。
# 值域与静态 clip 字段同口径：position = 半画布分数，scale = 倍率，
# rotation = 顺时针度，alpha = 0-1。alpha 一律不写，见 clip_common_keyframes。
CHANNEL_ORDER = ("position_x", "position_y", "uniform_scale", "rotation", "alpha")
PROPERTY_TYPE = {
    "position_x": "KFTypePositionX",
    "position_y": "KFTypePositionY",
    "uniform_scale": "UNIFORM_SCALE",
    "rotation": "KFTypeRotation",
    "alpha": "KFTypeAlpha",
}
CHANNEL_KEY = {
    "position_x": "x",
    "position_y": "y",
    "uniform_scale": "scale",
    "rotation": "rotation",
    "alpha": "alpha",
}


MATERIAL_KINDS = [
    "ai_translates", "audio_balances", "audio_effects", "audio_fades",
    "audio_track_indexes", "audios", "beats", "canvases", "chromas", "color_curves",
    "digital_humans", "drafts", "effects", "flowers", "green_screens", "handwrites",
    "hsl", "images", "log_color_wheels", "loudnesses", "manual_deformations", "masks",
    "material_animations", "material_colors", "multi_language_refs", "placeholders",
    "plugin_effects", "primary_color_wheels", "realtime_denoises", "shapes", "smart_crops",
    "smart_relights", "sound_channel_mappings", "speeds", "stickers", "tail_leaders",
    "text_templates", "texts", "time_marks", "transitions", "video_effects",
    "video_trackings", "videos", "vocal_beautifys", "vocal_separations",
]
PLATFORM = {"app_id": 3704, "app_source": "lv", "app_version": "5.9.0", "os": "windows"}
PHOTO_US = 10_800_000_000

# 原生字幕的样式镜像(来自源技能的 .cue 样式，fork 后以本表为准):
# 白字 46px / 底框 rgba(18,22,30,.82) / 圆角 18 / 边距 20x40 /
# 框宽上限 1500px(含边距)，且不超过画布宽。
SUBTITLE_CSS = {
    "font_px": 46,
    "box_rgb": (18, 22, 30),
    "box_alpha": 0.82,
    "radius_px": 18,
    "padding_x": 40,
    "padding_y": 20,
    "bottom_px": 58,
    "max_width_px": 1500,
    "line_height": 1.45,
}
# 剪映字号换算基准: 草稿 size 单位 ≈ 画布高的 1%(pyJianYingDraft 复刻的
# 剪映导入字幕默认 size 5 ≈ 54px@1080p)。实机像素复核归 D3 证据流程。
SUBTITLE_SIZE_UNIT_FRACTION = 0.01
# 量字幕文本宽度用的字体文件（可选）：环境变量指向一个 .ttf/.ttc；
# 不设或读不到时按字宽估算（CJK 全角 1 em，拉丁 0.55 em）。
SUBTITLE_FONT_ENV = "CLIMBING_SUBTITLE_FONT"


def _measure_font():
    """返回量字幕文本宽度用的 PIL 字体；没有可用字体时返回 None。"""
    path = os.environ.get(SUBTITLE_FONT_ENV, "").strip()
    if not path or not os.path.isfile(path):
        return None
    try:
        from PIL import ImageFont
        return ImageFont.truetype(path, SUBTITLE_CSS["font_px"])
    except Exception:
        return None


def subtitle_max_width_px(canvas_width):
    """字幕底框与折行的宽度上限（px）：源的 1500px，且不超过画布宽。"""
    return min(SUBTITLE_CSS["max_width_px"], int(canvas_width))


def subtitle_font_size(canvas_height):
    """46px(源 CSS) → 剪映字号单位(画布高的 1%/单位, 1080p → 4.26)。"""
    return round(SUBTITLE_CSS["font_px"]
                 / (canvas_height * SUBTITLE_SIZE_UNIT_FRACTION), 2)


def _cue_text_width(text, font=None):
    """cue 文本像素宽: 优先用指定字体实测(PIL), 无字体时按字宽估算。"""
    if font is not None:
        from PIL import ImageDraw, Image
        return ImageDraw.Draw(Image.new("RGB", (8, 8))).textlength(
            text, font=font)
    width = 0.0
    for char in text:
        if ord(char) > 0x2E7F:          # CJK 全角
            width += SUBTITLE_CSS["font_px"]
        elif char == " ":
            width += SUBTITLE_CSS["font_px"] * 0.3
        else:
            width += SUBTITLE_CSS["font_px"] * 0.55
    return width


def subtitle_box_metrics(text, canvas_width, canvas_height):
    """按字幕样式估底框几何(px) → 剪映 text background 分数字段。

    框宽 = min(宽度上限, 文本宽 + 2×40); 文本内容宽超过上限减去两侧边距时
    按字折行(逐字测量累积, 与浏览器的词组折行差异属已声明近似),
    框高 = 行数 × 46px×1.45 + 2×20。返回 (box_w, box_h)。
    """
    font = _measure_font()
    max_w = subtitle_max_width_px(canvas_width)
    content_max = max_w - 2 * SUBTITLE_CSS["padding_x"]
    line_height = SUBTITLE_CSS["font_px"] * SUBTITLE_CSS["line_height"]
    lines, current = 1, 0.0
    for char in text:
        width = _cue_text_width(char, font)
        if current + width > content_max and current > 0:
            lines += 1
            current = width
        else:
            current += width
    text_w = min(_cue_text_width(text, font), content_max) if lines == 1 \
        else content_max
    box_w = min(max_w, text_w + 2 * SUBTITLE_CSS["padding_x"])
    box_h = lines * line_height + 2 * SUBTITLE_CSS["padding_y"]
    return box_w, box_h


def subtitle_background_fields(text, canvas_width, canvas_height):
    """底框样式 → 剪映 text material 顶层字段(pyJianYingDraft 同 schema)。

    宽/高为画布分数, 圆角为框高分数(0-1 口径, 依剪映文本背景滑杆语义估),
    颜色 #RRGGBB + alpha 与源 CSS rgba(18,22,30,.82) 一致。
    """
    box_w, box_h = subtitle_box_metrics(text, canvas_width, canvas_height)
    rgb = SUBTITLE_CSS["box_rgb"]
    return {
        "background_style": 2,
        "background_color": "#{:02x}{:02x}{:02x}".format(*rgb),
        "background_alpha": SUBTITLE_CSS["box_alpha"],
        "background_round_radius": round(
            min(SUBTITLE_CSS["radius_px"] / box_h, 1.0), 4),
        "background_height": round(box_h / canvas_height, 4),
        "background_width": round(box_w / canvas_width, 4),
        "background_horizontal_offset": 0.0,
        "background_vertical_offset": 0.0,
    }


def hex_id():
    return uuid.uuid4().hex


def write_json(path, document):
    Path(path).write_text(
        json.dumps(document, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


def jianying_draft(timeline, name, folder, root, now=None):
    fps = timeline["fps"]

    def us(frame):
        return round(frame * 1_000_000 / fps)

    def span(start, end):
        return {"start": us(start), "duration": us(end) - us(start)}

    files = {item["id"]: item for item in timeline["files"]}
    materials = {kind: [] for kind in MATERIAL_KINDS}
    material_of = {}
    library = []
    library_of = {}

    def register(file, kind, media_name):
        if file["path"] in library_of:
            return library_of[file["path"]]
        entry_id = str(uuid.uuid4()).upper()
        library.append({
            "ai_group_type": "", "create_time": -1,
            "duration": 5_000_000 if kind == "photo" else us(file["duration_frames"]),
            "enter_from": 0, "extra_info": media_name, "file_Path": file["path"],
            "height": file.get("video", {}).get("h", 0), "id": entry_id,
            "import_time": -1, "import_time_ms": -1, "item_source": 1,
            "material_color_tag": "", "md5": "", "metetype": kind,
            "roughcut_time_range": {"duration": -1, "start": -1},
            "sub_time_range": {"duration": -1, "start": -1}, "type": 0,
            "width": file.get("video", {}).get("w", 0),
        })
        library_of[file["path"]] = entry_id
        return entry_id

    def material(file_id, media):
        key = (media, file_id)
        if key in material_of:
            return material_of[key]
        file = files[file_id]
        material_id = hex_id()
        media_name = Path(file["path"]).name
        if media == "video":
            still = file.get("video", {}).get("still", False)
            materials["videos"].append({
                "audio_fade": None, "category_id": "", "category_name": "local",
                "check_flag": 63487,
                "crop": {
                    "upper_left_x": 0, "upper_left_y": 0, "upper_right_x": 1,
                    "upper_right_y": 0, "lower_left_x": 0, "lower_left_y": 1,
                    "lower_right_x": 1, "lower_right_y": 1,
                },
                "crop_ratio": "free", "crop_scale": 1,
                "duration": PHOTO_US if still else us(file["duration_frames"]),
                "height": file.get("video", {}).get("h", timeline["height"]),
                "width": file.get("video", {}).get("w", timeline["width"]),
                "id": material_id,
                "local_material_id": register(file, "photo" if still else "video", media_name),
                "material_id": material_id, "material_name": media_name, "media_path": "",
                "path": file["path"], "type": "photo" if still else "video",
            })
        else:
            materials["audios"].append({
                "app_id": 0, "category_id": "", "category_name": "local", "check_flag": 3,
                "copyright_limit_type": "none", "duration": us(file["duration_frames"]),
                "effect_id": "", "formula_id": "", "id": material_id,
                "local_material_id": register(file, "music", media_name),
                "music_id": material_id, "name": media_name, "path": file["path"],
                "source_platform": 0, "type": "extract_music", "wave_points": [],
            })
        material_of[key] = material_id
        return material_id

    def speed(value=1.0):
        speed_id = hex_id()
        materials["speeds"].append({
            "curve_speed": None, "id": speed_id, "mode": 0,
            "speed": float(value), "type": "speed",
        })
        return speed_id

    def segment(fields):
        return {
            "enable_adjust": True, "enable_color_correct_adjust": False,
            "enable_color_curves": True, "enable_color_match_adjust": False,
            "enable_color_wheels": True, "enable_lut": True,
            "enable_smart_color_adjust": False, "last_nonzero_volume": 1,
            "reverse": False, "track_attribute": 0, "track_render_index": 0,
            "visible": True, "id": hex_id(), "common_keyframes": [], "keyframe_refs": [],
            "speed": 1, "volume": 1, "is_tone_modify": False, **fields,
        }

    def clip_settings(transform=None):
        # 白名单变换: NLE 中立变换(画布中心原点/y 向上/顺时针度) → 剪映字段。
        # pyJianYingDraft 约定: transform 单位=半画布宽/高且 y 向上为正,
        # rotation 顺时针为正, alpha 0-1, scale 1=铺满画布。
        transform = transform or {}
        scale = float(transform.get("scale", 1.0))
        x = transform.get("x", 0.0) / (timeline["width"] / 2) + 0.0
        y = transform.get("y", 0.0) / (timeline["height"] / 2) + 0.0
        return {
            "alpha": transform.get("alpha", 1.0),
            "flip": {"horizontal": False, "vertical": False},
            "rotation": transform.get("rotation", 0.0),
            "scale": {"x": scale, "y": scale},
            "transform": {"x": x, "y": y},
        }

    def clip_common_keyframes(clip):
        """轨迹采样 → 段级 common_keyframes(工单 #46/#47)。

        字段形状对齐 pyJianYingDraft 逆向 schema: 每属性一组
        {id, keyframe_list, material_id:"", property_type}, 单帧
        {curveType:"Line", graphID:"", left_control/right_control,
        id, time_offset(段内微秒), values:[v]}。只为实际变化的通道产 KF,
        静止段/静止通道零 KF; 值域与静态 clip 字段同口径(半画布单位/
        绝对倍率/0-1), UNIFORM_SCALE 与段上 uniform_scale.on 配套。
        alpha 通道一律不写(纵深防御, 工单 #50): T5 实机证据显示
        KFTypeAlpha 在不透明视频段渲染整段黑场, 禁写策略在 motion_kf
        提取层实施, 这里兜底拦住任何上游残留。
        """
        samples = clip.get("keyframes") or []
        duration = us(clip["end"]) - us(clip["start"])
        lists = []
        for channel in CHANNEL_ORDER:
            if channel == "alpha":
                continue
            key = CHANNEL_KEY[channel]
            values = [sample["transform"][key] for sample in samples]
            if not values or max(values) == min(values):
                continue
            def normalize(value):
                if channel == "position_x":
                    return round(value / (timeline["width"] / 2), 6)
                if channel == "position_y":
                    return round(value / (timeline["height"] / 2), 6)
                return round(float(value), 6)
            keyframe_list = [{
                "curveType": "Line", "graphID": "",
                "left_control": {"x": 0.0, "y": 0.0},
                "right_control": {"x": 0.0, "y": 0.0},
                "id": hex_id(),
                # 末帧 KF 钳到段时长内: us(f) 与 us(end)-us(start) 的取整差 1µs
                "time_offset": min(us(sample["frame"]), duration),
                "values": [normalize(sample["transform"][key])],
            } for sample in samples]
            lists.append({
                "id": hex_id(), "keyframe_list": keyframe_list,
                "material_id": "", "property_type": PROPERTY_TYPE[channel],
            })
        return lists

    tracks = []
    render_index = 0
    for track in timeline["video"]:
        index = render_index
        render_index += 1
        segments = []
        for clip in track["clips"]:
            file = files[clip["file_id"]]
            still = file.get("video", {}).get("still", False)
            segments.append(segment({
                "material_id": material(clip["file_id"], "video"),
                "target_timerange": span(clip["start"], clip["end"]),
                "source_timerange": (
                    {"start": 0, "duration": us(clip["end"]) - us(clip["start"])}
                    if still else span(clip["in"], clip["out"])
                ),
                "visible": track["enabled"] and clip["enabled"],
                "volume": clip.get("volume", 0),
                "last_nonzero_volume": clip.get("volume", 0) or 1,
                "speed": float(clip.get("speed", 1.0)),
                "extra_material_refs": [speed(clip.get("speed", 1.0))],
                "clip": clip_settings(clip.get("transform")),
                "common_keyframes": clip_common_keyframes(clip),
                "uniform_scale": {
                    "on": True,
                    "value": float(clip.get("transform", {}).get("scale", 1.0)),
                },
                "hdr_settings": {"intensity": 1, "mode": 1, "nits": 1000},
                "render_index": index,
            }))
        tracks.append({
            "attribute": 0, "flag": 0, "id": hex_id(), "is_default_name": False,
            "name": track["name"], "type": "video", "segments": segments,
        })
    for track in timeline["audio"]:
        index = render_index
        render_index += 1
        segments = []
        for clip in track["clips"]:
            refs = [speed()]
            levels = clip.get("levels")
            if levels and len(levels) > 1:
                fade_in = levels[1]["when"] if levels[0]["value"] == 0 else 0
                fade_out = (
                    levels[-1]["when"] - levels[-2]["when"]
                    if levels[-1]["value"] == 0 else 0
                )
                if fade_in or fade_out:
                    fade_id = hex_id()
                    materials["audio_fades"].append({
                        "id": fade_id, "fade_in_duration": us(fade_in),
                        "fade_out_duration": us(fade_out), "fade_type": 0, "type": "audio_fade",
                    })
                    refs.append(fade_id)
            level = max((item["value"] for item in levels), default=clip.get("gain", 1)) if levels else clip.get("gain", 1)
            segments.append(segment({
                "material_id": material(clip["file_id"], "audio"),
                "target_timerange": span(clip["start"], clip["end"]),
                "source_timerange": span(clip["in"], clip["out"]),
                "volume": level if clip["enabled"] else 0,
                "last_nonzero_volume": level or 1,
                "extra_material_refs": refs, "clip": None, "hdr_settings": None,
                "render_index": index,
            }))
        tracks.append({
            "attribute": 0 if track["enabled"] else 1, "flag": 0, "id": hex_id(),
            "is_default_name": False, "name": track["name"], "type": "audio",
            "segments": segments,
        })
    texts = [item for item in timeline["texts"] if item["text"].strip()]
    subtitle_tasks = []
    timestamp = int(now if now is not None else time.time() * 1000)
    if texts:
        language = "zh-CN"
        task = f"{hex_id()[:24]}_0_0"
        group = f"{language}_{timestamp}"
        subtitle_tasks.append({
            "id": task, "type": 10, "language": language, "content": "",
            "remove_invalid_task_id": "", "ai_accurate_recognize_enable": False,
            "supplies_commit_id": "", "is_local_asr": False,
        })
        index = render_index
        segments = []
        for cue in texts:
            text = cue["text"].strip()
            offset = cue.get("transform") or {}
            offset_x = offset.get("x", 0.0) / (timeline["width"] / 2)
            offset_y = offset.get("y", 0.0) / (timeline["height"] / 2)
            text_id = hex_id()
            # 工单 #50: 字幕样式对齐源 cue CSS —— 46px→剪映字号(画布高 1%
            # /单位), 白字无描边, 底框 rgba(18,22,30,.82) 圆角经 text
            # background 字段原生表达; 字体剪映无 CourseSans, 落默认黑体
            # (最近似无衬线, 实机渲染差异属已声明近似)
            materials["texts"].append({
                "id": text_id, "type": "subtitle", "add_type": 1,
                "recognize_task_id": task, "recognize_text": text, "language": language,
                "group_id": group,
                "words": {"start_time": [], "end_time": [], "text": []},
                "current_words": {"start_time": [], "end_time": [], "text": []},
                "subtitle_keywords": {"range": []}, "typesetting": 0, "alignment": 1,
                "letter_spacing": 0, "line_spacing": 0.02, "line_feed": 1,
                "line_max_width": round(
                    subtitle_max_width_px(timeline["width"]) / timeline["width"],
                    4),
                "force_apply_line_max_width": False,
                # 7|16: 基础位 + 文本背景位(无描边 8 位)
                "check_flag": 23,
                "global_alpha": 1,
                **subtitle_background_fields(
                    text, timeline["width"], timeline["height"]),
                "content": json.dumps({
                    "styles": [{
                        "fill": {"alpha": 1, "content": {
                            "render_type": "solid", "solid": {"alpha": 1, "color": [1, 1, 1]},
                        }},
                        "range": [0, len(text)],
                        "size": subtitle_font_size(timeline["height"]),
                        "bold": False,
                        "italic": False, "underline": False,
                        # 源 CSS 无描边, 描边会造成可见偏差 → 不写
                        "strokes": [],
                    }], "text": text,
                }, ensure_ascii=False, separators=(",", ":")),
            })
            segments.append(segment({
                "material_id": text_id,
                "target_timerange": span(cue["start"], cue["end"]),
                "source_timerange": None, "extra_material_refs": [],
                # 字幕默认位于底部: 剪映字幕惯例 transform.y=-0.8(半画布单位),
                # Studio 单条/整轨位置编辑叠加其上原生保留
                "clip": {
                    "alpha": 1, "flip": {"horizontal": False, "vertical": False},
                    "rotation": 0, "scale": {"x": 1, "y": 1},
                    "transform": {"x": offset_x, "y": -0.8 + offset_y},
                },
                "uniform_scale": {"on": True, "value": 1},
                "render_index": index,
            }))
        tracks.append({
            "attribute": 0, "flag": 1, "id": hex_id(), "is_default_name": False,
            "name": "Subtitles", "type": "text", "segments": segments,
        })
    duration = us(timeline["duration_frames"])
    draft_id = str(uuid.uuid4()).upper()
    info = {
        "canvas_config": {
            "width": timeline["width"], "height": timeline["height"], "ratio": "original",
        },
        "color_space": 0,
        "config": {
            "adjust_max_index": 1, "attachment_info": [], "combination_max_index": 1,
            "export_range": None, "extract_audio_last_index": 1,
            "lyrics_recognition_id": "", "lyrics_sync": True, "lyrics_taskinfo": [],
            "maintrack_adsorb": False, "material_save_mode": 0,
            "multi_language_current": "none", "multi_language_list": [],
            "multi_language_main": "none", "multi_language_mode": "none",
            "original_sound_last_index": 1, "record_audio_last_index": 1,
            "sticker_max_index": 1, "subtitle_keywords_config": None,
            "subtitle_recognition_id": "", "subtitle_sync": True,
            "subtitle_taskinfo": subtitle_tasks, "system_font_list": [], "video_mute": False,
            "zoom_info_params": None,
        },
        "cover": None, "create_time": 0, "duration": duration, "extra_info": None,
        "fps": fps, "free_render_index_mode_on": False, "group_container": None,
        "id": draft_id, "keyframe_graph_list": [],
        "keyframes": {
            "adjusts": [], "audios": [], "effects": [], "filters": [], "handwrites": [],
            "stickers": [], "texts": [], "videos": [],
        },
        "last_modified_platform": PLATFORM, "platform": PLATFORM, "materials": materials,
        "mutable_config": None, "name": name, "new_version": "110.0.0",
        "relationships": [], "render_index_track_mode_on": False, "retouch_cover": None,
        "source": "default", "static_cover_image_path": "", "time_marks": None,
        "tracks": tracks, "update_time": 0, "version": 360000,
    }
    meta = {
        "cloud_package_completed_time": "", "draft_cloud_capcut_purchase_info": "",
        "draft_cloud_last_action_download": False, "draft_cloud_materials": [],
        "draft_cloud_purchase_info": "", "draft_cloud_template_id": "",
        "draft_cloud_tutorial_info": "", "draft_cloud_videocut_purchase_info": "",
        "draft_cover": "", "draft_deeplink_url": "",
        "draft_enterprise_info": {
            "draft_enterprise_extra": "", "draft_enterprise_id": "",
            "draft_enterprise_name": "", "enterprise_material": [],
        },
        "draft_fold_path": str(folder), "draft_id": draft_id,
        "draft_is_ai_packaging_used": False, "draft_is_ai_shorts": False,
        "draft_is_ai_translate": False, "draft_is_article_video_draft": False,
        "draft_is_from_deeplink": "false", "draft_is_invisible": False,
        "draft_materials": [
            {"type": kind, "value": library if kind == 0 else []}
            for kind in (0, 1, 2, 3, 6, 7, 8)
        ],
        "draft_materials_copied_info": [], "draft_name": name, "draft_new_version": "",
        "draft_removable_storage_device": "", "draft_root_path": str(root),
        "draft_segment_extra_info": [], "draft_type": "", "tm_draft_cloud_completed": "",
        "tm_draft_cloud_modified": 0, "tm_draft_create": timestamp * 1000,
        "tm_draft_modified": timestamp * 1000, "tm_draft_removed": 0, "tm_duration": duration,
    }
    return {"info": info, "meta": meta}


def write_jianying_draft(timeline, name, folder, root):
    folder = Path(folder).resolve()
    draft = jianying_draft(timeline, name, folder, Path(root).resolve())
    write_json(folder / "draft_content.json", draft["info"])
    write_json(folder / "draft_info.json", draft["info"])
    write_json(folder / "draft_meta_info.json", draft["meta"])
    return draft
