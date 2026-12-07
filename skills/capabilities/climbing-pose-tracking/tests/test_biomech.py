"""biomech.py: joints and centre of mass of the main track, the support proxy,
the three-point-balance state machine, the support polygon and CoM transfers.

Pure helpers are tested on hand-checked geometry; the state machine and events
end to end on the synthetic ledger of synth.py.
"""
import json

import numpy as np
import pytest

import biomech as bm
import poseio
from synth import FPS, KP_ORDER, TORSO, person, person_xy, synth_spec, write_ledger, write_subject


def frames_from_kpts(arr, conf=0.9):
    """(N,17,2) -> per-frame kpts lists [x, y, conf] x 17."""
    arr = np.asarray(arr, dtype=float)
    return [[[float(x), float(y), conf] for x, y in row] for row in arr]


# ---------- anthropometry ----------

PAIRED = {"uarm", "farm", "hand", "thigh", "shank", "foot"}


def test_segment_masses_sum_to_one():
    total = sum(v["m"] for k, v in bm.SEGMENTS.items() if k not in PAIRED) \
        + 2 * sum(v["m"] for k, v in bm.SEGMENTS.items() if k in PAIRED)
    assert abs(total - 1.0) < 1e-9


# ---------- cleaning: what may be interpolated and what may not ----------

def test_clean_keypoints_interpolates_low_confidence_joints():
    kpts = frames_from_kpts(np.array([person_xy(540, 800), person_xy(540, 800), person_xy(540, 900)]))
    kpts[1][0] = [540.0, 800.0, 0.05]           # nose dropout in the middle frame
    P = bm.clean_keypoints(kpts, FPS)
    assert P[1, 0, 1] == pytest.approx(700.0)   # halfway between 650 and 750


def test_clean_keypoints_bridges_a_short_track_dropout():
    kpts = frames_from_kpts([person_xy(540, 800)] * 10) + [None] * 6 \
        + frames_from_kpts([person_xy(540, 800)] * 10)
    P = bm.clean_keypoints(kpts, FPS, max_gap_s=0.5)
    assert np.isfinite(P).all()                 # 6 frames = 0.2 s: bridged


def test_clean_keypoints_does_not_bridge_a_long_dropout():
    kpts = frames_from_kpts([person_xy(540, 800)] * 10) + [None] * 30 \
        + frames_from_kpts([person_xy(540, 800)] * 10)
    P = bm.clean_keypoints(kpts, FPS, max_gap_s=0.5)
    assert np.isfinite(P[:10]).all() and np.isfinite(P[40:]).all()
    assert np.isnan(P[10:40]).all()             # 1 s without the climber is not a pose


def test_clean_keypoints_never_extrapolates_beyond_the_detections():
    kpts = [None] * 20 + frames_from_kpts([person_xy(540, 800)] * 10) + [None] * 20
    P = bm.clean_keypoints(kpts, FPS, max_gap_s=0.5)
    assert np.isnan(P[:20]).all() and np.isnan(P[30:]).all()
    assert np.isfinite(P[20:30]).all()


def test_never_confident_joint_stays_missing_after_smoothing():
    kpts = frames_from_kpts([person_xy(540, 800) for _ in range(12)])
    for k in kpts:                              # left ear never localised
        k[3] = [0.0, 0.0, 0.0]
    S = bm.smooth(bm.clean_keypoints(kpts, FPS))
    assert np.isnan(S[:, 3]).all()              # it is not parked at the origin either
    assert np.isfinite(S[:, 0]).all()


# ---------- angles, scale, extension ----------

def test_angle_at_cardinals():
    b = np.array([0.0, 0.0])
    right, up, left = np.array([1.0, 0.0]), np.array([0.0, 1.0]), np.array([-1.0, 0.0])
    assert bm.angle_at(right, b, up) == pytest.approx(90.0)
    assert bm.angle_at(right, b, left) == pytest.approx(180.0)
    assert bm.angle_at(right, b, right) == pytest.approx(0.0)


def test_body_scale_known_torso():
    P = np.array([person_xy(540, 800, torso=120.0)])
    torso, _, _ = bm.body_scale(P)
    assert torso == pytest.approx(120.0)


