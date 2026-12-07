"""select_subject.py: one climber out of every track in the ledger.

The main track is chosen by evidence, not by a person looking at frames: the
track the pose model is most confident about for most of the video wins, and
only near-ties are settled by who is higher on the wall. `--track-id` overrides.
"""
import json

import pytest

import poseio
import select_subject as sel
from synth import FPS, HEIGHT, WIDTH, ledger_frames, ledger_meta, person, rope_like, write_ledger


def write(tmp_path, spec, name="pose.jsonl"):
    frames = ledger_frames(spec)
    path = tmp_path / name
    poseio.write_jsonl(path, [ledger_meta(len(frames), width=WIDTH, height=HEIGHT), *frames])
    return path


# ---------- hip midpoint (ported from the single-target follower) ----------

def test_hip_mid_valid():
    kpts = person(540, 800)
    assert sel.hip_mid(kpts) == (540.0, 800.0)


def test_hip_mid_low_conf_is_none():
    kpts = person(540, 800)
    kpts[11][2] = 0.1          # left hip not localised
    assert sel.hip_mid(kpts) is None


# ---------- per-track evidence ----------

def test_track_stats_summarise_each_track():
    frames = ledger_frames([[(3, person(540, 800))], [(3, person(540, 800)), (14, rope_like(100.0), 0.4)], None])
    stats = sel.track_stats(frames, WIDTH, HEIGHT)
    climber, rope = stats[3], stats[14]
    assert climber["frames"] == 2 and climber["coverage"] == pytest.approx(2 / 3, abs=1e-4)
    assert climber["mean_conf"] == pytest.approx(0.9) and climber["mean_kpt_conf"] == pytest.approx(0.9)
    assert climber["usable_rate"] == 1.0
    box = frames[0]["people"][0]["bbox"]          # track position = box centre / frame height
    assert climber["cy_p25"] == pytest.approx((box[1] + box[3]) / 2 / HEIGHT, abs=1e-4)
    # track confidence spreads each detection's (box confidence x pose confidence) over the whole clip
    assert climber["track_conf"] == pytest.approx(2 * 0.9 * 0.9 / 3, abs=1e-4)
    assert rope["mean_conf"] == pytest.approx(0.4) and rope["mean_kpt_conf"] == pytest.approx(0.02)
    assert rope["usable_rate"] == 0.0 and rope["track_conf"] < 0.05 * climber["track_conf"]


def test_untracked_detections_do_not_form_a_track():
    frames = ledger_frames([[(None, person(540, 800))], [(None, person(540, 800))]])
    assert sel.track_stats(frames, WIDTH, HEIGHT) == {}


# ---------- automatic choice ----------

def test_auto_picks_the_dominant_confident_track_over_a_rope():
    # a rope hanging from the anchor: detected in every frame, "highest" on screen, but not a body
    spec = [[(3, person(540, 900)), (14, rope_like(60.0), 0.4)] for _ in range(100)]
    track_id, rule = sel.choose_main_track(sel.track_stats(ledger_frames(spec), WIDTH, HEIGHT))
    assert track_id == 3
    assert "confidence" in rule


def test_auto_breaks_a_near_tie_by_who_is_higher_on_the_wall():
    # a well-detected spotter on the mat scores slightly higher than the climber;
    # within 15% they count as alike and the climber (higher) wins
    spec = [[(5, person(540, 700)), (9, person(540, 1500), 0.95)] for _ in range(100)]
    stats = sel.track_stats(ledger_frames(spec), WIDTH, HEIGHT)
    assert stats[9]["track_conf"] > stats[5]["track_conf"]          # the spotter is the nominal best
    track_id, rule = sel.choose_main_track(stats)
    assert track_id == 5 and "higher" in rule


def test_auto_takes_a_clear_confidence_winner_even_when_lower():
    # a weak "person" at the top of the frame must not beat a solid climber below it
    spec = [[(7, person(540, 1500), 0.95), (2, rope_like(80.0), 0.5)] for _ in range(100)]
    track_id, _ = sel.choose_main_track(sel.track_stats(ledger_frames(spec), WIDTH, HEIGHT))
    assert track_id == 7


