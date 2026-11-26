import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import run  # noqa: E402


@pytest.mark.parametrize("cues", [
    [None],
    [{"role": "hook", "text": ""}],
    [{"role": "", "text": "难点"}],
])
def test_final_narration_rejects_malformed_cue_immediately(tmp_path, cues):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(cues), encoding="utf-8")
    with pytest.raises(run.AdapterError, match="role/text"):
        run._narration_gate(path, "final")


def test_final_narration_rejects_duplicate_role(tmp_path):
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"wav")
    cue = {"role": "hook", "text": "难点", "dur": 1.0, "wav": str(wav)}
    path = tmp_path / "dup.json"
    path.write_text(json.dumps([cue, dict(cue)]), encoding="utf-8")
    with pytest.raises(run.AdapterError, match="重复 role"):
        run._narration_gate(path, "final")