def _leg_frame(ankle):
    """One frame in torso units: straight leg down from the hip, ankle moved to `ankle`."""
    k = person_xy(0.0, 0.0, torso=1.0)
    k[KP_ORDER.index("lhip")], k[KP_ORDER.index("lknee")] = (0.0, 0.0), (0.0, 0.5)
    k[KP_ORDER.index("lank")] = ankle
    k[KP_ORDER.index("rhip")], k[KP_ORDER.index("rknee")] = (0.0, 0.0), (0.0, 0.5)
    k[KP_ORDER.index("rank")] = ankle
    return k


def test_leg_extension_is_one_for_a_straight_leg_and_shorter_when_bent():
    straight = _leg_frame((0.0, 1.0))           # thigh 0.5 + shank 0.5 = hip-ankle 1.0
    bent = _leg_frame((0.5, 0.5))               # right triangle: hypotenuse sqrt(0.5)
    ext, leg_len = bm.leg_extension(np.array([straight, straight, bent]))
    assert leg_len["l"] == pytest.approx(1.0)
    assert ext["l"][0] == pytest.approx(1.0)
    assert ext["l"][2] == pytest.approx(np.hypot(0.5, 0.5))


# ---------- centre of mass ----------

def test_com_symmetric_pose_lies_on_axis():
    P = np.array([person_xy(540, 800)])
    com = bm.compute_com(P)
    assert com[0, 0] == pytest.approx(540.0, abs=1.0)


def test_com_within_body_span():
    P = np.array([person_xy(540, 800)])
    com = bm.compute_com(P)
    ys = P[0, :, 1]
    assert ys.min() - 1 <= com[0, 1] <= ys.max() + 1


def test_com_shifts_with_arms_up():
    base = np.array([person_xy(540, 800)])
    raised = base.copy()
    raised[0][KP_ORDER.index("lwr")] = [540 - 66, 800 - 145]     # arms overhead
    raised[0][KP_ORDER.index("rwr")] = [540 + 66, 800 - 145]
    assert bm.compute_com(raised)[0, 1] < bm.compute_com(base)[0, 1]   # up in image coords


def test_com_ignores_missing_segments_instead_of_parking_them_at_the_origin():
    full = np.array([person_xy(540, 800)])
    no_left_foot = full.copy()
    no_left_foot[0][KP_ORDER.index("lank")] = np.nan
    com = bm.compute_com(no_left_foot)
    assert np.isfinite(com[0]).all()
    assert com[0, 0] > 540.0                     # the left foot's mass is simply not counted


def test_com_is_undefined_without_a_trunk():
    no_hips = np.array([person_xy(540, 800)])
    no_hips[0][KP_ORDER.index("lhip")] = np.nan
    no_hips[0][KP_ORDER.index("rhip")] = np.nan
    no_shoulders = np.array([person_xy(540, 800)])
    no_shoulders[0][KP_ORDER.index("lsho")] = np.nan
    no_shoulders[0][KP_ORDER.index("rsho")] = np.nan
    assert np.isnan(bm.compute_com(no_hips)).all()
    assert np.isnan(bm.compute_com(no_shoulders)).all()


# ---------- support proxy ----------

def _wrist_series(positions, torso=120.0):
    """(N,17,2) with only the right wrist animated."""
    arr = np.array([person_xy(540, 800, torso) for _ in positions])
    for i, (wx, wy) in enumerate(positions):
        arr[i][KP_ORDER.index("rwr")] = [wx, wy]
    return arr


def test_support_latches_on_a_stationary_wrist():
    positions = [(606, 788) for _ in range(60)]
    support, _ = bm.detect_support(_wrist_series(positions), 120.0, FPS)
    assert support["rh"].sum() >= 55


def test_support_never_latches_on_a_moving_wrist():
    positions = [(606 + 8 * i, 788) for i in range(60)]        # 2 torso/s
    support, _ = bm.detect_support(_wrist_series(positions), 120.0, FPS)
    assert support["rh"].sum() == 0


def test_support_holds_through_a_slow_drift():
    # calibrated on the fixture clips: a hand or foot resting on a hold still
    # sways at up to ~0.2 torso/s; that is a limb in contact, not a moving one
    positions = [(606 + 0.6 * i, 788) for i in range(60)]       # 18 px/s = 0.15 torso/s
    support, _ = bm.detect_support(_wrist_series(positions), 120.0, FPS)
    assert support["rh"].sum() >= 55


def test_support_does_not_latch_on_a_limb_sliding_at_half_a_torso_per_second():
    positions = [(606 + 2 * i, 788) for i in range(60)]        # 60 px/s = 0.5 torso/s
    support, _ = bm.detect_support(_wrist_series(positions), 120.0, FPS)
    assert support["rh"].sum() == 0


