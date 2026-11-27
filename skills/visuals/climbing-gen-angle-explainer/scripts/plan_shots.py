# -*- coding: utf-8 -*-
"""plan_shots.py — shot list for the generated-angle crux explainer (branch C).

One narration cue = one generated shot. The shot list drives two layers that
share one timeline:

  shots.json  per cue: camera angle, reference window, MAGI prompt, HUD spec
              (canvas-relative callouts/arrows) + the beats section below
  beats.json  the beats section alone — feeds climbing-pose-overlay-explainer's
              gen_explainer.py, whose retimed.mp4/data.js become the real-footage
              PiP (pixel-locked skeleton/contacts/holds)

Moments (the source instant each step narrates) are spread over the crux window
and snapped to contact changes in analysis_route, so each cue's reference clip
centres on the phase it talks about. hook/principle carry no moment (narration
sets up / wraps up); edit shots.json when the director wants another choice.

Usage:
  python plan_shots.py --crux crux_instances/<id>.json --analysis analysis_route.json \
      --cues narration_timed.json --out-dir anim/<id> --appearance "<climber look>" \
      [--series mellow] [--crux-label "<route · crux>"] [--min-ref 2.0] [--ref-before 2.0] [--ref-after 2.5]
"""
import argparse
import json
import math
import re
from pathlib import Path

ROLE_ORDER = ("hook", "step1", "step2", "zoom", "step3", "principle")
LIMBS = ("lh", "rh", "lf", "rf")

# camera library: prompt camera text + where the climber/target hold should land
# (canvas fractions) so the HUD can reserve zones before a single frame exists
CAMERAS = {
    "wide":        {"name": "全景", "desc": "从远处正面拍摄整面攀岩墙的全景机位，能看到这条线路在墙上的位置",
                    "hold_pos": [0.55, 0.40], "hold_hint": "目标岩点位于画面中部偏上"},
    "side_45":     {"name": "斜侧 45°", "desc": "从攀爬者侧前方约 45 度拍摄的斜侧机位，镜头与胸口同高",
                    "hold_pos": [0.62, 0.38], "hold_hint": "目标岩点位于画面中上部偏右"},
    "side_90":     {"name": "正侧 90°", "desc": "与岩壁平行的正侧面机位，镜头与髋部同高，能清楚看到身体离开墙面的距离和伸展程度",
                    "hold_pos": [0.66, 0.36], "hold_hint": "目标岩点位于画面右上方三分之一处"},
    "low":         {"name": "低角仰拍", "desc": "从垫子高度向上拍摄的低角度仰拍机位，靠近攀爬者脚部一侧",
                    "hold_pos": [0.60, 0.40], "hold_hint": "目标岩点位于画面中部偏上"},
    "close_hands": {"name": "手部特写", "desc": "靠近目标岩点的手部特写机位，焦点在抓握岩点的手，人物上半身入画",
                    "hold_pos": [0.55, 0.42], "hold_hint": "被抓住的岩点位于画面正中"},
    "close_feet":  {"name": "脚部特写", "desc": "靠近脚点的脚部特写机位，焦点在踩点的脚和岩点，人物下半身入画",
                    "hold_pos": [0.55, 0.55], "hold_hint": "被踩住的脚点位于画面正中"},
}
# role -> default angle; tech keywords override; zoom is chosen from the cue text
ANGLE_BY_ROLE = {"hook": "side_45", "step1": "low", "step2": "side_90", "zoom": "close_hands",
                 "step3": "side_90", "principle": "wide"}
TECH_OVERRIDE = {
    "dyno":   {"step1": "low", "step2": "side_90", "step3": "close_hands"},
    "heel_hook": {"step1": "close_feet", "step2": "side_90", "step3": "side_45"},
    "flag":   {"step1": "side_90", "step2": "low", "step3": "side_45"},
    "knee":   {"step1": "close_feet", "step2": "side_90", "step3": "side_45"},
}
FEET_WORDS = re.compile(r"脚|蹬|踩|勾|挂|膝|腿|脚跟|脚尖")
HAND_WORDS = re.compile(r"手|抓|扣|握|拉|捏|指|点")
# schematic joint offsets around the person centre (canvas fractions)
JOINT_OFF = {"hips": (0.0, 0.0), "shoulders": (0.0, -0.11), "body": (0.0, 0.0),
             "lh": (-0.11, -0.13), "rh": (0.11, -0.13), "lf": (-0.07, 0.13), "rf": (0.07, 0.13)}
