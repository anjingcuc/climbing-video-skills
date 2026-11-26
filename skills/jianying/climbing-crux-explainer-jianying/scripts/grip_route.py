# -*- coding: utf-8 -*-
"""grip_route.py — GRIP route holds + pose/contact evidence in video pixels.

Run BEFORE technique refinement and animation generation. GRIP supplies hold
geometry; full-route orange holds are retained only when the climber's limb
trajectory confirms use. Contact refinement may use every detected hold ( Feet
can be open even on a single-colour route). Every contact carries on/off/unknown
evidence; a missing keypoint is never positive evidence for flight.

Usage:
  python grip_route.py analysis.json --grip-session <session/state.json>
      --pose pose.json --route orange --out route.json
      --analysis-out analysis_route.json
"""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import median_filter

CT = {"lh": 9, "rh": 10, "lf": 15, "rf": 16}
ROUTE_CN = {"red": "红", "orange": "橙", "yellow": "黄", "green": "绿",
            "blue": "蓝", "purple": "紫", "cyan": "青", "magenta": "品红"}


def grip_hold_contours(hold, aw, ah, sx, sy):
    """Recover ordered source-pixel outlines from GRIP's exact own_pixels mask."""
    pixels = hold.get("own_pixels") or []
    if not pixels:
        return []
    flat = np.asarray(pixels, dtype=np.int64)
    flat = flat[(flat >= 0) & (flat < aw * ah)]
    if not len(flat):
        return []
    mask = np.zeros((ah, aw), dtype=np.uint8)
    mask.reshape(-1)[flat] = 255
    found, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    outlines = []
    for contour in sorted(found, key=cv2.contourArea, reverse=True):
        if cv2.contourArea(contour) < 0.5:
            continue
        epsilon = max(0.65, 0.006 * cv2.arcLength(contour, True))
        approx = cv2.approxPolyDP(contour, epsilon, True).reshape(-1, 2)
        if len(approx) < 3:
            continue
        outlines.append([[round((float(x) + 0.5) * sx, 3),
                          round((float(y) + 0.5) * sy, 3)] for x, y in approx])
    return outlines


def grip_cluster_rgb(state, cluster):
    """GRIP colour-cluster mean RGB -> '#rrggbb' (clusters are listed in id order)."""
    try:
        clusters = state.get("clusters") or []
        if cluster is None or cluster < 0 or int(cluster) >= len(clusters):
            return None
        rgb = clusters[int(cluster)].get("rgb")
        if isinstance(rgb, (list, tuple)) and len(rgb) == 3:
            return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(v)))) for v in rgb)
    except (TypeError, ValueError, IndexError):
        pass
    return None


def state_holds(state):
    """GRIP analysis coordinates -> full source DISPLAY coordinates."""
    sx, sy = state["fw"] / state["aw"], state["fh"] / state["ah"]
    out = []
    excluded = set(state.get("excluded") or [])
    for h in state["holds"]:
        if h["id"] in excluded:
            continue
        x0, y0, x1, y1 = h["bbox"]
        box = [x0 * sx, y0 * sy, x1 * sx, y1 * sy]
        cx, cy = h["centroid"]
        outlines = grip_hold_contours(h, state["aw"], state["ah"], sx, sy)
        color_hex = grip_cluster_rgb(state, h.get("cluster"))
        entry = {"id": h["id"], "cluster": h.get("cluster"),
                 "kind": h.get("kind", "Hold"),
                 "x": cx * sx, "y": cy * sy,
                 "r": max(box[2] - box[0], box[3] - box[1]) / 2,
                 "bbox": box, "area": h.get("area", 0),
                 "contour": outlines[0] if outlines else None,
                 "contours": outlines,
                 "outline_source": "GRIP own_pixels + OpenCV external contour" if outlines else "bbox_fallback"}
        if color_hex:
            entry["color_hex"] = color_hex          # real hold colour, also for off-route holds
            entry["color_source"] = "GRIP colour cluster mean RGB"
        out.append(entry)
    return out


ALL_COLORS = -1      # sentinel cluster: every colour is a route candidate (spray wall / tagged line)


def route_cluster(state, route):
    if str(route).lower() in ("all", "*"):
        return ALL_COLORS
    if route.isdigit():
        return int(route)
    # `grip edit` may persist only cluster ids (names become null). An explicit
    # user/agent selection in that same session is therefore authoritative.
    if state.get("selected") is not None:
        return int(state["selected"])
    name = ROUTE_CN.get(route, route).lower()
    candidates = [c for c in state.get("clusters", [])
                  if name in str(c.get("name", "")).lower()]
    if not candidates:
        raise SystemExit("route %s not found; run grip edit --select first" % route)
    return max(candidates, key=lambda c: c.get("area_frac", 0))["id"]