def test_a_released_limb_needs_to_swing_faster_than_one_torso_per_second():
    positions = [(606, 788) for _ in range(40)] + [(606 + 1.2 * i, 788) for i in range(1, 31)]   # 0.3 torso/s
    support, _ = bm.detect_support(_wrist_series(positions), 120.0, FPS)
    assert not support["rh"][2] and support["rh"][4]            # latches after on_frames slow frames
    assert support["rh"][5:40].all() and support["rh"][69]      # 0.3 torso/s is below the release speed: still on


def test_support_hysteresis_survives_a_single_frame_spike():
    positions = [(606, 788) for _ in range(60)]
    positions[30] = (646, 788)                                  # one-frame jitter
    support, _ = bm.detect_support(_wrist_series(positions), 120.0, FPS)
    assert support["rh"][35]


def test_never_detected_limb_is_never_in_support():
    arr = np.array([person_xy(540, 800) for _ in range(60)])
    arr[:, KP_ORDER.index("rank")] = np.nan
    support, speed = bm.detect_support(arr, 120.0, FPS)
    assert not support["rf"].any() and np.isnan(speed["rf"]).all()


# ---------- geometry ----------

def test_point_in_tri_inside_and_outside():
    tri = (np.array([0.0, 0.0]), np.array([10.0, 0.0]), np.array([0.0, 10.0]))
    inside, m_in = bm.point_in_tri(np.array([2.0, 2.0]), *tri)
    outside, m_out = bm.point_in_tri(np.array([8.0, 8.0]), *tri)
    assert inside and not outside
    assert m_in == pytest.approx(2.0, abs=0.01)
    assert m_out == pytest.approx(4.24, abs=0.05)     # distance to the hypotenuse x+y=10


def test_dist_point_seg():
    a, b = np.array([0.0, 0.0]), np.array([10.0, 0.0])
    assert bm.dist_point_seg(np.array([5.0, 3.0]), a, b) == pytest.approx(3.0)
    assert bm.dist_point_seg(np.array([15.0, 4.0]), a, b) == pytest.approx(np.hypot(5, 4))


def test_support_hull_is_the_convex_hull_of_the_supporting_limbs():
    corners = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    hull = bm.support_hull(corners + [(5.0, 5.0), (0.0, 5.0)])    # interior and edge points drop out
    assert sorted(tuple(p) for p in hull) == sorted(corners)
    inside, margin = bm.point_in_poly(np.array([5.0, 4.0]), np.array(hull))
    assert inside and margin == pytest.approx(4.0)


def test_degenerate_hull_collapses_to_a_segment():
    assert bm.support_hull([(0.0, 0.0), (5.0, 5.0), (10.0, 10.0)]) == [[0.0, 0.0], [10.0, 10.0]]


def test_transfer_kind_names_the_three_point_chain():
    assert bm.transfer_kind("three_point", "three_point") == "three_point_transfer"
    assert bm.transfer_kind("four_point", "four_point") == "weight_shift"
    assert bm.transfer_kind(None, "three_point") == "weight_shift"
    assert bm.transfer_kind("three_point", "no_support") == "weight_shift"


# ---------- end to end on the synthetic ledger ----------

def _run(synth_ledger, tmp_path, **kw):
    ledger, subject = synth_ledger
    out = tmp_path / "biomech.json"
    bm.analyze(str(ledger), str(subject), str(out), **kw)
    return json.loads(out.read_text(encoding="utf-8"))


def test_analyze_synthetic_is_internally_consistent(synth_ledger, tmp_path):
    d = _run(synth_ledger, tmp_path)
    assert d["schema"] == poseio.BIOMECH_SCHEMA
    assert d["source"]["main_track_id"] == 1 and d["n_frames"] == 150 and d["fps"] == FPS
    assert d["stats"]["torso_px"] == pytest.approx(120.0, abs=1.0)
    for f in d["frames"]:
        assert f["n_support"] == sum(f["support"].values())
        assert f["state"] is None or f["state"] in poseio.STATES
        assert (f["com"] is None) == (f["state"] is None)
        assert (f["support_poly"] is None) or len(f["support_poly"]) >= 2
        assert json.dumps(f) == json.dumps(f, allow_nan=False)   # no NaN leaks into the file


