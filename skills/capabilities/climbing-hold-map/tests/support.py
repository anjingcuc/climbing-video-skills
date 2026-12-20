"""Hand-made inputs for the hold-map tests. numpy + OpenCV only (no GRIP, no GPU).

`make_fake_grip` writes a stand-in climb-cli: `analyze` installs a synthetic
session for the named image, `edit --add` cuts a synthetic hold out of the
region it is given, and every call is recorded. The synthetic frame is 400x600
display pixels; GRIP "analysed" it on a 200x300 raster, so every analysis
coordinate maps to display pixels by x2.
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

AW, AH, FW, FH = 200, 300, 400, 600
FPS = 30.0
IDENTITY = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]

RED = {"id": 0, "kind": "Colored", "hue": 25.0, "ab": [40.0, 20.0], "rgb": [220, 80, 70], "name": "红 red"}
DARK_RED = {"id": 1, "kind": "Colored", "hue": 20.0, "ab": [44.0, 18.0], "rgb": [200, 60, 60], "name": "深红 dark red"}
BLACK = {"id": 2, "kind": "Black", "hue": -1.0, "ab": [0.0, 0.0], "rgb": [46, 46, 52], "name": "黑 black"}


def pixels(rects):
    return [y * AW + x for x0, y0, x1, y1 in rects for y in range(y0, y1) for x in range(x0, x1)]


def grip_hold(hid, rects, cluster, kind="Colored", ab=None, hue=None):
    px = pixels(rects)
    xs, ys = [p % AW for p in px], [p // AW for p in px]
    return {"id": hid, "label": 0, "own_pixels": px, "area": len(px),
            "bbox": [min(xs), min(ys), max(xs) + 1, max(ys) + 1],
            "centroid": [sum(xs) / len(xs), sum(ys) / len(ys)], "hue": hue or 0.0,
            "ab": list(ab or [0.0, 0.0]), "sat": 0.5, "val": 0.5, "purity": 1.0,
            "kind": kind, "cluster": cluster, "lasso": False}


def grip_state(image, holds, clusters, excluded=(), selected=None, erased=()):
    """A GRIP session state.json for `image` with exact geometry and pixel masks."""
    return {"image": str(image), "fw": FW, "fh": FH, "aw": AW, "ah": AH, "wall_v": 0.6, "wall_s": 0.1,
            "timing_ms": 1.0, "params": {"analysis_max_dim": 3200, "color_tol_ab": 14.0},
            "selected": selected, "excluded": list(excluded), "erased": list(erased),
            "person": None, "holds": holds, "clusters": clusters}


def grip_summary(state):
    """What climb-cli prints for a session: clusters with names, holds with normalised boxes."""
    total = sum(h["area"] for h in state["holds"]) or 1
    return {
        "session": "fake", "image": state["image"], "size": {"full": [FW, FH], "analysis": [AW, AH]},
        "selected": state["selected"], "excluded": state["excluded"], "erased": state["erased"],
        "clusters": [{"id": c["id"], "name": c["name"], "count": len(c["holds"]),
                      "area_frac": round(100.0 * c["area"] / total, 1), "hue": c["hue"], "ab": c["ab"],
                      "rgb": c["rgb"], "holds": c["holds"]} for c in state["clusters"]],
        "holds": [{"id": h["id"], "cluster": h["cluster"], "kind": h["kind"],
                   "bbox_norm": [round(h["bbox"][0] / AW, 3), round(h["bbox"][1] / AH, 3),
                                 round(h["bbox"][2] / AW, 3), round(h["bbox"][3] / AH, 3)],
                   "area": h["area"], "lasso": False} for h in state["holds"]],
    }


def with_cluster_lists(holds, clusters):
    """Give each cluster its `holds` list and `area` the way GRIP stores them."""
    for c in clusters:
        c["holds"] = [h["id"] for h in holds if h["cluster"] == c["id"]]
        c["area"] = sum(h["area"] for h in holds if h["cluster"] == c["id"])
    return clusters


def make_fake_grip(folder, states):
    """A stand-in climb-cli: `analyze <image>` installs states[<image name>]; `edit --add`
    cuts a synthetic hold out of the region; every argv is recorded in calls.txt."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "states.json").write_text(json.dumps({k: v for k, v in states.items()}), encoding="utf-8")
    script = folder / "fake_grip.py"
    script.write_text(textwrap.dedent("""
        import json, os, struct, sys, zlib
        here = os.path.dirname(os.path.abspath(__file__))
        argv = sys.argv[1:]
        states = json.load(open(os.path.join(here, "states.json"), encoding="utf-8"))
        AW, AH, FW, FH = 200, 300, 400, 600

        def png():
            def chunk(t, d):
                return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
            raw = b"".join(b"\\x00" + b"\\x80" * 4 for _ in range(4))
            return b"\\x89PNG\\r\\n\\x1a\\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")

        def summary(state):
            total = sum(h["area"] for h in state["holds"]) or 1
            return {"session": "fake", "image": state["image"], "size": {"full": [FW, FH], "analysis": [AW, AH]},
                    "selected": state["selected"], "excluded": state["excluded"], "erased": state["erased"],
                    "clusters": [{"id": c["id"], "name": c["name"], "count": len(c["holds"]), "area_frac": round(100.0 * c["area"] / total, 1),
                                  "hue": c["hue"], "ab": c["ab"], "rgb": c["rgb"], "holds": c["holds"]} for c in state["clusters"]],
                    "holds": [{"id": h["id"], "cluster": h["cluster"], "kind": h["kind"], "area": h["area"], "lasso": False} for h in state["holds"]]}

        def recount(state):
            for c in state["clusters"]:
                c["holds"] = [h["id"] for h in state["holds"] if h["cluster"] == c["id"]]
                c["area"] = sum(h["area"] for h in state["holds"] if h["cluster"] == c["id"])

        def add(state, spec):
            x0, y0, x1, y1 = [float(v) for v in spec.split(",")]
            rx0, ry0, rx1, ry1 = int((x0 + 0.25 * (x1 - x0)) * AW), int((y0 + 0.25 * (y1 - y0)) * AH), int((x0 + 0.75 * (x1 - x0)) * AW), int((y0 + 0.75 * (y1 - y0)) * AH)
            if rx1 - rx0 < 2 or ry1 - ry0 < 2:
                return
            px = [y * AW + x for y in range(ry0, ry1) for x in range(rx0, rx1)]
            cx, cy = sum(p % AW for p in px) / len(px), sum(p // AW for p in px) / len(px)
            for h in state["holds"]:
                if abs(h["centroid"][0] - cx) < 8 and abs(h["centroid"][1] - cy) < 8:
                    return
            colored = [c for c in state["clusters"] if c["kind"] == "Colored"]
            cid = colored[0]["id"] if colored else state["clusters"][0]["id"]
            hid = max([h["id"] for h in state["holds"]] + [-1]) + 1
            state["holds"].append({"id": hid, "label": 0, "own_pixels": px, "area": len(px), "bbox": [rx0, ry0, rx1, ry1],
                                   "centroid": [cx, cy], "hue": 25.0, "ab": [40.0, 20.0], "sat": 0.5, "val": 0.5, "purity": 1.0,
                                   "kind": "Colored", "cluster": cid, "lasso": True})
            recount(state)

        if argv[0] == "analyze":
            image = argv[1]
            session = argv[argv.index("--session") + 1]
            os.makedirs(session, exist_ok=True)
            state = json.loads(json.dumps(states.get(os.path.basename(image), states["_default"])))
            open(os.path.join(session, "state.json"), "w", encoding="utf-8").write(json.dumps(state))
            open(os.path.join(session, "analysis.png"), "wb").write(png())
            print(json.dumps(summary(state)))
        elif argv[0] == "edit":
            session = argv[argv.index("--session") + 1]
            with open(os.path.join(session, "calls.txt"), "a", encoding="utf-8") as handle:
                handle.write(json.dumps(argv) + "\\n")
            state = json.load(open(os.path.join(session, "state.json"), encoding="utf-8"))
            for a in argv:
                if a.replace(",", "").replace(".", "").isdigit() and a.count(",") == 3:
                    add(state, a)
            open(os.path.join(session, "state.json"), "w", encoding="utf-8").write(json.dumps(state))
            print(json.dumps(summary(state)))
        else:
            sys.exit(2)
    """).lstrip(), encoding="utf-8")
    exe = folder / "fake_grip.cmd"
    exe.write_text('@echo off\n"%s" -B "%s" %%*\n' % (sys.executable, script), encoding="utf-8")
    return exe


