"""holds: one frame -> holds.json (GRIP's holds and colour candidates in display pixels).

Behind `run.py holds`:

    python scripts/run.py holds <帧> -o <项目>/holds/holds.json --session <项目>/work/grip_session [--grip-cli <climb-cli>] [--min-area 像素²] [--reanalyse]

GRIP is the only engine that finds holds. It is called with the one setting the
whole suite agrees on (`--max-dim 3200`; smaller misses half of the dark holds on
a wide frame) and never with `--debug-out` (its JPEG export fails on Rgba8
frames). The session directory it writes keeps the pixel masks; this command
keeps a stamp next to them, reuses a session that was made from the same frame
picking up manual `grip edit` changes, and maps analysis coordinates to display
pixels. Coordinates are display pixels of the frame, the same system the pose
ledger uses.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

import grip_common as common

MAX_DIM = 3200                  # the suite's fixed analysis setting
MIN_AREA_RASTER_PX2 = 80.0      # smallest detection that may be a hold, on GRIP's raster
STAMP_NAME = "climbing-holds.source.json"


def resolve_grip_cli(flag):
    """--grip-cli first, then CLIMBING_GRIP_CLI; neither is an input error."""
    grip = (flag or "").strip() or os.environ.get(common.ENV_GRIP_CLI, "").strip()
    if not grip:
        raise common.InputError("no GRIP engine: pass --grip-cli <climb-cli> or set "
                                f"{common.ENV_GRIP_CLI} (the path is in the workspace dependency table)")
    return grip


def run_grip(grip_cli, args):
    """Run climb-cli with `args` and return its parsed stdout JSON.
    The child shares this console; a non-zero exit is a tool error carrying its stderr."""
    try:
        proc = subprocess.run([grip_cli, *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
    except OSError as exc:
        raise common.ToolError(f"cannot run GRIP {grip_cli!r}: {exc}") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip()[-400:] or (proc.stdout or "").strip()[-400:]
        raise common.ToolError(f"GRIP {args[0]} exited {proc.returncode}: {tail}")
    try:
        return json.loads(proc.stdout)
    except ValueError as exc:
        raise common.ToolError(f"GRIP {args[0]} printed no JSON ({exc})") from exc


def default_session(image):
    """GRIP's own default session location for an image."""
    image = Path(image)
    return image.parent / "sessions" / image.stem


def hold_contours(flat, bbox, aw, sx, sy):
    """Outlines of a hold's own pixels (flat indices on the aw-wide analysis
    raster), as closed polygons in display pixels, largest outline first."""
    x0, y0, x1, y1 = bbox
    width, height = x1 - x0, y1 - y0
    if width <= 0 or height <= 0 or not len(flat or []):
        return []
    px = np.asarray(flat, dtype=np.int64)
    xs, ys = px % aw - x0, px // aw - y0
    keep = (xs >= 0) & (xs < width) & (ys >= 0) & (ys < height)
    if not keep.any():
        return []
    mask = np.zeros((height, width), dtype=np.uint8)
    mask[ys[keep], xs[keep]] = 255
    found, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    outlines = []
    for contour in sorted(found, key=cv2.contourArea, reverse=True):
        if cv2.contourArea(contour) < 0.5:
            continue
        approx = cv2.approxPolyDP(contour, max(0.65, 0.006 * cv2.arcLength(contour, True)), True).reshape(-1, 2)
        if len(approx) < 3:
            continue
        outlines.append([[round((float(x) + x0 + 0.5) * sx, 3), round((float(y) + y0 + 0.5) * sy, 3)]
                         for x, y in approx])
    return outlines


def ensure_session(grip_cli, image, session, digest, reanalyze):
    """(stdout summary, state, reused): analyse the frame, or reuse the session
    that was made from the very same bytes and read its latest state instead
    (so manual `grip edit --remove / --add / --select` changes show up)."""
    state_path = session / "state.json"
    stamp_path = session / STAMP_NAME
    if not reanalyze and state_path.is_file():
        stamp = common.read_json(stamp_path) if stamp_path.is_file() else {}
        if isinstance(stamp, dict) and stamp.get("image_sha256") == digest:
            try:
                summary = run_grip(grip_cli, ["edit", "--session", str(session)])
            except common.ToolError:
                summary = None          # an engine without the no-op edit: fall through to a fresh analysis
            if summary is not None:
                return summary, common.read_json(state_path), True
    summary = run_grip(grip_cli, ["analyze", str(image), "--session", str(session), "--max-dim", str(MAX_DIM)])
    return summary, common.read_json(state_path), False


