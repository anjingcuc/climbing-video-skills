# -*- coding: utf-8 -*-
"""gen_anim.build_data() unit tests (synthetic pose window)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from gen_anim import STAGE, build_data, cluster_holds  # noqa: E402

FPS = 30
N = 240


def synth():
    """A climber hangs on 3 contacts; between frames 90..130 the right hand
    reaches far right (com drifts away from the support centroid)."""
    frames = []
    for i in range(N):
        reach = max(0.0, min(1.0, (i - 90) / 20.0)) \
            * max(0.0, min(1.0, (130 - i) / 20.0))
        k = [[540 + 200 * reach, 600 - 60 * reach, .9] if j == 10
             else [540, 900, .9] if j in (11, 12)
             else [540, 500, .9] if j in (5, 6)
             else [540 - 150, 950, .9] if j == 15
             else [540, 950, .9] if j == 16
             else [540, 560, .9] for j in range(17)]
        com = [540 + 120 * reach, 760]
        frames.append({"i": i, "kpts": k, "com": com,
                       "contacts": {"lh": True, "rh": reach < .2,
                                    "lf": True, "rf": True},
                       "climbing": True})
    return frames


def analysis():
    return {"frames": synth(), "events": [],
            "stats": {"fps": FPS, "torso_px": 100}}


PRINCIPLE = {
    "id": "side_on", "name_zh": "侧身", "name_en": "Twist-lock",
    "principle_short": "重心收进支撑三角",
    "principle": "侧身转髋让肩线投影变窄，重心收进支撑三角，缩短重力力臂。",
    "hook": "为什么侧身能省一半力气？",
    "steps": [{"t": "转髋贴墙", "d": "踩点脚外旋，膝盖指向岩壁"},
              {"t": "重心内收", "d": "髋部转向岩壁，重心移进三角区"}],
    "citation": "《攀岩训练手册》HKCMCU 2023",
}


def test_timings_and_windows():
    data, cues, extra = build_data(analysis(), {"tech": "side_on", "t0": 3.0,
                                                "t1": 4.3},
                                   PRINCIPLE, speed=0.5, hold_s=1.4, pad=0.8)
    t = data["timings"]
    assert t["wa"] == int((3.0 - 0.8) * FPS)          # 66
    assert t["wb"] == min(N - 1, int((4.3 + 0.8) * FPS))
    # key frame lands inside the far-reach window (90..130)
    assert 90 <= t["kf"] <= 150
    assert t["dA"] > 0 and t["dB"] > 0 and t["hold"] > 0
    assert abs(t["outro"] - (t["intro"] + t["dA"] + t["hold"] + t["dB"])) <= 0.02
    # sequential layout: step1 segment == dA, step2 segment starts right
    # after it and lives inside the hold freeze
    s = data["steps"]
    assert len(s) == 2
    assert abs(s[0]["s"] - t["intro"]) <= 0.02
    assert abs(s[0]["e"] - s[0]["s"] - t["dA"]) <= 0.02
    assert abs(t["hold"] - (s[1]["e"] - s[1]["s"])) <= 0.02  # no zoom cue
    assert t["intro"] <= s[0]["s"] < s[0]["e"] <= s[1]["s"] < s[1]["e"] \
        <= t["outro"]
    # no coach.cue → no zoom overlay
    assert data["zoom"] is None
    # cues: hook + 2 steps + principle, time-ordered, inside duration,
    # pairwise non-overlapping (audio-anchored contract)
    assert len(cues) == 4
    assert all(c["end"] <= t["dur"] for c in cues)
    assert cues == sorted(cues, key=lambda c: c["start"])
    for a, b in zip(cues, cues[1:]):
        assert b["start"] >= a["end"] - 1e-9
    # hook slice sits around the peak-hold window, inside the film
    hw = extra["hook_window"]
    assert t["intro"] <= hw["in"] < hw["out"] <= t["outro"]


def test_narration_driven_timing(tmp_path):
    """Enriched cues (real TTS durations) stretch intro/outro/replay so
    every cue's audio fits its window; speed slows before it clips."""
    cues = [{"role": "hook", "text": "为什么侧身能省一半力气？",
             "dur": 2.9, "wav": "x.wav"},
            {"role": "step1", "text": "踩点脚外旋", "dur": 4.2, "wav": "x.wav"},
            {"role": "step2", "text": "重心内收", "dur": 5.1, "wav": "x.wav"},
            {"role": "principle", "text": "侧身转髋让肩线投影变窄。",
             "dur": 6.0, "wav": "x.wav"}]
    expected_text = {"hook": PRINCIPLE["hook"], "principle": PRINCIPLE["principle"],
                     "step1": PRINCIPLE["steps"][0]["d"],
                     "step2": PRINCIPLE["steps"][1]["d"]}
    for c in cues:
        c["text"] = expected_text[c["role"]]
        p = tmp_path / (c["role"] + ".wav")
        p.touch()
        c["wav"] = str(p)
    data, out_cues, _ = build_data(analysis(), {"tech": "side_on",
                                                "t0": 3.0, "t1": 4.3},
                                   PRINCIPLE, speed=0.5, hold_s=1.4,
                                   pad=0.8, cues_in=cues)
    t = data["timings"]
    assert t["intro"] >= 2.9 + 0.5            # hook audio fits the intro
    assert t["outro"] + 0.3 + 6.0 <= t["dur"]  # principle fits the outro
    steps = data["steps"]
    assert steps[1]["s"] - steps[0]["s"] >= 4.2   # step windows fit audio
    # audio never faster than requested max speed
    assert t["speed"] <= 0.5 + 1e-9
    assert all(c["end"] - c["start"] >= c.get("dur", 0) - 0.05
               for c in out_cues if c.get("role") == "hook" or
               c.get("role", "").startswith("step"))
    # audio-anchored contract: pairwise non-overlap
    for a, b in zip(out_cues, out_cues[1:]):
        assert b["start"] >= a["end"] - 1e-9