def calls(session):
    path = Path(session) / "calls.txt"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.exists() else []


def write_png(path, width=FW, height=FH, seed=1):
    import cv2
    import numpy as np
    rng = np.random.default_rng(seed)
    image = rng.integers(0, 255, size=(height, width, 3), dtype=np.uint8)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), image)
    return path


def motion_record(i, role, m=None, people=(), path=None, ok=True):
    import hold_common as common
    return {"schema": "climbing_camera_motion_v1", "kind": "frame", "i": i, "t": round(i / FPS, 4),
            "path": str(path or f"f{i:06d}.png"), "sha256": "%064d" % i if path is None else common.sha256_file(path),
            "role": role, "ok": ok, "M": m, "shift_px": 0.0 if m is None else common.shift_px(m, FW, FH),
            "zoom": None if m is None else common.m_scale(m), "person_boxes": [list(map(float, b)) for b in people]}


def motion_meta(reference, frames, kind="static"):
    return {"schema": "climbing_camera_motion_v1", "kind": "meta", "video": "clip.mp4", "video_sha256": "a" * 64,
            "width": FW, "height": FH, "fps": FPS, "n_frames": max(f["i"] for f in frames) + 1,
            "reference": {"i": reference["i"], "t": reference["t"], "path": reference["path"], "sha256": reference["sha256"]},
            "model": "similarity", "camera": {"kind": kind, "max_shift_px": 0.0, "zoom_range": [1.0, 1.0]},
            "params": {"method": "ecc", "downscale": 1080, "static_px": 3.0, "micro_shift_px": 40.0, "zoom_tol": 0.02}}


def write_motion(path, meta, frames):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in [meta] + frames), encoding="utf-8", newline="\n")


def detection_record(i, boxes=(), people=()):
    return {"schema": "climbing_hold_detections_v1", "kind": "frame", "i": i, "t": round(i / FPS, 4), "ok": True,
            "boxes": [list(map(float, b)) + [0.9] for b in boxes], "person_boxes": [list(map(float, b)) + [0.9] for b in people]}


def detection_meta(n_frames, stride=15):
    return {"schema": "climbing_hold_detections_v1", "kind": "meta", "video": "clip.mp4", "video_sha256": "a" * 64,
            "width": FW, "height": FH, "fps": FPS, "n_frames": n_frames, "stride": stride,
            "hold_model": {"path": "w.pt", "sha256": "b" * 64, "imgsz": 2560, "conf": 0.2, "device": "0"},
            "person_model": None}


def write_detections(path, meta, frames):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in [meta] + frames), encoding="utf-8", newline="\n")
