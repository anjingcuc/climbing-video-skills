# -*- coding: utf-8 -*-
import json
import sys
import wave
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from audio_preview import (  # noqa: E402
    AudioPreviewError,
    build_timeline,
    create_audio_preview,
)


def small_wav(path: Path, duration: float, rate: int = 22050) -> Path:
    """Create a real PCM WAV; no TTS model or external fixture is needed."""
    frames = int(round(duration * rate))
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"\x00\x00" * frames)
    return path


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as wav:
        return wav.getnframes() / wav.getframerate()


def test_preview_uses_real_wavs_and_expected_deterministic_duration(tmp_path):
    first = small_wav(tmp_path / "hook.wav", 0.20)
    second = small_wav(tmp_path / "step1.wav", 0.30)
    enriched = [
        {"role": "hook", "text": "开场", "wav": str(first), "dur": 0.20},
        {"role": "step1", "text": "第一步", "wav": str(second), "dur": 0.30,
         "focus": "hips", "zoom": 1.6},
    ]
    manifest = tmp_path / "narration_enriched.json"
    manifest.write_text(json.dumps(enriched, ensure_ascii=False), encoding="utf-8")

    timed, preview, timed_path = create_audio_preview(manifest, tmp_path / "preview")
    saved = json.loads(timed_path.read_text(encoding="utf-8"))
    assert saved == timed
    assert [cue["role"] for cue in timed] == ["hook", "step1"]
    assert timed[0]["start"] == pytest.approx(0.30)
    assert timed[0]["end"] == pytest.approx(0.50)
    assert timed[1]["start"] == pytest.approx(0.95)  # previous end + 0.45 gap
    assert timed[1]["end"] == pytest.approx(1.25)
    assert timed[1]["focus"] == "hips" and timed[1]["zoom"] == 1.6
    for before, after in zip(enriched, timed):
        assert (after["role"], after["text"], after["wav"], after["dur"]) == (
            before["role"], before["text"], before["wav"], before["dur"]
        )
    assert preview.is_file()
    # 0.30 lead + 0.20 audio + 0.45 gap + 0.30 audio = 1.25 real seconds.
    assert wav_duration(preview) == pytest.approx(1.25, abs=0.02)


def test_missing_wav_fails_before_any_preview_is_written(tmp_path):
    manifest = tmp_path / "narration_enriched.json"
    manifest.write_text(json.dumps([
        {"role": "hook", "text": "不能丢", "wav": str(tmp_path / "missing.wav"), "dur": 0.2}
    ], ensure_ascii=False), encoding="utf-8")
    with pytest.raises(AudioPreviewError, match="missing wav for role hook"):
        create_audio_preview(manifest, tmp_path / "preview")
    assert not (tmp_path / "preview" / "narration_preview.wav").exists()
    assert not (tmp_path / "preview" / "narration_timed.json").exists()


@pytest.mark.parametrize("duration", [0, -0.1, None, True])
def test_invalid_duration_fails(tmp_path, duration):
    wav = small_wav(tmp_path / "cue.wav", 0.1)
    with pytest.raises(AudioPreviewError, match="dur"):
        build_timeline([{"role": "hook", "text": "文本", "wav": str(wav), "dur": duration}])
