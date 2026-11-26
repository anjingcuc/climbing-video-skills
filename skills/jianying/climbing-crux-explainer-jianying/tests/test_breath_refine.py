# -*- coding: utf-8 -*-
"""snap_breaths + refine tests."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from build_draft import snap_breaths  # noqa: E402
from refine_tech import refine  # noqa: E402

FPS = 30


def segs():
    return [
        {"id": "main1", "src": "v01", "in": 0.0, "out": 51.5,
         "role": "main"},
        {"id": "anim1", "src": "anim", "in": 0.0, "out": 29.0,
         "role": "anim"},
        {"id": "replay1", "src": "v01", "in": 51.5, "out": 55.5,
         "role": "replay"},
        {"id": "main2", "src": "v01", "in": 55.5, "out": 100.0,
         "role": "main"},
    ]


def words():
    # word ends/starts around 50.5-52.5 and 55-57
    ws = []
    for s, e in [(50.2, 50.8), (51.0, 51.4), (52.0, 52.3), (52.4, 52.9),
                 (55.0, 55.4), (55.6, 56.0), (56.2, 56.6)]:
        ws.append((s, e))
    return ws


def test_breath_cut_out_lands_on_word_end():
    s = segs()
    adj = snap_breaths(s, {"v01": words()}, win=1.2)
    # main1.out 51.5 -> next segment is the ANIM (different src, no clamp)
    # so nearest word end in [50.3, 52.7] is 51.4 -> 51.44 (sentence ends,
    # we cut into the breath, still before the dyno at 51.9)
    m1 = s[0]
    assert abs(m1["out"] - 51.44) < 0.02
    assert adj  # an adjustment was logged


def test_replay_only_expands():
    s = segs()
    snap_breaths(s, {"v01": words()}, win=1.2)
    r = s[2]
    assert r["in"] <= 51.5 + 1e-6 and r["out"] >= 55.5 - 1e-6


def test_cut_in_lands_on_word_start():
    s = segs()
    snap_breaths(s, {"v01": words()}, win=1.2)
    m2 = s[3]
    # main2.in 55.5 -> nearest word start in [replay.out+0.1, 56.7]
    starts = [st for st, _ in words()]
    if m2["in"] != 55.5:                      # snapped
        assert any(abs(m2["in"] + 0.04 - st) < 0.01 for st in starts)
        assert m2["in"] >= s[2]["out"] + 0.09


def analysis(frames_spec, torso=100.0):
    frames = []
    for spec in frames_spec:
        f = {"i": spec["i"], "kpts": spec.get("kpts"), "climbing": True,
             "contact_evidence": spec.get("contact_evidence", {}),
             "contacts": spec.get("contacts",
                                  {"lh": True, "rh": True,
                                   "lf": True, "rf": True})}
        frames.append(f)
    return {"frames": frames, "events": [], "stats": {"fps": FPS,
                                                       "torso_px": torso}}


def kp(x, y):
    return [x, y]


def test_side_on_without_collapse_becomes_high_step():
    # shoulders stay WIDE (proj 1.5); left foot leaves at 15, lands HIGH at 20
    frames = []
    for i in range(25):
        k = [None] * 17
        k[5], k[6] = kp(0, 0), kp(150, 0)          # wide shoulders
        k[11], k[12] = kp(30, 200), kp(120, 200)
        k[13], k[14] = kp(20, 300), kp(130, 300)
        k[15] = kp(100, 320) if i < 15 else kp(10, 60)   # lands above knee
        k[16] = kp(125, 320)
        frames.append({"i": i, "kpts": k,
                       "contact_evidence": {
                           "lf": {"status": "off" if 15 <= i < 20 else "on"},
                           "rf": {"status": "on"}},
                       "contacts": {"lh": True, "rh": True,
                                    "lf": i < 15 or i >= 20,
                                    "rf": True}})
    a = analysis(frames)
    out = refine(a, [{"tech": "side_on", "t0": 0.0, "t1": 0.8,
                      "score": 1.0, "evidence": {}}])
    assert out[0]["tech"] == "high_step"
    assert out[0]["refine"]["high_step_landing"] is True


def test_dyno_without_airtime_becomes_foot_swap():
    # never both feet off; left leaves, right lands same point
    frames = []
    for i in range(30):
        k = [None] * 17
        k[15] = kp(100, 300) if i < 10 or i >= 16 else None
        k[16] = kp(96, 300) if 12 <= i < 20 else kp(150, 300)
        frames.append({"i": i, "kpts": k,
                       "contact_evidence": {
                           "lf": {"status": "off" if 10 <= i < 16 else "on"},
                           "rf": {"status": "on" if 12 <= i < 20 else "off"}},
                       "contacts": {"lh": True, "rh": True,
                                    "lf": not (10 <= i < 16),
                                    "rf": bool(12 <= i < 20)}})
    a = analysis(frames)
    out = refine(a, [{"tech": "dyno", "t0": 0.0, "t1": 1.0,
                      "score": 1.0, "evidence": {}}])
    assert out[0]["tech"] == "foot_swap"
    assert out[0]["refine"]["foot_swap_pattern"] is True
    assert out[0]["refine"]["both_feet_off_s"] < 0.2


def test_true_dyno_survives():
    frames = []
    for i in range(30):
        k = [None] * 17
        evidence = ({"lf": {"status": "off"}, "rf": {"status": "off"}}
                    if not 8 <= i < 20 else {})
        frames.append({"i": i, "kpts": k, "contact_evidence": evidence,
                       "contacts": {"lh": True, "rh": True,
                                    "lf": 8 <= i < 20, "rf": 8 <= i < 20}})
    a = analysis(frames)
    out = refine(a, [{"tech": "dyno", "t0": 0.0, "t1": 1.0,
                      "score": 1.0, "evidence": {}}])
    assert out[0]["tech"] == "dyno"
