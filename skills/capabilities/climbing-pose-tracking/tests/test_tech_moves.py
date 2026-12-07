"""tech_moves.py: the rule-based technique detectors on the biomechanics summary.

Each detector is checked on one hand-built posture that must fire it and one
that must not (the precision gates that used to false-positive on real footage).
"""
import json

import pytest

import poseio
import tech_moves as tm
from synth import FPS, KP_ORDER, TORSO, biomech_doc as _biomech_doc, biomech_frames as build_frames, \
    flight_frames as _flight_frames, person

BASE = (540, 800)


def detect(frames):
    return tm.detect(frames, FPS, TORSO)


def _names(out, kind):
    return [it["name"] for it in out[kind]]


# ---------- phases ----------

def test_side_on_detected_when_shoulders_collapse():
    edits = {i: {"lsho": (400, 680), "rsho": (420, 680)} for i in range(40)}
    assert "side_on" in _names(detect(build_frames(60, edits=edits)), "phases")


def test_side_on_not_fired_when_frontal():
    assert "side_on" not in _names(detect(build_frames(60)), "phases")     # natural wide shoulders


def test_heel_hook_when_ankle_above_knee():
    edits = {}
    for i in range(40):                       # right ankle raised above the right knee
        rk = person(540, 800, TORSO)[KP_ORDER.index("rknee")]
        edits[i] = {"rank": (rk[0] + 30, rk[1] - 0.5 * TORSO)}
    hooks = [p for p in detect(build_frames(60, edits=edits))["phases"] if p["name"] == "heel_hook"]
    assert hooks and hooks[0]["side"] == "r"


def test_heel_hook_not_fired_when_foot_below_knee():
    assert "heel_hook" not in _names(detect(build_frames(60)), "phases")


def test_cross_feet_when_ankle_order_flips():
    edits = {i: {"lank": (610, 920), "rank": (470, 920)} for i in range(30, 48)}   # 0.6 s flipped
    assert "cross_feet" in _names(detect(build_frames(80, edits=edits)), "phases")


def test_match_hands_when_wrists_together():
    edits = {i: {"lwr": (540, 788), "rwr": (548, 788)} for i in range(30)}
    assert "match_hands" in _names(detect(build_frames(60, edits=edits)), "phases")


def test_straight_arm_when_both_elbows_locked():
    frames = build_frames(60, support=("lh", "rh", "lf"))
    for f in frames:
        f["angles"] = {"lel": 168.0, "rel": 172.0, "lknee": 170.0, "rknee": 170.0}
    assert "straight_arm" in _names(detect(frames), "phases")


def test_flagging_when_free_leg_extended_sideways():
    edits = {i: {"rank": (540 + 1.4 * TORSO, 950)} for i in range(40)}   # right foot swung far out
    out = detect(build_frames(60, support=("lh", "rh", "lf"), edits=edits))
    flags = [p for p in out["phases"] if p["name"] == "flagging"]
    assert flags and flags[0]["side"] == "r"


# ---------- events ----------

def test_high_step_on_elevated_recontact():
    n = 80
    edits = {i: {"lank": (470, 800 - 0.9 * TORSO)} for i in range(42, 60)}   # well above hips/knees
    frames = build_frames(n, support=("lh", "rh", "rf"), edits=edits)
    for i in range(n):                       # left foot planted 0-29, off 30-41, replanted high at 42
        frames[i]["support"]["lf"] = (i < 30) or (i >= 42)
        frames[i]["support"]["rf"] = True
        frames[i]["n_support"] = sum(frames[i]["support"].values())
    hs = [e for e in detect(frames)["events"] if e["name"] == "high_step"]
    assert hs and hs[0]["side"] == "l"


def test_foot_swap_when_opposite_foot_takes_same_spot():
    n = 70
    frames = build_frames(n, support=("lh", "rh"))
    spot = (470, 920)
    for i in range(n):
        frames[i]["support"]["lf"] = i < 30
        frames[i]["support"]["rf"] = i >= 40
        frames[i]["n_support"] = 2 + int(frames[i]["support"]["lf"]) + int(frames[i]["support"]["rf"])
        frames[i]["kpts"][15] = list(spot)       # left ankle at the spot
        frames[i]["kpts"][16] = list(spot)       # right ankle takes the same spot
    assert "foot_swap" in _names(detect(frames), "events")


