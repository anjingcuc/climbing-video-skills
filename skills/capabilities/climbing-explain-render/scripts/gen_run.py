# -*- coding: utf-8 -*-
"""Dispatcher for the optional MAGI-2 generated-angle branch."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys


HERE = Path(__file__).resolve().parent
STEPS = {"plan": "plan_shots.py", "refs": "make_refs.py", "generate": "libtv_gen.py",
         "composite": "gen_composite.py"}


def forward(script, argv, python=None):
    return subprocess.call([python or sys.executable, str(HERE / script), *argv])


def main(argv=None):
    raw = list(sys.argv[1:] if argv is None else argv)
    if not raw or raw[0] in ("-h", "--help"):
        print("usage: run.py gen <%s> ..." % "|".join(STEPS))
        return 0
    step, rest = raw[0], raw[1:]
    if step not in STEPS:
        print("unknown gen step %r; expected %s" % (step, ", ".join(STEPS)), file=sys.stderr)
        return 2
    return forward(STEPS[step], rest)


if __name__ == "__main__":
    raise SystemExit(main())
