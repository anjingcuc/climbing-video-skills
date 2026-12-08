# -*- coding: utf-8 -*-
"""gen_anim.py — pose-data-driven technique explainer animation (hyperframes).

Builds a standalone schematic animation segment for one crux: the REAL
skeleton from climbing-pose-analysis replays slowly on a simplified wall,
with CoM/trail/plumb-line/support-triangle/moment-arm overlays and numbered
step cards; narration cues go to narration.json (native JianYing texts, NOT
baked). Renders via the hyperframes CLI (see SKILL.md) — nothing here
touches the source video.

Technical basis (技术报告/LLM攀岩动画教学方案评估.md): hybrid architecture —
motion truth comes from captured pose data, code only draws annotations.

Usage:
  python gen_anim.py <analysis.json> --crux crux.json \
      --principle principle.json --out-dir <proj>/anim/<id> \
      [--speed 0.45] [--hold 1.4] [--pad 0.8] [--title "侧身 · 为什么省力"]

Writes: <out-dir>/{index.html, data.js, narration.json, meta.json}
"""
import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
GSAP_LOCAL = HERE.parent / "assets" / "gsap.min.js"   # bundled, offline-safe
GSAP_CDN = "https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"
TOKENS = json.loads((HERE.parent / "assets" / "tokens.json").read_text(encoding="utf-8"))

# 1080x1920 base grid: play area between the title zone and the step zone
STAGE = (60, 310, 1020, 1400)
INTRO, OUTRO = 1.4, 2.8
CONTACT_KP = {"lh": 9, "rh": 10, "lf": 15, "rf": 16}

TECH_ZH = {"side_on": "侧身", "heel_hook": "挂脚跟", "flagging": "旗式",
           "cross_feet": "交叉脚", "match_hands": "并手", "straight_arm":
           "直臂休息", "high_step": "高脚", "foot_swap": "换脚",
           "cross_hands": "交叉手", "rock_over": "压重心", "drop_knee":
           "内扣膝", "lock_off": "锁臂", "knee_bar": "膝勾", "dyno":
           "动态跳跃", "mantle": "翻上", "重心转移": "重心转移",
           "undercling_barndoor": "反提 · 向右倒",
           "foot_hook_finish": "勾脚 · 稳定收尾"}


def fit(frames, holds):
    """Contain-fit bbox(all kpts + com + holds, +14% margin) into STAGE.
    Returns (map_fn, torso_scaled)."""
    xs, ys = [], []
    for f in frames:
        for p in (f["kpts"] or []):
            if p:
                xs.append(p[0]); ys.append(p[1])
        if f.get("com"):
            xs.append(f["com"][0]); ys.append(f["com"][1])
    for h in holds:
        xs.append(h["x"]); ys.append(h["y"])
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    mx, my = (x1 - x0) * 0.14 + 1e-6, (y1 - y0) * 0.14 + 1e-6
    x0, x1, y0, y1 = x0 - mx, x1 + mx, y0 - my, y1 + my
    sx = (STAGE[2] - STAGE[0]) / (x1 - x0)
    sy = (STAGE[3] - STAGE[1]) / (y1 - y0)
    s = min(sx, sy)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    tx = (STAGE[0] + STAGE[2]) / 2 - cx * s
    ty = (STAGE[1] + STAGE[3]) / 2 - cy * s

    def m(p):
        return [round(p[0] * s + tx, 1), round(p[1] * s + ty, 1)]
    return m, s


def cluster_holds(frames, torso_px, radius_scale=0.32):
    """Greedy-cluster per-limb contact keypoint positions -> hold points."""
    torso = torso_px
    samples = {k: [] for k in CONTACT_KP}
    for f in frames:
        c = f.get("contacts") or {}
        for limb, j in CONTACT_KP.items():
            if c.get(limb) and f["kpts"] and f["kpts"][j]:
                samples[limb].append((f["kpts"][j][0], f["kpts"][j][1]))
    holds = []
    for limb, pts in samples.items():
        clusters = []
        for p in pts:
            near = None
            for c in clusters:
                if ((p[0] - c["x"]) ** 2 + (p[1] - c["y"]) ** 2) ** 0.5 \
                        < radius_scale * torso:
                    near = c
                    break
            if near:
                near["x"] = (near["x"] * near["n"] + p[0]) / (near["n"] + 1)
                near["y"] = (near["y"] * near["n"] + p[1]) / (near["n"] + 1)
                near["n"] += 1
            else:
                clusters.append({"x": p[0], "y": p[1], "n": 1, "limb": limb})
        holds += [c for c in clusters if c["n"] >= 4]
    holds.sort(key=lambda h: -h["n"])
    return holds[:12]


