# -*- coding: utf-8 -*-
"""flow_retime.py — narration-anchored segmented slow motion (shared engine).

ONE continuous forward pass over a source window: every narration cue names
the source instant it narrates (`moment`), that instant lands `at` (60 %) into
the cue, and the footage between two such instants is one segment played at its
own constant speed. Source time never rewinds (no replay); cues are not filled
with freezes unless the footage is too short, and then the freeze sits ON the
narrated instant. Dead time is cut only when there is too much footage.

Used by climbing-pose-overlay-explainer (real footage) and by gen_anim.py
(`--flow-beats`, Three.js timeline) so both branches keep the same
narration-to-motion map. Pure functions; no ffmpeg, no I/O.

  flow_specs(cues, beats, defaults)        -> (anchor specs, limits of the last cue's beat)
  flow_solve(specs, last_limits, cues, window, window_limits)
                                           -> (pieces, report)
  flow_frame_plan(pieces, tail, ramp)      -> (rows [(part, src_t)], hud segments)
  flow_pick_indices(src_times, w0, ofps, n_frames)
"""
FPS = 30
V_MIN = 0.2          # slowest playback before a hold is needed (default floor)
V_MAX = 1.0          # never faster than real time; surplus footage is cut instead
ANCHOR_AT = 0.60        # the narrated instant lands 60 % into its cue
ANCHOR_BAND = (0.35, 0.80)  # ... and may float inside this band of the cue
HOLD_COST, CUT_COST = 2.0, 1.0  # a freeze is worse than trimming dead footage
RAMP_S = 0.30           # speed ramps across a boundary last this long in total
SEEK_EPS = 0.004        # seek just before a frame so that frame is the first kept
TAIL = 1.0              # hold the last frame after the final cue


def _snap(t):
    """Snap a source time to the analysis frame grid (frame i <-> i / FPS)."""
    return round(t * FPS) / FPS


def flow_specs(cues, beats, defaults=(V_MIN, V_MAX)):
    """Anchor spec per cue: the source instant it narrates and where it lands.

    `moment` is the source second of the narrated instant. A legacy beat that
    only has a `src` window contributes its 60 % point. A beat with neither
    (e.g. a closing `principle`) owns no anchor: the footage simply plays on.
    Returns (specs, limits of the last cue's beat).
    """
    dvmin, dvmax = defaults
    specs, last = [], (dvmin, dvmax)
    for cue in cues:
        role = cue["role"]
        beat = beats["beats"].get(role)
        if beat is None:
            raise SystemExit("beats.json lacks an entry for cue role %r" % role)
        vmin = float(beat.get("min_speed", dvmin))
        vmax = float(beat.get("max_speed", dvmax))
        if not 0 < vmin <= vmax:
            raise SystemExit("beat %r needs 0 < min_speed <= max_speed" % role)
        lo, hi = beat.get("band", ANCHOR_BAND)
        last = (vmin, vmax)
        item = {"role": role, "cue": cue, "vmin": vmin, "vmax": vmax,
                "lo": float(lo), "hi": float(hi), "at": float(beat.get("at", ANCHOR_AT)),
                "cut_mode": beat.get("cut", "mid")}
        if not 0 <= item["lo"] < item["at"] < item["hi"] <= 1:
            raise SystemExit("beat %r needs 0 <= band[0] < at < band[1] <= 1" % role)
        moment = beat.get("moment")
        item["derived"] = False
        if moment is None and isinstance(beat.get("src"), (list, tuple)) and len(beat["src"]) == 2:
            a, b = beat["src"]
            moment = a + (b - a) * item["at"]
            item["derived"] = True
        if moment is None:
            continue
        item["m"] = _snap(float(moment))
        specs.append(item)
    return specs, last


