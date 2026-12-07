"""Hand-made inputs for the grip-contact tests. Standard library only.

GRIP itself is never run here: `make_stub_grip` writes a stand-in executable
that copies a synthetic session (tests build it with `grip_state`) into the
`--session` directory and prints a GRIP-shaped summary, recording every call.

The synthetic frame is 80x120 display pixels; GRIP "analysed" it on a 40x60
raster, so every analysis coordinate maps to display pixels by x2.
"""
from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SKILL = TESTS.parent
SCRIPTS = SKILL / "scripts"
FIXTURES = TESTS / "fixtures"
sys.path.insert(0, str(SCRIPTS))

AW, AH, FW, FH = 40, 60, 80, 120

# half-open rectangles of each synthetic hold on the analysis raster
HOLD_RECTS = {
    7: [(4, 10, 10, 15)],                 # 6x5 block, one outline
    2: [(20, 30, 24, 34), (30, 30, 32, 32)],  # two blobs: a 4x4 and a 2x2
    9: [(12, 50, 13, 52)],                # 1x2 sliver: too thin for an outline
    5: [(36, 2, 39, 5)],                  # removed by the operator (excluded)
}
HOLD_CLUSTER = {7: 0, 2: 1, 9: 1, 5: 1}
HOLD_KIND = {7: "Colored", 2: "Black", 9: "Black", 5: "Black"}
CLUSTERS = [  # id = position, the way GRIP writes them
    {"kind": "Colored", "hue": 20.0, "ab": [36.5, 13.3], "rgb": [224, 131, 135], "holds": [7], "area": 30},
    {"kind": "Black", "hue": -1.0, "ab": [0.0, 0.0], "rgb": [46, 46, 52], "holds": [2, 9, 5], "area": 24},
]
STDOUT_CLUSTERS = [
    {"ab": [36.5, 13.3], "area_frac": 60.0, "count": 1, "holds": [7], "hue": 20.0, "id": 0,
     "name": "红 red", "rgb": [224, 131, 135]},
    {"ab": [0.0, 0.0], "area_frac": 40.0, "count": 3, "holds": [2, 9, 5], "hue": -1.0, "id": 1,
     "name": "黑 black", "rgb": [46, 46, 52]},
]


def pixels(rect):
    x0, y0, x1, y1 = rect
    return [y * AW + x for y in range(y0, y1) for x in range(x0, x1)]


def grip_state(image, excluded=(5,), selected=None, max_dim=3200):
    """A GRIP session state.json: exact geometry plus the pixel masks."""
    holds = []
    for hid, rects in HOLD_RECTS.items():
        px = [p for rect in rects for p in pixels(rect)]
        xs, ys = [p % AW for p in px], [p // AW for p in px]
        holds.append({"id": hid, "label": hid, "own_pixels": px, "area": len(px),
                      "bbox": [min(xs), min(ys), max(xs) + 1, max(ys) + 1],
                      "centroid": [sum(xs) / len(xs), sum(ys) / len(ys)],
                      "hue": 20.0, "ab": [36.5, 13.3], "sat": 0.5, "val": 0.8, "purity": 1.0,
                      "kind": HOLD_KIND[hid], "cluster": HOLD_CLUSTER[hid], "lasso": False})
    return {"image": str(image), "fw": FW, "fh": FH, "aw": AW, "ah": AH, "wall_v": 0.5,
            "wall_s": 0.05, "timing_ms": 1.0,
            "params": {"analysis_max_dim": max_dim, "wall_k": 5.5},
            "selected": selected, "excluded": list(excluded), "holds": holds,
            "clusters": [dict(c) for c in CLUSTERS]}


def grip_stdout(image, session, excluded=(5,), selected=None, actions=None):
    """What GRIP prints on stdout after analyze / edit: a rounded summary."""
    state = grip_state(image, excluded, selected)
    doc = {"clusters": [dict(c) for c in STDOUT_CLUSTERS],
           "excluded": list(excluded), "hint": "edit --select <cluster_id> ...",
           "holds": [{"id": h["id"], "cluster": h["cluster"], "kind": h["kind"], "area": h["area"],
                      "bbox_norm": [round(v / d, 3) for v, d in zip(h["bbox"], (AW, AH, AW, AH))],
                      "lasso": False} for h in sorted(state["holds"], key=lambda h: h["id"])],
           "image": str(image), "selected": selected, "session": str(session),
           "size": {"analysis": [AW, AH], "full": [FW, FH]}, "timing_ms": 1.0}
    if actions is not None:
        doc["actions"] = actions
    return doc


def make_stub_grip(folder, state=None, stdout=None, exit_code=0, stderr=""):
    """A stand-in for climb-cli: `analyze` / `edit` both install `state` into
    --session and print `stdout`; each call is appended to <session>/calls.txt."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "state.json").write_text(json.dumps(state or grip_state("frame.png")), encoding="utf-8")
    (folder / "stdout.json").write_text(json.dumps(stdout or grip_stdout("frame.png", "session"),
                                                   ensure_ascii=False), encoding="utf-8")
    script = folder / "stub_grip.py"
    script.write_text(textwrap.dedent("""
        import json, os, shutil, sys
        sys.stdout.reconfigure(encoding="utf-8")
        here = os.path.dirname(os.path.abspath(__file__))
        argv = sys.argv[1:]
        session = argv[argv.index("--session") + 1] if "--session" in argv else None
        if session:
            os.makedirs(session, exist_ok=True)
            shutil.copy(os.path.join(here, "state.json"), os.path.join(session, "state.json"))
            with open(os.path.join(session, "calls.txt"), "a", encoding="utf-8") as handle:
                handle.write(json.dumps(argv) + "\\n")
        sys.stderr.write(os.environ.get("STUB_GRIP_STDERR", ""))
        if os.environ.get("STUB_GRIP_FAIL"):
            sys.exit(int(os.environ["STUB_GRIP_FAIL"]))
        with open(os.path.join(here, "stdout.json"), encoding="utf-8") as handle:
            sys.stdout.write(handle.read())
    """).lstrip(), encoding="utf-8")
    exe = folder / "stub_grip.cmd"
    exe.write_text('@"%s" -B "%s" %%*\n' % (sys.executable, script), encoding="utf-8")
    return exe


def calls(session):
    """Every argv the stub was called with, oldest first."""
    path = Path(session) / "calls.txt"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def set_stub(folder, **kwargs):
    """Change what an existing stub installs / prints (state, stdout, ...)."""
    folder = Path(folder)
    if "state" in kwargs:
        (folder / "state.json").write_text(json.dumps(kwargs["state"]), encoding="utf-8")
    if "stdout" in kwargs:
        (folder / "stdout.json").write_text(json.dumps(kwargs["stdout"], ensure_ascii=False), encoding="utf-8")