def build_data(analysis, crux, principle, speed, hold_s, pad, cues_in=None,
               holds_data=None, scene_data=None, flow_beats=None):
    """Pure logic -> data dict for the template + narration cues.

    cues_in: optional list of {text, dur?, wav?} — narration manifest
    (gen_narration.py enriches texts with real TTS durations). Timing is
    AUDIO-ANCHORED: cues are laid out sequentially (hook → step1 → step2 →
    zoom → step3 → principle) with a fixed GAP so they never overlap;
    motion phases adapt to the audio windows (course-voice rule: never
    tempo-fit audio); `speed` stays the upper bound of the replay rate."""
    frames_all, stats = analysis["frames"], analysis["stats"]
    fps, torso = stats["fps"], max(stats["torso_px"], 1e-6)
    t0, t1 = crux["t0"], crux["t1"]
    wa = max(0, int((t0 - pad) * fps))
    wb = min(len(frames_all) - 1, int((t1 + pad) * fps))
    if wb - wa < int(2.0 * fps):
        wb = min(len(frames_all) - 1, wa + int(2.0 * fps))
    win = [f for f in frames_all if wa <= f["i"] <= wb]

    if holds_data:
        # GRIP is upstream ground truth for hold geometry. Keep only the local
        # neighbourhood for this shot; the full-route map remains in route.json.
        pts = [p for f in win for p in (f.get("kpts") or []) if p]
        x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
        y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
        margin = 0.45 * torso
        used_ids = {e.get("hold_id") for f in win
                    for e in (f.get("contact_evidence") or {}).values()
                    if e.get("status") == "on" and e.get("hold_id") is not None}
        holds_src = []
        for h in holds_data.get("holds", []):
            near = (x0 - margin <= h["x"] <= x1 + margin and
                    y0 - margin <= h["y"] <= y1 + margin)
            # Prefer holds actually used in this crux; near-only is the fallback
            # for legacy analysis without contact_evidence.
            if (h.get("id") in used_ids) or (not used_ids and near):
                q = dict(h)
                q["limb"] = (h.get("limb") or
                             (h.get("limbs") or ["route"])[0])
                holds_src.append(q)
        if not holds_src:
            raise ValueError("no GRIP route holds overlap the crux window")
        context_src = []
        for h in holds_data.get("candidate_holds", []):
            if h.get("id") in used_ids:
                continue
            near = (x0 - margin <= h["x"] <= x1 + margin and
                    y0 - margin <= h["y"] <= y1 + margin)
            # every other GRIP hold near the crux stays as low-opacity context
            # so the wall reads like the real gym (user 2026-11-25); touched
            # (confirmed) holds are kept first, untouched candidates follow
            if near:
                context_src.append(dict(h, limb=(h.get("limb") or
                                                (h.get("limbs") or ["route"])[0])))
        context_src.sort(key=lambda h: 0 if h.get("status") == "confirmed" else 1)
        context_src = context_src[:40]
    else:
        holds_src = cluster_holds(win, torso_px=torso)
        context_src = []
    m, fit_s = fit(win, holds_src)

    def arm_of(f):
        if not f.get("com"):
            return None
        cps = [f["kpts"][CONTACT_KP[k]] for k in CONTACT_KP
               if (f.get("contacts") or {}).get(k)
               and f["kpts"] and f["kpts"][CONTACT_KP[k]]]
        if len(cps) < 2:
            return None
        cx = sum(p[0] for p in cps[:3]) / min(3, len(cps))
        return abs(f["com"][0] - cx) / torso

    fdat = []
    for f in win:
        k = [m(p) if p else None for p in (f["kpts"] or [])]
        fdat.append({
            "i": f["i"],
            "k": k,
            "com": m(f["com"]) if f.get("com") else None,
            "c": [l for l in CONTACT_KP if (f.get("contacts") or {}).get(l)],
            "h": {l: (f.get("contact_evidence") or {})[l]["hold_id"]
                  for l in CONTACT_KP
                  if (f.get("contact_evidence") or {}).get(l, {}).get("status") == "on"
                  and (f.get("contact_evidence") or {})[l].get("hold_id") is not None},
            "a": round(arm_of(f), 3) if arm_of(f) is not None else 0.0})

    # key frame: max moment arm inside the crux (t_peak override wins)
    if crux.get("t_peak") is not None:
        kf = int(crux["t_peak"] * fps)
    else:
        lo = max(wa, int(t0 * fps)); hi = min(wb, int(t1 * fps))
        cand = [(f["a"], f["i"]) for f in fdat if lo <= f["i"] <= hi]
        kf = max(cand)[1] if cand else (wa + wb) // 2
    kf = max(wa + int(1.2 * fps), min(wb - int(0.8 * fps), kf))

    steps = [s for s in principle.get("steps", [])][:3] or [{"t": "动作要点", "d": ""}]

    def need_of(cue):
        if cue.get("dur"):
            return float(cue["dur"])
        return len(cue.get("text", "")) / 4.7 + 0.5   # ~4.7 chars/s est

    if cues_in is not None:
        by_role = {"hook": None, "steps": [None] * len(steps), "principle": None}
        for c in cues_in:
            r = c.get("role", "")
            if r == "hook":
                by_role["hook"] = c
            elif r == "principle":
                by_role["principle"] = c
            elif r.startswith("step"):
                idx = int(r[4:] or 0) - 1
                if 0 <= idx < len(steps):
                    by_role["steps"][idx] = c
        hook_need = need_of(by_role["hook"]) if by_role["hook"] else 0.0
        prin_need = need_of(by_role["principle"]) if by_role["principle"] else 0.0
        step_needs = [need_of(c) if c else 1.6 for c in by_role["steps"]]
    else:
        hook_need = (len(principle.get("hook", "")) / 4.7 + 0.5
                     if principle.get("hook") else 0.0)
        prin_need = (len(principle.get("principle", "")) / 4.7 + 0.8
                     if principle.get("principle") else 0.0)
        step_needs = [len(s.get("d", "")) / 4.7 + 0.8 for s in steps]

    # ---- Shot C 特写 target: zoom close-up on the key contact limb at kf
    # (target 只依赖 kf 帧位置; 时序在下方顺序排布中确定) ----
    coach = principle.get("coach") or {}
    zoom_txt = coach.get("cue") or ""
    zoom_cue = next((c for c in (cues_in or [])
                     if c.get("role") == "zoom"), None)
    zoom_audio = (float(zoom_cue["dur"]) if zoom_cue and zoom_cue.get("dur")
                  else (len(zoom_txt) / 4.7 if zoom_txt else 0.0))
    kfr = fdat[max(0, min(len(fdat) - 1, kf - wa))]
    zoom = None
    zl = crux.get("zoom_limb")
    if zoom_audio:
        order = [zl] if zl else ["lh", "rh", "lf", "rf"]
        for pri in order:
            kind = "hand" if pri in ("lh", "rh") else "foot"
            k = kfr["k"][CONTACT_KP[pri]] if pri in CONTACT_KP else None
            if zl and pri == zl and k:
                # override limb may be out-of-contact (e.g. wall push)
                zoom = {"t0": 0.0, "dur": 0.0, "tx": k[0], "ty": k[1],
                        "scale": 2.35, "kind": kind}
                break
            if pri in kfr["c"] and k:
                zoom = {"t0": 0.0, "dur": 0.0, "tx": k[0], "ty": k[1],
                        "scale": 2.35, "kind": kind}
                break
        if zoom is None and kfr["com"]:
            zoom = {"t0": 0.0, "dur": 0.0, "tx": kfr["com"][0],
                    "ty": kfr["com"][1], "scale": 2.2, "kind": "body"}
    if zoom is None:
        zoom_audio = 0.0

    # ---- 音频为锚的顺序排布 (audio-anchored sequential layout) ----
    # cue 顺序固定: hook → step1 → step2 → zoom → step3 → principle。
    # 每条 cue 占 [cursor, cursor+音频时长+GAP], 构造上互不重叠;
    # 动作相位反向适配音频窗口 (音频永不压缩, 动作可以更慢):
    #   intro = hook 段 (冻结起始姿态)
    #   dA (wa→kf 慢放) = step1 段
    #   hold (kf 定格+特写) = step2 段 + zoom 段 (zoom.t0 = step2 结束时刻)
    #   dB (kf→wb 慢放) = step3 段
    #   outro = principle 段
    GAP = 0.45
    LEAD = 0.30
    motion_s = (wb - wa) / fps
    n = len(steps)

    def need_k(k):
        return step_needs[k] if k < len(step_needs) else 0.0

    s1, s2, s3 = need_k(0), need_k(1), need_k(2)
    hook_start = LEAD
    intro = (hook_start + hook_need + GAP) if hook_need else INTRO
    dA = max(s1 + GAP, 0.8)                          # step1 段
    hold = ((s2 + GAP) if s2 else 0.0) + \
        ((zoom_audio + GAP) if zoom else 0.0)        # step2 段 + zoom 段
    if hold <= 0.0:
        hold = hold_s                                # 无口播时的静默定格
    dB = max(s3 + GAP, 0.8)                          # step3 段

    # 慢放倍率由音频总长反推; 上限取 min(0.6, --speed) (超出则富余计入
    # hold 定格延长), 下限放宽到 0.15 (允许更慢)
    sp = motion_s / max(dA + hold + dB, 0.1)
    cap = min(0.6, speed)
    if sp > cap:
        hold += motion_s / cap - (dA + hold + dB)
        sp = cap
    sp = max(0.15, sp)
    replay = dA + hold + dB
    outro_s = intro + replay
    dur = outro_s + ((prin_need + GAP + 0.75) if prin_need else OUTRO)

    # cue 窗口排布: cursor 累进, 任意两条 cue 不重叠
    cursor = intro
    s1_start = cursor
    cursor += dA
    s2_start = cursor
    cursor += (s2 + GAP) if s2 else 0.0
    if zoom:
        zoom["t0"] = round(cursor, 2)                # step2 结束时刻
        zoom["dur"] = round(zoom_audio + GAP, 2)     # zoom 音频+GAP
        cursor += zoom_audio + GAP
    s3_start = cursor
    prin_start = outro_s

    if n > 0:
        steps[0]["s"] = round(s1_start, 2)
        steps[0]["e"] = round(s1_start + dA, 2)
    if n > 1:
        steps[1]["s"] = round(s2_start, 2)
        steps[1]["e"] = round(s2_start + s2 + GAP, 2)
    if n > 2:
        steps[2]["s"] = round(s3_start, 2)
        steps[2]["e"] = round(s3_start + dB, 2)

    # hook slice for the opening (DIRECTION.md: crux+anim cold open)
    hook_win = {"in": round(intro + dA - 0.4, 2),
                "out": round(intro + dA + min(hold, 2.6) + 0.4, 2)}

    name_zh = principle.get("name_zh") or TECH_ZH.get(crux["tech"], crux["tech"])
    name_en = principle.get("name_en") or crux["tech"]
    src = principle.get("source") or {}
    citation = principle.get("citation") or src.get("book", "")
    scene_holds = {}
    if isinstance(scene_data, dict):
        for scene_route in scene_data.get("routes", []):
            for scene_hold in scene_route.get("holds", []):
                scene_holds[str(scene_hold.get("id"))] = scene_hold
    scene_wall = scene_data.get("wall", {}) if isinstance(scene_data, dict) else {}

    def stage_hold(h, context=False):
        center = m((h["x"], h["y"]))
        contours = []
        for outline in h.get("contours") or ([h["contour"]] if h.get("contour") else []):
            mapped = [m(point) for point in outline if len(point) >= 2]
            if len(mapped) >= 3:
                contours.append(mapped)
        scene_hold = scene_holds.get(str(h.get("id")), {})
        contact_pixel = h.get("contact_pixel")
        if contact_pixel is None and isinstance(h.get("contact_point"), list) \
                and len(h["contact_point"]) == 2:
            contact_pixel = h["contact_point"]
        contact = m(contact_pixel) if contact_pixel else center
        result = {"x": center[0], "y": center[1],
                  "r": round(max(10.0, min(48.0, h.get("r", 30) * fit_s)), 1),
                  "limb": h["limb"], "id": h.get("id"),
                  "contact": contact,
                  "contour": contours[0] if contours else None,
                  "contours": contours,
                  "outline_source": h.get("outline_source", "bbox_fallback"),
                  "context": context}
        for source_key, target_key in (
                ("type", "type"), ("type_source", "type_source"),
                ("color_hex", "color_hex"), ("depth", "depth"),
                ("radius", "world_radius"), ("world_position", "world_position"),
                ("surface_contact_point", "surface_contact_point"),
                ("surface_normal", "surface_normal"), ("source_pixel", "source_pixel")):
            if scene_hold.get(source_key) is not None:
                result[target_key] = scene_hold[source_key]
        # GRIP centre in source pixels: lets the Three.js stage fit the real
        # wall photo onto the same plane as the holds (no second projection).
        if result.get("source_pixel") is None and h.get("x") is not None:
            result["source_pixel"] = [h["x"], h["y"]]
        result["status"] = h.get("status")
        return result

    data = {
        "meta": {"name_zh": name_zh, "name_en": name_en,
                 "tech": crux["tech"],
                 "principle_short": principle.get("principle_short",
                                                  principle.get("principle", "")[:22]),
                 "citation": citation, "page": src.get("page"),
                 "route_color": (holds_data or {}).get("color", "orange"),
                 "wall_tilt_deg": scene_wall.get("tilt_deg", 0.0)},
        "stage": {"x0": STAGE[0], "y0": STAGE[1], "x1": STAGE[2], "y1": STAGE[3]},
        "tokens": TOKENS,
        "holds": [stage_hold(h) for h in holds_src],
        "context_holds": [stage_hold(h, context=True) for h in context_src],
        "frames": fdat,
        "steps": steps,
        "zoom": zoom,
        "shots": [],
        "timings": {"dur": round(dur, 2), "intro": round(intro, 2),
                    "dA": round(dA, 2), "hold": round(hold, 2),
                    "dB": round(dB, 2),
                    "outro": round(intro + replay, 2),
                    "wa": wa, "kf": kf, "wb": wb, "fps": fps,
                    "speed": round(sp, 3)},
    }

    cues = []
    if principle.get("hook"):
        cues.append({"start": round(hook_start, 2),
                     "end": round(hook_start + hook_need, 2),
                     "text": principle["hook"], "role": "hook"})
    step_span = [(s1_start, s1), (s2_start, s2), (s3_start, s3)]
    for k, s in enumerate(steps):
        if s.get("d"):
            st, nd = step_span[k]
            cue = {"start": round(st, 2),
                   "end": round(st + nd, 2),
                   "text": s["d"], "role": "step%d" % (k + 1)}
            for key in ("focus", "zoom", "focus_at"):
                if s.get(key) is not None:
                    cue[key] = s[key]
            cues.append(cue)
    if zoom_txt and zoom:
        cues.append({"start": round(zoom["t0"], 2),
                     "end": round(zoom["t0"] + zoom_audio, 2),
                     "text": zoom_txt, "role": "zoom"})
    if principle.get("principle"):
        cues.append({"start": round(prin_start, 2),
                     "end": round(prin_start + prin_need, 2),
                     "text": principle["principle"], "role": "principle"})
    # 口播时间序固定: hook → step1 → step2 → zoom → step3 → principle
    cues.sort(key=lambda c: c["start"])

    # ---- 可选：与实拍分支同一张「口播锚点分段慢放」时间表（flow_retime.py）----
    flow_table, flow_pieces, flow_report = None, [], None
    flow_tail, orbit, title_until = 1.6, None, None
    if flow_beats is not None:
        import flow_retime as fr
        if cues_in is None or any(not c.get("dur") for c in cues_in):
            raise ValueError("flow timing (--flow-beats) needs the real narration: every cue wav + dur")
        cursor = 0.30                                   # = audio_preview: 0.30 s lead, 0.45 s gaps
        dur_by_role = {c.get("role"): float(c["dur"]) for c in cues_in}
        for c in cues:
            c["start"] = round(cursor, 2)
            c["end"] = round(cursor + dur_by_role[c["role"]], 2)
            cursor = c["end"] + 0.45
        t_end = float(cues[-1]["end"])
        fcues = [{"role": c["role"], "start": c["start"], "end": c["end"]} for c in cues]
        specs, last = fr.flow_specs(fcues, flow_beats, (0.05, 1.0))   # 3D has no frame-rate floor
        window = flow_beats.get("window") or [t0, t1]
        limits = flow_beats.get("window_limits") or [max(0.0, t0 - pad), min(len(frames_all) / fps, t1 + pad)]
        flow_pieces, flow_report = fr.flow_solve(specs, last, fcues, window, limits, (0.05, 1.0))
        rows, _hud = fr.flow_frame_plan(flow_pieces, tail=flow_tail)
        flow_table = [round(r[1] * fps - wa, 4) for r in rows]       # source frame index rel. to wa
        key_cue = next((c for c in cues if c["role"] == (flow_report["anchors"][-1]["role"] if flow_report["anchors"] else "step3")), cues[-1])
        # orbit = [入, 出, 方位角°]. A dynamic move (dyno / deadpoint / swing)
        # turns to the side from just before the take-off sentence's anchor to
        # just after the latch, so the flight and the centre-of-mass arc are seen
        # in depth; other techniques keep the front view with a gentle 34°.
        _dynamic = re.search(r"dyno|deadpoint|swing|lunge|动态|摆荡|跳跃", "%s %s" % (crux["tech"], name_zh), re.I)
        if _dynamic and len(flow_report["anchors"]) >= 2:
            orbit = [round(max(0.0, float(flow_report["anchors"][-2]["out"]) - 0.3), 2),
                     round(min(t_end, float(flow_report["anchors"][-1]["out"]) + 1.0), 2), 46]
        else:
            orbit = [round(key_cue["start"], 2), round(min(t_end, key_cue["end"] + 0.45), 2), 34]
        title_until = round(float(cues[0]["end"]), 2)
        # the timeline IS the flow table: phases, step cards, hook slice follow the cues
        for s in steps:
            cue = next((c for c in cues if c["role"] in ("step1", "step2", "step3") and c["text"] == s.get("d")), None)
            if cue:
                s["s"], s["e"] = cue["start"], cue["end"]
        key_t = float(flow_report["anchors"][-1]["out"]) if flow_report["anchors"] else key_cue["start"]
        hook_win = {"in": round(max(0.0, key_t - 1.4), 2),
                    "out": round(min(t_end, key_t + 1.2), 2)}
        speeds = [p["speed"] for p in flow_pieces] or [0.0]
        data["timings"] = {"dur": round(len(flow_table) / fps, 2), "intro": 0.30,
                           "dA": 0.0, "hold": 0.0, "dB": 0.0, "outro": round(t_end, 2),
                           "wa": wa, "kf": kf, "wb": wb, "fps": fps,
                           "speed": round(sum(speeds) / len(speeds), 3), "mode": "flow",
                           "flow": flow_table, "flow_fps": fps, "title_until": title_until, "orbit": orbit,
                           "tail": flow_tail, "pieces": flow_pieces, "anchors": flow_report["anchors"],
                           "window": flow_report["window"]}
    if cues_in:   # carry synthesized audio refs through to the track builder
        by_role = {c.get("role"): c for c in cues_in}
        for c in cues:
            src_cue = by_role.get(c.get("role"))
            if src_cue:
                for k in ("wav", "dur", "focus", "zoom", "focus_at"):
                    if src_cue.get(k) is not None:
                        c[k] = src_cue[k]

    if cues_in is not None:
        # Second pass is a delivery gate, not a partial-audio fallback: every
        # expected cue must have identical text, an existing wav and real dur.
        expected_roles = {c["role"] for c in cues if c.get("text")}
        extra = set(by_role) - expected_roles
        errors = []
        for c in cues:
            if not c.get("text"):
                continue
            src_cue = by_role.get(c["role"])
            if not src_cue:
                errors.append("missing role " + c["role"])
                continue
            if src_cue.get("text") != c["text"]:
                errors.append("text mismatch " + c["role"])
            if not c.get("wav") or not Path(c["wav"]).exists():
                errors.append("missing wav " + c["role"])
            if not c.get("dur") or float(c["dur"]) <= 0:
                errors.append("invalid duration " + c["role"])
        if extra:
            errors.append("unexpected roles " + ",".join(sorted(extra)))
        if errors:
            raise ValueError("narration delivery gate: " + "; ".join(errors))

    # Narration-linked camera shots. Each cue declares the body part(s) it
    # discusses; camera timing comes from the REAL audio cue, never a separate
    # guessed timeline. tx/ty are fallback targets; the template tracks focus
    # on the current pose frame during the shot.
    focus_j = {"lh": [9], "rh": [10], "lf": [15], "rf": [16],
               "hips": [11, 12], "shoulders": [5, 6]}
    focus_label = {"lh": "左手 · 抓握细节", "rh": "右手 · 抓握细节",
                   "lf": "左脚 · 脚部细节", "rf": "右脚 · 脚部细节",
                   "hips": "髋部 · 重心路径", "com": "重心 · 力臂",
                   "shoulders": "肩髋 · 对墙关系"}

    def frame_i_at(t):
        if flow_table is not None:
            p = min(max(t, 0.0), (len(flow_table) - 1) / fps) * fps
            i = int(p)
            u = p - i
            j = min(i + 1, len(flow_table) - 1)
            return wa + int(round(flow_table[i] + (flow_table[j] - flow_table[i]) * u))
        if t < intro:
            return wa
        u = t - intro
        if u < dA:
            return wa + u * sp * fps
        u -= dA
        if u < hold:
            return kf
        u -= hold
        if u < dB:
            return kf + u * sp * fps
        return wb

    shots = []
    for c in cues:
        focus = c.get("focus")
        if not focus or c.get("role") == "zoom":
            continue
        parts = focus if isinstance(focus, list) else [focus]
        fi = (kf if c.get("focus_at") == "peak" else
              int(round(frame_i_at((c["start"] + c["end"]) / 2))))
        fr = fdat[max(0, min(len(fdat) - 1, fi - wa))]
        points = []
        for part in parts:
            if part == "com" and fr.get("com"):
                points.append(fr["com"])
            else:
                for j in focus_j.get(part, []):
                    if fr["k"][j]:
                        points.append(fr["k"][j])
        if not points:
            raise ValueError("focus cue %s has no valid pose target: %s" %
                             (c["role"], parts))
        tx = sum(p[0] for p in points) / len(points)
        ty = sum(p[1] for p in points) / len(points)
        default_zoom = 1.75 if len(points) == 1 else 1.40
        scale = max(1.15, min(2.25, float(c.get("zoom") or default_zoom)))
        label = " + ".join(focus_label.get(p, "关键姿态") for p in parts)
        shots.append({"t0": round(c["start"] + 0.08, 2),
                      "dur": round(c["end"] - c["start"] + 0.20, 2),
                      "tx": round(tx, 1), "ty": round(ty, 1),
                      "scale": round(scale, 2), "label": label,
                      "role": c["role"], "focus": parts})
    data["shots"] = shots
    meta = {"hook_window": hook_win, "cues": cues, "shots": shots}
    return data, cues, meta


