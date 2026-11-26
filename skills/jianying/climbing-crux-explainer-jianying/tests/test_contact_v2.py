# -*- coding: utf-8 -*-
"""contact_v2.refine() on synthetic frames: ground / dwell / swing /
pass-through / track-outlier / unknown preservation."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import contact_v2 as cv  # noqa: E402

FPS, TORSO, FH = 30, 100.0, 1000.0
GY = cv.GROUND_FRAC * FH


def frame(i, lf, rf, hip, status=("on", "on", "off", "off"), hold=46, speed=0.05):
    kpts = [[0.0, 0.0, 1.0]] * 17
    kpts[11], kpts[12] = [hip[0], hip[1], 1.0], [hip[0] + 20.0, hip[1], 1.0]
    kpts[15], kpts[16] = [lf[0], lf[1], 1.0], [rf[0], rf[1], 1.0]
    ev = {limb: {"status": st, "hold_id": hold if st == "on" else None, "speed_torso_s": speed,
                 "nearest_hold_id": 46, "edge_d": 100.0}
          for limb, st in zip(("lh", "rh", "lf", "rf"), status)}
    return {"i": i, "t": i / FPS, "kpts": kpts, "com": [hip[0], hip[1]], "climbing": True,
            "contact_evidence": ev, "contacts": {}, "contacts_velocity": {}, "state": "3pt"}


def make(frames):
    return {"stats": {"fps": FPS, "torso_px": TORSO}, "meta": {"contact_model": "grip_route_v1"},
            "frames": frames}


def standing(n=20):
    return [frame(i, (300, GY + 60), (340, GY + 62), (320, 500)) for i in range(n)]


def planted(n=30):
    return [frame(i, (500 + (i % 3) - 1, 400 + (i % 2)), (700, 420), (600, 300)) for i in range(n)]


def swinging(n=30):
    return [frame(i, (500 + 40 * i, 400 + 5 * i), (700, 420), (600, 300), speed=1.5) for i in range(n)]


def test_ground_frames_become_on_ground():
    out, rep = cv.refine(make(standing()), FH)
    assert all(f["contact_evidence"][x]["status"] == "on" and f["contact_evidence"][x]["hold_id"] == "ground"
               for f in out["frames"] for x in ("lf", "rf"))
    assert rep["ground_frames"] == {"lf": 20, "rf": 20}
    assert "contact_v2" in out["meta"]["contact_model"]


def test_stationary_off_foot_gets_dwell_anchor():
    out, rep = cv.refine(make(planted()), FH)
    lf = out["frames"][15]["contact_evidence"]["lf"]
    assert lf["status"] == "on" and lf["hold_id"].startswith("inf_lf_")
    assert lf["reason"] == "dwell" and lf["on_route"] is False
    assert {a["limb"] for a in rep["inferred_anchors"]} == {"lf", "rf"}   # both feet are planted here
    assert rep["dwell_frames"]["lf"] == 30 and rep["dwell_frames"]["rf"] == 30
    assert out["meta"]["inferred_anchors"][0]["kind"] == "inferred_foot"


def test_swinging_foot_stays_off():
    out, rep = cv.refine(make(swinging()), FH)
    assert all(f["contact_evidence"]["lf"]["status"] == "off" for f in out["frames"])
    assert rep["inferred_anchors"] == [] or all(a["limb"] != "lf" for a in rep["inferred_anchors"])


def test_fast_foot_flying_past_a_hold_is_off_but_a_planted_touch_stays_on():
    frames = planted(20)
    for i in range(5, 8):                       # 3 frames "on" hold 46 at 1.5 torso/s
        frames[i]["contact_evidence"]["lf"].update(status="on", hold_id=46, speed_torso_s=1.5)
    for i in range(12, 15):                     # 3 frames "on" hold 46, nearly still
        frames[i]["contact_evidence"]["lf"].update(status="on", hold_id=46, speed_torso_s=0.1)
    out, rep = cv.refine(make(frames), FH)
    lf = [f["contact_evidence"]["lf"] for f in out["frames"]]
    assert all(lf[i]["status"] == "off" and lf[i]["reason"] == "pass_through" for i in range(5, 8))
    assert len(rep["pass_through_removed"]) == 1
    assert lf[12]["status"] == "on" and lf[12]["hold_id"] == 46


def test_track_outlier_marks_unknown_and_not_climbing():
    frames = planted(30)
    for i in range(10, 30):                     # hip teleports and never returns
        for j in (11, 12):
            frames[i]["kpts"][j] = [frames[i]["kpts"][j][0] + 2000.0, frames[i]["kpts"][j][1], 1.0]
    out, rep = cv.refine(make(frames), FH)
    assert all(out["frames"][i]["climbing"] is False and out["frames"][i]["track_outlier"] for i in range(10, 30))
    assert all(out["frames"][15]["contact_evidence"][x]["status"] == "unknown" for x in cv.CT)
    assert rep["track_outlier_frames"] == [[round(10 / FPS, 2), round(29 / FPS, 2)]]
    assert all(out["frames"][i]["climbing"] for i in range(10))


def test_unknown_is_never_turned_into_off_or_on():
    frames = standing(5)
    for f in frames:
        f["contact_evidence"]["lf"] = {"status": "unknown", "hold_id": None, "reason": "keypoint"}
    out, _ = cv.refine(make(frames), FH)
    assert all(f["contact_evidence"]["lf"]["status"] == "unknown" for f in out["frames"])
    assert all(f["contacts"]["lf"] is False for f in out["frames"])
