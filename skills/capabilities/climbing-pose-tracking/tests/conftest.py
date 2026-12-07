"""pytest fixtures for the pose-tracking engine tests (runner: python -m pytest tests).

Runner-free helpers live in synth.py so stdlib unittest can import them too.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from synth import *  # noqa: E402,F401,F403
import synth  # noqa: E402


@pytest.fixture
def synth_ledger(tmp_path):
    """Ledger + subject of one climber (track 1) performing synth_spec()."""
    spec = synth.synth_spec()
    ledger = write_ledger(tmp_path / "pose.jsonl", spec)
    subject = write_subject(tmp_path / "subject.json", 1, None, len(spec))
    return ledger, subject
