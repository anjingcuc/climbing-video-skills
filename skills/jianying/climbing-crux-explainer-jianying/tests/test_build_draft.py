# -*- coding: utf-8 -*-
"""build_draft.build() unit tests (tmp files + prefilled probe cache; the
jianying_writer import must succeed — skip if course-compose is absent)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
try:
    import build_draft  # noqa: E402
except Exception as e:  # course-compose / writer not importable
    pytest.skip("jianying_writer unavailable: %s" % e, allow_module_level=True)

FPS = 30


def setup_sources(tmp_path):
    proj = tmp_path / "proj"
    (proj / "assets").mkdir(parents=True)
    v = proj / "assets" / "a.mp4"
    v.write_bytes(b"x")
    anim = proj / "anim" / "side" / "render.mp4"
    anim.parent.mkdir(parents=True)
    anim.write_bytes(b"x")
    cache = {str(v): {"dur": 20.0, "w": 2160, "h": 3840},
             str(anim): {"dur": 12.0, "w": 1080, "h": 1920}}
    return proj, v, anim, cache


def plan_of(v, anim, caps=None, narration=None):
    return {
        "sources": [
            {"id": "v01", "path": str(v), "kind": "source"},
            {"id": "anim01", "path": str(anim), "kind": "anim"},
        ],
        "segments": [
            {"id": "hook", "src": "v01", "in": 10.0, "out": 12.0,
             "role": "hook"},
            {"id": "main1", "src": "v01", "in": 0.0, "out": 10.0,
             "role": "main"},
            {"id": "anim1", "src": "anim01", "in": 0.0, "out": None,
             "role": "anim"},
            {"id": "replay", "src": "v01", "in": 9.0, "out": 12.0,
             "role": "replay"},
            {"id": "main2", "src": "v01", "in": 12.0, "out": 20.0,
             "role": "main"},
        ],
        "captions": ([{"src": "v01", "file": caps}] if caps else [])
        + ([{"src": "anim01", "file": narration}] if narration else []),
    }


def test_butt_join_and_volumes(tmp_path):
    proj, v, anim, cache = setup_sources(tmp_path)
    tl, rep = build_draft.build(plan_of(v, anim), proj, cache)
    assert rep["gap_violations"] == []
    clips = tl["video"][0]["clips"]
    assert clips[0]["volume"] == 1      # source keeps its speech audio
    assert clips[2]["volume"] == 1      # animation carries the TTS voiceover
    total = sum(c["end"] - c["start"] for c in clips)
    assert tl["duration_frames"] == total
    # anim out=None -> full 12s
    anim_clip = clips[2]
    assert anim_clip["out"] - anim_clip["in"] == 12 * FPS


def test_cue_mapping_clips_to_segment(tmp_path):
    proj, v, anim, cache = setup_sources(tmp_path)
    caps = proj / "caps.json"
    caps.write_text(json.dumps([
        {"start": 9.5, "end": 10.5, "text": "难点来了"},     # main1 tail
        {"start": 11.5, "end": 13.0, "text": "跨段字幕"},    # crosses cut
        {"start": 19.5, "end": 21.0, "text": "结尾"},       # crosses end
    ], ensure_ascii=False), encoding="utf-8")
    narr = proj / "anim" / "side" / "narration.json"
    narr.write_text(json.dumps([
        {"start": 1.6, "end": 4.0, "text": "第一步：转髋贴墙"}],
        ensure_ascii=False), encoding="utf-8")
    tl, rep = build_draft.build(plan_of(v, anim, caps, narr), proj, cache)
    texts = tl["texts"]
    assert rep["texts"] == len(texts) >= 3
    # 9.5-10.5 cue lives inside main1 [0,10s]: clipped to end 10.0
    m1 = [t for t in texts if t["text"] == "难点来了"][0]
    assert m1["end"] - m1["start"] == pytest.approx(0.5 * FPS, abs=2)
    # anim narration y is the anim slot, footage cue the footage slot
    y_by_text = {t["text"]: t["transform"]["y"] for t in texts}
    assert y_by_text["第一步：转髋贴墙"] == build_draft.Y_ANIM
    assert build_draft.Y_ANIM == 38.4  # native narration remains inside the canvas at 88%
    assert y_by_text["难点来了"] == build_draft.Y_FOOTAGE
    # no cue bleeds past the film end
    assert all(t["end"] <= tl["duration_frames"] for t in texts)


def test_missing_source_fails(tmp_path):
    proj, v, anim, cache = setup_sources(tmp_path)
    p = plan_of(v, anim)
    p["sources"][0]["path"] = str(proj / "assets" / "nope.mp4")
    with pytest.raises(SystemExit):
        build_draft.build(p, proj, cache)


def test_title_slot(tmp_path):
    proj, v, anim, cache = setup_sources(tmp_path)
    png = proj / "draft_assets" / "title_card.png"
    png.parent.mkdir(parents=True)
    png.write_bytes(b"x")
    p = plan_of(v, anim)
    p["segments"].insert(1, {"id": "title", "role": "title", "dur": 2.6,
                             "png": "draft_assets/title_card.png"})
    tl, rep = build_draft.build(p, proj, cache)
    assert rep["gap_violations"] == []
    title = tl["video"][0]["clips"][1]
    assert title["out"] - title["in"] == int(2.6 * FPS)
    assert title["volume"] == 0


def test_breath_snapping_never_replays_a_word_already_heard():
    # dyno_1124: cut-out after "起来" (9.548), the replay cut-in sits just before
    # "屁股" (9.835). The old rule (nearest word start to the WINDOW CENTRE)
    # snapped 9.86 back to 9.118 and the viewer heard "起来" twice.
    words = [(7.029, 7.271), (7.312, 7.574), (7.574, 7.831), (8.515, 8.752), (8.752, 8.942),
             (8.942, 9.118), (9.118, 9.548), (9.835, 10.102), (10.102, 10.168), (10.335, 10.588)]
    segs = [
        {"id": "main1", "src": "v", "in": 0.0, "out": 9.4, "role": "main"},
        {"id": "anim1", "src": "a", "in": 0.0, "out": 12.0, "role": "anim"},
        {"id": "replay1", "src": "v", "in": 9.86, "out": 12.4, "role": "replay"},
        {"id": "main2", "src": "v", "in": 12.4, "out": 80.0, "role": "main"},
    ]
    adj = build_draft.snap_breaths(segs, {"v": words})
    out = {k: (a, b) for k, _, a, b in adj}
    assert abs(out["main1"][1] - (9.548 + 0.04)) < 1e-9          # cut out after the word completes
    assert 9.835 - 0.04 - 1e-9 <= segs[2]["in"] <= 9.86           # resumes on the next word (a <50 ms offset is kept as planned)
    assert segs[2]["in"] >= segs[0]["out"]                        # nothing already heard plays again
