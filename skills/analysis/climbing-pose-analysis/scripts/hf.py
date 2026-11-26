"""Run HyperFrames with one hidden console and a bounded browser-startup retry.

The CLI is pinned for reproducibility. A startup-only failure gets one retry
using an installed Chrome and (unless --gpu was explicit) software ANGLE.
Composition errors are returned immediately and never retried.
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

from procutil import NO_WINDOW

HF_VERSION = "0.9.84"
STARTUP_MARKERS = (
    "0x800700e8", "windows refused to start the browser", "networkservice",
    "failed to launch chrome", "chrome exited before", "browser process exited",
)


def system_chrome():
    candidates = [os.environ.get("HYPERFRAMES_BROWSER_PATH"),
                  r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                  r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                  r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate))
    for name in ("chrome", "chrome.exe", "msedge", "msedge.exe"):
        found = shutil.which(name)
        if found:
            return found
    return None


def is_startup_failure(returncode, log_text):
    if returncode == 0:
        return False
    text = log_text.lower()
    return any(marker in text for marker in STARTUP_MARKERS)


def run_once(cwd, hf_args, log_path, browser_path=None, software=False):
    batch = cwd / ".hf_run.cmd"
    inner = subprocess.list2cmdline(
        ["npx", "--yes", f"hyperframes@{HF_VERSION}"] + hf_args +
        (["--browser-gpu=software"] if software else []))
    batch.write_text(f'@{inner} > "{log_path}" 2>&1\n', encoding="utf-8")
    prefix = ""
    if browser_path:
        prefix = f"$env:HYPERFRAMES_BROWSER_PATH='{browser_path.replace(chr(39), chr(39) * 2)}'; "
    ps = (prefix + f"$p = Start-Process -FilePath 'cmd.exe' "
          f"-ArgumentList '/c','{batch}' -WorkingDirectory '{cwd}' "
          f"-WindowStyle Hidden -PassThru -Wait; exit $p.ExitCode")
    return subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                          creationflags=NO_WINDOW)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cwd", default=".")
    ap.add_argument("--tail", type=int, default=60, help="log lines to print")
    ap.add_argument("args", nargs=argparse.REMAINDER,
                    help="hyperframes args after --")
    a = ap.parse_args()
    hf_args = [x for x in a.args if x != "--"] or ["check"]
    cwd = Path(a.cwd).resolve()
    final_log = cwd / "hf_last.log"
    logs = []
    result = None
    try:
        for attempt in (1, 2):
            attempt_log = cwd / f"hf_last_attempt{attempt}.log"
            software = attempt == 2 and "--gpu" not in hf_args
            result = run_once(cwd, hf_args, attempt_log,
                              browser_path=system_chrome(),
                              software=software)
            text = attempt_log.read_text(encoding="utf-8", errors="replace") if attempt_log.exists() else ""
            logs.append(text)
            if attempt == 1 and is_startup_failure(result.returncode, text):
                print("[hf.py] Chrome startup failed; retry once with installed Chrome" +
                      (" + software ANGLE" if software else "") + ".")
                continue
            break
        combined = "\n[hf.py] retry log boundary\n".join(logs)
        final_log.write_text(combined, encoding="utf-8")
        print("\n".join(combined.splitlines()[-a.tail:]))
        sys.exit(result.returncode if result else 1)
    finally:
        (cwd / ".hf_run.cmd").unlink(missing_ok=True)


if __name__ == "__main__":
    main()
