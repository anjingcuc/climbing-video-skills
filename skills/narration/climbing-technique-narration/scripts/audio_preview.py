# -*- coding: utf-8 -*-
"""Create a complete standalone narration preview from real per-cue WAVs."""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Any

LEAD_S = 0.30
GAP_S = 0.45
OUTPUT_RATE = 22050


class AudioPreviewError(ValueError):
    """The enriched manifest or preview audio fails a delivery gate."""


def _nonempty(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AudioPreviewError(f"{field} must be non-empty text")
    return value.strip()


def validate_enriched(cues: Any) -> list[dict[str, Any]]:
    """Require every cue to have unique role, text, an existing WAV and dur > 0."""
    if not isinstance(cues, list) or not cues:
        raise AudioPreviewError("enriched narration must be a non-empty JSON array")
    seen: set[str] = set()
    for index, cue in enumerate(cues):
        if not isinstance(cue, dict):
            raise AudioPreviewError(f"cue {index} must be a JSON object")
        role = _nonempty(cue.get("role"), f"cue {index}.role")
        _nonempty(cue.get("text"), f"cue {role}.text")
        if role in seen:
            raise AudioPreviewError(f"duplicate role: {role}")
        seen.add(role)
        wav = _nonempty(cue.get("wav"), f"cue {role}.wav")
        if not Path(wav).expanduser().is_file():
            raise AudioPreviewError(f"missing wav for role {role}: {wav}")
        dur = cue.get("dur")
        if isinstance(dur, bool) or not isinstance(dur, (int, float)):
            raise AudioPreviewError(f"cue {role}.dur must be a number greater than 0")
        if not math.isfinite(float(dur)) or float(dur) <= 0:
            raise AudioPreviewError(f"cue {role}.dur must be greater than 0")
    return cues


def build_timeline(cues: Any) -> list[dict[str, Any]]:
    """Lay out every cue in manifest order, preserving role/text/wav/dur."""
    validate_enriched(cues)
    cursor = LEAD_S
    timed: list[dict[str, Any]] = []
    for source in cues:
        cue = dict(source)
        dur = float(cue["dur"])
        cue["start"] = round(cursor, 6)
        cue["end"] = round(cursor + dur, 6)
        timed.append(cue)
        cursor += dur + GAP_S
    return timed


def _ffmpeg() -> str:
    configured = os.environ.get("CLIMBING_FFMPEG", "ffmpeg")
    if Path(configured).is_file():
        return configured
    found = shutil.which(configured)
    if not found:
        raise AudioPreviewError(
            f"ffmpeg adapter not found: {configured}; install ffmpeg or set CLIMBING_FFMPEG"
        )
    return found


def _wav_duration(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as wav:
            rate = wav.getframerate()
            if rate <= 0:
                raise AudioPreviewError(f"invalid preview WAV sample rate: {path}")
            return wav.getnframes() / rate
    except (wave.Error, EOFError) as exc:
        raise AudioPreviewError(f"cannot read generated preview WAV {path}: {exc}") from exc


def render_preview(timed: list[dict[str, Any]], output_path: str | Path) -> Path:
    """Mix all cue WAVs at their timeline starts with ffmpeg adelay + amix."""
    if not timed:
        raise AudioPreviewError("cannot render an empty narration timeline")
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.stem + ".tmp.wav")
    if temporary.exists():
        temporary.unlink()

    inputs: list[str] = []
    filters: list[str] = []
    for index, cue in enumerate(timed):
        inputs.extend(["-i", str(Path(cue["wav"]).expanduser())])
        delay_ms = int(round(float(cue["start"]) * 1000))
        filters.append(f"[{index}:a]adelay=delays={delay_ms}:all=1[a{index}]")
    labels = "".join(f"[a{index}]" for index in range(len(timed)))
    total = float(timed[-1]["end"])
    filters.append(
        f"{labels}amix=inputs={len(timed)}:duration=longest:normalize=0:"
        f"dropout_transition=0,apad,atrim=duration={total:.6f}[out]"
    )
    command = [
        _ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
        *inputs, "-filter_complex", ";".join(filters), "-map", "[out]",
        "-ar", str(OUTPUT_RATE), "-ac", "1", "-c:a", "pcm_s16le", str(temporary),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError as exc:
        raise AudioPreviewError(f"failed to execute ffmpeg: {exc}") from exc
    if result.returncode != 0:
        temporary.unlink(missing_ok=True)
        detail = (result.stderr or result.stdout or "unknown ffmpeg error").strip()
        raise AudioPreviewError(f"narration preview ffmpeg failed: {detail[-1200:]}")
    if not temporary.is_file():
        raise AudioPreviewError("ffmpeg reported success but produced no narration preview WAV")

    actual = _wav_duration(temporary)
    tolerance = max(0.02, 2 / OUTPUT_RATE)
    if abs(actual - total) > tolerance:
        temporary.unlink(missing_ok=True)
        raise AudioPreviewError(
            f"narration preview duration mismatch: expected {total:.3f}s, got {actual:.3f}s"
        )
    temporary.replace(output)
    return output


def create_audio_preview(
    enriched_path: str | Path, out_dir: str | Path | None = None
) -> tuple[list[dict[str, Any]], Path, Path]:
    enriched_file = Path(enriched_path)
    cues = json.loads(enriched_file.read_text(encoding="utf-8"))
    timed = build_timeline(cues)
    destination = Path(out_dir) if out_dir else enriched_file.parent
    destination.mkdir(parents=True, exist_ok=True)
    preview = render_preview(timed, destination / "narration_preview.wav")
    timed_path = destination / "narration_timed.json"
    timed_path.write_text(json.dumps(timed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return timed, preview, timed_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("enriched", help="TTS narration_enriched.json")
    parser.add_argument("--out-dir", default=None, help="default: enriched manifest directory")
    args = parser.parse_args()
    timed, preview, timed_path = create_audio_preview(args.enriched, args.out_dir)
    print(f"wrote {timed_path} and {preview} ({len(timed)} cues, {timed[-1]['end']:.3f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
