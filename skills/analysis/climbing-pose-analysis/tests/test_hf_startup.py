import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import hf  # noqa: E402


def test_startup_error_retries_once_with_system_chrome_and_software(monkeypatch, tmp_path):
    calls = []

    def fake(cwd, args, log_path, browser_path=None, software=False):
        calls.append((browser_path, software))
        log_path.write_text("0x800700e8 NetworkService" if len(calls) == 1 else "check passed",
                            encoding="utf-8")
        return SimpleNamespace(returncode=1 if len(calls) == 1 else 0)

    monkeypatch.setattr(hf, "run_once", fake)
    monkeypatch.setattr(hf, "system_chrome", lambda: "C:/chrome.exe")
    monkeypatch.setattr(sys, "argv", ["hf.py", "--cwd", str(tmp_path), "--", "check"])
    with pytest.raises(SystemExit) as exit_info:
        hf.main()
    assert exit_info.value.code == 0
    assert calls == [("C:/chrome.exe", False), ("C:/chrome.exe", True)]
    assert "retry log boundary" in (tmp_path / "hf_last.log").read_text(encoding="utf-8")


def test_composition_error_does_not_retry(monkeypatch, tmp_path):
    calls = []

    def fake(cwd, args, log_path, browser_path=None, software=False):
        calls.append((browser_path, software))
        log_path.write_text("TypeError: invalid pose data", encoding="utf-8")
        return SimpleNamespace(returncode=2)

    monkeypatch.setattr(hf, "run_once", fake)
    monkeypatch.setattr(sys, "argv", ["hf.py", "--cwd", str(tmp_path), "--", "check"])
    with pytest.raises(SystemExit) as exit_info:
        hf.main()
    assert exit_info.value.code == 2
    assert len(calls) == 1


def test_startup_marker_requires_nonzero_exit():
    assert hf.is_startup_failure(1, "0x800700e8 NetworkService")
    assert not hf.is_startup_failure(0, "0x800700e8 NetworkService")
    assert not hf.is_startup_failure(2, "invalid composition")
    assert hf.HF_VERSION == "0.9.84"
