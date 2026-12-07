"""poseio.py: the ledger reader enforces the product's structural promises."""
import pytest

import poseio
from conftest import ledger_frames, ledger_meta, person, write_ledger


def test_read_ledger_returns_meta_and_every_frame(tmp_path):
    path = write_ledger(tmp_path / "pose.jsonl", [person(540, 800), None, person(540, 780)])
    meta, frames = poseio.read_ledger(path)
    assert meta["schema"] == poseio.LEDGER_SCHEMA and meta["n_frames"] == 3
    assert len(frames) == 3 and frames[1]["people"] == []


def test_read_ledger_rejects_a_missing_meta_line(tmp_path):
    path = tmp_path / "pose.jsonl"
    poseio.write_jsonl(path, ledger_frames([[(1, person(540, 800))]]))
    with pytest.raises(poseio.ProductError, match="meta"):
        poseio.read_ledger(path)


def test_read_ledger_rejects_a_frame_index_gap(tmp_path):
    frames = ledger_frames([[(1, person(540, 800))], [(1, person(540, 800))]])
    frames[1]["i"] = 5
    path = tmp_path / "pose.jsonl"
    poseio.write_jsonl(path, [ledger_meta(2), *frames])
    with pytest.raises(poseio.ProductError, match="not contiguous"):
        poseio.read_ledger(path)


def test_read_ledger_rejects_a_frame_count_mismatch(tmp_path):
    path = tmp_path / "pose.jsonl"
    poseio.write_jsonl(path, [ledger_meta(5), *ledger_frames([[(1, person(540, 800))]])])
    with pytest.raises(poseio.ProductError, match="n_frames"):
        poseio.read_ledger(path)


def test_main_detections_picks_the_most_confident_detection_per_frame():
    a, b = person(540, 800), person(541, 801)
    frames = ledger_frames([[(3, a), (14, b)], [(14, b)], [(3, a), (3, b)], None])
    frames[2]["people"][1]["conf"] = 0.95
    frames[0]["people"][1]["conf"] = 0.2
    main = poseio.main_detections(frames, 3)
    assert [m is None for m in main] == [False, True, False, True]
    assert main[0]["kpts"] == a            # track 14 is ignored even when listed first
    assert main[2]["kpts"] == b            # same track twice: the more confident one wins