def edge_distance(p, h):
    """Distance outside a hold bbox; zero inside it."""
    x0, y0, x1, y1 = h["bbox"]
    dx = max(x0 - p[0], 0.0, p[0] - x1)
    dy = max(y0 - p[1], 0.0, p[1] - y1)
    return float(np.hypot(dx, dy))


def speeds(frames, torso, fps, k=5):
    n = len(frames)
    idx = np.arange(n)
    iu, il = np.minimum(idx + k, n - 1), np.maximum(idx - k, 0)
    dt = np.maximum((iu - il) / fps, 1 / fps)
    out = {}
    for limb, j in CT.items():
        p = np.full((n, 2), np.nan)
        for i, f in enumerate(frames):
            kpt = (f.get("kpts") or [None] * 17)[j]
            if kpt:
                p[i] = kpt[:2]
        d = np.linalg.norm(p[iu] - p[il], axis=-1)
        out[limb] = median_filter(d / dt / max(torso, 1e-6), size=5)
    return out


def fill_short_gaps(on, max_gap=2):
    out = on.copy()
    n = len(out)
    for i in range(n):
        if out[i]:
            continue
        left = next((j for j in range(i - 1, -1, -1) if out[j]), None)
        right = next((j for j in range(i + 1, n) if out[j]), None)
        if left is not None and right is not None and right - left - 1 <= max_gap:
            out[left + 1:right] = True
    return out


def refine_contacts(analysis, holds, pose=None):
    """Return per-frame on/off/unknown evidence and corrected boolean contacts.

    On requires proximity to an actual GRIP hold. Off means a valid endpoint is
    away from every usable hold (or moving too fast through a brief proximity).
    Unknown is reserved for absent/low-confidence raw detections. In particular,
    the old velocity-only False is not treated as flight evidence by itself.
    """
    frames = analysis["frames"]
    fps, torso = analysis["stats"]["fps"], max(analysis["stats"]["torso_px"], 1e-6)
    sp = speeds(frames, torso, fps)
    raw = {}
    if pose:
        raw = {f["i"]: f for f in pose.get("frames", [])}
    evidence = [{} for _ in frames]
    corrected = {limb: np.zeros(len(frames), bool) for limb in CT}
    usable = [h for h in holds if h.get("area", 0) >= 80]
    for limb, j in CT.items():
        candidates = np.zeros(len(frames), bool)
        known = np.zeros(len(frames), bool)
        nearest_ids = [None] * len(frames)
        distances = [None] * len(frames)
        enter = (0.18 if limb.endswith("h") else 0.27) * torso
        for i, f in enumerate(frames):
            kpts = f.get("kpts") or []
            p = kpts[j] if len(kpts) > j else None
            pf = raw.get(f["i"])
            rp = (pf.get("kpts") or [None] * 17)[j] if pf else p
            if not p or not rp or (len(rp) > 2 and rp[2] < 0.20):
                evidence[i][limb] = {"status": "unknown", "reason": "keypoint"}
                continue
            known[i] = True
            best = min(usable, key=lambda h: edge_distance(p, h)) if usable else None
            if best is None:
                evidence[i][limb] = {"status": "unknown", "reason": "no_holds"}
                continue
            d = edge_distance(p, best)
            nearest_ids[i], distances[i] = best["id"], d
            # The old detector contributes supporting evidence but cannot create
            # contact far away from a hold. Fast pass-through is not planted.
            old = bool((f.get("contacts") or {}).get(limb))
            candidates[i] = d <= enter and (sp[limb][i] <= 1.8 or old)
        # Two-frame minimum + tiny-gap bridge suppress isolated crossings.
        for i in range(1, len(frames)):
            if candidates[i - 1] and candidates[i]:
                candidates[i - 1:i + 1] = True
        candidates = fill_short_gaps(candidates)
        for i, f in enumerate(frames):
            if not known[i]:
                continue
            on = bool(candidates[i])
            corrected[limb][i] = on
            hid = nearest_ids[i]
            hh = next((h for h in usable if h["id"] == hid), None)
            evidence[i][limb] = {
                "status": "on" if on else "off",
                "hold_id": hid if on else None,
                "nearest_hold_id": hid,
                "on_route": bool(hh and hh.get("on_route")),
                "edge_d": round(distances[i], 1),
                "speed_torso_s": round(float(sp[limb][i]), 3),
                "velocity_contact": bool((f.get("contacts") or {}).get(limb)),
            }
    return evidence, corrected


