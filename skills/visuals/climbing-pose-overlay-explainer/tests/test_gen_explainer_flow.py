# -*- coding: utf-8 -*-
"""Flow re-timing (segmented slow motion, user 2026-11-25): pure functions only."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import gen_explainer as ge  # noqa: E402

FPS = ge.FPS
ROLES = ("hook", "step1", "step2", "zoom", "step3", "principle")


def flow_cues():
    spans = ((0.3, 3.3), (3.75, 6.75), (7.2, 9.2), (9.65, 11.15), (11.6, 13.6), (14.05, 20.05))
    return [{"role": r, "start": s, "end": e} for r, (s, e) in zip(ROLES, spans)]


def flow_beats(moments, **extra):
    beats = {}
    for role, m in zip(ROLES, moments):
        beats[role] = {"focus": ["body"]}
        if m is not None:
            beats[role]["moment"] = m
    return dict({"timing": "flow", "beats": beats}, **extra)


def solve(moments, window, limits=(9.0, 14.0), **extra):
    cs = flow_cues()
    bt = flow_beats(moments, **extra)
    specs, last = ge.flow_specs(cs, bt)
    pieces, report = ge.flow_solve(specs, last, cs, window, limits)
    return cs, pieces, report


def test_flow_is_one_forward_pass_and_anchors_land_inside_their_cues():
    cs, pieces, report = solve([10.3, 10.9, 11.2, None, 11.45, None], window=(10.0, 12.6))
    rows, hud = ge.flow_frame_plan(pieces, tail=1.0)
    srcs = [t for _, t in rows]
    assert srcs == sorted(srcs)                                   # source time never rewinds: no replay
    assert len(rows) == round((cs[-1]["end"] + 1.0) * FPS)        # exact output length
    for an in report["anchors"]:
        cue = next(c for c in cs if c["role"] == an["role"])
        assert cue["start"] <= an["out"] <= cue["end"]            # narrated instant lands inside its cue
        i = min(int(round(an["out"] * FPS)), len(srcs) - 1)
        assert abs(srcs[i] - an["src"]) <= 1.0 / FPS + 1e-6
    for p in pieces:
        assert ge.V_MIN - 1e-9 <= p["speed"] <= ge.V_MAX + 1e-9   # never faster than real time
    assert 9.0 <= report["window"][0] <= 10.0 and 12.6 <= report["window"][1] <= 14.0
    assert all(h["t1"] > h["t0"] for h in hud) and hud[-1]["beat"] == "tail"


def test_flow_refuses_moments_that_would_rewind_the_footage():
    with pytest.raises(SystemExit):
        solve([10.3, 10.1, None, None, None, None], window=(10.0, 12.6))


def test_flow_refuses_a_moment_outside_the_window():
    with pytest.raises(SystemExit):
        solve([9.5, None, None, None, None, None], window=(10.0, 12.6))


def _anchor_holds(pieces, anchors):
    """Holds of pieces that end on a narrated instant (the last piece ends on the window end)."""
    by_role = {a["role"]: a["src"] for a in anchors}
    return [p for p in pieces if p["hold"] > 0 and p["beat"] in by_role]


def test_flow_freezes_on_the_narrated_instant_only_when_footage_is_short():
    cs, pieces, report = solve([10.2, 10.4, None, None, None, None], window=(10.0, 10.6),
                               limits=(10.0, 10.6))
    rows, hud = ge.flow_frame_plan(pieces, tail=0.0)
    holds = _anchor_holds(pieces, report["anchors"])
    assert holds                                               # 0.6 s of footage cannot fill 20 s of narration
    by_role = {a["role"]: a["src"] for a in report["anchors"]}
    assert all(abs(p["s1"] - by_role[p["beat"]]) < 1e-6 for p in holds)   # frozen ON the instant
    assert len(rows) == round(cs[-1]["end"] * FPS)
    srcs = [t for _, t in rows]
    assert srcs == sorted(srcs) and srcs[0] == 10.0 and srcs[-1] == 10.6


def test_flow_borrows_footage_at_the_window_ends_before_freezing():
    cs, free, report = solve([10.2, 10.4, None, None, None, None], window=(10.0, 10.6))
    _, pinned, _ = solve([10.2, 10.4, None, None, None, None], window=(10.0, 10.6),
                         limits=(10.0, 10.6))
    assert report["window"][0] < 10.0 and report["window"][1] > 10.6   # window grew inside its limits
    assert 9.0 <= report["window"][0] and report["window"][1] <= 14.0
    assert sum(p["hold"] for p in free) < sum(p["hold"] for p in pinned)  # borrowing removed freezes
    for p in free:
        assert ge.V_MIN - 1e-9 <= p["speed"] <= ge.V_MAX + 1e-9


def test_flow_cut_skips_dead_time_in_the_middle_of_a_piece():
    # 4.5 s of approach for a 3 s hook: 1.5 s of dead time is cut, never fast-forwarded
    pieces = [
        {"k": 0, "beat": "hook", "s0": 10.0, "s1": 14.5, "o0": 0.0, "o1": 3.0,
         "speed": ge.V_MAX, "hold": 0.0, "cut": 1.5, "cut_mode": "mid"},
        {"k": 1, "beat": "principle", "s0": 14.5, "s1": 15.1, "o0": 3.0, "o1": 6.0,
         "speed": ge.V_MIN, "hold": 0.0, "cut": 0.0, "cut_mode": "end"},
    ]
    rows, hud = ge.flow_frame_plan(pieces, tail=0.0, ramp=0.0)
    srcs = [t for _, t in rows]
    assert srcs == sorted(srcs) and len(rows) == 6 * FPS
    jumps = [b - a for a, b in zip(srcs, srcs[1:])]
    assert max(jumps) > 1.0                                       # the dead second was skipped
    assert not any(11.5 + 1e-6 < t < 13.0 - 1e-6 for t in srcs)   # exactly the middle of the piece
    assert abs(srcs[-1] - (15.1 - ge.V_MIN / FPS)) < 1e-6          # last frame just before the window end


def test_flow_ramps_keep_every_anchor_exact():
    cs, pieces, report = solve([10.3, 10.9, 11.2, 11.35, 11.5, None], window=(10.0, 12.4))
    rows, _ = ge.flow_frame_plan(pieces, tail=0.0, ramp=0.6)
    for an in report["anchors"]:
        i = int(round(an["out"] * FPS))
        assert abs(rows[i][1] - an["src"]) <= 1.0 / FPS + 1e-6
    srcs = [t for _, t in rows]
    assert srcs == sorted(srcs)
    # a ramp never introduces a frame-to-frame jump larger than real-time playback
    assert max(b - a for a, b in zip(srcs, srcs[1:])) <= ge.V_MAX / FPS + 1e-6


def test_flow_legacy_window_derives_a_moment_at_sixty_percent():
    bt = flow_beats([None, None, None, None, None, None])
    bt["beats"]["step2"] = {"src": [20.0, 21.0], "focus": ["body"]}
    specs, last = ge.flow_specs(flow_cues(), bt)
    assert [s["role"] for s in specs] == ["step2"]
    assert abs(specs[0]["m"] - 20.6) < 1e-9 and specs[0]["derived"]
    assert last == (ge.V_MIN, ge.V_MAX)


def test_flow_respects_per_beat_speed_limits():
    bt = flow_beats([10.2, 10.3, None, None, None, None], window=(10.0, 10.6),
                    window_limits=[10.0, 10.6])
    bt["beats"]["step1"]["min_speed"] = 0.05
    cs = flow_cues()
    specs, last = ge.flow_specs(cs, bt)
    pieces, report = ge.flow_solve(specs, last, cs, bt["window"], bt["window_limits"])
    step1 = next(p for p in pieces if p["beat"] == "step1")
    assert 0.05 - 1e-9 <= step1["speed"] < ge.V_MIN               # deeper slow motion was allowed


def test_flow_render_segments_are_frame_exact_and_continuous():
    cs, pieces, report = solve([10.3, 10.9, None, None, 11.45, None], window=(10.0, 12.6))
    segs = ge.flow_render_segments(pieces, tail=1.0)
    rows = ge.seg_frame_table(segs)
    assert len(rows) == sum(s["frames"] for s in segs) == round((cs[-1]["end"] + 1.0) * FPS)
    t, f = 0.0, 0
    for s in segs:                                   # contiguous on the output frame grid
        assert abs(s["out_t0"] - t) < 1e-9 and int(round(s["out_t0"] * FPS)) == f
        assert abs(s["frames"] - (s["out_t1"] - s["out_t0"]) * FPS) < 1e-9
        t, f = s["out_t1"], f + s["frames"]
        if s["mode"] == "play":
            assert s["speed"] > 0 and s["src_t1"] > s["src_t0"]
            assert abs(s["speed"] - (s["src_t1"] - s["src_t0"]) / (s["frames"] / FPS)) < 1e-4
        else:
            assert s["src_t0"] == s["src_t1"] and s["speed"] == 0.0
    srcs = [x for _, x in rows]
    assert srcs == sorted(srcs) and segs[-1]["beat"] == "tail"
    # every frame's source time is what setpts + minterpolate show: k * speed / FPS
    for si, s in enumerate(segs):
        mine = [x for j, x in rows if j == si]
        assert len(mine) == s["frames"]
        if s["mode"] == "play":
            assert abs(mine[1] - mine[0] - s["speed"] / FPS) < 1e-6


def test_flow_render_segments_split_a_cut_into_two_runs():
    pieces = [
        {"k": 0, "beat": "hook", "s0": 10.0, "s1": 14.5, "o0": 0.0, "o1": 3.0,
         "speed": ge.V_MAX, "hold": 0.0, "cut": 1.5, "cut_mode": "mid"},
        {"k": 1, "beat": "principle", "s0": 14.5, "s1": 15.1, "o0": 3.0, "o1": 6.0,
         "speed": ge.V_MIN, "hold": 0.3, "cut": 0.0, "cut_mode": "end"},
    ]
    segs = ge.flow_render_segments(pieces, tail=0.0)
    plays = [s for s in segs if s["mode"] == "play"]
    assert len(plays) == 3 and len([s for s in segs if s["mode"] == "hold"]) == 1
    # the cut keeps 1.5 s before and 1.5 s after the skipped 1.5 s (frame-rounded)
    assert abs(plays[0]["src_t1"] - 11.5) <= 1.0 / FPS + 1e-6
    assert abs(plays[1]["src_t0"] - 13.0) <= 1.0 / FPS + 1e-6
    assert abs(plays[1]["src_t1"] - 14.5) < 1e-6                       # never beyond the anchor
    assert all(s["speed"] <= ge.V_MAX + 1e-6 for s in plays)


def test_ffmpeg_command_scales_flow_segments_to_canvas(monkeypatch):
    seen = []
    monkeypatch.setattr(ge, "run", lambda cmd: seen.append(cmd))
    segs = [{"mode": "play", "src_t0": 10.0, "src_t1": 12.0, "speed": 0.5, "frames": 120, "seek": 9.996},
            {"mode": "hold", "src_t0": 12.0, "src_t1": 12.0, "frames": 14, "seek": 11.996}]
    ge.render_retimed(Path("src.mp4"), segs, [620, 1140, 2160, 3840], Path("out.mp4"), scale=0.5)
    cmd = seen[0]
    assert cmd[cmd.index("-ss") + 1] == "9.996"
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "crop=1540:2700:620:1140,scale=1540:2700:flags=lanczos" not in fc
    assert fc.count("crop=1540:2700:620:1140,scale=770:1350:flags=lanczos") == 2   # canvas resolution
    assert "concat=n=2:v=1:a=0" in fc


def test_flow_pick_indices_are_monotonic_and_clamped():
    idx = ge.flow_pick_indices([10.0, 10.0, 10.0333, 10.5], 10.0, 300, 100)
    assert idx == sorted(idx) and idx[0] == 0 and idx[1] == 0 and idx[-1] == 99
    assert ge.flow_pick_indices([10.0, 10.0333], 10.0, 300, 1000) == [0, 10]


def test_lerp_kpts_blends_neighbours_and_keeps_the_weaker_confidence():
    a = [[0.0, 0.0, 0.9], None]
    b = [[10.0, 20.0, 0.5], [5.0, 5.0, 0.8]]
    out = ge.lerp_kpts(a, b, 0.5)
    assert out[0] == [5.0, 10.0, 0.5] and out[1] == [5.0, 5.0, 0.8]
    assert ge.lerp_kpts(None, b, 0.3) == b and ge.lerp_kpts(a, None, 0.3) == a
    assert ge.lerp_kpts(None, None, 0.3) is None


def test_pose_at_blends_pose_for_interpolated_frames():
    frames = [{"kpts": [[float(j), float(j), 1.0] for j in range(17)], "com": [0.0, 0.0],
               "contact_evidence": {"lf": {"status": "on", "hold_id": 3}}},
              {"kpts": [[float(j + 10), float(j + 10), 1.0] for j in range(17)], "com": [10.0, 10.0],
               "contact_evidence": {"lf": {"status": "off", "hold_id": None}}}]
    near, k, com = ge.pose_at(frames, 30.0, 0.6 / 30.0, interp=True)
    assert near is frames[1] and k[5] == [11.0, 11.0, 1.0] and com == [6.0, 6.0]
    near, k, _ = ge.pose_at(frames, 30.0, 0.6 / 30.0, interp=False)
    assert near is frames[1] and k[5][0] == 15.0                 # nearest frame, no blending


def test_review_points_need_a_source_and_a_label():
    cues = [{"role": "p1"}, {"role": "r9"}]
    good = {"beats": {"p1": {"tone": "good", "source": "Young 1920 p.178", "label": "蓄力足"},
                      "r9": {"kicker": "练习"}}}
    ge.validate_kind("review", good, cues)                # intro/outro without a tone need no source
    with pytest.raises(SystemExit, match="source"):
        ge.validate_kind("review", {"beats": {"p1": {"tone": "fix", "label": "甩腿"}}}, cues)
    with pytest.raises(SystemExit, match="label"):
        ge.validate_kind("review", {"beats": {"p1": {"tone": "fix", "source": "x"}}}, cues)
    with pytest.raises(SystemExit, match="tone"):
        ge.validate_kind("review", {"beats": {"p1": {"tone": "maybe", "source": "x", "label": "y"}}}, cues)
    with pytest.raises(SystemExit, match="correct"):
        # an improvement point must say what to do instead, not only what is wrong
        ge.validate_kind("review", {"beats": {"p1": {"tone": "fix", "source": "x", "label": "右腿甩上去"}}}, cues)
    with pytest.raises(SystemExit, match="kind"):
        ge.validate_kind("ad", {}, cues)
    ge.validate_kind("explainer", {}, cues)                # the explainer keeps its own rules


def test_legacy_window_honours_a_beats_own_min_speed():
    cues = [{"role": "p1", "start": 0.3, "end": 6.3}]
    beats = {"beats": {"p1": {"src": [24.3, 24.72], "min_speed": 0.07}}}
    segs = [s for s in ge.build_segments(cues, beats, tail=0.0) if s["mode"] == "play"]
    assert abs(segs[0]["speed"] - 0.07) < 1e-9 and abs(segs[0]["out_t1"] - 6.3) < 0.05   # whole sentence, no long freeze
    slow = ge.build_segments(cues, {"beats": {"p1": {"src": [24.3, 24.72]}}}, tail=0.0)
    holds = sum(s["out_t1"] - s["out_t0"] for s in slow if s["mode"] == "hold")
    assert holds > 3.0                                                      # skill default 0.2x freezes most of it


def test_beats_level_speed_limits_feed_the_solver():
    class Args:
        min_speed = None
        max_speed = None
    assert ge.speed_defaults(Args(), {"speed": {"min": 0.1, "max": 0.6}}) == (0.1, 0.6)
    assert ge.speed_defaults(Args(), {}) == (ge.V_MIN, ge.V_MAX)          # skill defaults
    class Cli:
        min_speed = 0.3
        max_speed = None
    assert ge.speed_defaults(Cli(), {"speed": {"min": 0.1, "max": 0.4}}) == (0.3, 0.4)   # flag wins
