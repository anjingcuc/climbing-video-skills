"""Run a pinned HyperFrames CLI with one hidden console (no npx resolution).

Why a local runner: the shared pose-skill `hf.py` is edited by other branches
(2026-11-23 it moved to 0.9.84 mid-run; 0.9.84 then hung on "Checking
browser..." behind another process's chrome-headless-shell install), so a
render that passed `check` under one version must not silently switch
versions before `render`. This runner resolves the cached install of
HF_VERSION in the npx cache and calls its bin directly; npx is only the
fallback when that version is not cached yet.

Usage:
  python hf_run.py --cwd <project> [--tail 40] [--bin <hyperframes.mjs>] -- check | snapshot ... | render
"""
import argparse
import glob
import json
import os
import subprocess
import sys
from pathlib import Path

HF_VERSION = "0.8.6"
NO_WINDOW = 0x08000000


def cached_bin(version, environ=None):
    env = os.environ if environ is None else environ
    override = env.get("HYPERFRAMES_BIN")
    if override and Path(override).is_file():
        return Path(override)
    local = env.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    for pj in glob.glob(str(Path(local) / "npm-cache" / "_npx" / "*" / "node_modules" / "hyperframes" / "package.json")):
        try:
            if json.loads(Path(pj).read_text(encoding="utf-8")).get("version") == version:
                bin_ = Path(pj).parent / "bin" / "hyperframes.mjs"
                if bin_.is_file():
                    return bin_
        except (OSError, ValueError):
            continue
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cwd", default=".")
    ap.add_argument("--tail", type=int, default=60)
    ap.add_argument("--bin", default=None)
    ap.add_argument("args", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    hf_args = [x for x in a.args if x != "--"] or ["check"]
    cwd = Path(a.cwd).resolve()
    log = cwd / "hf_last.log"
    batch = cwd / ".hf_run.cmd"
    bin_ = Path(a.bin) if a.bin else cached_bin(HF_VERSION)
    if bin_ is not None:
        inner = subprocess.list2cmdline(["node", str(bin_), *hf_args])
    else:
        inner = subprocess.list2cmdline(["npx", "--yes", "hyperframes@%s" % HF_VERSION, *hf_args])
    batch.write_text(f'@{inner} > "{log}" 2>&1\n', encoding="utf-8")
    ps = (f"$p = Start-Process -FilePath 'cmd.exe' -ArgumentList '/c','{batch}' "
          f"-WorkingDirectory '{cwd}' -WindowStyle Hidden -PassThru -Wait; exit $p.ExitCode")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=NO_WINDOW)
    batch.unlink(missing_ok=True)
    if log.exists():
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
        print("\n".join(lines[-a.tail:]))
    sys.exit(r.returncode)


if __name__ == "__main__":
    main()