def select_route_holds(holds, cluster, evidence):
    counts = {h["id"]: {"n": 0, "limbs": set(), "times": []} for h in holds}
    for f in evidence:
        for limb, e in f.items():
            if e.get("status") == "on" and e.get("hold_id") in counts:
                z = counts[e["hold_id"]]
                z["n"] += 1
                z["limbs"].add(limb)
    out = []
    for h in holds:
        z = counts[h["id"]]
        # `all` (cluster -1): a spray wall / tape-tagged line has no single
        # colour, so contact evidence alone decides what belongs to the line.
        in_colour = cluster == ALL_COLORS or h.get("cluster") == cluster
        h["on_route"] = in_colour and z["n"] >= 4
        h["n_contact_frames"] = z["n"]
        h["limbs"] = sorted(z["limbs"])
        h["status"] = "confirmed" if h["on_route"] else "unconfirmed"
        if h["on_route"]:
            out.append(dict(h))
    return sorted(out, key=lambda h: -h["y"])


def apply_contacts(analysis, evidence, corrected):
    """Write a derived analysis; preserve source pose/CoM, refresh support state."""
    out = dict(analysis)
    frames = []
    for i, f0 in enumerate(analysis["frames"]):
        f = dict(f0)
        f["contacts_velocity"] = dict(f0.get("contacts") or {})
        f["contact_evidence"] = evidence[i]
        f["contacts"] = {k: bool(corrected[k][i]) for k in CT}
        f["n"] = sum(f["contacts"].values())
        if not f.get("climbing"):
            f["state"] = "idle"
        else:
            # Preserve upstream validator/state vocabulary: 0/1 detected
            # supports share the legacy `1pt` bucket; per-limb unknown lives
            # in contact_evidence and must be used for flight decisions.
            f["state"] = "%dpt" % min(f["n"], 4) if f["n"] else "1pt"
        # Old polygon/moment values were computed from old contacts; never
        # present them as refined evidence. gen_anim recomputes its own arm.
        f["margin"] = f["inside"] = None
        f["bd"] = 0.0
        frames.append(f)
    out["frames"] = frames
    out["meta"] = dict(out.get("meta") or {})
    out["meta"]["contact_model"] = "grip_route_v1: GRIP geometry + pose speed + raw confidence"
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("analysis")
    ap.add_argument("--grip-session", required=True, help="GRIP session/state.json")
    ap.add_argument("--pose", default=None, help="raw pose.json for confidence/unknown")
    ap.add_argument("--route", default="orange",
                    help="route colour name, a GRIP cluster id, or `all` "
                         "(spray wall / tape-tagged line: every colour is a candidate)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--analysis-out", required=True)
    a = ap.parse_args()
    analysis = json.loads(Path(a.analysis).read_text(encoding="utf-8"))
    state = json.loads(Path(a.grip_session).read_text(encoding="utf-8"))
    pose = json.loads(Path(a.pose).read_text(encoding="utf-8")) if a.pose else None
    cluster = route_cluster(state, a.route)
    holds = state_holds(state)
    evidence, corrected = refine_contacts(analysis, holds, pose)
    route = select_route_holds(holds, cluster, evidence)
    route_ids = {h["id"] for h in route}
    for e in evidence:
        for item in e.values():
            item["on_route"] = item.get("nearest_hold_id") in route_ids
    refined = apply_contacts(analysis, evidence, corrected)
    Path(a.analysis_out).write_text(json.dumps(refined, ensure_ascii=False,
                                               separators=(",", ":")), encoding="utf-8")
    on_frames = sum(e.get("status") == "on" for f in evidence for e in f.values())
    unknown = sum(e.get("status") == "unknown" for f in evidence for e in f.values())
    old_on = sum(bool((f.get("contacts") or {}).get(k))
                 for f in analysis["frames"] for k in CT)
    recovered = int(sum(bool(corrected[k][i]) and
                        not bool((f.get("contacts") or {}).get(k))
                        for i, f in enumerate(analysis["frames"]) for k in CT))
    in_colour = [h for h in holds if cluster == ALL_COLORS or h.get("cluster") == cluster]
    report = {"schema": "grip_route_v2", "color": a.route, "cluster": cluster,
              "source": "GRIP + pose contact evidence",
              "image_size": [state["fw"], state["fh"]],
              "n_grip_color_holds": len(in_colour),
              "n": len(route),
              "holds": route,
              "candidate_holds": [dict(h) for h in in_colour],
              "contact_summary": {"on_frames": on_frames, "unknown_frames": unknown,
                                  "velocity_on_frames": old_on,
                                  "recovered_on_frames": recovered}}
    Path(a.out).write_text(json.dumps(report, ensure_ascii=False, indent=1),
                           encoding="utf-8")
    print("GRIP route: %d/%d %s holds confirmed by contact"
          % (len(route), report["n_grip_color_holds"],
             "all-colour" if cluster == ALL_COLORS else a.route))
    print("contact on=%d unknown=%d recovered=%d (old velocity on=%d)"
          % (on_frames, unknown, recovered, old_on))
    print("route ids:", [h["id"] for h in route])
    print("wrote", a.out, "and", a.analysis_out)


if __name__ == "__main__":
    main()
