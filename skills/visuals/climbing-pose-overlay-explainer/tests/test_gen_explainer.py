# -*- coding: utf-8 -*-
"""gen_explainer pure functions: segment plan, frame table, locked-off camera
and the ffmpeg command (captured, never executed)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import gen_explainer as ge  # noqa: E402

FPS = ge.FPS


def cues(*spans):
    roles = ("hook", "step1", "step2", "zoom", "step3", "principle")
    return [{"role": r, "start": s, "end": e} for r, (s, e) in zip(roles, spans)]


def beats(windows, focus=("body",)):
    roles = ("hook", "step1", "step2", "zoom", "step3", "principle")
    return {"beats": {r: {"src": list(w), "focus": list(focus)} for r, w in zip(roles, windows)}}


def test_play_then_freeze_fills_each_cue_and_never_exceeds_real_time():
    cs = cues((0.3, 3.3), (3.75, 8.75), (9.2, 14.2), (14.65, 17.15), (17.6, 22.6), (23.05, 31.05))
    bt = beats([(10.0, 12.0), (20.0, 21.0), (30.0, 31.0), (40.0, 42.0), (50.0, 52.0), (60.0, 68.0)])
    segs = ge.build_segments(cs, bt, tail=1.0)
    plays = [s for s in segs if s["mode"] == "play"]
    assert len(plays) == 6
    assert all(s["speed"] <= 1.0 + 1e-9 for s in plays)            # slow motion only
    assert all(s["speed"] >= ge.V_MIN for s in plays)
    assert abs(plays[0]["speed"] - 2.0 / 3.0) < 1e-6              # 2 s footage over a 3 s cue
    assert abs(plays[5]["speed"] - 1.0) < 1e-6                    # 8 s footage over an 8 s cue: real time
    # cue gaps (0.45 s) and the remainder of each cue are freezes on the window edge
    holds = [s for s in segs if s["mode"] == "hold"]
    assert segs[0]["mode"] == "hold" and segs[0]["pre"] and segs[0]["src_t0"] == 10.0
    assert holds[-1]["beat"] == "tail" and abs(holds[-1]["out_t1"] - 32.05) < 1e-6
    t = 0.0
    for s in segs:                                                  # contiguous output timeline
        assert abs(s["out_t0"] - t) < 1e-9
        t = s["out_t1"]
    for s in segs:                                                  # freezes pin one source frame
        if s["mode"] == "hold":
            assert s["src_t0"] == s["src_t1"]


def test_window_longer_than_its_cue_is_rejected():
    cs = cues((0.3, 2.3), (2.75, 3.75), (4.2, 5.2), (5.65, 6.65), (7.1, 8.1), (8.55, 9.55))
    bt = beats([(10.0, 12.5), (20.0, 20.5), (30.0, 30.5), (40.0, 40.5), (50.0, 50.5), (60.0, 60.5)])
    with pytest.raises(SystemExit):
        ge.build_segments(cs, bt, tail=0.0)


def test_frame_table_has_exact_per_segment_counts():
    cs = cues((0.3, 2.3), (2.75, 3.75), (4.2, 5.2), (5.65, 6.65), (7.1, 8.1), (8.55, 9.55))
    bt = beats([(10.0, 11.0), (20.0, 20.5), (30.0, 30.5), (40.0, 40.5), (50.0, 50.5), (60.0, 60.5)])
    segs = ge.build_segments(cs, bt, tail=1.0)
    rows = ge.frame_table(segs)
    assert len(rows) == sum(s["frames"] for s in segs)
    # per-segment rounding keeps every segment within half a frame of its duration
    for s in segs:
        assert abs(s["frames"] - (s["out_t1"] - s["out_t0"]) * FPS) <= 0.5 + 1e-9
    assert abs(len(rows) / FPS - segs[-1]["out_t1"]) <= 0.5 * len(segs) / FPS + 1e-9
    per = {}
    for si, src_t in rows:
        per.setdefault(si, []).append(src_t)
    for si, s in enumerate(segs):
        ts = per[si]
        assert len(ts) == s["frames"]
        if s["mode"] == "play":
            assert ts[0] >= s["src_t0"] and ts[-1] <= s["src_t1"] and ts == sorted(ts)
        else:
            assert set(ts) == {s["src_t0"]}


def _frames(n, body):
    out = []
    for i in range(n):
        k = [[0.0, 0.0, 1.0]] * 17
        for j, p in body(i).items():
            k[j] = [float(p[0]), float(p[1]), 1.0]
        k[0] = [5000.0, 5000.0, 1.0]            # face keypoint tracking the rope: must be ignored
        out.append({"kpts": k, "com": [600.0, 400.0]})
    return out


def test_locked_off_camera_contains_scene_with_margin_and_stays_in_frame():
    frames = _frames(60, lambda i: {5: (500 + i, 300), 6: (600 + i, 300), 11: (520 + i, 500),
                                    12: (580 + i, 500), 15: (520 + i, 700), 16: (580 + i, 700)})
    rows = [(0, i / FPS) for i in range(60)]
    holds = [700.0, 150.0, 900.0, 250.0]      # a hold up-right of the climber
    (cx, cy, wh), scene = ge.static_camera(frames, rows, holds, torso=100.0, fw=2160, fh=3840)
    ww = wh * 9 / 16
    Sw, Sh = scene[2] - scene[0], scene[3] - scene[1]
    assert ww >= ge.SCENE_MARGIN * Sw and wh >= ge.SCENE_MARGIN * Sh
    assert cx - ww / 2 <= scene[0] and cx + ww / 2 >= scene[2]    # scene fully inside the window
    assert cy - wh / 2 <= scene[1] and cy + wh / 2 >= scene[3]
    assert cx - ww / 2 >= 0 and cx + ww / 2 <= 2160 and cy - wh / 2 >= 0 and cy + wh / 2 <= 3840
    assert scene[0] >= 500.0                                       # rope keypoint (5000) excluded


def test_camera_is_clamped_when_the_scene_touches_the_top_of_the_frame():
    frames = _frames(10, lambda i: {5: (500, 60), 6: (600, 60), 11: (520, 200), 12: (580, 200),
                                    15: (520, 350), 16: (580, 350)})
    rows = [(0, i / FPS) for i in range(10)]
    (cx, cy, wh), _ = ge.static_camera(frames, rows, None, torso=100.0, fw=2160, fh=3840)
    assert cy - wh / 2 >= 0 and abs(cy - wh / 2) < 1e-6             # pinned to the top edge


def test_ffmpeg_command_uses_input_options_and_exact_frame_counts(monkeypatch):
    seen = []

    def fake_run(cmd):
        seen.append(cmd)
    monkeypatch.setattr(ge, "run", fake_run)
    segs = [{"mode": "play", "src_t0": 10.0, "src_t1": 12.0, "speed": 0.5, "frames": 120},
            {"mode": "hold", "src_t0": 12.0, "src_t1": 12.0, "frames": 14}]
    ge.render_retimed(Path("src.mp4"), segs, [100, 200, 1100, 1400], Path("out.mp4"))
    cmd = seen[0]
    assert "-frames:v" not in cmd                           # an output option: invalid per input
    assert cmd.count("-i") == 2 and cmd[cmd.index("-ss") + 1] == "10.000"
    assert cmd[cmd.index("-t") + 1] == "2.200"
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "minterpolate=fps=30:mi_mode=mci" in fc and "concat=n=2:v=1:a=0" in fc
    assert "select='lt(n\\,120)'" in fc and "select='lt(n\\,14)'" in fc
    assert "crop=1000:1200:100:200" in fc


def test_runner_resolves_the_pinned_cached_version(tmp_path):
    import hf_run
    cache = tmp_path / "npm-cache" / "_npx" / "aaa"
    (cache / "node_modules" / "hyperframes" / "bin").mkdir(parents=True)
    (cache / "node_modules" / "hyperframes" / "package.json").write_text('{"version": "0.9.84"}', encoding="utf-8")
    (cache / "node_modules" / "hyperframes" / "bin" / "hyperframes.mjs").write_text("", encoding="utf-8")
    env = {"LOCALAPPDATA": str(tmp_path)}
    assert hf_run.cached_bin(hf_run.HF_VERSION, env) is None        # other version ignored
    other = tmp_path / "npm-cache" / "_npx" / "bbb" / "node_modules" / "hyperframes"
    (other / "bin").mkdir(parents=True)
    (other / "package.json").write_text('{"version": "%s"}' % hf_run.HF_VERSION, encoding="utf-8")
    (other / "bin" / "hyperframes.mjs").write_text("", encoding="utf-8")
    assert hf_run.cached_bin(hf_run.HF_VERSION, env) == other / "bin" / "hyperframes.mjs"
    explicit = tmp_path / "x.mjs"
    explicit.write_text("", encoding="utf-8")
    assert hf_run.cached_bin(hf_run.HF_VERSION, dict(env, HYPERFRAMES_BIN=str(explicit))) == explicit


def test_arrows_are_prominent_and_the_review_hud_exists():
    s = (Path(__file__).resolve().parent.parent / "assets" /
         "explainer_template.html").read_text(encoding="utf-8")
    assert s.count('markerWidth="7.5" markerHeight="7.5"') == 3           # bigger heads
    assert "const AS = Math.max(1, Math.min(2.2, Number(D.arrow_scale) || 1));" in s
    assert 'A.ln.setAttribute("stroke-width", W(10 * AS));' in s and 'A.halo.setAttribute("d", path);' in s
    assert "const fs = W(30 * Math.min(AS, 1.25));" in s                  # label on the 30px level
    assert '<div id="review-list"' in s and 'const REVIEW = D.kind === "review";' in s
    assert 'if (D.tiles === "hidden") document.getElementById("limbs").style.display = "none";' in s
    # the halo copies the path only AFTER `path` exists: a use-before-init inside the
    # GSAP onUpdate threw every frame, killed the whole arrow pass and never reached
    # hyperframes' page_error (round-3 regression: arrows silently vanished)
    assert s.index('A.grp.setAttribute("opacity", fade);') < s.index("let path = `M ${p0[0]}")
    assert s.index('A.ln.setAttribute("d", path);') < s.index('A.halo.setAttribute("d", path);')
    # coach review: every improvement point shows the correct action as a second line
    assert "正确做法：' + c.correct + '" in s and ".step-c {" in s


def test_overlay_template_includes_mechanics_and_evidence_bound_magnifier():
    template = (Path(__file__).resolve().parent.parent / "assets" /
                "explainer_template.html").read_text(encoding="utf-8")
    assert "function convexHull" in template
    assert 'const supportContacts = []' in template
    assert 'F.c[nm].s' in template
    assert 'momentArm.setAttribute("d"' in template
    assert 'kind === "torque"' in template
    assert 'kind === "motion"' in template
    assert 'magCtx.drawImage(film' in template
    assert "D.crop[0]" in template and "D.crop[1]" in template
    assert "film.videoWidth" in template and "const rs =" in template   # canvas-res footage → film px
    assert 'beat.mode === "hold"' in template


def test_overlay_template_shows_principle_source_at_the_bottom():
    template = (Path(__file__).resolve().parent.parent / "assets" /
                "explainer_template.html").read_text(encoding="utf-8")
    assert '<div id="source-card"' in template and 'id="sc-c"' in template
    assert "D.principle && D.principle.citation && pCue" in template
    assert 'principleCard.style.display = "none"' in template      # legacy data: no empty card


def test_principle_card_requires_book_citation(tmp_path, monkeypatch):
    bad = tmp_path / "p.json"
    bad.write_text(json.dumps({"id": "x", "principle_short": "只有结论"}), encoding="utf-8")
    with pytest.raises(SystemExit):
        monkeypatch.setattr(sys, "argv", ["gen_explainer.py", "--video", "v.mp4", "--analysis", "a.json", "--route", "r.json",
                           "--cues", "c.json", "--beats", "b.json", "--crux", "x.json", "--out-dir", str(tmp_path / "o"),
                           "--principle", str(bad), "--skip-ffmpeg"])
        ge.main()


def test_support_tiles_can_move_to_the_top_right_for_wide_scenes():
    template = (Path(__file__).resolve().parent.parent / "assets" /
                "explainer_template.html").read_text(encoding="utf-8")
    assert "#limbs.right { left: auto; right: 24px; top: 108px;" in template
    assert 'D.tiles === "top-right"' in template
    src = (Path(__file__).resolve().parent.parent / "scripts" / "gen_explainer.py").read_text(encoding="utf-8")
    assert '"tiles": beats.get("tiles", "bottom-left")' in src        # explicit opt-in, legacy stays left
    assert 'spd.get("min", V_MIN)' in src                                   # beats["speed"] honoured
