# -*- coding: utf-8 -*-
"""tech_holds.detect() on synthetic skeletons: rail_hang, barndoor_lean,
leg_hook and the flagging / dyno relabels."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import tech_holds as th  # noqa: E402

FPS, TORSO = 30, 100.0
# COCO: 5 lsho 6 rsho 7 lel 8 rel 9 lwr 10 rwr 11 lhip 12 rhip 13 lknee 14 rknee 15 lank 16 rank


def frame(i, joints, on, holds, com):
    """joints: {index: (x, y)}; on/holds: {limb: bool/hold id} for the limbs."""
    kpts = [[0.0, 0.0, 1.0]] * 17
    for j, p in joints.items():
        kpts[j] = [float(p[0]), float(p[1]), 1.0]
    ev = {}
    for limb in ("lh", "rh", "lf", "rf"):
        st = "on" if on.get(limb) else "off"
        ev[limb] = {"status": st, "hold_id": holds.get(limb) if st == "on" else None,
                    "speed_torso_s": 0.05}
    return {"i": i, "t": i / FPS, "kpts": kpts, "com": list(com), "climbing": True,
            "contact_evidence": ev}


ROUTE = {"candidate_holds": [
    {"id": 118, "bbox": [1000, 1000, 1040, 1100], "status": "confirmed"},   # tall rail, h/w 2.5
    {"id": 63, "bbox": [1300, 700, 1340, 740], "status": "confirmed"},      # squarish
    {"id": 100, "bbox": [1300, 400, 1360, 450], "status": "confirmed"},
], "holds": []}


def rail_hang_frame(i, hip_x=1150):
    # left arm straight and lateral: wrist 90 px left of the shoulder midline
    joints = {5: (1190, 800), 6: (1110, 800), 7: (1105, 850), 9: (1060, 900),
              11: (hip_x + 10, 1000), 12: (hip_x - 10, 1000),
              13: (hip_x + 10, 1150), 15: (hip_x + 10, 1300),
              14: (hip_x - 10, 1150), 16: (hip_x - 10, 1300), 10: (1320, 720)}
    return frame(i, joints, {"lh": True, "rh": True, "lf": True, "rf": True},
                 {"lh": 118, "rh": 63, "lf": 118, "rf": 63}, (hip_x, 950))


def hook_frame(i):
    # right leg extended sideways: ankle 110 px right of the hip midline, knee straight
    joints = {5: (990, 300), 6: (1070, 300), 7: (985, 350), 9: (960, 380),
              8: (1075, 350), 10: (1100, 380),
              11: (1010, 420), 12: (1050, 420), 13: (1030, 580), 15: (1030, 700),
              14: (1120, 430), 16: (1160, 440)}
    return frame(i, joints, {"lh": True, "rh": True, "lf": True, "rf": True},
                 {"lh": 63, "rh": 63, "lf": 63, "rf": 100}, (1040, 420))


def test_rail_hang_then_barndoor_lean():
    frames = [rail_hang_frame(i) for i in range(40)]
    # release the left hand at frame 40; hips travel 60 px (0.6 torso) right within 2.5 s
    for i in range(40, 116):
        f = rail_hang_frame(i, hip_x=1150 + min(60.0, (i - 40) * 1.0))
        f["contact_evidence"]["lh"] = {"status": "off", "hold_id": None, "speed_torso_s": 1.0}
        frames.append(f)
    an = {"frames": frames, "stats": {"fps": FPS, "torso_px": TORSO}}
    out, rep = th.detect(an, {"phases": [], "events": []}, ROUTE)
    hang = [p for p in out["phases"] if p["name"] == "rail_hang"]
    assert len(hang) == 1 and hang[0]["side"] == "左手" and hang[0]["evidence"]["hold_ids"] == [118]
    assert abs(hang[0]["t1"] - 39 / FPS) < 0.05
    lean = [e for e in out["events"] if e["name"] == "barndoor_lean"]
    assert len(lean) == 1 and lean[0]["side"] == "右" and abs(lean[0]["t"] - 40 / FPS) < 0.05
    assert lean[0]["evidence"]["released"] == "lh" and lean[0]["evidence"]["other_hold_ids"] == [63]
    assert rep["relabels"] == []


def test_leg_hook_phase():
    frames = [hook_frame(i) for i in range(25)]
    an = {"frames": frames, "stats": {"fps": FPS, "torso_px": TORSO}}
    out, _ = th.detect(an, {"phases": [], "events": []}, ROUTE)
    hook = [p for p in out["phases"] if p["name"] == "leg_hook"]
    assert len(hook) == 1 and hook[0]["side"] == "右脚"
    assert hook[0]["evidence"]["hold_ids"] == [100] and hook[0]["evidence"]["lateral_torso_med"] > 1.0
    assert not [p for p in out["phases"] if p["name"] == "rail_hang"]   # 63 is not a tall rail


def test_flagging_with_planted_foot_is_relabelled():
    frames = [rail_hang_frame(i) for i in range(40)]        # rf "on" throughout
    an = {"frames": frames, "stats": {"fps": FPS, "torso_px": TORSO}}
    tech = {"phases": [{"name": "flagging", "t0": 0.2, "t1": 0.9, "side": "右", "conf": 0.9}], "events": []}
    out, rep = th.detect(an, tech, ROUTE)
    fl = [p for p in out["phases"] if p.get("orig_tech") == "flagging"]
    assert len(fl) == 1 and fl[0]["name"] == "重心转移"
    assert rep["relabels"][0]["from"] == "flagging"


def _dyno_case(feet_off_frames, hands_on, com_dx):
    frames = [rail_hang_frame(i) for i in range(40)]
    for i in range(10, 10 + feet_off_frames):
        for limb in ("lf", "rf"):
            frames[i]["contact_evidence"][limb] = {"status": "off", "hold_id": None, "speed_torso_s": 1.0}
        if not hands_on:
            frames[i]["contact_evidence"]["rh"] = {"status": "off", "hold_id": None, "speed_torso_s": 1.0}
        frames[i]["com"] = [1150 + com_dx * (i - 10) / max(1, feet_off_frames), 950]
    return {"frames": frames, "stats": {"fps": FPS, "torso_px": TORSO}}


def test_dyno_relabels_cut_loose_or_insufficient():
    tech = {"phases": [], "events": [{"name": "dyno", "t": 15 / FPS, "side": "", "conf": 1.0}]}
    out, _ = th.detect(_dyno_case(12, hands_on=True, com_dx=40.0), tech, ROUTE)
    assert out["events"][0]["name"] == "cut_loose" and out["events"][0]["orig_tech"] == "dyno"
    out, _ = th.detect(_dyno_case(12, hands_on=True, com_dx=10.0), tech, ROUTE)   # < 0.30 torso
    assert out["events"][0]["name"] == "dyno"
    out, _ = th.detect(_dyno_case(0, hands_on=True, com_dx=40.0), tech, ROUTE)    # no both-off frame
    assert out["events"][0]["name"] == "重心转移" and out["events"][0]["orig_tech"] == "dyno"
