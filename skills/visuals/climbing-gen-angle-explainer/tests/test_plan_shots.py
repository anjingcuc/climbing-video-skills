# -*- coding: utf-8 -*-
"""Pure-logic tests for plan_shots.py (no models, ffmpeg or network)."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "plan_shots.py"
spec = importlib.util.spec_from_file_location("plan_shots", SCRIPT)
ps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ps)

ROLES = ("hook", "step1", "step2", "zoom", "step3", "principle")


def write(tmp, name, obj):
    p = tmp / name
    p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return p


def analysis_frames(t0, t1, changes):
    frames, sig = [], 0
    t = t0 - 1.0
    while t <= t1 + 1.0:
        if any(abs(t - c) < 1e-6 for c in changes):
            sig += 1
        frames.append({"t": round(t, 3), "com": [100, 500 - 10 * sig],
                       "contact_evidence": {l: {"status": "on" if (sig + i) % 2 else "off", "hold_id": sig}
                                            for i, l in enumerate(ps.LIMBS)}})
        t += 0.1
    return frames


def run_plan(tmp, cues, tech="heel_hook"):
    crux = write(tmp, "crux.json", {"crux_id": "c1", "tech": tech, "t0": 10.0, "t1": 16.0, "t_peak": 14.0})
    analysis = write(tmp, "analysis.json", {"meta": {"duration": 69.0},
                                            "frames": analysis_frames(10.0, 16.0, [11.0, 12.5, 13.8])})
    cues_p = write(tmp, "timed.json", {"cues": cues})
    out = tmp / "anim"
    r = subprocess.run([sys.executable, str(SCRIPT), "--crux", str(crux), "--analysis", str(analysis),
                        "--cues", str(cues_p), "--out-dir", str(out), "--appearance", "白T恤"],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return json.loads((out / "shots.json").read_text(encoding="utf-8")), json.loads((out / "beats.json").read_text(encoding="utf-8"))


def default_cues():
    return [{"role": r, "text": "右脚挂高一点", "start": 0.3 + i, "end": 3.3 + i, "dur": 3.0, "wav": "x.wav"}
            for i, r in enumerate(ROLES)]


def test_one_shot_per_cue_with_increasing_moments(tmp_path):
    doc, beats = run_plan(tmp_path, default_cues())
    assert [s["role"] for s in doc["shots"]] == list(ROLES)
    moments = [s["moment"] for s in doc["shots"] if s["role"] in ("step1", "step2", "zoom", "step3")]
    assert moments == sorted(moments) and len(set(moments)) == 4
    assert all(10.0 <= m <= 14.0 for m in moments)
    assert doc["shots"][0]["moment"] is None and doc["shots"][-1]["moment"] is None
    assert beats["beats"]["principle"].get("moment") is None
    # moments snap onto contact changes when one is close enough
    assert any(abs(m - 11.0) < 0.11 or abs(m - 12.5) < 0.11 or abs(m - 13.8) < 0.11 for m in moments)


def test_angles_follow_tech_and_never_repeat(tmp_path):
    doc, _ = run_plan(tmp_path, default_cues(), tech="heel_hook")
    angles = [s["angle"] for s in doc["shots"]]
    assert doc["shots"][1]["angle"] == "close_feet"          # heel_hook step1 override
    assert all(a != b for a, b in zip(angles, angles[1:]))   # every shot adds information
    assert all(a in ps.CAMERAS for a in angles)


def test_zoom_angle_comes_from_cue_text(tmp_path):
    cues = default_cues()
    cues[3]["text"] = "左手扣住那个大点"
    doc, _ = run_plan(tmp_path, cues, tech="side_on")
    assert doc["shots"][3]["angle"] == "close_hands"
    cues[3]["text"] = "右脚挂到上面那个点"
    doc, _ = run_plan(tmp_path, cues, tech="side_on")
    assert doc["shots"][3]["angle"] == "close_feet"


def test_reference_windows_and_gen_duration(tmp_path):
    doc, _ = run_plan(tmp_path, default_cues())
    for s in doc["shots"]:
        a, b = s["ref"]
        assert 2.0 <= b - a <= 30.0 and a >= 0.0 and b <= 69.0
        assert 4 <= s["gen_dur"] <= 30 and s["gen_dur"] >= s["cue_dur"]
        assert s["start"] < s["end"]
    assert doc["shots"][0]["ref"] == [9.5, 16.5]            # hook: whole crux window (+-0.5 s)
    # every reference clip stays inside the crux window: no mat demo, no next move
    for s in doc["shots"]:
        a, b = s["ref"]
        assert a >= 9.5 - 1e-6 and b <= 16.5 + 1e-6


def test_prompt_locks_subject_and_forbids_overlays(tmp_path):
    doc, _ = run_plan(tmp_path, default_cues())
    for s in doc["shots"]:
        p = s["prompt"]
        assert "白T恤" in p and ps.CAMERAS[s["angle"]]["desc"] in p
        assert "不出现任何文字" in p and "9:16" in p
    assert "脚部特写" in doc["shots"][1]["prompt"] or "脚点" in doc["shots"][1]["prompt"]


def test_hud_only_on_step_cues(tmp_path):
    doc, _ = run_plan(tmp_path, default_cues())
    assert doc["shots"][0]["hud"]["callouts"] == [] and doc["shots"][-1]["hud"]["callouts"] == []
    assert all(s["hud"]["callouts"][0]["at"] == ps.CAMERAS[s["angle"]]["hold_pos"]
               for s in doc["shots"][1:-1])
