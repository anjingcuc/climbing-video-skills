# -*- coding: utf-8 -*-
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from engine_adapter import AdapterError, shared_script  # noqa: E402


def test_missing_shared_adapter_fails_with_override_hint(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIMBING_CRUX_SCRIPTS", str(tmp_path))
    with pytest.raises(AdapterError) as caught:
        shared_script("gen_narration.py")
    message = str(caught.value)
    assert "gen_narration.py" in message
    assert "CLIMBING_CRUX_SCRIPTS" in message
