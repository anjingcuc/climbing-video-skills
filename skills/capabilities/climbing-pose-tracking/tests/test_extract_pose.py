"""extract_pose.py: the ledger keeps every detection of every frame.

The tracker itself (ultralytics, GPU) is replaced by duck-typed results; what is
under test is the ledger the CLI promises: one meta line, one frame line per
video frame, track id + confidence + 17 keypoints per detection.
"""
import numpy as np
import pytest

import extract_pose as ep
import poseio
from conftest import fake_result, person


def test_frame_record_keeps_every_detection_with_track_id_and_conf():
    kpts = np.array([person(540, 800), person(540, 1500)])
    rec = ep.frame_record(7, 30.0, np.array([3, 14]),
                          np.array([[0.0, 0.0, 100.0, 200.0], [5.0, 6.0, 50.0, 90.0]]),
                          np.array([0.91234, 0.4]), kpts)
    assert rec["kind"] == "frame" and rec["i"] == 7 and rec["t"] == 0.2333
    assert [p["track_id"] for p in rec["people"]] == [3, 14]
    assert [p["conf"] for p in rec["people"]] == [0.912, 0.4]
    assert rec["people"][1]["bbox"] == [5.0, 6.0, 50.0, 90.0]
    first = rec["people"][0]["kpts"]
    assert len(first) == 17 and all(len(p) == 3 for p in first)
    assert first[0] == [540.0, 650.0, 0.9]     # nose sits 1.25 torso above the hips


def test_frame_record_without_detections_keeps_an_empty_frame():
    rec = ep.frame_record(3, 30.0, None, np.zeros((0, 4)), np.zeros((0,)), np.zeros((0, 17, 3)))
    assert rec == {"kind": "frame", "i": 3, "t": 0.1, "people": []}


def test_frame_record_untracked_detection_has_null_track_id():
    rec = ep.frame_record(0, 30.0, None, np.array([[0.0, 0.0, 10.0, 20.0]]), np.array([0.8]),
                          np.array([person(540, 800)]))
    assert rec["people"][0]["track_id"] is None


def test_collect_yields_one_frame_per_video_frame_even_when_nobody_is_detected():
    results = [fake_result([3], [person(540, 800)]), fake_result(None, []),
               fake_result(None, [person(540, 800)])]
    recs = list(ep.collect(results, 30.0))
    assert [r["i"] for r in recs] == [0, 1, 2]
    assert recs[1]["people"] == []
    assert recs[2]["people"][0]["track_id"] is None   # detection the tracker did not label


class _FlakyPath:
    """Path stand-in whose resolve() raises a transient network-share lock."""
    failures = 2
    calls = 0

    def __init__(self, value):
        self._value = str(value)

    def __str__(self):
        return self._value

    def resolve(self):
        type(self).calls += 1
        if type(self).calls <= type(self).failures:
            raise PermissionError(33, "The process cannot access the file because another process has locked a portion of the file")
        return _FlakyPath("resolved.mp4")


def test_resolve_source_retries_a_transient_share_lock(monkeypatch):
    _FlakyPath.failures, _FlakyPath.calls = 2, 0
    monkeypatch.setattr(ep, "Path", _FlakyPath)
    monkeypatch.setattr(ep.time, "sleep", lambda s: None)
    assert ep.resolve_source("Z:\\clip.mp4") == "resolved.mp4"
    assert _FlakyPath.calls == 3   # two locked attempts, then the lock is gone


def test_resolve_source_falls_back_to_the_absolute_path_when_still_locked(monkeypatch, capsys):
    _FlakyPath.failures, _FlakyPath.calls = 99, 0
    monkeypatch.setattr(ep, "Path", _FlakyPath)
    monkeypatch.setattr(ep.time, "sleep", lambda s: None)
    source = ep.resolve_source("clip.mp4", attempts=3)
    assert source.endswith("clip.mp4") and source != "clip.mp4"   # absolute, not the bare name
    assert "WARNING" in capsys.readouterr().err


def _patch_tracker(monkeypatch, results):
    monkeypatch.setattr(ep, "iter_tracks", lambda *a, **k: iter(results))
    monkeypatch.setattr(ep, "probe_video", lambda video: (30.0, 1080, 1920))
    monkeypatch.setattr(ep, "resolve_source", lambda video, **k: str(video))


class _FakeCapture:
    """Duck-typed cv2.VideoCapture: grab advances to the next frame (False only at
    the end of the stream), retrieve decodes the grabbed frame - with scripted
    failures such as a 4K frame that could not be allocated."""

    def __init__(self, n_frames, fail=None):
        self.n_frames, self.fail, self.pos, self.released = n_frames, dict(fail or {}), -1, 0

    def grab(self):
        if self.pos + 1 >= self.n_frames:
            return False
        self.pos += 1
        return True

    def retrieve(self):
        left = self.fail.get(self.pos, 0)
        if left:
            self.fail[self.pos] = left - 1
            return False, None
        return True, np.full((4, 4, 3), self.pos, np.uint8)

    def release(self):
        self.released += 1


def test_decode_stops_cleanly_at_the_end_of_the_stream():
    capture = _FakeCapture(3)
    frames = list(ep.decode_frames(capture))
    assert [i for i, _ in frames] == [0, 1, 2] and [int(f[0, 0, 0]) for _, f in frames] == [0, 1, 2]
    assert capture.released == 1