def build_track(cues, total_s, out_wav):
    """Place per-cue wavs at their starts on silence -> one narration track
    (ffmpeg adelay + amix, levels untouched, padded to total duration)."""
    expected = [c for c in cues if c.get("text")]
    have = [c for c in expected if c.get("wav") and Path(c["wav"]).exists()]
    if not have:
        return None                         # first-pass timing preview only
    if len(have) != len(expected):
        raise ValueError("partial narration is not deliverable: %d/%d wavs" %
                         (len(have), len(expected)))
    inputs, labels = [], []
    for k, c in enumerate(have):
        inputs += ["-i", c["wav"]]
        ms = int(max(0.0, c["start"]) * 1000)
        labels.append("[%d:a]adelay=%d|%d[a%d]" % (k, ms, ms, k))
    mix = "".join("[a%d]" % k for k in range(len(have)))
    filt = ";".join(labels) + (";%samix=inputs=%d:normalize=0,apad,atrim="
                               "duration=%.2f[out]" %
                               (mix, len(have), total_s))
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", *inputs,
                        "-filter_complex", filt, "-map", "[out]",
                        "-ar", "22050", "-ac", "1",
                        str(out_wav)], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("narration track failed: %s" % r.stderr[-500:])
    return out_wav


def load_sprite(rig_dir):
    """sprite_rig2.py output -> two-view rigged parts + joint discs, all
    embedded as data URLs (project stays self-contained)."""
    import base64
    rd = Path(rig_dir)
    j = json.loads((rd / "rig.json").read_text(encoding="utf-8"))

    def b64(p):
        return "data:image/png;base64," + \
            base64.b64encode((rd / p).read_bytes()).decode()

    def view(folder):
        out = {}
        for name, p in j["parts"].items():
            f = "%s/%s.png" % (folder, name)
            if not (rd / f).exists():
                continue
            out[name] = {**{k: p[k] for k in
                            ("ax", "ay", "tx", "ty", "len", "w", "h")},
                         "data": b64(f)}
        return out

    def discs(folder):
        out = {}
        for name in j.get("discs", {}):
            f = "%s/%s.png" % (folder, name)
            if (rd / f).exists():
                d = j["discs"][name]
                out[name] = {**d, "data": b64(f)}
        return out

    return {"joints": j["joints"], "parts": view("parts"),
            "parts_b": view("parts_b"),
            "discs": discs("discs"), "discs_b": discs("discs_b")}


