# -*- coding: utf-8 -*-
"""mine_cruxes.rank() unit tests (synthetic analysis/tech/captions)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from mine_cruxes import rank  # noqa: E402

FPS = 30


def analysis(climb_from=0, climb_to=10 * FPS, events=None):
    frames = [{"i": i, "climbing": climb_from <= i < climb_to}
              for i in range(climb_to + 30)]
    return {"frames": frames, "events": events or [],
            "stats": {"fps": FPS, "torso_px": 100}}


def test_scores_weight_duration_caption_and_disp():
    a = analysis(events=[{"t0": 2.0, "t1": 4.0, "disp": 0.30}])
    tech = {"phases": [{"name": "heel_hook", "t0": 2.0, "t1": 6.0,
                        "side": "r", "conf": 0.9}],
            "events": []}
    caps = [{"start": 2.5, "end": 4.0, "text": "这里好难，脚一直滑"}]
    out = rank(a, tech, caps, top=6, min_gap=3.0)
    assert len(out) == 1
    c = out[0]
    # 3.0 weight + 1.0 duration bonus (4s/4 capped) + 2.0 caption + 0.8 disp
    assert c["score"] >= 3.0 + 1.0 + 2.0 + 0.8 - 0.01
    assert c["tech"] == "heel_hook"
    assert c["evidence"]["caption_hits"]
    assert c["evidence"]["max_disp"] == 0.30


def test_cluster_merges_near_duplicates():
    a = analysis()
    tech = {"phases": [{"name": "lock_off", "t0": 3.0, "t1": 5.0, "conf": .9},
                       {"name": "dyno", "t0": 4.0, "t1": 4.6, "conf": .9}],
            "events": []}
    out = rank(a, tech, None, top=6, min_gap=3.0)
    kept = [c for c in out if "merged" not in c]
    assert len(out) == 1
    assert out[0]["tech"] in ("lock_off", "dyno")
    assert out[0]["merged"]  # the loser is recorded


def test_non_climbing_guard():
    a = analysis(climb_from=0, climb_to=2 * FPS)  # climbing ends at 2s
    tech = {"phases": [{"name": "heel_hook", "t0": 5.0, "t1": 8.0,
                        "conf": .9}], "events": []}
    out = rank(a, tech, None, top=6)
    assert out == []


def test_fallback_to_big_transfers():
    a = analysis(events=[{"t0": 1.0, "t1": 3.0, "disp": 0.45},
                         {"t0": 6.0, "t1": 7.0, "disp": 0.10}])
    out = rank(a, {"phases": [], "events": []}, None, top=6)
    assert [c["tech"] for c in out] == ["重心转移"]
    assert out[0]["t0"] == 1.0