PERSON_CENTRE = (0.5, 0.50)


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def cues_of(timed):
    if isinstance(timed, list):
        return timed
    for k in ("cues", "narration", "items"):
        if isinstance(timed, dict) and isinstance(timed.get(k), list):
            return timed[k]
    raise SystemExit("narration_timed.json: no cue list found")


def ordered_roles(cues):
    return [c["role"] for c in cues]


def contact_changes(analysis, t0, t1):
    """Source instants where a limb's (status, hold) changes inside the window."""
    frames = analysis.get("frames") or []
    out, prev = [], None
    for fr in frames:
        t = float(fr.get("t", 0))
        ev = fr.get("contact_evidence") or {}
        sig = tuple(((ev.get(l) or {}).get("status"), (ev.get(l) or {}).get("hold_id")) for l in LIMBS)
        if prev is not None and sig != prev and t0 - 0.3 <= t <= t1 + 0.3:
            out.append(t)
        prev = sig
    return out


def snap(m, changes, tol):
    if not changes:
        return m
    best = min(changes, key=lambda c: abs(c - m))
    return best if abs(best - m) <= tol else m


def pick_angle(role, idx, tech, text, prev_angle):
    angle = ANGLE_BY_ROLE.get(role, "side_45")
    for key, table in TECH_OVERRIDE.items():
        if key in tech and role in table:
            angle = table[role]
    if role == "zoom":
        f, h = len(FEET_WORDS.findall(text)), len(HAND_WORDS.findall(text))
        angle = "close_feet" if f > h else "close_hands"
    if angle == prev_angle:                      # every shot adds information
        alt = {"side_90": "side_45", "side_45": "side_90", "low": "side_90", "wide": "side_45",
               "close_hands": "close_feet", "close_feet": "close_hands"}
        angle = alt.get(angle, "side_45")
    return angle


def ref_window(moment, t0, t1, before, after, min_ref, video_dur, margin=0.5):
    """Reference clip around the shot's moment, kept INSIDE the crux window (+-margin).

    The clip must show the real move only: an earlier demo on the mat or the next
    move would be re-shot by the model as if it were part of this step.
    """
    lo, hi = max(0.0, t0 - margin), min(video_dur, t1 + margin)
    if moment is None:
        a, b = lo, hi
    else:
        a, b = max(lo, moment - before), min(hi, moment + after)
    if b - a < min_ref:                         # short crux: centre the minimum length on the moment
        c = moment if moment is not None else (a + b) / 2
        a, b = max(0.0, c - min_ref / 2), min(video_dur, c + min_ref / 2)
        if b - a < min_ref:                     # hit the video end: slide the window back
            a = max(0.0, b - min_ref)
    return [round(a, 2), round(b, 2)]


def build_prompt(cam, action, appearance, close, tight=False):
    action = action.rstrip("。；;")
    if close:
        size = "画面主体为{}，攀爬者相应部位居中".format(cam["name"])
    elif tight:
        # the model drifts to a wide shot when asked only for "留白"; name the medium shot
        size = "中景，攀爬者全身居中，身体高度约占画面高度的一半，四周适度留白"
    else:
        size = "攀爬者全身位于画面中央，四周留白"
    return ("参考视频中的攀爬者动作与岩壁是唯一依据：同一位攀爬者（{}），同一面攀岩墙、同一组岩点，"
            "按参考视频里的动作与节奏重新拍摄。\n机位：{}。\n动作：{}。\n构图：竖屏 9:16，{}；{}。\n"
            "风格：写实体育纪录片摄影，室内攀岩馆自然光，清晰锐利，固定机位，无镜头抖动，无变速，无慢动作；"
            "画面中不出现任何文字、字幕、箭头、图形叠加或边框。").format(appearance, cam["desc"], action, size, cam["hold_hint"])