def test_rock_over_after_foothold_recontact():
    n = 70
    frames = build_frames(n, support=("lh", "rh", "rf"))
    ank_x = 480.0
    for i in range(n):
        frames[i]["kpts"][15] = [ank_x, 920]
        frames[i]["support"]["lf"] = (i < 20) or (i >= 30)
        frames[i]["n_support"] = sum(frames[i]["support"].values())
        if i < 30:
            frames[i]["com"] = [ank_x + 120, 820]                 # CoM right of the foot
        else:
            u = min(1.0, (i - 30) / 15)                           # gradual rock-over
            frames[i]["com"] = [ank_x + 120 - 110 * u, 820 - 36 * u]
    assert "rock_over" in _names(detect(frames), "events")


def test_nothing_on_ground_demo():
    out = detect(build_frames(60, climbing=False))
    assert out["phases"] == [] and out["events"] == []


# ---------- v2 library: drop_knee / lock_off / knee_bar / dyno / mantle ----------

def test_drop_knee_when_knee_twists_inside():
    edits = {i: {"rknee": (546, 860)} for i in range(40)}      # right knee pulled toward the midline
    frames = build_frames(60, edits=edits)
    for f in frames:
        f["angles"]["rknee"] = 120.0
    dk = [p for p in detect(frames)["phases"] if p["name"] == "drop_knee"]
    assert dk and dk[0]["side"] == "r"


def test_drop_knee_not_fired_neutral_stance():
    frames = build_frames(60)
    for f in frames:
        f["angles"]["rknee"] = 170.0
    assert "drop_knee" not in _names(detect(frames), "phases")


def test_lock_off_when_one_arm_bent_other_hand_moves():
    frames = build_frames(60, support=("lh", "lf", "rf"))
    for f in frames:
        f["angles"]["lel"] = 75.0            # left arm loaded and bent
        f["angles"]["rel"] = 140.0
    lo = [p for p in detect(frames)["phases"] if p["name"] == "lock_off"]
    assert lo and lo[0]["side"] == "l"


def test_knee_bar_when_free_ankle_on_opposite_knee():
    rk = person(540, 800, TORSO)[KP_ORDER.index("rknee")]
    edits = {i: {"lank": (rk[0], rk[1])} for i in range(40)}   # left ankle hooked at the right knee
    out = detect(build_frames(60, support=("lh", "rh", "rf"), edits=edits))
    kb = [p for p in out["phases"] if p["name"] == "knee_bar"]
    assert kb and kb[0]["side"] == "l"


def test_dyno_when_both_feet_leave_and_com_launches():
    out = detect(_flight_frames(1.2 * TORSO / 8.0))            # 4.5 torso/s upward
    assert "dyno" in _names(out, "events")


def test_dyno_event_carries_its_evidence():
    dyno = [e for e in detect(_flight_frames(1.2 * TORSO / 8.0))["events"] if e["name"] == "dyno"][0]
    assert dyno["t"] == pytest.approx(0.5)                      # both feet leave at frame 15
    assert dyno["air_s"] == pytest.approx(18 / FPS, abs=0.05)
    assert dyno["rise"] > 4.0                                   # torso/s


def test_a_swing_is_not_a_dyno():
    """Feet off for the same 0.6 s but the CoM only drifts up at 0.6 torso/s: the
    coach's swing-through (feet cut, one hand stays) is not a dyno."""
    out = detect(_flight_frames(0.6 * TORSO / FPS))
    assert "dyno" not in _names(out, "events")


def test_missing_pose_frames_do_not_become_a_dyno():
    """A main-track dropout leaves the CoM undefined; it must not read as a launch."""
    frames = build_frames(60, support=("lh", "rh", "lf", "rf"))
    for i in range(20, 50):                  # feet 'off' during a long pose gap
        frames[i]["support"] = {"lh": True, "rh": False, "lf": False, "rf": False}
        frames[i]["n_support"] = 1
        frames[i]["com"] = None
        frames[i]["kpts"] = None
    assert "dyno" not in _names(detect(frames), "events")