def test_analyze_ground_person_is_idle(tmp_path):
    ledger = write_ledger(tmp_path / "pose.jsonl", [person(540, 1500) for _ in range(60)])
    subject = write_subject(tmp_path / "subject.json", 1, None, 60)
    d = _run((ledger, subject), tmp_path)
    assert all(f["state"] == "idle" for f in d["frames"])
    assert d["stats"]["climbing_s"] == 0.0 and d["events"] == []


def test_analyze_detects_a_right_hand_transfer(synth_ledger, tmp_path):
    d = _run(synth_ledger, tmp_path)
    assert d["stats"]["state_s"]["three_point"] > 0
    moves = [e for e in d["events"] if "rh" in e["moved"] and e["t0"] > 1.5]    # skip the stand->wall jump
    assert moves, f"no transfer attributed to rh: {d['events']}"
    e = moves[0]
    assert e["disp"] > 0.20 and e["t1"] > e["t0"] and e["dur"] > 0
    assert 60 / FPS - 1 <= e["t0"] <= 80 / FPS + 1          # around the move (2.0-3.7 s)
    assert e["kind"] == bm.transfer_kind(e["state_before"], e["state_after"])
    assert e["state_before"] in poseio.STATES and e["state_after"] in poseio.STATES


def _hanging_on(dw=60.0, dy=156.0, cy=800.0):
    """A climbing pose: both hands on holds above the head, feet planted."""
    k = person(540, cy)
    k[KP_ORDER.index("lwr")] = [540.0 - dw, cy - dy, 0.9]
    k[KP_ORDER.index("rwr")] = [540.0 + dw, cy - dy, 0.9]
    return k


def test_four_point_support_polygon_is_the_convex_hull(tmp_path):
    spec = [person(540, 1500) for _ in range(30)] + [_hanging_on() for _ in range(60)]
    ledger = write_ledger(tmp_path / "pose.jsonl", spec)
    subject = write_subject(tmp_path / "subject.json", 1, None, len(spec))
    f = _run((ledger, subject), tmp_path)["frames"][70]
    assert f["state"] == "four_point" and f["n_support"] == 4
    assert len(f["support_poly"]) == 4
    assert 644.0 < f["com"][1] < 920.0 and f["com_in_support"] is True    # CoM between the hands and the feet
    tips = sorted((round(p[0], 1), round(p[1], 1)) for p in
                  (f["limbs"][limb]["xy"] for limb in poseio.LIMBS))
    assert sorted((round(p[0], 1), round(p[1], 1)) for p in f["support_poly"]) == tips


def test_com_above_the_hands_is_outside_the_support(tmp_path):
    spec = [person(540, 1500) for _ in range(30)] + [person(540, 800) for _ in range(60)]   # arms hanging
    ledger = write_ledger(tmp_path / "pose.jsonl", spec)
    subject = write_subject(tmp_path / "subject.json", 1, None, len(spec))
    f = _run((ledger, subject), tmp_path)["frames"][70]
    assert f["state"] == "four_point" and f["com"][1] < 788.0            # CoM above the wrist line
    assert f["com_in_support"] is False and f["support_margin"] is not None


def test_no_pose_outside_the_reviewed_bounds(synth_ledger, tmp_path):
    ledger, _ = synth_ledger
    subject = write_subject(tmp_path / "subject.json", 1, [2.0, 4.0], 150)
    d = _run((ledger, subject), tmp_path)
    assert d["source"]["reliable_bounds_s"] == [2.0, 4.0]
    before = [f for f in d["frames"] if f["t"] < 2.0]
    inside = [f for f in d["frames"] if 2.2 <= f["t"] <= 3.8]
    assert before and all(f["state"] is None and f["kpts"] is None for f in before)
    assert inside and all(f["state"] is not None for f in inside)


def test_stale_subject_is_rejected(synth_ledger, tmp_path):
    ledger, _ = synth_ledger
    subject = write_subject(tmp_path / "subject.json", 1, None, 10)      # another clip
    with pytest.raises(poseio.ProductError, match="subject"):
        bm.analyze(str(ledger), str(subject), str(tmp_path / "biomech.json"))


def test_biomech_runs_through_the_launcher(synth_ledger, tmp_path):
    import run
    ledger, subject = synth_ledger
    out = tmp_path / "biomech.json"
    run.main(["biomech", str(ledger), str(subject), "-o", str(out)])
    assert json.loads(out.read_text(encoding="utf-8"))["n_frames"] == 150
