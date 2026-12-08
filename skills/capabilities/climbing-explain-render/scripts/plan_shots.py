# -*- coding: utf-8 -*-
"""Plan one MAGI-2 camera shot per narration cue without calling paid services."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re

import jsonschema


HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
ROLE_ORDER = ("hook", "step1", "step2", "zoom", "step3", "principle")
LIMBS = ("lh", "rh", "lf", "rf")
CAMERAS = {
    "wide": {"name": "全景", "desc": "从远处正面拍摄整面攀岩墙的全景机位，能看到这条线路在墙上的位置",
             "hold_pos": [0.55, 0.40], "hold_hint": "目标岩点位于画面中部偏上"},
    "side_45": {"name": "斜侧 45°", "desc": "从攀爬者侧前方约 45 度拍摄的斜侧机位，镜头与胸口同高",
                "hold_pos": [0.62, 0.38], "hold_hint": "目标岩点位于画面中上部偏右"},
    "side_90": {"name": "正侧 90°", "desc": "与岩壁平行的正侧面机位，镜头与髋部同高，能清楚看到身体离开墙面的距离和伸展程度",
                "hold_pos": [0.66, 0.36], "hold_hint": "目标岩点位于画面右上方三分之一处"},
    "low": {"name": "低角仰拍", "desc": "从垫子高度向上拍摄的低角度仰拍机位，靠近攀爬者脚部一侧",
            "hold_pos": [0.60, 0.40], "hold_hint": "目标岩点位于画面中部偏上"},
    "close_hands": {"name": "手部特写", "desc": "靠近目标岩点的手部特写机位，焦点在抓握岩点的手，人物上半身入画",
                    "hold_pos": [0.55, 0.42], "hold_hint": "被抓住的岩点位于画面正中"},
    "close_feet": {"name": "脚部特写", "desc": "靠近脚点的脚部特写机位，焦点在踩点的脚和岩点，人物下半身入画",
                   "hold_pos": [0.55, 0.55], "hold_hint": "被踩住的脚点位于画面正中"},
}
ANGLE_BY_ROLE = {"hook": "side_45", "step1": "low", "step2": "side_90", "zoom": "close_hands",
                 "step3": "side_90", "principle": "wide"}
TECH_OVERRIDE = {
    "dyno": {"step1": "low", "step2": "side_90", "step3": "close_hands"},
    "heel_hook": {"step1": "close_feet", "step2": "side_90", "step3": "side_45"},
    "flag": {"step1": "side_90", "step2": "low", "step3": "side_45"},
    "knee": {"step1": "close_feet", "step2": "side_90", "step3": "side_45"},
}
FEET_WORDS = re.compile(r"脚|蹬|踩|勾|挂|膝|腿|脚跟|脚尖")
HAND_WORDS = re.compile(r"手|抓|扣|握|拉|捏|指|点")
JOINT_OFF = {"hips": (0.0, 0.0), "shoulders": (0.0, -0.11), "body": (0.0, 0.0),
             "lh": (-0.11, -0.13), "rh": (0.11, -0.13), "lf": (-0.07, 0.13), "rf": (0.07, 0.13)}
PERSON_CENTRE = (0.5, 0.50)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def validate(value, schema_name):
    schema = load(SKILL / "contracts" / schema_name)
    jsonschema.Draft202012Validator(schema).validate(value)


def cues_of(timed):
    if not isinstance(timed, dict) or timed.get("schema") != "climbing_narration_timed_v1":
        raise SystemExit("只接受 climbing_narration_timed_v1 口播时间轴对象")
    if timed.get("kind") != "principle" or not isinstance(timed.get("cues"), list) or not timed["cues"]:
        raise SystemExit("换机位讲解需要非空 kind=principle 的 cues")
    return timed["cues"]


def contact_changes(path, t0, t1):
    if path is None:
        return []
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    out, previous = [], None
    for row in rows:
        if row.get("kind") != "frame":
            continue
        t = float(row.get("t", 0))
        signature = tuple(((row.get(limb) or {}).get("status"), (row.get(limb) or {}).get("hold_id")) for limb in LIMBS)
        if previous is not None and signature != previous and t0 - 0.3 <= t <= t1 + 0.3:
            out.append(t)
        previous = signature
    return out


def snap(moment, changes, tolerance):
    if not changes:
        return moment
    best = min(changes, key=lambda value: abs(value - moment))
    return best if abs(best - moment) <= tolerance else moment


def pick_angle(role, tech, text, previous):
    angle = ANGLE_BY_ROLE.get(role, "side_45")
    for key, table in TECH_OVERRIDE.items():
        if key in tech and role in table:
            angle = table[role]
    if role == "zoom":
        feet, hands = len(FEET_WORDS.findall(text)), len(HAND_WORDS.findall(text))
        angle = "close_feet" if feet > hands else "close_hands"
    if angle == previous:
        angle = {"side_90": "side_45", "side_45": "side_90", "low": "side_90", "wide": "side_45",
                 "close_hands": "close_feet", "close_feet": "close_hands"}.get(angle, "side_45")
    return angle


def ref_window(moment, t0, t1, before, after, min_ref, video_dur, margin=0.5):
    lo, hi = max(0.0, t0 - margin), min(video_dur, t1 + margin)
    if hi - lo + 1e-6 < min_ref:
        raise SystemExit("难点窗口连同 ±0.5 s 借片不足最小参考时长 %.1f s" % min_ref)
    if moment is None:
        a, b = lo, hi
    else:
        a, b = max(lo, moment - before), min(hi, moment + after)
    if b - a < min_ref:
        centre = moment if moment is not None else (a + b) / 2
        a, b = max(lo, centre - min_ref / 2), min(hi, centre + min_ref / 2)
        if b - a < min_ref:
            if a <= lo + 1e-6:
                b = min(hi, a + min_ref)
            if b >= hi - 1e-6:
                a = max(lo, b - min_ref)
    return [round(a, 3), round(b, 3)]


def build_prompt(camera, action, appearance, close, tight=False):
    action = action.rstrip("。；;")
    if close:
        size = "画面主体为{}，攀爬者相应部位居中".format(camera["name"])
    elif tight:
        size = "中景，攀爬者全身居中，身体高度约占画面高度的一半，四周适度留白"
    else:
        size = "攀爬者全身位于画面中央，四周留白"
    return ("参考视频中的攀爬者动作与岩壁是唯一依据：同一位攀爬者（{}），同一面攀岩墙、同一组岩点，"
            "按参考视频里的动作与节奏重新拍摄。\n机位：{}。\n动作：{}。\n构图：竖屏 9:16，{}；{}。\n"
            "风格：写实体育纪录片摄影，室内攀岩馆自然光，清晰锐利，固定机位，无镜头抖动，无变速，无慢动作；"
            "画面中不出现任何文字、字幕、箭头、图形叠加或边框。").format(
                appearance, camera["desc"], action, size, camera["hold_hint"])


def joint_pt(name):
    dx, dy = JOINT_OFF.get(name, (0.0, 0.0))
    return [round(PERSON_CENTRE[0] + dx, 3), round(PERSON_CENTRE[1] + dy, 3)]


def com_delta(biomech, moment, span=0.4):
    frames = biomech.get("frames") or []
    values = []
    for target in (moment - span, moment + span):
        candidates = [(abs(float(frame.get("t", 0)) - target), frame["com"])
                      for frame in frames if frame.get("com")]
        values.append(min(candidates, key=lambda item: item[0])[1] if candidates else None)
    if not values[0] or not values[1]:
        return 0.0
    return float(values[0][1]) - float(values[1][1])


def overrides(items, value_name):
    result = {}
    for item in items:
        if "=" not in item:
            raise SystemExit("--%s 需要 role=%s" % (value_name, value_name))
        role, raw = item.split("=", 1)
        result[role] = raw
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crux", required=True, type=Path)
    parser.add_argument("--biomech", required=True, type=Path)
    parser.add_argument("--contacts", type=Path)
    parser.add_argument("--cues", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--principle", type=Path)
    parser.add_argument("--appearance", default="浅色上衣、深色长裤、攀岩鞋")
    parser.add_argument("--series", default="攀岩讲解")
    parser.add_argument("--crux-label", default="")
    parser.add_argument("--min-ref", type=float, default=2.0)
    parser.add_argument("--ref-before", type=float, default=2.0)
    parser.add_argument("--ref-after", type=float, default=2.5)
    parser.add_argument("--snap", type=float, default=0.12)
    parser.add_argument("--moment", action="append", default=[], help="role=t，可重复")
    parser.add_argument("--min-speed", action="append", default=[], help="role=v，可重复")
    parser.add_argument("--angle", action="append", default=[], help="role=angle，可重复")
    parser.add_argument("--tight", action="append", default=[], help="需要中景的 role，可重复")
    parser.add_argument("--dry-run", action="store_true", help="只写计划；本命令从不调用 libtv/ffmpeg")
    args = parser.parse_args(argv)

    crux, biomech = load(args.crux), load(args.biomech)
    cues = cues_of(load(args.cues))
    principle = load(args.principle) if args.principle else {}
    crux_id = str(crux.get("id") or crux.get("crux_id") or "")
    if not crux_id:
        raise SystemExit("crux 必须含 id/crux_id")
    moment_overrides = {key: float(value) for key, value in overrides(args.moment, "t").items()}
    speed_overrides = {key: float(value) for key, value in overrides(args.min_speed, "v").items()}
    angle_overrides = overrides(args.angle, "angle")
    unknown_angles = set(angle_overrides.values()) - set(CAMERAS)
    if unknown_angles:
        raise SystemExit("未知机位：" + ", ".join(sorted(unknown_angles)))

    labels = {"hook": principle.get("name_zh") or principle.get("hook", ""),
              "principle": principle.get("principle_short") or principle.get("principle", ""),
              "zoom": (principle.get("coach") or {}).get("cue") or ""}
    steps = principle.get("steps") or []
    for index, step in enumerate(steps, 1):
        labels["step%d" % index] = step.get("t") or step.get("d") or ""
    for cue in cues:
        labels.setdefault(cue["role"], cue.get("text", ""))
    labels = {key: ((value or "")[:14] if key != "principle" else (value or "")[:24]) for key, value in labels.items()}

    t0, t1 = float(crux["t0"]), float(crux["t1"])
    t_peak = float(crux.get("t_peak") or (t0 + t1) / 2)
    tech = str(crux.get("tech") or "")
    video_dur = float((biomech.get("stats") or {}).get("duration_s") or t1 + 0.5)
    step_roles = [cue["role"] for cue in cues if cue["role"] in ("step1", "step2", "zoom", "step3")]
    changes = contact_changes(args.contacts, t0, t1)
    moments = {}
    for index, role in enumerate(step_roles):
        fraction = 1.0 if len(step_roles) == 1 else index / (len(step_roles) - 1)
        moment = t0 + fraction * max(0.3, t_peak - t0)
        moments[role] = round(snap(moment, changes, args.snap * (t1 - t0)), 3)
    for index in range(1, len(step_roles)):
        role, previous = step_roles[index], step_roles[index - 1]
        if moments[role] <= moments[previous] + 0.05:
            moments[role] = round(moments[previous] + 0.08, 3)
    for role, moment in moment_overrides.items():
        if role not in moments:
            raise SystemExit("--moment 的角色不是 step/zoom：" + role)
        moments[role] = round(moment, 3)
    if any(moment < t0 or moment > t1 for moment in moments.values()) or any(
            moments[b] <= moments[a] for a, b in zip(step_roles, step_roles[1:])):
        raise SystemExit("moment 必须严格递增且落在难点窗口内")

    beats, shots, previous_angle = {}, [], None
    for index, cue in enumerate(cues):
        role, text = cue["role"], cue.get("text", "")
        if role not in ROLE_ORDER:
            raise SystemExit("换机位分支不支持口播角色：" + role)
        label = labels.get(role) or text[:14]
        angle = angle_overrides.get(role) or pick_angle(role, tech, text, previous_angle)
        if angle == previous_angle:
            raise SystemExit("相邻镜头机位重复：%s=%s；请用 --angle 改机位" % (role, angle))
        camera = CAMERAS[angle]
        moment = moments.get(role)
        reference = ref_window(moment, t0, t1, args.ref_before, args.ref_after, args.min_ref, video_dur)
        duration = float(cue.get("dur") or (float(cue["end"]) - float(cue["start"])))
        if duration <= 0 or float(cue["end"]) <= float(cue["start"]):
            raise SystemExit("cue 必须有正的实测时长：" + role)
        gen_duration = int(max(4, min(30, math.ceil(duration + 0.5))))
        if role == "hook":
            action = "攀爬者进入这条线路的难点：{}，开始做这个动作".format(label or tech)
        elif role == "principle":
            action = "攀爬者连贯完成难点动作的全过程：{}".format(label or tech)
        else:
            full = next((step.get("d") for step in steps if step.get("t") == label), "") if label else ""
            action = "攀爬者{}".format(full or label or text)
        hud = {"callouts": ([{"text": label or camera["name"], "at": camera["hold_pos"]}]
                             if role not in ("hook", "principle") else []), "arrows": []}
        if moment is not None:
            delta = com_delta(biomech, moment)
            if abs(delta) > 0.02:
                dy = -0.12 if delta > 0 else 0.08
                hud["arrows"].append({"kind": "motion", "label": "重心上行" if delta > 0 else "重心下沉",
                                      "from": joint_pt("hips"), "to": [0.5, round(0.5 + dy, 3)]})
        shots.append({"role": role, "index": index, "text": text,
                      "start": float(cue["start"]), "end": float(cue["end"]), "cue_dur": round(duration, 3),
                      "moment": moment, "angle": angle, "angle_name": camera["name"], "ref": reference,
                      "gen_dur": gen_duration,
                      "prompt": build_prompt(camera, action, args.appearance, angle.startswith("close"), role in args.tight),
                      "hud": hud})
        beat = {"focus": ["body"], "label": label or text[:12]}
        if moment is not None:
            beat.update({"moment": moment, "at": 0.6, "min_speed": speed_overrides.get(role, 0.1)})
        if role == "principle":
            beat["min_speed"] = 0.1
        beats[role] = beat
        previous_angle = angle

    beats_doc = {"schema": "climbing_explain_beats_v1", "crux_id": crux_id, "style": "gen", "timing": "flow",
                 "window": [t0, t1], "window_limits": [round(max(0.0, t0 - 1.5), 3), round(t1 + 1.5, 3)],
                 "speed": {"min": 0.2, "max": 1.0}, "tiles": "top-right", "beats": beats, "arrows": []}
    shots_doc = {"schema": "climbing_gen_angle_shots_v1", "crux_id": crux_id, "tech": tech,
                 "window": [t0, t1], "t_peak": t_peak, "appearance": args.appearance,
                 "series": args.series, "label": args.crux_label or tech, "dry_run": bool(args.dry_run),
                 "model": {"model": "MAGI-2", "modeType": "mixed2video", "ratio": "9:16", "resolution": "1080p"},
                 "person_centre": list(PERSON_CENTRE), "shots": shots}
    validate(shots_doc, "shots.schema.json")
    validate(beats_doc, "beats.schema.json")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    write_json(args.out_dir / "shots.json", shots_doc)
    write_json(args.out_dir / "beats.json", beats_doc)
    for shot in shots:
        print("%-9s %-11s ref=%-15s gen=%2ds  %s" % (
            shot["role"], shot["angle"], shot["ref"], shot["gen_dur"], shot["text"][:28]))
    print("dry-run=" + str(bool(args.dry_run)).lower() + "；未调用 libtv/ffmpeg；wrote", args.out_dir / "shots.json")


if __name__ == "__main__":
    main()
