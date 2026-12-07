"""run.py: one launcher, an explicit interpreter, everything else forwarded verbatim."""
import sys

import pytest

import run as launcher


@pytest.fixture
def other_python(tmp_path):
    """A stand-in for the pose environment's interpreter: a real file, not this one."""
    path = tmp_path / "env" / "python.exe"
    path.parent.mkdir()
    path.write_bytes(b"")
    return str(path)


@pytest.fixture
def reexec(monkeypatch):
    """Capture the re-execution instead of starting a process; returns the calls."""
    calls = []
    monkeypatch.setattr(launcher.subprocess, "call", lambda cmd, **kw: calls.append((cmd, kw)) or 7)
    return calls


def _cmd(call):
    return call[0]


# ---------- which interpreter runs the engine ----------

def test_resolve_python_prefers_the_flag_over_the_env():
    assert launcher.resolve_python("flag-python", {"CLIMBING_PYTHON_POSE": "env-python"}) == "flag-python"


def test_resolve_python_falls_back_to_the_env():
    assert launcher.resolve_python(None, {"CLIMBING_PYTHON_POSE": "env-python"}) == "env-python"


def test_resolve_python_falls_back_to_the_current_interpreter():
    assert launcher.resolve_python(None, {}) == sys.executable


# ---------- dispatch ----------

def test_current_interpreter_runs_the_command_in_process(monkeypatch, capsys):
    monkeypatch.delenv(launcher.ENV_PYTHON, raising=False)
    with pytest.raises(SystemExit) as stop:
        launcher.main(["extract", "--help"])
    assert stop.value.code == 0
    assert "--model" in capsys.readouterr().out          # the engine's own help, not the launcher's


def test_other_interpreter_is_re_executed_with_the_same_arguments(other_python, reexec):
    rc = launcher.main(["--python", other_python, "extract", "clip.mp4", "-o", "out.jsonl", "--model", "w.pt"])
    assert rc == 7                                       # the engine's exit code is passed through
    cmd = _cmd(reexec[0])
    assert cmd[0] == other_python
    assert cmd[1].endswith("extract_pose.py")
    assert cmd[2:] == ["clip.mp4", "-o", "out.jsonl", "--model", "w.pt"]


def test_re_execution_keeps_the_console_so_engine_output_is_not_lost(other_python, reexec):
    """CREATE_NO_WINDOW gives the child no console, and a console stdout handle it
    cannot write to: the engine's output and --help silently vanished."""
    launcher.main(["--python", other_python, "extract"])
    assert "creationflags" not in reexec[0][1]


def test_env_interpreter_is_re_executed_too(other_python, reexec, monkeypatch):
    monkeypatch.setenv(launcher.ENV_PYTHON, other_python)
    assert launcher.main(["extract", "x"]) == 7
    assert _cmd(reexec[0])[0] == other_python


def test_python_flag_accepts_the_equals_form(other_python, reexec):
    launcher.main([f"--python={other_python}", "extract"])
    assert _cmd(reexec[0])[0] == other_python


def test_python_flag_wins_over_the_env(other_python, reexec, monkeypatch):
    monkeypatch.setenv(launcher.ENV_PYTHON, "ignored-python")
    launcher.main(["--python", other_python, "extract"])
    assert _cmd(reexec[0])[0] == other_python


def test_unknown_command_is_an_error(capsys):
    with pytest.raises(SystemExit) as stop:
        launcher.main(["render"])
    assert stop.value.code == 2
    assert "render" in capsys.readouterr().err


def test_missing_interpreter_is_a_clear_error(tmp_path, capsys):
    with pytest.raises(SystemExit) as stop:
        launcher.main(["--python", str(tmp_path / "nope" / "python.exe"), "extract"])
    assert stop.value.code == 2
    assert "--python" in capsys.readouterr().err


def test_launcher_help_lists_the_commands(capsys):
    assert launcher.main(["--help"]) == 0
    assert "extract" in capsys.readouterr().out