def build_holds(state, summary, image, session, digest, min_area=None):
    """The holds document: GRIP's session state + stdout summary -> display pixels."""
    try:
        fw, fh, aw, ah = (int(state[k]) for k in ("fw", "fh", "aw", "ah"))
    except (KeyError, TypeError, ValueError) as exc:
        raise common.ToolError(f"GRIP state has no usable sizes ({exc})") from exc
    if min(fw, fh, aw, ah) <= 0:
        raise common.ToolError(f"GRIP state sizes must be positive, got {fw}x{fh} full, {aw}x{ah} analysis")
    size = summary.get("size") or {}
    if [size.get("full"), size.get("analysis")] != [[fw, fh], [aw, ah]]:
        raise common.ToolError(f"GRIP stdout sizes {size} differ from its state {fw}x{fh}/{aw}x{ah}")
    grip_params = state.get("params") or {}
    if grip_params.get("analysis_max_dim", MAX_DIM) != MAX_DIM:
        raise common.ToolError(f"the session was analysed with --max-dim {grip_params.get('analysis_max_dim')}, "
                               f"not {MAX_DIM}: rerun with --reanalyse")
    sx, sy = fw / aw, fh / ah
    if min_area is None:
        min_area = MIN_AREA_RASTER_PX2 * sx * sy        # the old rule: 80 px² on the analysis raster

    kinds = [c.get("kind") for c in state.get("clusters") or []]
    clusters, by_id = [], {}
    for info in sorted(summary.get("clusters") or [], key=lambda c: c.get("id", 0)):
        cid = info.get("id")
        if not isinstance(cid, int) or cid < 0:
            continue
        rgb = info.get("rgb") if isinstance(info.get("rgb"), list) and len(info["rgb"]) == 3 else [0, 0, 0]
        cluster = {"id": cid, "name": str(info.get("name") or f"cluster {cid}"),
                   "kind": (kinds[cid] if cid < len(kinds) and kinds[cid] else None) or "Colored",
                   "rgb": [int(round(float(v))) for v in rgb], "color_hex": common.hex_color(rgb) or "#000000",
                   "n_holds": 0, "area_frac": info.get("area_frac", 0.0)}
        clusters.append(cluster)
        by_id[cid] = cluster

    excluded = set(state.get("excluded") or summary.get("excluded") or [])
    holds, n_excluded = [], 0
    for hold in sorted(state.get("holds") or [], key=lambda h: h.get("id", 0)):
        hid, cid = hold.get("id"), hold.get("cluster")
        if hid in excluded:
            n_excluded += 1
            continue
        if not isinstance(cid, int) or cid < 0:
            raise common.ToolError(f"hold {hid} has no colour cluster; the GRIP state is unusable")
        if cid not in by_id:
            raise common.ToolError(f"hold {hid} belongs to cluster {cid}, which GRIP's summary does not list")
        x0, y0, x1, y1 = hold["bbox"]
        cx, cy = hold["centroid"]
        contours = hold_contours(hold.get("own_pixels"), hold["bbox"], aw, sx, sy)
        area = float(hold.get("area", 0)) * sx * sy
        holds.append({"id": hid, "cluster": cid, "kind": hold.get("kind") or "Hold",
                      "x": round((cx + 0.5) * sx, 3), "y": round((cy + 0.5) * sy, 3),
                      "bbox": [round(x0 * sx, 3), round(y0 * sy, 3), round(x1 * sx, 3), round(y1 * sy, 3)],
                      "area": round(area, 3), "usable": area >= min_area,
                      "color_hex": by_id[cid]["color_hex"],
                      "contours": contours, "outline_source": "pixels" if contours else "bbox"})
        by_id[cid]["n_holds"] += 1
    selected = state.get("selected")
    return {
        "schema": common.HOLDS_SCHEMA,
        "source": {"image": str(image), "image_sha256": digest, "session": str(session),
                   "size": {"full": [fw, fh], "analysis": [aw, ah]},
                   "params": {"max_dim": MAX_DIM, "min_area": round(float(min_area), 3)},
                   "grip_params": grip_params,
                   "selected_cluster": selected if isinstance(selected, int) and selected >= 0 else None,
                   "n_excluded": n_excluded},
        "width": fw, "height": fh, "n_holds": len(holds),
        "clusters": clusters, "holds": holds,
    }


def analyze(image, out, grip_cli=None, session=None, min_area=None, reanalyze=False):
    """Analyse one frame and write holds.json; return (document, session reused?)."""
    image = Path(image)
    if not image.is_file():
        raise common.InputError(f"frame not found: {image}")
    grip_cli = resolve_grip_cli(grip_cli)
    session = Path(session) if session else default_session(image)
    digest = common.sha256_file(image)
    summary, state, reused = ensure_session(grip_cli, image, session, digest, reanalyze)
    doc = build_holds(state, summary, image, session, digest, min_area)
    if not reused:
        common.write_json(session / STAMP_NAME, {"image": str(image), "image_sha256": digest, "max_dim": MAX_DIM})
    common.write_json(out, doc, indent=1)
    return doc, reused


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(
        prog="run.py holds",
        description="一帧岩壁 -> holds.json：GRIP 岩点与颜色候选（显示像素坐标）。")
    parser.add_argument("image", help="岩壁完整可见的一帧（climbing-media-prep frames 的输出）")
    parser.add_argument("-o", "--out", required=True, help="holds.json 的路径")
    parser.add_argument("--grip-cli", default=None,
                        help=f"GRIP 的 climb-cli；缺省回退环境变量 {common.ENV_GRIP_CLI}")
    parser.add_argument("--session", default=None,
                        help="GRIP 会话目录（约 16 MB）；缺省用 GRIP 自己的默认位置 <帧目录>/sessions/<帧名>/")
    parser.add_argument("--min-area", type=float, default=None,
                        help=f"可作接触目标的最小岩点面积（显示像素²）；缺省按分析栅格 {MIN_AREA_RASTER_PX2:g} 像素² 换算")
    parser.add_argument("--reanalyse", action="store_true", help="不用已有会话，重新调 GRIP analyze")
    args = parser.parse_args(argv)
    try:
        doc, reused = analyze(args.image, args.out, args.grip_cli, args.session, args.min_area, args.reanalyse)
    except common.InputError as exc:
        print(f"run.py holds: {exc}", file=sys.stderr)
        return 2
    except common.ToolError as exc:
        print(f"run.py holds: {exc}", file=sys.stderr)
        return 3
    top = ", ".join(f"{c['name']} {c['n_holds']}" for c in sorted(doc["clusters"], key=lambda c: -c["n_holds"])[:5])
    print(f"holds: {doc['n_holds']} holds, {len(doc['clusters'])} colour clusters ({top}); "
          f"{sum(h['usable'] for h in doc['holds'])} usable; "
          f"{'reused session' if reused else 'analysed ' + str(args.image)} -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