def test_a_long_flight_is_a_lower_off_not_a_dyno():
    """Feet off for several seconds with a fast CoM is the lower-off at the end
    of a roped climb (the fixture's difficulty sample shows 6.9 s and 14 s runs);
    a dyno is over in about a second."""
    frames = build_frames(180)
    for i in range(15, 120):                 # 3.5 s "flight"
        frames[i]["support"] = {"lh": False, "rh": False, "lf": False, "rf": False}
        frames[i]["n_support"] = 0
    for i in range(15, 40):                  # a quick hop at the start of it
        frames[i]["com"] = [540.0, 800.0 - 0.15 * TORSO * (i - 14)]
    assert "dyno" not in _names(detect(frames), "events")


def test_mantle_when_low_hands_extend_and_com_rises():
    k = person(540, 800, TORSO)
    frames = build_frames(60)
    sho_y = k[KP_ORDER.index("lsho")][1]
    for i in range(60):
        frames[i]["kpts"][KP_ORDER.index("lwr")][1] = sho_y + 0.3 * TORSO   # palms on a low shelf
        frames[i]["kpts"][KP_ORDER.index("rwr")][1] = sho_y + 0.3 * TORSO
        if i < 20:
            frames[i]["angles"]["lel"] = frames[i]["angles"]["rel"] = 100.0
            frames[i]["com"] = [540.0, 800.0]
        else:
            frames[i]["angles"]["lel"] = frames[i]["angles"]["rel"] = 160.0
            frames[i]["com"] = [540.0, 800.0 - 0.5 * TORSO]
    assert "mantle" in _names(detect(frames), "events")


# ---------- tightened precision gates ----------

def test_match_hands_not_fired_when_both_feet_off():
    edits = {i: {"lwr": (540, 788), "rwr": (548, 788)} for i in range(30)}
    assert "match_hands" not in _names(detect(build_frames(60, support=("lh", "rh"), edits=edits)), "phases")


def test_match_hands_not_fired_at_loose_wrist_gap():
    edits = {i: {"lwr": (540, 788), "rwr": (578, 788)} for i in range(30)}
    assert "match_hands" not in _names(detect(build_frames(60, edits=edits)), "phases")


def test_flagging_not_fired_when_other_foot_also_free():
    edits = {i: {"lank": (300.0, 860.0)} for i in range(40)}   # swung out
    frames = build_frames(60, support=("lh", "rh"), edits=edits)
    for f in frames:
        f["angles"]["lknee"] = 170.0
    assert "flagging" not in _names(detect(frames), "phases")


# ---------- the product ----------

def test_tech_writes_techniques_with_an_absolute_time_offset(tmp_path):
    import run
    n = 80
    edits = {i: {"lank": (470, 800 - 0.9 * TORSO)} for i in range(42, 60)}
    frames = build_frames(n, support=("lh", "rh", "rf"), edits=edits)
    for i in range(n):
        frames[i]["support"]["lf"] = (i < 30) or (i >= 42)
        frames[i]["n_support"] = sum(frames[i]["support"].values())
    biomech = tmp_path / "biomech.json"
    poseio.write_json(biomech, _biomech_doc(frames))
    out = tmp_path / "techniques.json"
    run.main(["tech", str(biomech), "-o", str(out), "--from-t", "0.5"])
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["schema"] == poseio.TECHNIQUES_SCHEMA and doc["from_t"] == 0.5
    assert doc["source"]["biomech"] == str(biomech) and doc["source"]["main_track_id"] == 1
    assert [e["name"] for e in doc["events"]] == ["high_step"]
    assert doc["events"][0]["t"] == pytest.approx(42 / FPS, abs=0.01)     # frame 42 on the clip's timeline
    assert set(doc["events"][0]) >= {"name", "t", "side", "conf"}
    assert json.dumps(doc) == json.dumps(doc, allow_nan=False)


def test_tech_rejects_a_start_beyond_the_clip(tmp_path):
    biomech = tmp_path / "biomech.json"
    poseio.write_json(biomech, _biomech_doc(build_frames(30)))
    with pytest.raises(poseio.ProductError, match="beyond"):
        tm.main([str(biomech), "-o", str(tmp_path / "techniques.json"), "--from-t", "9.0"])