def joint_pt(name):
    dx, dy = JOINT_OFF.get(name, (0.0, 0.0))
    return [round(PERSON_CENTRE[0] + dx, 3), round(PERSON_CENTRE[1] + dy, 3)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--crux", required=True)
    ap.add_argument("--analysis", required=True)
    ap.add_argument("--cues", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--appearance", default="米白色印花短袖T恤、黑色长裤、攀岩鞋")
    ap.add_argument("--series", default="")
    ap.add_argument("--crux-label", default="")
    ap.add_argument("--min-ref", type=float, default=2.0)
    ap.add_argument("--ref-before", type=float, default=2.0)
    ap.add_argument("--ref-after", type=float, default=2.5)
    ap.add_argument("--snap", type=float, default=0.12, help="snap tolerance as fraction of window")
    ap.add_argument("--principle", default="", help="principle.json: step titles become HUD labels / shot actions")
    ap.add_argument("--moment", action="append", default=[], help="override role=t (repeatable), e.g. step2=29.97")
    ap.add_argument("--min-speed", action="append", default=[], help="beat min_speed role=v (repeatable), e.g. step2=0.07")
    ap.add_argument("--angle", action="append", default=[], help="camera override role=angle (repeatable), e.g. step3=low")
    ap.add_argument("--tight", action="append", default=[], help="roles whose shot must stay a medium shot (repeatable)")
    a = ap.parse_args()

    crux = load(a.crux)
    analysis = load(a.analysis)
    cues = cues_of(load(a.cues))
    principle = load(a.principle) if a.principle else {}
    override_m = {kv.split("=", 1)[0]: float(kv.split("=", 1)[1]) for kv in a.moment if "=" in kv}
    override_v = {kv.split("=", 1)[0]: float(kv.split("=", 1)[1]) for kv in a.min_speed if "=" in kv}
    override_a = {kv.split("=", 1)[0]: kv.split("=", 1)[1] for kv in a.angle if "=" in kv and kv.split("=", 1)[1] in CAMERAS}
    # HUD label per cue role: the principle's short titles, else the cue text
    steps = principle.get("steps") or []
    label_of = {"hook": principle.get("name_zh") or principle.get("hook", ""),
                "principle": principle.get("principle_short") or principle.get("principle", ""),
                "zoom": (principle.get("coach") or {}).get("cue") or ""}
    for k, st in enumerate(steps, 1):
        label_of["step%d" % k] = st.get("t") or st.get("d") or ""
    for c in cues:                      # a role the principle does not name falls back to its text
        label_of.setdefault(c["role"], c.get("text", ""))
    # HUD labels: <=14 chars on step cards; the principle sentence may run longer (its card wraps)
    label_of = {k: ((v or "")[:14] if k != "principle" else (v or "")[:24]) for k, v in label_of.items()}
    t0, t1 = float(crux["t0"]), float(crux["t1"])
    t_peak = float(crux.get("t_peak") or (t0 + t1) / 2)
    tech = str(crux.get("tech") or "")
    meta = analysis.get("meta") or {}
    video_dur = float(meta.get("duration") or meta.get("video_duration") or (t1 + 10))

    # moments for the step-like cues, spread over [t0, t_peak] and snapped to contact changes
    step_roles = [c["role"] for c in cues if c["role"] in ("step1", "step2", "zoom", "step3")]
    changes = contact_changes(analysis, t0, t1)
    moments = {}
    if step_roles:
        n = len(step_roles)
        for i, r in enumerate(step_roles):
            frac = 1.0 if n == 1 else i / (n - 1)
            m = t0 + frac * max(0.3, t_peak - t0)
            moments[r] = round(snap(m, changes, a.snap * (t1 - t0)), 3)
        for i in range(1, n):                   # strictly increasing: a later cue never rewinds
            if moments[step_roles[i]] <= moments[step_roles[i - 1]] + 0.05:
                moments[step_roles[i]] = round(moments[step_roles[i - 1]] + 0.08, 3)
        for r, t in override_m.items():          # director's hand-placed anchors win
            moments[r] = round(t, 3)

    beats = {r: {} for r in ROLE_ORDER}
    arrows, shots = [], []
    prev_angle, prev_role = None, None
    for c in cues:
        role, text = c["role"], c.get("text", "")
        label = label_of.get(role) or text[:14]
        angle = pick_angle(role, len(shots), tech, text, prev_angle)
        angle = override_a.get(role, angle)
        cam = CAMERAS[angle]
        m = moments.get(role)
        ref = ref_window(m, t0, t1, a.ref_before, a.ref_after, a.min_ref, video_dur)
        dur = float(c.get("dur") or (float(c["end"]) - float(c["start"])))
        gen_dur = int(max(4, min(30, math.ceil(dur + 0.5))))
        if role == "hook":
            action = "攀爬者进入这条线路的难点：{}，开始做这个动作".format(label or tech)
        elif role == "principle":
            action = "攀爬者连贯完成难点动作的全过程：{}".format(label or tech)
        else:
            # the shot's action is the principle's full sentence for that step (zoom = the
            # step it comments on); the HUD keeps the short title
            full = next((st.get("d") for st in steps if st.get("t") == label), "") if label else ""
            if not full and role == "zoom":
                prev = [c_["role"] for c_ in cues[:len(shots)] if c_["role"].startswith("step")]
                full = next((st.get("d") for st in steps if st.get("t") == label_of.get(prev[-1] if prev else "")), "")
            action = "攀爬者{}".format(full or label or text)
        close = angle.startswith("close")
        hud = {
            "callouts": [{"text": label or cam["name"], "at": cam["hold_pos"]}] if role not in ("hook", "principle") else [],
            "arrows": [],
        }
        # schematic CoM arrow: real rise/fall from the analysis around the moment
        if m is not None:
            com_dy = com_delta(analysis, m)
            if abs(com_dy) > 0.02:
                dy = -0.12 if com_dy > 0 else 0.08
                hud["arrows"].append({"kind": "motion", "label": "重心上行" if com_dy > 0 else "重心下沉",
                                      "from": joint_pt("hips"), "to": [0.5, round(0.5 + dy, 3)]})
        shots.append({
            "role": role, "index": len(shots), "text": text, "start": float(c["start"]), "end": float(c["end"]),
            "cue_dur": round(dur, 3), "moment": m, "angle": angle, "angle_name": cam["name"],
            "ref": ref, "gen_dur": gen_dur, "prompt": build_prompt(cam, action, a.appearance, close, role in a.tight),
            "hud": hud,
        })
        b = {"focus": ["body"], "label": label or (text[:12])}
        if m is not None:
            b.update({"moment": m, "at": 0.6})
            b["min_speed"] = override_v.get(role, 0.1)
        if role == "principle":
            b["min_speed"] = 0.1
        beats[role] = b
        prev_angle, prev_role = angle, role

    beats_doc = {"crux_id": crux["crux_id"], "timing": "flow", "window": [t0, t1],
                 "window_limits": [round(max(0.0, t0 - 1.5), 2), round(t1 + 1.5, 2)],
                 "speed": {"min": 0.2, "max": 1.0}, "beats": beats, "arrows": arrows}
    shots_doc = {"schema": "climbing_gen_angle_shots_v1", "crux_id": crux["crux_id"], "tech": tech,
                 "window": [t0, t1], "t_peak": t_peak, "appearance": a.appearance,
                 "series": a.series, "label": a.crux_label or tech,
                 "model": {"model": "MAGI-2", "modeType": "mixed2video", "ratio": "9:16", "resolution": "1080p"},
                 "person_centre": list(PERSON_CENTRE), "shots": shots, "beats": beats_doc}
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "shots.json").write_text(json.dumps(shots_doc, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "beats.json").write_text(json.dumps(beats_doc, ensure_ascii=False, indent=1), encoding="utf-8")
    for s in shots:
        print("%-9s %-8s ref=%-13s gen=%2ds  %s" % (s["role"], s["angle"], s["ref"], s["gen_dur"], s["text"][:28]))
    print("wrote", out / "shots.json", "and beats.json")


def com_delta(analysis, m, span=0.4):
    """CoM vertical change (source px, +up) from m-span to m+span."""
    frames = analysis.get("frames") or []
    ys = []
    for target in (m - span, m + span):
        best = None
        for fr in frames:
            if fr.get("com"):
                d = abs(float(fr.get("t", 0)) - target)
                if best is None or d < best[0]:
                    best = (d, fr["com"])
        ys.append(best[1] if best else None)
    if not ys[0] or not ys[1]:
        return 0.0
    return float(ys[0][1]) - float(ys[1][1])


if __name__ == "__main__":
    main()
