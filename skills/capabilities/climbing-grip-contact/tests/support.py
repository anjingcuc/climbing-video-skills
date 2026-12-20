"""Hand-made inputs for the grip-contact tests. Standard library only.

GRIP itself is never run here: `make_stub_grip` writes a stand-in executable
that copies a synthetic session (tests build it with `grip_state`) into the
`--session` directory and prints a GRIP-shaped summary, recording every call.

The synthetic frame is 80x120 display pixels; GRIP "analysed" it on a 40x60
raster, so every analysis coordinate maps to display pixels by x2.
"""
from __future__ import annotations

import contextlib
import json
import os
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


# ---- synthetic pose + holds for the contact tests -------------------------
# A 400x600 frame; the climber's torso is 100 px, so the enter radii are
# 18 px for a hand and 27 px for a foot, and the mat starts at y = 540.
B_WIDTH, B_HEIGHT, B_TORSO, B_FPS = 400, 600, 100.0, 10.0
LIMBS = ("lh", "rh", "lf", "rf")
HOLD_A, HOLD_B, HOLD_TINY, HOLD_LOW = (1, [100, 100, 120, 120]), (2, [200, 300, 220, 320]), \
    (3, [300, 100, 302, 102]), (4, [190, 550, 210, 570])
STANDARD_HOLDS = [HOLD_A, HOLD_B, (HOLD_TINY[0], HOLD_TINY[1], False), HOLD_LOW]


def hex_of(rgb):
    return "#%02x%02x%02x" % tuple(rgb)


def holds_doc(entries=STANDARD_HOLDS, width=B_WIDTH, height=B_HEIGHT, clusters=None, of=None):
    """A complete holds document from (id, bbox[, usable]) triples.

    clusters: [(id, name, rgb)] colour clusters; of: {hold id: cluster id} (0 when left out).
    """
    own, clusters = of or {}, clusters or [(0, "Colored", [128, 128, 128])]
    colour = {cid: hex_of(rgb) for cid, _, rgb in clusters}
    holds = []
    for entry in entries:
        hid, (x0, y0, x1, y1) = entry[0], [float(v) for v in entry[1]]
        holds.append({"id": hid, "cluster": own.get(hid, 0), "kind": "Colored",
                      "x": (x0 + x1) / 2, "y": (y0 + y1) / 2, "bbox": [x0, y0, x1, y1],
                      "area": (x1 - x0) * (y1 - y0), "usable": entry[2] if len(entry) > 2 else True,
                      "color_hex": colour[own.get(hid, 0)], "contours": [], "outline_source": "bbox"})
    return {"schema": "climbing_holds_v1", "width": width, "height": height, "n_holds": len(holds),
            "source": {"image": "work/frames/frame.png", "image_sha256": "0" * 64, "session": "work/grip_session",
                       "size": {"full": [width, height], "analysis": [width, height]},
                       "params": {"max_dim": 3200, "min_area": 50.0}, "grip_params": {"analysis_max_dim": 3200},
                       "selected_cluster": None, "n_excluded": 0},
            "clusters": [{"id": cid, "name": name, "kind": "Colored", "rgb": list(rgb), "color_hex": hex_of(rgb),
                          "n_holds": sum(1 for h in holds if h["cluster"] == cid), "area_frac": 0.0}
                         for cid, name, rgb in clusters],
            "holds": holds}


# two coloured lines on the test wall: red = holds 1 and 4, black = holds 2 and the 3 px² sliver
COLOURED = dict(clusters=[(0, "红 red", [224, 131, 135]), (1, "黑 black", [46, 46, 52])],
                of={1: 0, 2: 1, 3: 1, 4: 0})
A, B, LOW = {"lh": (110, 110, 0.0)}, {"lf": (210, 310, 0.0)}, {"rf": (200, 560, 0.0)}
# a climb of the black line on the test wall: left hand parked on A for 10 frames; left foot on
# B at 1.0-1.4 s and again at 2.2-2.5 s; right hand on A at 1.5-1.7 s; right foot on LOW for
# only 3 frames (1.8-2.0 s); a right-hand sweep over B at 2.1 s
CLIMB = [A] * 10 + [B] * 5 + [{"rh": (110, 110, 0.0)}] * 3 + [LOW] * 3 + [{"rh": (210, 310, 2.0)}] + [B] * 4


def write_climb(tmp, spec=CLIMB, **holds_kwargs):
    """(holds path, contacts path) for a hand-made climb: the holds document is
    written directly, contacts.jsonl by the contacts engine."""
    import grip_contacts
    tmp = Path(tmp)
    holds_path, summary_path = tmp / "holds.json", tmp / "biomech.json"
    holds_path.write_text(json.dumps(holds_doc(**holds_kwargs)), encoding="utf-8")
    bio = biomech(spec)
    summary_path.write_text(json.dumps(bio), encoding="utf-8")
    ledger = write_ledger(tmp, bio)
    contacts = tmp / "contacts.jsonl"
    with open(os.devnull, "w", encoding="utf-8") as sink, contextlib.redirect_stdout(sink):
        code = grip_contacts.main([str(holds_path), str(summary_path), "-o", str(contacts), "--ledger", str(ledger)])
    assert code == 0, "the contacts engine did not write the hand-made climb"
    return holds_path, contacts