def test_zoom_sequential_layout(tmp_path):
    """zoom 特写口令排在 step2 之后、step3 之前; 全部 cue 两两无重叠;
    zoom.t0 = step2 段结束时刻, zoom.dur = zoom 音频 + GAP."""
    prin = dict(PRINCIPLE)
    prin["steps"] = PRINCIPLE["steps"] + [
        {"t": "锁定", "d": "右手锁定，肩背收紧"}]
    prin["coach"] = {"cue": "盯住右手点，肩膀别松"}
    cues = [{"role": "hook", "text": "h", "dur": 2.9, "wav": "x.wav"},
            {"role": "step1", "text": "a", "dur": 4.2, "wav": "x.wav"},
            {"role": "step2", "text": "b", "dur": 5.1, "wav": "x.wav"},
            {"role": "zoom", "text": "z", "dur": 3.4, "wav": "x.wav"},
            {"role": "step3", "text": "c", "dur": 3.8, "wav": "x.wav"},
            {"role": "principle", "text": "p", "dur": 6.0, "wav": "x.wav"}]
    expected_text = {"hook": prin["hook"], "principle": prin["principle"],
                     "step1": prin["steps"][0]["d"], "step2": prin["steps"][1]["d"],
                     "step3": prin["steps"][2]["d"], "zoom": prin["coach"]["cue"]}
    for c in cues:
        c["text"] = expected_text[c["role"]]
        p = tmp_path / (c["role"] + ".wav")
        p.touch()
        c["wav"] = str(p)
    data, out_cues, _ = build_data(
        analysis(), {"tech": "side_on", "t0": 3.0, "t1": 4.3,
                     "zoom_limb": "lh"},
        prin, speed=0.5, hold_s=1.4, pad=0.8, cues_in=cues)
    t = data["timings"]
    z = data["zoom"]
    assert z is not None
    # fixed time order: hook → step1 → step2 → zoom → step3 → principle
    roles = [c["role"] for c in sorted(out_cues, key=lambda c: c["start"])]
    assert roles == ["hook", "step1", "step2", "zoom", "step3", "principle"]
    for a, b in zip(out_cues, out_cues[1:]):
        assert b["start"] >= a["end"] - 1e-9      # pairwise non-overlap
    # every window fits its audio
    for c in out_cues:
        assert c["end"] - c["start"] >= c.get("dur", 0) - 0.05
    s = data["steps"]
    # zoom.t0 = step2 segment end; zoom.dur = zoom audio + GAP
    assert abs(z["t0"] - s[1]["e"]) <= 0.02
    assert abs(z["dur"] - (3.4 + 0.45)) <= 0.02
    # step3 segment follows the zoom segment immediately
    assert abs(s[2]["s"] - (z["t0"] + z["dur"])) <= 0.02
    # hold = step2 segment + zoom segment (zoom stays inside the freeze)
    assert abs(t["hold"] - ((s[1]["e"] - s[1]["s"]) + z["dur"])) <= 0.02
    # phase mapping: dA = step1 segment, dB = step3 segment
    assert abs(t["dA"] - (s[0]["e"] - s[0]["s"])) <= 0.02
    assert abs(t["dB"] - (s[2]["e"] - s[2]["s"])) <= 0.02
    assert 0.15 - 1e-9 <= t["speed"] <= 0.5 + 1e-9