def flow_solve(specs, last_limits, cues, window, window_limits, defaults=(V_MIN, V_MAX)):
    """Anchor-based piecewise retiming of one continuous forward pass.

    boundaries = (window start, t=0) -> (moment_k, out_k) ... -> (window end, last cue end)
    Each piece i plays s1-s0 seconds of footage in o1-o0 seconds of narration:
    speed = clamp((s1-s0)/(o1-o0), vmin, vmax). Below vmin the cue cannot be
    filled -> a hold ON the anchor instant; above vmax there is too much
    footage -> dead time is cut. The solver floats every anchor inside its cue
    (and lets the outer pieces borrow/drop footage at the window ends) to
    minimise 2*hold + cut. Returns (pieces, report).
    """
    dvmin, dvmax = defaults
    w0, w1 = _snap(float(window[0])), _snap(float(window[1]))
    wl0, wl1 = float(window_limits[0]), float(window_limits[1])
    t_end = float(cues[-1]["end"])
    for cue, nxt in zip(cues, cues[1:]):
        if cue["end"] > nxt["start"] + 1e-6:
            raise SystemExit("flow: cues overlap or are unordered (%s -> %s)"
                             % (cue["role"], nxt["role"]))
    ms = [sp["m"] for sp in specs]
    for a, b in zip(ms, ms[1:]):
        if b <= a:
            raise SystemExit("flow: beat moments must increase with cue order; a later cue "
                             "naming an earlier instant would rewind the footage (that is a "
                             "replay). Moments: %s" % ms)
    if ms and (ms[0] < w0 - 1e-6 or ms[-1] > w1 + 1e-6):
        raise SystemExit("flow: every beat moment must lie inside the window %s" % [w0, w1])
    if w1 <= w0:
        raise SystemExit("flow: window end must be after its start")
    lims = [(sp["vmin"], sp["vmax"]) for sp in specs] + [tuple(last_limits)]
    o = [sp["cue"]["start"] + sp["at"] * (sp["cue"]["end"] - sp["cue"]["start"]) for sp in specs]

    def build(o, w0, w1):
        bounds = [(w0, 0.0)] + [(sp["m"], ok) for sp, ok in zip(specs, o)] + [(w1, t_end)]
        out = []
        for k in range(len(bounds) - 1):
            s0, o0 = bounds[k]
            s1, o1 = bounds[k + 1]
            ds, do = max(0.0, s1 - s0), max(1e-6, o1 - o0)
            vmin, vmax = lims[k]
            raw = ds / do
            out.append({"k": k, "s0": s0, "s1": s1, "o0": o0, "o1": o1,
                        "speed": min(max(raw, vmin), vmax),
                        "hold": max(0.0, do - ds / vmin) if raw < vmin else 0.0,
                        "cut": max(0.0, ds - vmax * do) if raw > vmax else 0.0})
        return out

    def cost(pieces):
        return sum(HOLD_COST * p["hold"] + CUT_COST * p["cut"] for p in pieces)

    def fit_ends(pieces, w0, w1):
        """The outer pieces may borrow (or drop) footage at the window ends."""
        def want(p, lim):
            do = p["o1"] - p["o0"]
            return min(max(p["s1"] - p["s0"], lim[0] * do), lim[1] * do)
        if len(pieces) == 1 and (pieces[0]["hold"] > 1e-6 or pieces[0]["cut"] > 1e-6):
            length = want(pieces[0], lims[0])
            w0 = min(max(pieces[0]["s1"] - length, wl0), pieces[0]["s1"] - 1.0 / FPS)
            w1 = max(w0 + 1.0 / FPS, min(w0 + length, wl1))
            return w0, w1
        p = pieces[0]
        if p["hold"] > 1e-6 or p["cut"] > 1e-6:
            w0 = min(max(p["s1"] - want(p, lims[0]), wl0), p["s1"] - 1.0 / FPS)
        p = pieces[-1]
        if p["hold"] > 1e-6 or p["cut"] > 1e-6:
            w1 = max(min(p["s0"] + want(p, lims[-1]), wl1), p["s0"] + 1.0 / FPS)
        return w0, w1

    pieces = build(o, w0, w1)
    w0, w1 = fit_ends(pieces, w0, w1)
    for _ in range(8):
        changed = False
        for k, sp in enumerate(specs):
            cue = sp["cue"]
            c0, c1 = cue["start"], cue["end"]
            a, b = c0 + sp["lo"] * (c1 - c0), c0 + sp["hi"] * (c1 - c0)
            best = (cost(build(o, w0, w1)), o[k])
            for j in range(17):
                cand = a + (b - a) * j / 16.0
                trial = list(o)
                trial[k] = cand
                c = cost(build(trial, w0, w1))
                if c < best[0] - 1e-9:
                    best = (c, cand)
            if abs(best[1] - o[k]) > 1e-9:
                o[k] = best[1]
                changed = True
        pieces = build(o, w0, w1)
        w0n, w1n = fit_ends(pieces, w0, w1)
        if abs(w0n - w0) > 1e-9 or abs(w1n - w1) > 1e-9:
            w0, w1 = w0n, w1n
            changed = True
        if not changed:
            break
    pieces = build(o, w0, w1)
    for k, p in enumerate(pieces):
        p["beat"] = specs[k]["role"] if k < len(specs) else cues[-1]["role"]
        p["cut_mode"] = specs[k]["cut_mode"] if k < len(specs) else "mid"
        if k < len(specs):
            p["cut_mode"] = "start" if k == 0 else p["cut_mode"]
        else:
            p["cut_mode"] = "end"
    for p in pieces:
        for key in ("s0", "s1", "o0", "o1", "speed", "hold", "cut"):
            p[key] = round(p[key], 4)
    anchors = [{"role": sp["role"], "src": sp["m"], "out": round(ok, 3),
                "at": round((ok - sp["cue"]["start"]) / (sp["cue"]["end"] - sp["cue"]["start"]), 3),
                "moment_source": "legacy src window (60 %)" if sp["derived"] else "beat.moment"}
               for sp, ok in zip(specs, o)]
    return pieces, {"window": [w0, w1], "anchors": anchors, "cost": round(cost(pieces), 3)}