def test_decode_retries_a_frame_that_failed_once():
    capture = _FakeCapture(3, fail={1: 2})        # frame 1 fails twice, then decodes
    frames = list(ep.decode_frames(capture, retries=3))
    assert [i for i, _ in frames] == [0, 1, 2]
    assert int(frames[1][1][0, 0, 0]) == 1        # the real frame 1, nothing skipped or shifted


def test_a_frame_that_cannot_be_decoded_is_an_error_not_a_shorter_clip():
    """Seen in the smoke run: OpenCV could not allocate one 4K frame, the tracker's
    own loader ended the stream early and a 2698-frame ledger came out of a
    2703-frame clip with exit code 0 - every later frame time silently shifted."""
    capture = _FakeCapture(5, fail={2: 99})
    with pytest.raises(SystemExit, match="frame 2"):
        list(ep.decode_frames(capture, retries=2))
    assert capture.released == 1


def test_extract_writes_a_complete_ledger(tmp_path, monkeypatch):
    _patch_tracker(monkeypatch, [
        fake_result([3], [person(540, 800)]),
        fake_result([3, 14], [person(540, 800), person(540, 1500)]),
        fake_result(None, [])])
    out = tmp_path / "pose" / "pose.jsonl"
    ep.main([str(tmp_path / "clip.mp4"), "-o", str(out), "--model", "yolo11x-pose.pt"])
    meta, frames = poseio.read_ledger(out)
    assert meta["schema"] == poseio.LEDGER_SCHEMA and meta["model"] == "yolo11x-pose.pt"
    assert (meta["fps"], meta["n_frames"], meta["width"], meta["height"]) == (30.0, 3, 1080, 1920)
    assert meta["keypoints"] == poseio.KEYPOINT_NAMES
    assert [p["track_id"] for p in frames[1]["people"]] == [3, 14]
    assert b"\r\n" not in out.read_bytes()          # JSON Lines stays LF on Windows


def test_model_falls_back_to_climbing_yolo_weights(tmp_path, monkeypatch):
    _patch_tracker(monkeypatch, [fake_result([1], [person(540, 800)])])
    monkeypatch.setenv("CLIMBING_YOLO_WEIGHTS", "env-weights.pt")
    out = tmp_path / "pose.jsonl"
    ep.main(["clip.mp4", "-o", str(out)])
    assert poseio.read_ledger(out)[0]["model"] == "env-weights.pt"


def test_model_without_flag_or_env_is_an_error(tmp_path, monkeypatch):
    monkeypatch.delenv("CLIMBING_YOLO_WEIGHTS", raising=False)
    with pytest.raises(SystemExit):
        ep.main(["clip.mp4", "-o", str(tmp_path / "pose.jsonl")])


def test_matching_ledger_is_reused_without_invoking_the_tracker(tmp_path, monkeypatch):
    video = tmp_path / "clip.mp4"
    weights = tmp_path / "weights.pt"
    video.write_bytes(b"source")
    weights.write_bytes(b"weights")
    out = tmp_path / "pose.jsonl"
    argv = [str(video), "-o", str(out), "--model", str(weights), "--fps", "30"]
    _patch_tracker(monkeypatch, [fake_result([1], [person(540, 800)])])
    ep.main(argv)

    def fail_tracker(*args, **kwargs):
        raise AssertionError("matching ledger must not run the GPU tracker")

    monkeypatch.setattr(ep, "iter_tracks", fail_tracker)
    ep.main(argv)
    monkeypatch.setattr(ep, "iter_tracks", lambda *args, **kwargs: iter([fake_result([1], [person(540, 800)])]))
    ep.main(argv + ["--no-resume"])
    assert poseio.read_ledger(out)[0]["n_frames"] == 1


# ---------- frame rate: time must not drift against the source ----------

@pytest.mark.parametrize("raw, expected", [
    (30.034077, 30.0),      # phone clips report a jittery average around the nominal rate
    (29.97003, 29.97),      # NTSC rates are real and must not be snapped to 30
    (59.94, 59.94),
    (23.5, 23.5),           # unknown rate: keep what was measured
])
def test_nominal_fps_snaps_to_the_common_rate_only_when_close(raw, expected):
    assert ep.nominal_fps(raw) == pytest.approx(expected)


def test_nominal_fps_snapping_is_idempotent():
    assert ep.nominal_fps(ep.nominal_fps(30.034077)) == 30.0
    assert ep.nominal_fps(30.0) == 30.0


def test_frame_times_follow_the_given_fps(tmp_path, monkeypatch):
    _patch_tracker(monkeypatch, [fake_result([1], [person(540, 800)])] * 51)
    out = tmp_path / "pose.jsonl"
    ep.main(["clip.mp4", "-o", str(out), "--model", "w.pt", "--fps", "25"])
    meta, frames = poseio.read_ledger(out)
    assert meta["fps"] == 25.0
    assert frames[50]["t"] == 2.0 and frames[1]["t"] == 0.04


def test_a_jittery_average_passed_with_fps_is_snapped_too(tmp_path, monkeypatch):
    """climbing-media-prep reports avg_frame_rate (30.034 for a 30 fps phone clip)."""
    _patch_tracker(monkeypatch, [fake_result([1], [person(540, 800)])] * 91)
    out = tmp_path / "pose.jsonl"
    ep.main(["clip.mp4", "-o", str(out), "--model", "w.pt", "--fps", "30.034077"])
    meta, frames = poseio.read_ledger(out)
    assert meta["fps"] == 30.0 and frames[90]["t"] == 3.0    # not 2.997