def test_coordinates_fit_stage():
    data, _, _ = build_data(analysis(), {"tech": "side_on", "t0": 3.0,
                                         "t1": 4.3},
                            PRINCIPLE, speed=0.5, hold_s=1.4, pad=0.8)
    xs, ys = [], []
    for f in data["frames"]:
        for p in f["k"]:
            if p:
                xs.append(p[0]); ys.append(p[1])
        if f["com"]:
            xs.append(f["com"][0]); ys.append(f["com"][1])
    assert min(xs) >= STAGE[0] - 1 and max(xs) <= STAGE[2] + 1
    assert min(ys) >= STAGE[1] - 1 and max(ys) <= STAGE[3] + 1
    # moment arm in torso units exists and is 0 when <2 contacts
    assert any(f["a"] > 0 for f in data["frames"])
    assert all(f["a"] == 0 for f in data["frames"] if len(f["c"]) < 2)


def test_holds_clustering():
    holds = cluster_holds(synth(), torso_px=100)
    limbs = {h["limb"] for h in holds}
    assert "lf" in limbs and "rf" in limbs   # stable feet cluster
    assert len(holds) <= 12


def test_grip_holds_and_narration_camera_shots(tmp_path):
    prin = dict(PRINCIPLE)
    prin["steps"] = [dict(PRINCIPLE["steps"][0], focus=["lh", "hips"]),
                     dict(PRINCIPLE["steps"][1], focus="rf", zoom=1.9)]
    grips = {"holds": [{"id": 63, "x": 540, "y": 900, "r": 35,
                        "limbs": ["lf"]}]}
    cues = [{"role": "hook", "text": "h", "dur": 2.0},
            {"role": "step1", "text": "a", "dur": 3.0},
            {"role": "step2", "text": "b", "dur": 3.0},
            {"role": "principle", "text": "p", "dur": 3.0}]
    expected_text = {"hook": prin["hook"], "principle": prin["principle"],
                     "step1": prin["steps"][0]["d"],
                     "step2": prin["steps"][1]["d"]}
    for c in cues:
        c["text"] = expected_text[c["role"]]
        p = tmp_path / (c["role"] + ".wav")
        p.touch()
        c["wav"] = str(p)
    data, out_cues, meta = build_data(
        analysis(), {"tech": "side_on", "t0": 3.0, "t1": 4.3},
        prin, speed=0.5, hold_s=1.4, pad=0.8, cues_in=cues, holds_data=grips)
    assert len(data["holds"]) == 1 and data["holds"][0]["id"] == 63
    assert data["holds"][0]["r"] > 10
    assert len(data["shots"]) == 2
    assert data["shots"][0]["focus"] == ["lh", "hips"]
    assert data["shots"][1]["scale"] == 1.9
    ordered = sorted(out_cues, key=lambda c: c["start"])
    for shot in data["shots"]:
        cue = next(c for c in out_cues if c["role"] == shot["role"])
        assert abs(shot["t0"] - (cue["start"] + 0.08)) < 0.02
        assert shot["dur"] >= cue["dur"]
        nxt = next((c for c in ordered if c["start"] > cue["start"]), None)
        if nxt:
            # pull-back ends 0.15s after shot.t0+dur, before the next cue
            assert shot["t0"] + shot["dur"] + 0.15 <= nxt["start"] + 1e-9
    assert meta["shots"] == data["shots"]


def test_narration_gate_rejects_missing_wav():
    cues = [{"role": "hook", "text": "为什么侧身能省一半力气？", "dur": 2.9},
            {"role": "step1", "text": "踩点脚外旋", "dur": 4.2},
            {"role": "step2", "text": "重心内收", "dur": 5.1},
            {"role": "principle", "text": "侧身转髋让肩线投影变窄。", "dur": 6.0}]
    with pytest.raises(ValueError, match="narration delivery gate"):
        build_data(analysis(), {"tech": "side_on", "t0": 3.0, "t1": 4.3},
                   PRINCIPLE, speed=0.5, hold_s=1.4, pad=0.8, cues_in=cues)


def test_focus_without_pose_target_fails():
    prin = dict(PRINCIPLE)
    prin["steps"] = [dict(PRINCIPLE["steps"][0], focus="toe"),
                     PRINCIPLE["steps"][1]]
    with pytest.raises(ValueError, match="no valid pose target"):
        build_data(analysis(), {"tech": "side_on", "t0": 3.0, "t1": 4.3},
                   prin, speed=0.5, hold_s=1.4, pad=0.8)


DYNO = dict(PRINCIPLE, id="dyno_swing", name_zh="摆荡 Dyno", name_en="Swing dyno")


