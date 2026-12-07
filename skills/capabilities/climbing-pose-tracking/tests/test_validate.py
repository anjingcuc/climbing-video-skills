"""validate.py: the quality gates behind `run.py check`.

Schemas and the ledger reader own the structure; these checks own what a
schema cannot say (state must follow from support, counts must agree) and the
bars a clip must clear before downstream skills may trust a product.
"""
import copy
import json
from pathlib import Path

import pytest

import poseio
import validate as va
from synth import FPS, HEIGHT, WIDTH, ledger_frames, ledger_meta, person, rope_like

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def good_biomech():
    return json.loads((FIXTURES / "biomech.good.json").read_text(encoding="utf-8"))


# ---------- ledger ----------

def ledger(spec, min_detect=0.75, **meta):
    frames = ledger_frames(spec)
    return va.validate_ledger(ledger_meta(len(frames), **meta), frames, min_detect)


def test_ledger_with_a_person_in_most_frames_passes():
    assert ledger([[(1, person(540, 800))]] * 80 + [None] * 20) == []


def test_ledger_below_the_detection_rate_fails():
    errs = ledger([[(1, person(540, 800))]] * 50 + [None] * 50, min_detect=0.75)
    assert any("detection rate" in e for e in errs)


def test_ledger_keypoints_outside_the_frame_fail():
    frames = ledger_frames([[(1, person(540, 800))]])
    frames[0]["people"][0]["kpts"][0] = [99999.0, 800.0, 0.9]
    errs = va.validate_ledger(ledger_meta(1), frames, width=WIDTH, height=HEIGHT)
    assert any("outside frame" in e for e in errs)


# ---------- subject ----------

def subject_doc(**overrides):
    doc = {"main_track_id": 3, "n_frames": 300, "fps": FPS, "coverage": 0.9, "frames_present": 270,
           "time_bounds_s": [0.5, 9.0],
           "reliable_bounds_s": None,
           "selection": {"mode": "auto", "rule": "rule", "requested_track_id": None},
           "candidates": [
               {"track_id": 3, "frames": 270, "chosen": True},
               {"track_id": 14, "frames": 30, "chosen": False}]}
    doc.update(overrides)
    return doc


def test_subject_passes():
    assert va.validate_subject(subject_doc()) == []


@pytest.mark.parametrize("overrides, fragment", [
    ({"coverage": 0.3}, "coverage"),
    ({"time_bounds_s": [9.0, 0.5]}, "time_bounds_s"),
    ({"reliable_bounds_s": [40.0, 50.0]}, "reliable_bounds_s"),
    ({"frames_present": 50}, "frames_present"),
    ({"selection": {"mode": "track_id", "rule": "r", "requested_track_id": 14}}, "requested_track_id"),
])
def test_subject_inconsistencies_fail(overrides, fragment):
    errs = va.validate_subject(subject_doc(**overrides))
    assert any(fragment in e for e in errs), errs


def test_subject_must_mark_exactly_the_main_track_as_chosen():
    two = subject_doc()
    two["candidates"][1]["chosen"] = True
    assert any("chosen" in e for e in va.validate_subject(two))
    none = subject_doc()
    none["candidates"][0]["chosen"] = False
    assert any("chosen" in e for e in va.validate_subject(none))


# ---------- biomech ----------

def broken(**frame_changes):
    doc = good_biomech()
    frame = next(f for f in doc["frames"] if f["climbing"])
    frame.update(frame_changes)
    return doc


def test_good_biomech_passes():
    assert va.validate_biomech(good_biomech()) == []


def test_state_must_follow_the_support_count():
    frame = next(f for f in good_biomech()["frames"] if f["climbing"] and f["state"] == "three_point")
    doc = good_biomech()
    target = next(f for f in doc["frames"] if f["i"] == frame["i"])
    target["state"] = "four_point"                        # three supports, claims four
    assert any("state" in e for e in va.validate_biomech(doc))


def test_support_count_must_match_the_limbs():
    frame = next(f for f in good_biomech()["frames"] if f["n_support"] > 0)
    doc = good_biomech()
    target = next(f for f in doc["frames"] if f["i"] == frame["i"])
    target["n_support"] -= 1
    assert any("n_support" in e for e in va.validate_biomech(doc))


def test_bad_angle_and_negative_margin_fail():
    assert any("angle" in e for e in va.validate_biomech(broken(angles={"lknee": 200.0})))
    assert any("support_margin" in e for e in va.validate_biomech(broken(support_margin=-0.5)))


def test_com_outside_frame_and_low_pose_rate_fail():
    doc = broken(com=[5000.0, 800.0])
    assert any("com" in e for e in va.validate_biomech(doc, width=WIDTH, height=HEIGHT))
    doc = good_biomech()
    doc["stats"]["pose_rate"] = 0.2
    assert any("pose rate" in e for e in va.validate_biomech(doc, min_pose=0.5))


def test_stats_and_events_must_agree_with_the_frames():
    doc = good_biomech()
    doc["stats"]["state_s"]["idle"] += 7.0
    assert any("state_s" in e for e in va.validate_biomech(doc))

    # frames without a pose carry no state and no state seconds: that pattern is consistent, not an error
    doc = good_biomech()
    gone = [f for f in doc["frames"] if f["state"] == "idle"][:20]
    for f in gone:
        f.update(state=None, com=None, kpts=None, state_since=None, com_speed=None, n_support=0, climbing=False,
                 support={limb: False for limb in poseio.LIMBS}, support_poly=None, com_in_support=None,
                 support_margin=None, barn_door=None, angles={}, leg_ext={"l": None, "r": None},
                 limbs={limb: {"xy": None, "speed": None} for limb in poseio.LIMBS})
    doc["stats"]["state_s"]["idle"] -= len(gone) / FPS
    assert va.validate_biomech(doc) == []

    doc = good_biomech()
    doc["stats"]["transfers"] += 1
    assert any("transfers" in e for e in va.validate_biomech(doc))

    doc = good_biomech()
    doc["events"].append({"t0": 2.0, "t1": 1.0, "dur": -1.0, "moved": [], "dx": 0, "dy": 0, "disp": 0,
                          "state_before": "three_point", "state_after": "three_point",
                          "kind": "weight_shift"})
    errs = va.validate_biomech(doc)
    assert any("t1<=t0" in e for e in errs) and any("moved" in e for e in errs) and any("kind" in e for e in errs)


def test_calibration_hint_reports_limb_speeds_and_support_rates(capsys):
    va.main(["biomech", str(FIXTURES / "biomech.good.json")])
    out = capsys.readouterr().out
    for limb in poseio.LIMBS:
        assert limb in out and "p25" in out
    assert "on-speed" in out                      # how to act on the numbers


def test_check_exit_codes_follow_the_verdict(tmp_path):
    import run
    assert run.main(["check", "biomech", str(FIXTURES / "biomech.good.json")]) == 0
    poseio.write_json(tmp_path / "bad.json", broken(state="four_point"))
    assert run.main(["check", "biomech", str(tmp_path / "bad.json")]) == 1
