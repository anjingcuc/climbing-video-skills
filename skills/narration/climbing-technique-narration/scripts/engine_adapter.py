# -*- coding: utf-8 -*-
"""Thin subprocess adapters for the shared crux-explainer engines.

No book extraction or IndexTTS implementation is copied into this skill.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from audio_preview import validate_enriched
from narration_script import validate_script

SHARED_SCRIPTS_ENV = "CLIMBING_CRUX_SCRIPTS"
BOOK_PYTHON_ENV = "CLIMBING_BOOK_PYTHON"
TTS_PYTHON_ENV = "CLIMBING_TTS_PYTHON"
TTS_REPO_ENV = "CLIMBING_INDEX_TTS_REPO"
VOICE_SOURCE_ENV = "CLIMBING_ANJING_M4A"
SPEED_ENV = "CLIMBING_TTS_SPEED"
DEFAULT_SPEED = 1.15      # explainer pace (user 2026-11-25: 口播速度加快一些)
DEFAULT_SHARED_SCRIPTS = Path(
    r"C:\Users\anjing\.agents\skills\climbing-crux-explainer-jianying\scripts"
)
DEFAULT_TTS_PYTHON = Path(r"D:\workspace\AI-video-cut\.venv-tts\Scripts\python.exe")
DEFAULT_VOICE_SOURCE = Path(r"D:\workspace\anjing.m4a")


class AdapterError(RuntimeError):
    """A shared engine, runtime, input or output is unavailable/invalid."""


def shared_script(filename: str) -> Path:
    root = Path(os.environ.get(SHARED_SCRIPTS_ENV, str(DEFAULT_SHARED_SCRIPTS))).expanduser()
    script = root / filename
    if not script.is_file():
        raise AdapterError(
            f"shared engine adapter missing: {script}; "
            f"set {SHARED_SCRIPTS_ENV} to the crux-explainer scripts directory"
        )
    return script


def _executable(configured: str | Path, description: str) -> str:
    value = str(configured)
    if Path(value).is_file():
        return value
    found = shutil.which(value)
    if found:
        return found
    raise AdapterError(f"{description} not found: {value}")


def _run(command: list[str], engine: str) -> None:
    try:
        result = subprocess.run(command, check=False)
    except OSError as exc:
        raise AdapterError(f"failed to execute shared {engine} engine: {exc}") from exc
    if result.returncode != 0:
        raise AdapterError(f"shared {engine} engine failed with exit code {result.returncode}")


def run_book_pages(
    books_dir: str | Path,
    output: str | Path,
    tech: list[str] | None = None,
    keywords: list[str] | None = None,
    pages: int = 1,
    max_hits_per_book: int = 8,
) -> None:
    """Delegate legal-book page extraction to extract_book_pages.py."""
    script = shared_script("extract_book_pages.py")
    python = _executable(os.environ.get(BOOK_PYTHON_ENV, sys.executable), "book extraction Python")
    command = [
        python, str(script), str(books_dir),
        "--tech", *(tech or []), "--keyword", *(keywords or []),
        "-o", str(output), "--pages", str(pages),
        "--max-hits-per-book", str(max_hits_per_book),
    ]
    _run(command, "book-pages")


def run_tts(
    narration: str | Path,
    repo: str | Path | None,
    out_dir: str | Path,
    device: str = "auto",
    speed: float | None = None,
    keep_silence: bool = False,
) -> Path:
    """Delegate IndexTTS2 synthesis, then enforce complete enriched output.

    `speed` defaults to CLIMBING_TTS_SPEED or DEFAULT_SPEED: the shared engine
    keeps each raw take and time-stretches it with pitch/formants preserved.
    """
    script = shared_script("gen_narration.py")
    python = _executable(os.environ.get(TTS_PYTHON_ENV, str(DEFAULT_TTS_PYTHON)), "IndexTTS Python")
    repo_value = repo or os.environ.get(TTS_REPO_ENV)
    if not repo_value:
        raise AdapterError(
            f"IndexTTS repo must be supplied by the project with --repo or {TTS_REPO_ENV}"
        )
    repo_path = Path(repo_value).expanduser()
    if not repo_path.is_dir():
        raise AdapterError(f"IndexTTS repo directory not found: {repo_path}")

    narration_path = Path(narration)
    script_cues = json.loads(narration_path.read_text(encoding="utf-8"))
    validate_script(script_cues)
    destination = Path(out_dir)
    destination.mkdir(parents=True, exist_ok=True)
    ref = destination / "ref.wav"
    voice_source = Path(os.environ.get(VOICE_SOURCE_ENV, str(DEFAULT_VOICE_SOURCE))).expanduser()
    if not ref.is_file() and not voice_source.is_file():
        raise AdapterError(
            f"fixed voice reference is unavailable: reuse {ref} or provide anjing.m4a at "
            f"{voice_source} (override with {VOICE_SOURCE_ENV})"
        )

    pace = float(speed if speed is not None else os.environ.get(SPEED_ENV, DEFAULT_SPEED))
    if not 0.5 <= pace <= 2.0:
        raise AdapterError(f"narration speed must be within [0.5, 2.0], got {pace}")
    command = [
        python, str(script), str(narration_path), "--repo", str(repo_path),
        "--out-dir", str(destination), "--ref", str(ref),
        "--make-ref", str(voice_source), "--device", device,
        "--speed", "%.4f" % pace,
    ]
    if keep_silence:
        command.append("--keep-silence")
    _run(command, "IndexTTS2 narration")

    enriched_path = destination / "narration_enriched.json"
    if not enriched_path.is_file():
        raise AdapterError(f"shared IndexTTS2 engine did not write {enriched_path}")
    enriched = json.loads(enriched_path.read_text(encoding="utf-8"))
    validate_enriched(enriched)
    if len(enriched) != len(script_cues) or any(
        before.get("role") != after.get("role") or before.get("text") != after.get("text")
        for before, after in zip(script_cues, enriched)
    ):
        raise AdapterError("TTS enriched manifest changed or omitted cue role/text entries")
    return enriched_path