def _flow_build(tmp, tech="dyno", name_zh="摆荡 Dyno"):
    """Flow-timeline build with a real narration delivery (texts + wav files)."""
    wav = tmp / "cue.wav"
    wav.write_bytes(b"RIFF")
    texts = [("hook", PRINCIPLE["hook"], 2.0), ("step1", PRINCIPLE["steps"][0]["d"], 2.0),
             ("step2", PRINCIPLE["steps"][1]["d"], 2.0), ("principle", PRINCIPLE["principle"], 3.0)]
    cues = [{"role": r, "text": x, "dur": d, "wav": str(wav)} for r, x, d in texts]
    beats = {"timing": "flow", "window": [2.0, 5.0], "window_limits": [1.5, 5.5],
             "beats": {"hook": {}, "step1": {"moment": 3.3}, "step2": {"moment": 4.0}, "principle": {}}}
    principle = dict(DYNO, name_zh=name_zh)
    return build_data(analysis(), {"tech": tech, "t0": 3.0, "t1": 4.3}, principle, speed=0.5, hold_s=1.4, pad=0.8,
                      cues_in=cues, flow_beats=beats), beats


def test_flow_timeline_is_the_narration_anchor_table(tmp_path):
    (data, cues, extra), beats = _flow_build(tmp_path)
    t = data["timings"]
    assert t["mode"] == "flow" and t["flow_fps"] == FPS
    flow = t["flow"]
    assert len(flow) == round(t["dur"] * FPS)                 # one entry per output frame
    assert all(b >= a for a, b in zip(flow, flow[1:]))          # source time never rewinds: no replay
    # cue layout equals audio_preview: 0.30 s lead, 0.45 s gaps
    starts = [c["start"] for c in cues]
    assert starts == [0.3, 2.75, 5.2, 7.65] and abs(cues[-1]["end"] - 10.65) < 1e-9
    assert abs(t["outro"] - cues[-1]["end"]) < 1e-9 and t["title_until"] == cues[0]["end"]
    # each moment lands inside its own sentence (60 % by default, band 0.35-0.80)
    wa = t["wa"]
    for cue, moment in zip(cues[1:3], (3.3, 4.0)):
        k = min(range(len(flow)), key=lambda i: abs(flow[i] - (moment * FPS - wa)))
        at = (k / FPS - cue["start"]) / (cue["end"] - cue["start"])
        assert 0.35 - 1e-6 <= at <= 0.80 + 1e-6, (cue["role"], at)
    # the whole table stays inside the source clip
    assert wa + flow[0] >= 0 and wa + flow[-1] <= N - 1


def test_flow_orbit_turns_to_the_side_only_for_dynamic_moves(tmp_path):
    (data, cues, extra), _ = _flow_build(tmp_path)
    orbit = data["timings"]["orbit"]
    assert len(orbit) == 3 and orbit[2] == 46                         # [in, out, azimuth]
    assert orbit[0] < orbit[1] <= data["timings"]["dur"]
    # orbit opens just before the take-off anchor and closes after the latch anchor
    anchors = data["timings"]["anchors"]
    assert abs(orbit[0] - (anchors[-2]["out"] - 0.3)) < 0.01
    assert abs(orbit[1] - (anchors[-1]["out"] + 1.0)) < 0.01
    # a static technique keeps the front view with the default 34 deg
    (static, static_cues, _), _ = _flow_build(tmp_path, tech="side_on", name_zh="侧身")
    assert static["timings"]["orbit"][2] == 34
    key_cue = next(c for c in static_cues if c["role"] == "step2")      # last anchor = step2 here
    assert abs(static["timings"]["orbit"][0] - key_cue["start"]) < 0.01
    assert abs(static["timings"]["orbit"][1] - (key_cue["end"] + 0.45)) < 0.01


def test_flow_hook_slice_is_centred_on_the_last_anchor(tmp_path):
    (data, cues, extra), _ = _flow_build(tmp_path)
    key = data["timings"]["anchors"][-1]["out"]
    assert abs(extra["hook_window"]["in"] - (key - 1.4)) < 0.01
    assert abs(extra["hook_window"]["out"] - (key + 1.2)) < 0.01


def test_three_js_template_has_shared_hold_offsets_scan_and_data_driven_orbit():
    template = (Path(__file__).resolve().parent.parent / "scripts" / "anim3d_template.html").read_text(encoding="utf-8")
    assert "c.sharedOffset = Math.round(mag)" in template             # matched hands side by side
    assert "const ORBIT_AZ = ORBIT && ORBIT.length >= 3 ? ORBIT[2] : 34;" in template
    assert "window.__ANIM3D_SCAN" in template and "CLEARANCE_PAIRS" in template
    assert 'return bone ? bone.getWorldPosition(new THREE.Vector3()) : null;' in template   # no shared temp vector
    assert "upperArmM = 0.22813" in template                            # stage units -> metres via the rig
    assert "scanFps = Number(TM.fps) || 30" in template                 # FPS is not defined in the template scope