def flow_parts(pieces, ramp=RAMP_S):
    """Output-timeline parts: play runs with linear speed ramps, and holds.

    A ramp is linear in speed and centred on the boundary between two
    time-adjacent play runs, so its source integral equals the constant-speed
    integral: every anchor still lands exactly where the solver put it.
    """
    runs = []
    for p in pieces:
        v = max(1e-6, p["speed"])
        keep = (p["s1"] - p["s0"]) - p["cut"]
        if p["cut"] > 1e-9:
            frac = {"start": 0.0, "end": 1.0}.get(p.get("cut_mode", "mid"), 0.5)
            head, rest = keep * frac, keep * (1.0 - frac)
            runs.append({"p": p, "mode": "play", "o0": p["o0"], "o1": p["o0"] + head / v,
                         "s0": p["s0"], "s1": p["s0"] + head})
            runs.append({"p": p, "mode": "play", "o0": p["o1"] - p["hold"] - rest / v,
                         "o1": p["o1"] - p["hold"], "s0": p["s1"] - rest, "s1": p["s1"]})
        else:
            runs.append({"p": p, "mode": "play", "o0": p["o0"], "o1": p["o1"] - p["hold"],
                         "s0": p["s0"], "s1": p["s1"]})
        if p["hold"] > 1e-6:
            runs.append({"p": p, "mode": "hold", "o0": p["o1"] - p["hold"], "o1": p["o1"],
                         "s0": p["s1"], "s1": p["s1"]})
    for r in runs:
        r["v"] = (r["s1"] - r["s0"]) / max(1e-6, r["o1"] - r["o0"]) if r["mode"] == "play" else 0.0
    for a, b in zip(runs, runs[1:]):
        if (a["mode"] == b["mode"] == "play" and abs(a["o1"] - b["o0"]) < 1e-6
                and abs(a["v"] - b["v"]) > 1e-6 and ramp > 0):
            tau = min(ramp / 2.0, 0.35 * (a["o1"] - a["o0"]), 0.35 * (b["o1"] - b["o0"]))
            a["ramp_out"] = (tau, b["v"])
            b["ramp_in"] = (tau, a["v"])
    parts = []
    for r in runs:
        if r["mode"] == "hold":
            parts.append({"p": r["p"], "mode": "hold", "o0": r["o0"], "o1": r["o1"],
                          "s0": r["s0"], "v0": 0.0, "v1": 0.0})
            continue
        v = r["v"]
        t, s_pos = r["o0"], r["s0"]
        din, dout = r.get("ramp_in"), r.get("ramp_out")
        if din:
            tau, va = din
            parts.append({"p": r["p"], "mode": "play", "o0": t, "o1": t + tau, "s0": s_pos,
                          "v0": va, "v1": (va + v) / 2.0})
            s_pos += tau * (va + v) / 2.0
            t += tau
        end_main = r["o1"] - (dout[0] if dout else 0.0)
        if end_main - t > 1e-9:
            parts.append({"p": r["p"], "mode": "play", "o0": t, "o1": end_main, "s0": s_pos,
                          "v0": v, "v1": v})
            s_pos += (end_main - t) * v
            t = end_main
        if dout:
            tau, vb = dout
            parts.append({"p": r["p"], "mode": "play", "o0": t, "o1": t + tau, "s0": s_pos,
                          "v0": (v + vb) / 2.0, "v1": vb})
    return parts


def flow_src_at(parts, t):
    """(part index, source time) shown at output time t; continuous inside a piece."""
    for i, pt in enumerate(parts):
        if t < pt["o1"] - 1e-9 or i == len(parts) - 1:
            dur = max(1e-9, pt["o1"] - pt["o0"])
            d = min(max(t - pt["o0"], 0.0), dur)
            return i, pt["s0"] + pt["v0"] * d + 0.5 * (pt["v1"] - pt["v0"]) * d * d / dur
    return len(parts) - 1, parts[-1]["s0"]


def flow_frame_plan(pieces, tail=TAIL, ramp=RAMP_S):
    """rows [(part index, source time)] for every output frame + HUD segments."""
    parts = flow_parts(pieces, ramp)
    t_end = pieces[-1]["o1"]
    n_main = int(round(t_end * FPS))
    rows = [flow_src_at(parts, k / FPS) for k in range(n_main)]
    n_tail = int(round((t_end + tail) * FPS))
    rows += [(len(parts), pieces[-1]["s1"])] * (n_tail - n_main)
    hud = [{"beat": pt["p"]["beat"], "mode": pt["mode"], "t0": round(pt["o0"], 3),
            "t1": round(pt["o1"], 3), "src0": round(pt["s0"], 3), "speed": round(pt["p"]["speed"], 3)}
           for pt in parts]
    hud.append({"beat": "tail", "mode": "hold", "t0": round(t_end, 3), "t1": round(t_end + tail, 3),
                "src0": round(pieces[-1]["s1"], 3), "speed": 0.0})
    return rows, hud


def flow_pick_indices(src_times, w0, ofps, n_frames):
    """Oversampled-frame index for every planned source time.

    Frame j of the oversampled stream is source time w0 + j/ofps, so the index
    is simply the rounded offset; the list stays monotonic because the plan is.
    """
    return [min(n_frames - 1, max(0, int(round((t - w0) * ofps)))) for t in src_times]