def biomech(spec, fps=B_FPS, torso=B_TORSO):
    """A biomechanics summary with only what contacts reads.

    spec: one item per frame - None (no pose), {limb: (x, y, speed[, support])}, or
    ({...}, False) for a frame in which the climber is on the mat (not climbing);
    a limb left out was not localised in that frame.
    """
    frames = []
    for i, item in enumerate(spec):
        limbs, climbing = (item, True) if isinstance(item, dict) or item is None else item
        support, tips = {}, {}
        for code in LIMBS:
            value = None if limbs is None else limbs.get(code)
            if value is None:
                support[code], tips[code] = False, {"xy": None, "speed": None}
            else:
                support[code] = bool(value[3]) if len(value) > 3 else False
                tips[code] = {"xy": [float(value[0]), float(value[1])], "speed": float(value[2])}
        frames.append({"i": i, "t": round(i / fps, 4), "state": None if limbs is None else "three_point",
                       "climbing": limbs is not None and climbing, "support": support, "limbs": tips})
    return {"schema": "climbing_biomech_v1", "source": {"main_track_id": 1}, "fps": fps,
            "n_frames": len(frames), "torso_px": torso, "frames": frames}


def write_ledger(tmp, bio, width=B_WIDTH, height=B_HEIGHT):
    """A raw main-track ledger matching biomech(); available tips have conf 0.9."""
    names = ["nose", "leye", "reye", "lear", "rear", "lsho", "rsho", "lel", "rel",
             "lwr", "rwr", "lhip", "rhip", "lknee", "rknee", "lank", "rank"]
    indices = {"lh": 9, "rh": 10, "lf": 15, "rf": 16}
    records = [{"kind": "meta", "schema": "climbing_pose_ledger_v1", "fps": bio["fps"],
                "n_frames": bio["n_frames"], "width": width, "height": height, "keypoints": names}]
    for i, frame in enumerate(bio["frames"]):
        people = []
        if frame["state"] is not None:
            kpts = [[0.0, 0.0, 0.9] for _ in names]
            for limb, index in indices.items():
                xy = frame["limbs"][limb]["xy"]
                kpts[index] = [*(xy or [0.0, 0.0]), 0.9 if xy is not None else 0.0]
            people.append({"track_id": bio["source"]["main_track_id"], "conf": 0.9,
                           "bbox": [0, 0, width, height], "kpts": kpts})
        records.append({"kind": "frame", "i": i, "t": frame["t"], "people": people})
    path = Path(tmp) / "pose.jsonl"
    path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    return path


# ---- synthetic camera motion (climbing-hold-map's climbing_camera_motion_v1) ----
# M maps a frame's display pixels onto the reference frame: x' = a*x + b*y + tx.
# The reference frame is the one holds.json was measured on.
IDENTITY = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]


def shift_x(dx):
    """A pure horizontal translation of dx px: x' = x + dx (the tripod was nudged)."""
    return [[1.0, 0.0, float(dx)], [0.0, 1.0, 0.0]]


def motion_doc(samples, n_frames, width=B_WIDTH, height=B_HEIGHT, fps=B_FPS, camera=("micro_shift", 20.0)):
    """Records of a motion file: the meta line and one frame record per
    (frame index, M) sample; M None marks a sampled frame with ok=false (no transform)."""
    first = samples[0][0]
    records = [{"schema": "climbing_camera_motion_v1", "kind": "meta", "video": "assets/clip.mp4",
                "video_sha256": "0" * 64, "width": width, "height": height, "fps": fps, "n_frames": n_frames,
                "reference": {"i": first, "t": first / fps, "path": "work/frames/ref.png", "sha256": "0" * 64},
                "model": "similarity",
                "camera": {"kind": camera[0], "max_shift_px": camera[1], "zoom_range": [1.0, 1.0]},
                "params": {"method": "ecc", "downscale": 480, "static_px": 3, "micro_shift_px": 40, "zoom_tol": 0.02}}]
    for i, M in samples:
        ok = M is not None
        records.append({"schema": "climbing_camera_motion_v1", "kind": "frame", "i": i, "t": i / fps,
                        "path": "work/frames/frame_%04d.png" % i, "sha256": "0" * 64, "role": "keyframe",
                        "ok": ok, "M": M, "shift_px": abs(M[0][2]) if ok else None, "zoom": 1.0 if ok else None,
                        "person_boxes": []})
    return records


def write_motion(tmp, records, name="motion.jsonl"):
    """Write motion records (see motion_doc) as JSON Lines, exactly as given."""
    path = Path(tmp) / name
    path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    return path
