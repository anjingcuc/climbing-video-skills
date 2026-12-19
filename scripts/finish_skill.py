#!/usr/bin/env python3
"""Run one skill's tests, install it, then verify the whole climbing suite."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
GROUPS = ("entries", "capabilities")


def discover(name):
    for group in GROUPS:
        path = ROOT / "skills" / group / name
        if path.is_dir():
            return path
    raise ValueError("unknown climbing skill: " + name)


def run_command(command, dry_run=False):
    print("+", " ".join(map(str, command)), flush=True)
    if dry_run:
        return 0
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run(command, cwd=ROOT, env=env, check=False).returncode


def test_command(skill):
    if (skill / "tests" / "conftest.py").is_file():
        python = os.environ.get("CLIMBING_PYTHON_POSE") or sys.executable
        return [python, "-B", "-m", "pytest", str(skill / "tests"), "-q"]
    return [sys.executable, "-B", "-m", "unittest", "discover", "-s",
            str(skill / "tests"), "-p", "test_*.py"]


def finish(names, dry_run=False):
    skills = [discover(name) for name in names]
    for skill in skills:
        code = run_command(test_command(skill), dry_run)
        if code:
            return code
    code = run_command([sys.executable, "-B", "-m", "unittest", "discover", "scripts/tests"], dry_run)
    if code:
        return code
    install = [sys.executable, "-B", "scripts/install.py"]
    for skill in skills:
        install += ["--skill", skill.name]
    code = run_command(install, dry_run)
    if code:
        return code
    code = run_command([sys.executable, "-B", "scripts/install.py", "--check", "--strict"], dry_run)
    if code:
        return code
    return run_command([sys.executable, "-B", "scripts/check_skills.py"], dry_run)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill", action="append", dest="names",
                        help="skill to finish; repeat for several skills, omit for all")
    parser.add_argument("--dry-run", action="store_true", help="print commands without running them")
    args = parser.parse_args(argv)
    names = args.names or sorted(path.name for group in GROUPS
                                for path in (ROOT / "skills" / group).iterdir() if path.is_dir())
    try:
        return finish(names, args.dry_run)
    except ValueError as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
