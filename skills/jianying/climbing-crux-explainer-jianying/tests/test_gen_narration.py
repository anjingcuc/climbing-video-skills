# -*- coding: utf-8 -*-
"""Regression: reference cutting must pass ffmpeg input with -i."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from gen_narration import cut_ref  # noqa: E402


def test_cut_ref_uses_ffmpeg_input_flag(monkeypatch, tmp_path):
    calls = []

    class R:
        def __init__(self, stderr=""):
            self.stderr = stderr

    def run(cmd, **kwargs):
        calls.append(cmd)
        if "silencedetect" in " ".join(cmd):
            return R("silence_start: 0.0\nsilence_end: 20.0")
        return R()

    monkeypatch.setattr("subprocess.run", run)
    src, out = tmp_path / "voice.m4a", tmp_path / "ref.wav"
    cut_ref(src, out, want_s=10)
    cmd = calls[-1]
    assert "-i" in cmd
    assert cmd[cmd.index("-i") + 1] == str(src)
    assert cmd[-1] == str(out)
