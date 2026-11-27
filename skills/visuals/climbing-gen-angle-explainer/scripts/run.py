# -*- coding: utf-8 -*-
"""run.py — thin dispatcher for the generated-angle explainer (branch C).

Every step is one script; this only resolves paths and forwards arguments.
Shared implementations stay in their owners:
  real layer   climbing-pose-overlay-explainer/scripts/gen_explainer.py  (CLIMBING_OVERLAY_SCRIPTS)
  flow solver  climbing-crux-explainer-jianying/scripts/flow_retime.py   (CLIMBING_CRUX_SCRIPTS, via the overlay)
  hyperframes  hf_run.py (pinned 0.8.6, copied from the overlay skill)

  python run.py <step> ...        step = plan | real | refs | gen | fit | check | composite | hf | finalize
Run `check` with the climb environment (ultralytics); everything else runs on any Python 3.9+.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parent.parent
OVERLAY = Path(os.environ.get("CLIMBING_OVERLAY_SCRIPTS", SKILLS / "climbing-pose-overlay-explainer" / "scripts"))
CHECK_PY = os.environ.get("CLIMBING_GEN_PYTHON", "")


def fwd(script, argv):
    cmd = [sys.executable, str(HERE / script), *argv]
    return subprocess.call(cmd)


def real(argv):
    gen = OVERLAY / "gen_explainer.py"
    if not gen.is_file():
        print("overlay generator missing: %s (set CLIMBING_OVERLAY_SCRIPTS)" % gen, file=sys.stderr)
        return 2
    return subprocess.call([sys.executable, str(gen), *argv])


def check(argv):
    py = CHECK_PY or sys.executable
    return subprocess.call([py, str(HERE / "check_shots.py"), *argv])


def hf(argv):
    return subprocess.call([sys.executable, str(HERE / "hf_run.py"), *argv])


def fit(argv):
    # the timeline end is the real layer's duration; forward the caller's argv untouched
    if "--duration" in argv:
        return fwd("fit_shots.py", argv)
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--shots", required=True)
    ns, _ = ap.parse_known_args(argv)
    import re
    text = (Path(ns.shots).parent / "real" / "data.js").read_text(encoding="utf-8")
    m = re.search(r"\"dur\":\s*([0-9.]+)", text)
    if not m:
        print("cannot read duration from real/data.js; run the real layer first or pass --duration", file=sys.stderr)
        return 2
    return fwd("fit_shots.py", [*argv, "--duration", m.group(1)])


STEPS = {
    "plan": ("plan_shots.py", fwd), "real": (None, real), "refs": ("make_refs.py", fwd), "gen": ("libtv_gen.py", fwd),
    "fit": (None, fit), "check": (None, check), "composite": ("gen_composite.py", fwd), "hf": (None, hf),
    "finalize": ("finalize.py", fwd),
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print("usage: run.py <%s> ..." % "|".join(STEPS))
        return 0
    step, argv = sys.argv[1], sys.argv[2:]
    if step not in STEPS:
        print("unknown step %r; expected one of %s" % (step, ", ".join(STEPS)), file=sys.stderr)
        return 2
    script, fn = STEPS[step]
    return fn(argv) if script is None else fwd(script, argv)


if __name__ == "__main__":
    sys.exit(main())