def load_analysis(path, contacts_path=None):
    """Read current biomech + contacts contracts, or a legacy analysis object."""
    analysis = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(analysis, dict) or not isinstance(analysis.get("frames"), list):
        raise ValueError("analysis/biomech must be an object with frames")
    if contacts_path is not None:
        rows = [json.loads(line) for line in Path(contacts_path).read_text(encoding="utf-8-sig").splitlines()
                if line.strip()]
        by_frame = {row.get("i"): row for row in rows if isinstance(row, dict) and row.get("kind") == "frame"}
        for frame in analysis["frames"]:
            contact = by_frame.get(frame.get("i"))
            if contact is None:
                continue
            frame["contact_evidence"] = {limb: contact.get(limb, {}) for limb in CONTACT_KP}
            frame["contacts"] = {limb: contact.get(limb, {}).get("status") == "on" for limb in CONTACT_KP}
    return analysis


def load_narration(path):
    """Return engine cues with absolute WAVs from climbing_narration_timed_v1."""
    source = Path(path).resolve()
    value = json.loads(source.read_text(encoding="utf-8-sig"))
    if isinstance(value, list):
        return value                       # legacy preview input; final is gated by run.py
    if not isinstance(value, dict) or value.get("schema") != "climbing_narration_timed_v1":
        raise ValueError("narration must be climbing_narration_timed_v1")
    cues = []
    for raw in value.get("cues", []):
        cue = dict(raw)
        wav = Path(cue.get("wav", ""))
        if wav.is_absolute():
            raise ValueError("narration_timed wav paths must be relative to the contract")
        cue["wav"] = str((source.parent / wav).resolve())
        cues.append(cue)
    return cues


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("analysis")
    ap.add_argument("--crux", required=True)
    ap.add_argument("--principle", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--speed", type=float, default=0.45,
                    help="replay rate UPPER bound; narration may slow it")
    ap.add_argument("--hold", type=float, default=1.4)
    ap.add_argument("--pad", type=float, default=0.8)
    ap.add_argument("--narration", default=None,
                    help="climbing-narration narration_timed.json (relative wav + measured dur; "
                         "legacy enriched arrays remain preview-only)")
    ap.add_argument("--holds", default=None,
                    help="climbing-grip-contact holds.json; real GRIP geometry in "
                         "source display pixels (preferred over contact guesses)")
    ap.add_argument("--contacts", default=None,
                    help="climbing-grip-contact contacts.jsonl; joined to biomech frames by i")
    ap.add_argument("--scene", default=None,
                    help="optional scene.json; adds declared wall tilt and audited hold surfaces")
    ap.add_argument("--flow-beats", default=None,
                    help="beats.json of the real-footage branch; the Three.js timeline then follows the "
                         "same narration-anchored segmented slow motion (needs --narration)")
    ap.add_argument("--sprite", default=None,
                    help="sprite_rig.py output dir (rigged character; "
                         "fallback: capsule figure)")
    ap.add_argument("--no-html", action="store_true",
                    help="write data.js/narration/meta only — for "
                         "LLM-authored bespoke scene code (3D etc.)")
    a = ap.parse_args()

    analysis = load_analysis(a.analysis, a.contacts)
    crux = json.loads(Path(a.crux).read_text(encoding="utf-8"))
    principle = json.loads(Path(a.principle).read_text(encoding="utf-8"))
    cues_in = load_narration(a.narration) if a.narration else None
    holds_data = (json.loads(Path(a.holds).read_text(encoding="utf-8"))
                  if a.holds else None)
    scene_data = (json.loads(Path(a.scene).read_text(encoding="utf-8"))
                  if a.scene else None)

    flow_beats = (json.loads(Path(a.flow_beats).read_text(encoding="utf-8"))
                  if a.flow_beats else None)
    data, cues, extra = build_data(analysis, crux, principle,
                                   a.speed, a.hold, a.pad, cues_in=cues_in,
                                   holds_data=holds_data, scene_data=scene_data, flow_beats=flow_beats)
    if a.sprite:
        data["rig"] = load_sprite(a.sprite)

    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "data.js").write_text(
        "window.__ANIM_DATA = " + json.dumps(data, ensure_ascii=False,
                                             separators=(",", ":")) + ";",
        encoding="utf-8")
    (out / "narration.json").write_text(
        json.dumps(cues, ensure_ascii=False, indent=1), encoding="utf-8")
    track = build_track(cues, data["timings"]["dur"], out / "narration_track.wav")
    meta = {"crux": crux, "principle_id": principle.get("id"),
            "duration_s": data["timings"]["dur"],
            "timings": data["timings"], "n_frames": len(data["frames"]),
            "n_holds": len(data["holds"]), "cues": cues,
            "hook_window": extra["hook_window"],
            "zoom": data.get("zoom"), "shots": data.get("shots", []),
            "holds_source": "GRIP" if holds_data else "contact-clusters",
            "narration_track": str(track) if track else None}
    (out / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.no_html:
        print("data-only project: %s (dur %.1fs, cues %d%s)"
              % (out, data["timings"]["dur"], len(cues),
                 " +VOICE" if track else ""))
        return
    html = (HERE / "anim_template.html").read_text(encoding="utf-8")
    html = html.replace("{{DURATION}}", "%.2f" % data["timings"]["dur"])
    if GSAP_LOCAL.exists():
        shutil.copyfile(GSAP_LOCAL, out / "gsap.min.js")
    else:
        html = html.replace('src="gsap.min.js"', f'src="{GSAP_CDN}"')
    (out / "index.html").write_text(html, encoding="utf-8")
    t = data["timings"]
    print("anim %s: dur %.1fs (intro %.1f + replay %.1f [dA %.1f hold %.1f "
          "dB %.1f @%.2fx] + outro %.1f) frames %d holds %d kf=%d cues %d%s"
          % (out.name, t["dur"], t["intro"], t["dA"] + t["hold"] + t["dB"],
             t["dA"], t["hold"], t["dB"], t["speed"], t["outro"],
             len(data["frames"]), len(data["holds"]), t["kf"], len(cues),
             " +VOICE" if track else ""))
    print("camera shots:", len(data.get("shots", [])),
          [(s["role"], s["focus"], s["scale"]) for s in data.get("shots", [])])
    print("hook slice: %.2f-%.2fs" % (extra["hook_window"]["in"],
                                      extra["hook_window"]["out"]))
    print("next: hf.py check / render, then mux_narration.py %s" % out)


if __name__ == "__main__":
    main()