def test_auto_needs_at_least_one_labelled_track():
    with pytest.raises(poseio.ProductError, match="track"):
        sel.choose_main_track({})


# ---------- the subject record ----------

def test_subject_reports_presence_coverage_and_time_bounds(tmp_path):
    spec = [None] * 10 + [[(1, person(540, 800))]] * 50 + [None] * 40
    out = tmp_path / "subject.json"
    sel.main([str(write(tmp_path, spec)), "-o", str(out)])
    subject = json.loads(out.read_text(encoding="utf-8"))
    assert subject["schema"] == poseio.SUBJECT_SCHEMA and subject["main_track_id"] == 1
    assert subject["selection"] == {"mode": "auto", "rule": subject["selection"]["rule"], "requested_track_id": None}
    assert subject["frames_present"] == 50 and subject["coverage"] == pytest.approx(0.5)
    assert subject["time_bounds_s"] == [round(10 / FPS, 4), round(59 / FPS, 4)]
    assert subject["reliable_bounds_s"] is None
    assert subject["n_frames"] == 100 and subject["fps"] == FPS


def test_candidates_are_ranked_and_mark_chosen(tmp_path):
    spec = [[(3, person(540, 900)), (14, rope_like(60.0), 0.4)] for _ in range(30)]
    out = tmp_path / "subject.json"
    sel.main([str(write(tmp_path, spec)), "-o", str(out)])
    subject = json.loads(out.read_text(encoding="utf-8"))
    assert [c["track_id"] for c in subject["candidates"]] == [3, 14]
    assert [c["chosen"] for c in subject["candidates"]] == [True, False]
    assert subject["candidates"][1]["frames"] == 30        # the rejected track stays auditable


def test_track_id_override_beats_the_automatic_choice(tmp_path):
    spec = [[(5, person(540, 700)), (9, person(540, 1500), 0.95)] for _ in range(30)]
    path = write(tmp_path, spec)
    auto = tmp_path / "auto.json"
    sel.main([str(path), "-o", str(auto)])
    assert json.loads(auto.read_text(encoding="utf-8"))["main_track_id"] == 5   # higher on the wall

    out = tmp_path / "subject.json"
    sel.main([str(path), "-o", str(out), "--track-id", "9"])
    subject = json.loads(out.read_text(encoding="utf-8"))
    assert subject["main_track_id"] == 9
    assert subject["selection"]["mode"] == "track_id" and subject["selection"]["requested_track_id"] == 9
    # candidates stay ranked by confidence, whatever was chosen
    assert [c["track_id"] for c in subject["candidates"]] == [9, 5]
    assert [c["chosen"] for c in subject["candidates"]] == [True, False]


def test_track_id_missing_from_the_ledger_is_an_error(tmp_path):
    path = write(tmp_path, [[(1, person(540, 800))]] * 5)
    with pytest.raises(poseio.ProductError, match="42"):
        sel.main([str(path), "-o", str(tmp_path / "subject.json"), "--track-id", "42"])


def test_reliable_bounds_are_recorded_only_when_reviewed(tmp_path):
    path = write(tmp_path, [[(1, person(540, 800))]] * 120)
    auto = tmp_path / "auto.json"
    sel.main([str(path), "-o", str(auto)])
    assert json.loads(auto.read_text(encoding="utf-8"))["reliable_bounds_s"] is None

    reviewed = tmp_path / "reviewed.json"
    sel.main([str(path), "-o", str(reviewed), "--t0", "1.0", "--t1", "3.0"])
    assert json.loads(reviewed.read_text(encoding="utf-8"))["reliable_bounds_s"] == [1.0, 3.0]


def test_select_runs_through_the_launcher(tmp_path):
    out = tmp_path / "subject.json"
    path = write(tmp_path, [[(1, person(540, 800))]] * 5)
    import run
    run.main(["select", str(path), "-o", str(out)])
    assert json.loads(out.read_text(encoding="utf-8"))["main_track_id"] == 1
