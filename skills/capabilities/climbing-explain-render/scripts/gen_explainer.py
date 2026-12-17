# -*- coding: utf-8 -*-
"""gen_explainer.py — narration-timed pose-overlay crux explainer (2D branch).

Replaces the Three.js animation step with REAL footage: the source window of a
confirmed crux is re-timed onto the narration timeline, one locked-off camera
keeps the climber and relevant holds centred, and skeleton / contact / GRIP-hold
/ technique layers are drawn on top.

Two re-timing models, chosen by beats.json `"timing"` (or --timing):

  "flow" (default, user 2026-11-25: 分段慢动作而不是重放，避免卡顿)
    ONE continuous forward pass over the source window. Each cue names the
    source instant it narrates (`moment`); that instant lands `at` (60 %) into
    the cue, so the footage between two such instants is one segment played at
    its own constant speed. Source time never rewinds (no replay) and nothing
    freezes between cues. An anchor-based solver floats each instant inside its
    cue to keep every segment between --min-speed/--max-speed; only when the
    footage cannot fill a cue is a short hold placed ON the narrated instant,
    and only when there is too much footage is dead time cut. Speeds ramp
    across segment boundaries (the ramp is symmetric, so anchors stay exact).

  "window" (legacy)
    Each cue plays its beat's `src` window once, then freezes on its last frame;
    gaps freeze on the next beat's first frame.

Pipeline per crux (deterministic; nothing is left to the renderer):
  1. cues (narration_timed.json) + beats.json (authored shot plan) -> segments
     [{out_t0,out_t1,src_t0,src_t1,mode,beat,speed,frames}].
  2. ffmpeg: one crop covering every camera window; each play segment is
     setpts-stretched + motion-interpolated (mci) and trimmed to EXACTLY its
     frame count; holds are cloned frames; concat -> retimed.mp4 (no audio).
     flow: one segment per solved run (speed constant inside a run, it changes
     only at narrated instants), rendered at canvas resolution.
  3. per output frame: source time -> (interpolated) keypoints -> the fixed
     camera (cx, cy, wh); data.js carries frames, camera, holds, support
     mechanics and optional magnifier metadata for the HTML template.
  4. index.html (explainer_template.html) + narration_track.wav -> the
     hyperframes composition (rendered separately with `hf.py -- render`).

Overlay style (--style, default skeleton):
  "skeleton"  explainer_template.html: skeleton, contact rings, GRIP hold outlines,
              support mechanics, technique arrows, step HUD (unchanged).
  "boulder"   explainer_boulder_template.html: the climbing-boulder-narration-draft
              look. No skeleton. Hold highlights (beats.<role>.holds), amber force
              arrows that start ON THE HOLD the limb is really on when the arrow
              lights up (not on the wrist), cyan displacement arrows, labels that
              stay off the climber, a top-left technique card, an N-point support
              pill and the principle bar. boulder_style.py precomputes every frame
              and gates the evidence (boulder_audit.json); the template only draws.
              Re-timing, the flow solver and data.js (frames/camera/holds) are shared.

Usage:
  python gen_explainer.py --video <src> --analysis analysis_route.json --route route.json \
      --anchors inferred_anchors.json --cues narration_timed.json --beats beats.json \
      --crux crux_instances/<id>.json --out-dir <project>/anim/<id> [--title ...] \
      [--style boulder --hud-top 0 --holds-extra <GRIP session state.json>]
"""
import argparse
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE.parent / "assets" / "explainer_template.html"
BOULDER_TEMPLATE = HERE.parent / "assets" / "explainer_boulder_template.html"
ANALYSIS_TEMPLATE = HERE.parent / "assets" / "overlay_template.html"
STYLES = ("explainer", "boulder", "analysis")
GSAP_ASSET = HERE.parent / "assets" / "gsap.min.js"
TOKENS = json.loads((HERE.parent / "assets" / "tokens.json").read_text(encoding="utf-8"))
FPS = 30
V_MIN = 0.2          # slowest playback before a hold is needed (flow default floor)
V_MAX = 1.0          # never faster than real time; surplus footage is cut instead
LEAD = 0.0           # narration_timed already starts at 0.30 s
TAIL = 1.0           # hold the last frame after the final cue
CANVAS_W, CANVAS_H = TOKENS["layout"]["canvas"]
ANCHOR_X, ANCHOR_Y = TOKENS["layout"]["anchor"]
MAX_BODY_FRAC = 0.78  # body never taller than this fraction of the canvas
LIMB_KP = {"lh": 9, "rh": 10, "lf": 15, "rf": 16,
           "hips": [11, 12], "shoulders": [5, 6]}
ROLE_ORDER = ("hook", "step1", "step2", "zoom", "step3", "principle")



def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise SystemExit("command failed (%d): %s\n%s" % (r.returncode, " ".join(cmd[:3]), r.stderr[-2000:]))
    return r


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def reveal_error(args, rule, json_path, hold_id=None, doc_anchor="references/real.md#explainer默认"):
    """Fail through the public CLI with one machine-readable reveal-gate error."""
    report = {"ok": False, "rule": rule, "json_path": json_path,
              "hold_id": hold_id, "doc_anchor": doc_anchor}
    compact = json.dumps(report, ensure_ascii=False, separators=(",", ":"))
    if args.check_only:
        print(compact)
    else:
        print(compact, file=sys.stderr)
    raise SystemExit(2)


def load_reveal_allowlist(args, route):
    """Consume the producer reveal contract; R is display permission, not evidence."""
    reveal = load(args.reveal)
    script = Path(__file__).resolve()
    candidates = [
        script.parents[3] / "capabilities" / "climbing-grip-contact" / "contracts" / "reveal.schema.json",
        script.parents[2] / "climbing-grip-contact" / "contracts" / "reveal.schema.json",
    ]
    schema_path = next((path for path in candidates if path.is_file()), None)
    if schema_path is None:
        reveal_error(args, "reveal_schema_unavailable", "$.reveal")
    import jsonschema
    errors = sorted(jsonschema.Draft202012Validator(load(schema_path)).iter_errors(reveal),
                    key=lambda error: list(error.absolute_path))
    if errors:
        error = errors[0]
        reveal_error(args, "reveal_schema", error.json_path,
                     doc_anchor="references/real.md#boulder" if args.style == "boulder" else "references/real.md#explainer默认")
    reveal_ids = set(reveal["reveal_hold_ids"])
    if not reveal_ids:
        reveal_error(args, "reveal_empty", "$.reveal_hold_ids")
    if list(reveal["image_size"]) != list(route["image_size"]):
        reveal_error(args, "reveal_dimensions", "$.image_size")
    known = {h["id"] for h in route.get("holds", []) + route.get("candidate_holds", [])}
    unknown = sorted(reveal_ids - known)
    if unknown:
        reveal_error(args, "reveal_unknown_hold_id", "$.reveal_hold_ids", unknown[0])
    return reveal_ids


def validate_real_reveal_references(args, beats, reveal_hold_ids):
    """Static real-style gate: names in beats never acquire permission from geometry."""
    style = args.style
    doc_anchor = "references/real.md#boulder" if style == "boulder" else "references/real.md#explainer默认"
    for role, beat in beats.get("beats", {}).items():
        for index, entry in enumerate(beat.get("holds") or []):
            hold_id = entry[0]
            if hold_id not in reveal_hold_ids:
                reveal_error(args, style + "_hold_outside_reveal",
                             "$.beats.%s.holds[%d][0]" % (role, index), hold_id, doc_anchor)
    for index, arrow in enumerate(beats.get("arrows") or []):
        kind = arrow.get("kind") or ("motion" if arrow.get("motion") else "force")
        if kind in ("force", "torque"):
            for endpoint in ("from", "to"):
                value = arrow.get(endpoint)
                path = "$.arrows[%d].%s" % (index, endpoint)
                if isinstance(value, str) and value.startswith("inf_"):
                    reveal_error(args, style + "_inferred_force_forbidden", path, value, doc_anchor)
                if isinstance(value, str) and value.startswith("hold:"):
                    hold_id = int(value[5:])
                    if hold_id not in reveal_hold_ids:
                        reveal_error(args, style + "_arrow_endpoint_outside_reveal", path, hold_id, doc_anchor)
        not_before = arrow.get("not_before") or {}
        if "hold" in not_before:
            hold_id = not_before["hold"]
            path = "$.arrows[%d].not_before.hold" % index
            if isinstance(hold_id, str) and hold_id.startswith("inf_"):
                reveal_error(args, style + "_inferred_force_forbidden", path, hold_id, doc_anchor)
            if hold_id not in reveal_hold_ids:
                reveal_error(args, style + "_not_before_outside_reveal", path, hold_id, doc_anchor)


def load_real_inputs(biomech_path, holds_path, contacts_path):
    """Adapt the three producer contracts to the copied overlay engine.

    No producer CLI is called. Frame indices join biomech to contact tri-state;
    unknown remains unknown (never converted to off). GRIP's first/largest
    contour becomes the singular contour used by the legacy SVG template.
    """
    biomech = load(biomech_path)
    holds_doc = load(holds_path)
    if biomech.get("schema") != "climbing_biomech_v1":
        raise SystemExit("--biomech must be climbing_biomech_v1")
    if holds_doc.get("schema") != "climbing_holds_v1":
        raise SystemExit("--holds must be climbing_holds_v1")
    rows = [json.loads(line) for line in Path(contacts_path).read_text(encoding="utf-8").splitlines() if line.strip()]
    if not rows or rows[0].get("kind") != "meta" or rows[0].get("schema") != "climbing_contacts_v1":
        raise SystemExit("--contacts must start with climbing_contacts_v1 meta")
    meta = rows[0]
    if (meta.get("width"), meta.get("height")) != (holds_doc.get("width"), holds_doc.get("height")):
        raise SystemExit("holds/contacts frame dimensions differ")
    contact_frames = {row["i"]: row for row in rows[1:] if row.get("kind") == "frame"}
    source_frames = biomech.get("frames") or []
    if len(source_frames) != biomech.get("n_frames"):
        raise SystemExit("biomech n_frames does not match frames")
    if len(contact_frames) != len(source_frames):
        raise SystemExit("contacts/biomech frame counts differ: %d != %d" % (len(contact_frames), len(source_frames)))
    frames = []
    for i, source in enumerate(source_frames):
        contact = contact_frames.get(i)
        if contact is None:
            raise SystemExit("contacts missing frame %d" % i)
        frame = dict(source)
        frame["contact_evidence"] = {limb: contact[limb] for limb in ("lh", "rh", "lf", "rf")}
        frames.append(frame)
    stats = dict(biomech.get("stats") or {})
    stats.update({"fps": float(biomech["fps"]), "torso_px": float(biomech["torso_px"])})
    analysis = {"frames": frames, "stats": stats, "params": biomech.get("params") or {},
                "events": list(biomech.get("events") or [])}
    adapted_holds = []
    for hold in holds_doc.get("holds", []):
        item = dict(hold)
        contours = hold.get("contours") or []
        item["contour"] = contours[0] if contours else None
        item["status"] = "confirmed" if hold.get("usable") else "candidate"
        adapted_holds.append(item)
    route = {"image_size": [holds_doc["width"], holds_doc["height"]],
             "holds": adapted_holds, "candidate_holds": []}
    return analysis, route, list(meta.get("anchors") or [])


def even(v):
    return int(max(2, round(v / 2.0) * 2))


# ----------------------------------------------------------------------------- segments (legacy "window" timing)
def validate_kind(kind, beats, cues):
    """beats.kind: explainer (default) or review (coach review clip).

    A coach review is a list of judgements about the climber's own move; every
    point must say what it is about and where its principle comes from, so the
    viewer can check the reference instead of taking the coach's word for it.
    """
    if kind not in ("explainer", "review"):
        raise SystemExit("beats.kind 只能是 explainer 或 review")
    if kind != "review":
        return
    for c in cues:
        b_ = beats["beats"].get(c["role"], {})
        if not b_.get("tone"):
            continue
        if b_["tone"] not in ("good", "fix", "info"):
            raise SystemExit("review beat %r: tone 只能是 good / fix / info" % c["role"])
        if not str(b_.get("source") or "").strip():
            raise SystemExit("review beat %r 缺少 source：教练点评的每一条都要有原理参考来源" % c["role"])
        if not str(b_.get("label") or "").strip():
            raise SystemExit("review beat %r 缺少 label：清单上要显示这一条讲什么" % c["role"])
        if b_["tone"] == "fix" and not str(b_.get("correct") or "").strip():
            # 用户 2026-11-26：要指出我现在动作错误的地方，以及正确的应该怎么做
            raise SystemExit("review beat %r 是要改的一条，缺少 correct：要写明正确的做法" % c["role"])


def build_segments(cues, beats, tail=TAIL):
    """Output-timeline segments. Each cue maps to its beat's source window."""
    segs = []
    t = 0.0
    for k, cue in enumerate(cues):
        role = cue["role"]
        beat = beats["beats"].get(role)
        if beat is None:
            raise SystemExit("beats.json lacks a window for cue role %r" % role)
        s0, s1 = float(beat["src"][0]), float(beat["src"][1])
        cs, ce = float(cue["start"]), float(cue["end"])
        D = ce - cs
        L = s1 - s0
        if L / D > 1.0 + 1e-6:
            raise SystemExit("beat %r window %.2fs longer than cue %.2fs" % (role, L, D))
        if cs > t + 1e-6:            # gap before the cue: freeze on the beat's first frame
            segs.append({"out_t0": t, "out_t1": cs, "src_t0": s0, "src_t1": s0,
                         "mode": "hold", "beat": role, "pre": True})
            t = cs
        v = max(float(beat.get("min_speed", V_MIN)), L / D)   # a beat may allow a slower window than the default
        play_dur = L / v
        if play_dur > 1e-3:
            segs.append({"out_t0": t, "out_t1": t + play_dur, "src_t0": s0, "src_t1": s1,
                         "mode": "play", "beat": role, "speed": v})
            t += play_dur
        if ce - t > 1e-3:            # remainder of the cue: freeze on the last frame
            segs.append({"out_t0": t, "out_t1": ce, "src_t0": s1, "src_t1": s1,
                         "mode": "hold", "beat": role})
            t = ce
    if tail > 0:
        segs.append({"out_t0": t, "out_t1": t + tail, "src_t0": segs[-1]["src_t1"],
                     "src_t1": segs[-1]["src_t1"], "mode": "hold", "beat": "tail"})
    for s in segs:
        s["frames"] = int(round((s["out_t1"] - s["out_t0"]) * FPS))
    return segs


def frame_table(segs):
    """Per output frame: (segment index, source time). Exact frame counts."""
    rows = []
    for si, s in enumerate(segs):
        n = s["frames"]
        for k in range(n):
            if s["mode"] == "play":
                u = (k + 0.5) / n
                src_t = s["src_t0"] + u * (s["src_t1"] - s["src_t0"])
            else:
                src_t = s["src_t0"]
            rows.append((si, src_t))
    return rows


# ----------------------------------------------------------------------------- segments ("flow" timing)
# The only solver is the copied local module; no cross-skill script import.
import flow_retime as _fr  # noqa: E402
import stage_cache  # noqa: E402

flow_specs, flow_solve = _fr.flow_specs, _fr.flow_solve
flow_frame_plan, flow_pick_indices, _snap = _fr.flow_frame_plan, _fr.flow_pick_indices, _fr._snap
ANCHOR_AT, ANCHOR_BAND, HOLD_COST, CUT_COST, RAMP_S, SEEK_EPS = (
    _fr.ANCHOR_AT, _fr.ANCHOR_BAND, _fr.HOLD_COST, _fr.CUT_COST, _fr.RAMP_S, _fr.SEEK_EPS)


def flow_render_segments(pieces, tail=TAIL):
    """Frame-exact ffmpeg segments for the solved pieces (one mci pass per run).

    Speed is constant inside a run and changes only at narrated instants, so
    each run renders like a legacy slow-motion segment: seek to its first source
    frame, setpts-stretch, minterpolate to FPS, trim to the exact frame count.
    (Oversampling the whole window to 10x FPS was measured at > 4 s per frame
    with no output for 50 min; 30 fps mci costs about 0.5 s per frame.)
    Holds clone the narrated instant; a cut is two runs of the same piece.
    """
    segs = []
    for p in pieces:
        f0, f1 = int(round(p["o0"] * FPS)), int(round(p["o1"] * FPS))
        n_total = f1 - f0
        n_hold = min(n_total, int(round(p["hold"] * FPS)))
        n_play = n_total - n_hold
        keep = (p["s1"] - p["s0"]) - p["cut"]
        f = f0
        if n_play > 0:
            if p["cut"] > 1e-9:
                frac = {"start": 0.0, "end": 1.0}.get(p.get("cut_mode", "mid"), 0.5)
                head, rest = keep * frac, keep * (1.0 - frac)
                n_head = int(round(n_play * head / keep))
                n_head = n_play if n_play < 2 else max(1, min(n_play - 1, n_head))
                spans = [(p["s0"], p["s0"] + head, n_head), (p["s1"] - rest, p["s1"], n_play - n_head)]
            else:
                spans = [(p["s0"], p["s1"], n_play)]
            for sa, sb, n in spans:
                if n <= 0:
                    continue
                segs.append({"beat": p["beat"], "mode": "play", "out_t0": f / FPS, "out_t1": (f + n) / FPS,
                             "src_t0": sa, "src_t1": sb, "speed": (sb - sa) / (n / FPS),
                             "v": p["speed"], "frames": n, "seek": round(max(0.0, sa - SEEK_EPS), 4)})
                f += n
        if n_hold > 0:
            segs.append({"beat": p["beat"], "mode": "hold", "out_t0": f / FPS, "out_t1": f1 / FPS,
                         "src_t0": p["s1"], "src_t1": p["s1"], "speed": 0.0, "v": 0.0,
                         "frames": n_hold, "seek": round(max(0.0, p["s1"] - SEEK_EPS), 4)})
    if tail > 0:
        f0 = int(round(pieces[-1]["o1"] * FPS))
        f1 = int(round((pieces[-1]["o1"] + tail) * FPS))
        segs.append({"beat": "tail", "mode": "hold", "out_t0": f0 / FPS, "out_t1": f1 / FPS,
                     "src_t0": pieces[-1]["s1"], "src_t1": pieces[-1]["s1"], "speed": 0.0, "v": 0.0,
                     "frames": f1 - f0, "seek": round(max(0.0, pieces[-1]["s1"] - SEEK_EPS), 4)})
    for seg in segs:
        for key in ("src_t0", "src_t1", "speed"):
            seg[key] = round(seg[key], 5)
    return segs


def speed_defaults(args, beats):
    """Solver speed limits: CLI flag > beats["speed"] > skill default.

    A beat's own min_speed/max_speed still overrides both for that sentence.
    """
    spd = beats.get("speed") if isinstance(beats.get("speed"), dict) else {}
    return (float(args.min_speed if args.min_speed is not None else spd.get("min", V_MIN)),
            float(args.max_speed if args.max_speed is not None else spd.get("max", V_MAX)))


def seg_frame_table(segs):
    """Per output frame (segment index, source time): frame k of a play segment
    shows src_t0 + k * speed / FPS, which is what setpts + minterpolate produce."""
    rows = []
    for si, s in enumerate(segs):
        n = s["frames"]
        for k in range(n):
            src_t = s["src_t0"] + k * (s["src_t1"] - s["src_t0"]) / n if s["mode"] == "play" else s["src_t0"]
            rows.append((si, src_t))
    return rows


# ----------------------------------------------------------------------------- ffmpeg
def retimed_identity(video, segs, crop, out_mp4, scale):
    return stage_cache.fingerprint(
        {"video": video},
        {"segments": segs, "crop": crop, "scale": scale,
         "output": str(Path(out_mp4).resolve())},
        {"generator": __file__, "cache": stage_cache.__file__})


def render_retimed(video, segs, crop, out_mp4, scale=1.0, resume=True):
    """Frame-exact re-timed footage: mci slow motion for play, clones for holds.

    Always rendered at canvas resolution when the crop is larger than the canvas
    (both timing models): a full-frame 4K crop at native size stalled ffmpeg at
    16 GB on dyno_2400's review clip before the scale applied to it too.

    `scale` < 1 renders the crop at canvas resolution: the template sizes the
    video with CSS, so fewer pixels cost nothing visually and halve the mci time.
    """
    identity = retimed_identity(video, segs, crop, out_mp4, scale)
    cache_path = Path(out_mp4).with_suffix(".cache.json")
    if resume and stage_cache.load_valid(cache_path, identity) is not None:
        print("retimed reused:", out_mp4)
        return True
    src_w, src_h = crop[2] - crop[0], crop[3] - crop[1]
    cw, ch = even(src_w * scale), even(src_h * scale)
    cropf = "crop=%d:%d:%d:%d,scale=%d:%d:flags=lanczos" % (src_w, src_h, crop[0], crop[1], cw, ch)
    cmd = ["ffmpeg", "-y", "-v", "error"]
    inputs, chains, labels = 0, [], []
    for si, s in enumerate(segs):
        idx = inputs
        inputs += 1
        n = s["frames"]
        seek = s.get("seek", s["src_t0"])
        if s["mode"] == "play":
            src_dur = s["src_t1"] - s["src_t0"]
            cmd += ["-ss", "%.3f" % seek, "-t", "%.3f" % (src_dur + 0.2), "-i", str(video)]
            chains.append(
                "[%d:v]trim=duration=%.4f,setpts=(PTS-STARTPTS)/%.5f,%s,"
                "minterpolate=fps=%d:mi_mode=mci:mc_mode=obmc:me_mode=bidir:vsbmc=0,"
                "tpad=stop_mode=clone:stop_duration=2,select='lt(n\\,%d)',setpts=N/%d/TB,"
                "setsar=1,format=yuv420p[s%d]"
                % (idx, src_dur, s["speed"], cropf, FPS, n, FPS, si))
        else:
            cmd += ["-ss", "%.3f" % seek, "-t", "0.1", "-i", str(video)]
            chains.append(
                "[%d:v]trim=end_frame=1,setpts=PTS-STARTPTS,%s,tpad=stop_mode=clone:stop_duration=%.4f,fps=%d,"
                "select='lt(n\\,%d)',setpts=N/%d/TB,setsar=1,format=yuv420p[s%d]"
                % (idx, cropf, n / FPS + 0.2, FPS, n, FPS, si))
        labels.append("[s%d]" % si)
    cmd += ["-filter_complex", ";".join(chains) + ";" + "".join(labels)
            + "concat=n=%d:v=1:a=0[out]" % len(segs),
            "-map", "[out]", "-c:v", "libx264", "-preset", "medium", "-crf", "16",
            "-g", "15", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out_mp4)]
    run(cmd)
    stage_cache.write(cache_path, identity, [out_mp4])
    return False


# ----------------------------------------------------------------------------- pose
def _conf(p):
    """COCO confidence; analysis.json keypoints are plain [x, y] and count as valid."""
    return p[2] if len(p) > 2 else 1.0


def lerp_kpts(a, b, u):
    """Linear blend of two COCO keypoint lists (confidence = the weaker one).

    Accepts both `[x, y, conf]` (pose.json) and `[x, y]` (analysis.json) and
    keeps the arity of the input.
    """
    if not a and not b:
        return None
    if not a or not b or u <= 1e-6:
        return [list(p) if p else None for p in (a or b)]
    out = []
    for pa, pb in zip(a, b):
        if pa and pb and _conf(pa) > 0.05 and _conf(pb) > 0.05:
            row = [round(pa[0] + (pb[0] - pa[0]) * u, 1), round(pa[1] + (pb[1] - pa[1]) * u, 1)]
            if len(pa) > 2 and len(pb) > 2:
                row.append(round(min(_conf(pa), _conf(pb)), 3))
            out.append(row)
        else:
            pick = pa if (pa and (not pb or _conf(pa) >= _conf(pb))) else pb
            out.append(list(pick) if pick else None)
    return out


def lerp_com(a, b, u):
    if a and b:
        return [round(a[0] + (b[0] - a[0]) * u, 1), round(a[1] + (b[1] - a[1]) * u, 1)]
    return list(a or b) if (a or b) else None


def pose_at(frames_src, fps, src_t, interp):
    """Keypoints/CoM at a source time; contact evidence from the nearest frame.

    In flow mode the retimed video shows interpolated in-between frames, so the
    overlay blends the two neighbouring pose frames instead of stepping.
    """
    n = len(frames_src)
    p = min(max(src_t * fps, 0.0), n - 1e-6)
    near = frames_src[int(round(p))]
    if not interp:
        return near, near.get("kpts"), near.get("com")
    i0 = int(p)
    i1 = min(i0 + 1, n - 1)
    u = p - i0
    a, b = frames_src[i0], frames_src[i1]
    return near, lerp_kpts(a.get("kpts"), b.get("kpts"), u), lerp_com(a.get("com"), b.get("com"), u)


def body_points(kpts, med=None):
    """Shoulder..ankle keypoints (5..16) with skeletal outlier rejection.

    The climber faces the wall (back to camera), so face keypoints 0-4 track
    the rope/texture (measured: 'reye' drifted from y=1507 to 2104 during the
    162-170 s hook) and are never part of the body box. A limb joint that a
    detector flicks onto the wall during a fast swing is rejected through its
    bones: any bone whose length differs from the window median by more than
    BONE_TOL blames its distal joint (a torso bone only when both of its joints
    are implicated). A plain distance-from-median rule is not used: on a
    large-in-frame climber (dyno_1124, torso 369 px) the real reach spans
    2.6 torso and such a rule cut off the hands and the feet.
    """
    med = BONE_MED[0] if med is None else med
    k = kpts or []
    good = [len(k) > j and bool(k[j]) for j in range(17)]
    if not med:
        # no bone statistics (legacy call): keep the distance-from-median rule
        pts = [(k[j][0], k[j][1]) for j in range(5, 17) if good[j]]
        if not pts:
            return []
        mx = float(np.median([p[0] for p in pts]))
        my = float(np.median([p[1] for p in pts]))
        return [p for p in pts if ((p[0] - mx) ** 2 + (p[1] - my) ** 2) ** 0.5 <= 1.2 * BODY_TORSO[0]]
    blame = [0] * 17
    for bi, (a, b) in enumerate(BONES):
        if not (good[a] and good[b]) or not med[bi]:
            continue
        length = ((k[a][0] - k[b][0]) ** 2 + (k[a][1] - k[b][1]) ** 2) ** 0.5
        if abs(length / med[bi] - 1.0) > BONE_TOL:
            if (a, b) in TORSO_BONES:
                blame[a] += 1
                blame[b] += 1
            else:
                blame[max(a, b)] += 2              # distal joint of a limb bone
    for j in range(5, 17):
        if blame[j] >= 2:
            good[j] = False
    return [(k[j][0], k[j][1]) for j in range(5, 17) if good[j]]


BONES = [(5, 6), (5, 7), (7, 9), (6, 8), (8, 10), (5, 11), (6, 12),
         (11, 12), (11, 13), (13, 15), (12, 14), (14, 16)]
TORSO_BONES = {(5, 6), (11, 12), (5, 11), (6, 12)}
BONE_TOL = 0.6          # bone length deviation from the window median that flags a joint
BONE_MED = [None]       # per-bone median length over the used frames, set in main()
BODY_TORSO = [200.0]    # torso px, set in main() (legacy distance rule only)


def bone_medians(frames_src, rows):
    lens = [[] for _ in BONES]
    for _, src_t in rows[::2]:
        k = frames_src[int(round(src_t * FPS))].get("kpts") or []
        for bi, (a, b) in enumerate(BONES):
            if len(k) > max(a, b) and k[a] and k[b]:
                lens[bi].append(((k[a][0] - k[b][0]) ** 2 + (k[a][1] - k[b][1]) ** 2) ** 0.5)
    return [float(np.median(v)) if v else None for v in lens]


def focus_points(kpts, com, focus):
    pts = []

    def add(j):
        if isinstance(j, (list, tuple)):
            for jj in j:
                add(jj)
        elif kpts and len(kpts) > j and kpts[j]:
            pts.append((kpts[j][0], kpts[j][1]))
    for f in focus or ["body"]:
        if f == "body":
            pts.extend(body_points(kpts))
        elif f == "com":
            if com:
                pts.append((com[0], com[1]))
        else:
            add(LIMB_KP.get(f, f))
    return pts


def bbox(pts):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    if not xs:
        return None
    return [min(xs), min(ys), max(xs), max(ys)]


SCENE_MARGIN = 1.30       # fixed window = scene (climber over the whole crux + crux holds) * margin
CROP_PAD = 24             # source px of spare footage around the window
MIN_SCENE_H = 3.0         # window never shorter than 3 torso lengths (身位)


def static_camera(frames_src, rows, scene_holds, torso, fw, fh):
    """ONE fixed camera per crux (user 2026-11-23: 相机保持稳定，不要乱晃).

    scene = union over every used source frame of the climber's body (shoulder
    .. ankle, outlier-rejected) ∪ the crux's relevant GRIP holds. The window
    (9:16) = scene * SCENE_MARGIN, so the whole climber and the holds stay in
    frame with 留白; its centre is the mean body centre blended 0.6/0.4 with
    the scene centre (攀岩者居中) and clamped so the scene keeps its margin.
    Returns (cx, cy, wh), scene bbox.
    """
    S, body_centres = scene_holds, []
    for _, src_t in rows[::2]:
        pts = body_points(frames_src[int(round(src_t * FPS))].get("kpts"))
        b = bbox(pts)
        if b:
            S = b if S is None else [min(S[0], b[0]), min(S[1], b[1]), max(S[2], b[2]), max(S[3], b[3])]
            body_centres.append(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))
    if S is None:
        return (fw / 2, fh / 2, min(fh, fw * CANVAS_H / CANVAS_W)), None
    Sw, Sh = max(1.0, S[2] - S[0]), max(1.0, S[3] - S[1])
    wh = max(SCENE_MARGIN * Sh, SCENE_MARGIN * Sw * CANVAS_H / CANVAS_W, MIN_SCENE_H * torso)
    wh = min(wh, fh, fw * CANVAS_H / CANVAS_W)
    ww = wh * CANVAS_W / CANVAS_H
    bc = (sum(c[0] for c in body_centres) / len(body_centres),
          sum(c[1] for c in body_centres) / len(body_centres)) if body_centres else \
         ((S[0] + S[2]) / 2, (S[1] + S[3]) / 2)
    sc = ((S[0] + S[2]) / 2, (S[1] + S[3]) / 2)
    cx, cy = 0.6 * bc[0] + 0.4 * sc[0], 0.6 * bc[1] + 0.4 * sc[1]
    # keep the scene inside the window with its margin (half the slack per side)
    sx = max(0.0, (ww - Sw) / 2 - 0.02 * ww)
    sy = max(0.0, (wh - Sh) / 2 - 0.02 * wh)
    cx = min(max(cx, sc[0] - sx), sc[0] + sx)
    cy = min(max(cy, sc[1] - sy), sc[1] + sy)
    # and inside the frame
    cx = min(max(cx, ww / 2), fw - ww / 2)
    cy = min(max(cy, wh / 2), fh - wh / 2)
    return (cx, cy, wh), S


def _gaussian_smooth(values, sigma):
    """Pure-stdlib 1D Gaussian smoothing with edge-clamp padding."""
    n = len(values)
    if n <= 1 or sigma <= 0.0:
        return list(values)
    radius = max(1, int(math.ceil(3.0 * sigma)))
    weights = [math.exp(-0.5 * (k / sigma) ** 2) for k in range(-radius, radius + 1)]
    wsum = sum(weights)
    weights = [w / wsum for w in weights]
    out = []
    for i in range(n):
        acc = 0.0
        for offset, w in enumerate(weights, -radius):
            idx = 0 if i + offset < 0 else (n - 1 if i + offset >= n else i + offset)
            acc += values[idx] * w
        out.append(acc)
    return out


def tracking_camera(frames_src, rows, scene_holds, torso, fw, fh, mode="auto"):
    """Select static vs smooth horizontal tracking camera from first principles.

    - Compact / vertical crux (Sw <= 0.96 * ww) or mode='static': locked-off camera,
      identical to static_camera() with cam_dx=None.
    - Wide horizontal traverse / run-and-jump (Sw > 0.96 * ww) or mode='track':
      keep full 9:16 portrait height (wh), crop the full horizontal scene span,
      and compute a C2 smooth per-frame canvas pan cam_dx[n] that keeps the climber
      centred inside [0, CANVAS_W] with zero black side bars.
    Returns ((cx_ref, cy, wh), scene, crop, cam_dx, camera_mode).
    """
    (cx0, cy, wh), scene = static_camera(frames_src, rows, scene_holds, torso, fw, fh)
    ww = wh * CANVAS_W / CANVAS_H
    x0 = min(max(0.0, cx0 - ww / 2 - CROP_PAD), fw - ww - 2 * CROP_PAD)
    y0 = min(max(0.0, cy - wh / 2 - CROP_PAD), fh - wh - 2 * CROP_PAD)
    static_crop = [even(x0), even(y0), even(x0 + ww + 2 * CROP_PAD), even(y0 + wh + 2 * CROP_PAD)]
    sw = 0.0 if scene is None else max(1.0, scene[2] - scene[0])
    if mode == "static" or (mode == "auto" and (scene is None or sw <= ww * 0.96)) or fw <= ww + 2 * CROP_PAD:
        return (cx0, cy, wh), scene, static_crop, None, "static"

    # Wide crop covering the entire horizontal span of climber + crux holds
    pad_x = max(float(CROP_PAD), 0.10 * ww)
    crop_x0 = max(0.0, scene[0] - pad_x)
    crop_x1 = min(float(fw), scene[2] + pad_x)
    if crop_x1 - crop_x0 < ww + 2 * CROP_PAD:
        mid = (crop_x0 + crop_x1) / 2.0
        crop_x0 = max(0.0, min(mid - ww / 2 - CROP_PAD, fw - ww - 2 * CROP_PAD))
        crop_x1 = min(float(fw), crop_x0 + ww + 2 * CROP_PAD)
    crop = [even(crop_x0), even(y0), even(crop_x1), even(y0 + wh + 2 * CROP_PAD)]
    crop[0] = max(0, min(crop[0], fw - 2))
    crop[2] = max(crop[0] + 2, min(crop[2], fw))

    # Extract per-output-frame climber body horizontal span & centre
    n = len(rows)
    b_mid, b_lo, b_hi = [None] * n, [None] * n, [None] * n
    src_fps = len(frames_src) and FPS
    for i, (_, src_t) in enumerate(rows):
        fi = min(max(0, int(round(src_t * src_fps))), len(frames_src) - 1)
        pts = body_points(frames_src[fi].get("kpts"))
        b = bbox(pts)
        if b:
            b_lo[i], b_hi[i], b_mid[i] = float(b[0]), float(b[2]), (b[0] + b[2]) / 2.0
    valid = [i for i, v in enumerate(b_mid) if v is not None]
    if not valid:
        return (cx0, cy, wh), scene, static_crop, None, "static"
    for i in range(n):
        if b_mid[i] is None:
            near = min(valid, key=lambda j: abs(j - i))
            b_mid[i], b_lo[i], b_hi[i] = b_mid[near], b_lo[near], b_hi[near]

    min_cx = crop[0] + ww / 2.0
    max_cx = crop[2] - ww / 2.0
    if max_cx <= min_cx + 1.0:
        return (cx0, cy, wh), scene, static_crop, None, "static"

    smooth = _gaussian_smooth(b_mid, sigma=max(8.0, 0.55 * FPS))
    clamped = []
    for i, cxt in enumerate(smooth):
        bw = b_hi[i] - b_lo[i]
        pad_b = min(0.08 * ww, max(0.0, (ww - bw) / 2.0))
        lo_need = b_hi[i] - ww / 2.0 + pad_b
        hi_need = b_lo[i] + ww / 2.0 - pad_b
        if lo_need <= hi_need:
            cxt = min(max(cxt, lo_need), hi_need)
        else:
            cxt = b_mid[i]
        clamped.append(min(max(cxt, min_cx), max_cx))
    final_cx = [min(max(v, min_cx), max_cx) for v in _gaussian_smooth(clamped, sigma=max(4.0, 0.20 * FPS))]

    k = CANVAS_H / wh
    cam_dx = [round((0.5 - ANCHOR_X) * CANVAS_W + (cx0 - cxt) * k, 2) for cxt in final_cx]
    return (cx0, cy, wh), scene, crop, cam_dx, "track"


def skeleton_html(a, crux, fw, fh, crop, dur, cue_meta, cues):
    """explainer_template.html filled in: step cards (one .clip per cue, text written in
    markup) + tweens. The historical (default) composition, unchanged."""
    clips, tweens = [], []
    for k, c in enumerate(cue_meta):
        cs, ce = c["start"], c["end"]
        ws, win = max(0.0, cs - 0.15), (ce - cs) + 0.45
        # step-card kicker and dot colour: the beat may name them (review points),
        # otherwise the explainer's fixed wording
        cls = c.get("tone") or {"hook": "hook", "zoom": "coach", "principle": "principle"}.get(c["role"], "")
        label = c["label"] or c["text"]
        key = c.get("kicker") or {"hook": "提问", "step1": "步骤 1", "step2": "步骤 2", "zoom": "口令",
                                  "step3": "步骤 3", "principle": "原理"}.get(c["role"], c["role"])
        clips.append(
            '<div id="step%d" class="clip step" data-start="%.2f" data-duration="%.2f" data-track-index="%d">'
            '<div id="stepin%d" class="step-in" style="opacity:0"><span class="step-dot %s"></span>'
            '<span><span class="step-k">%s</span><br><span class="step-t">%s</span>%s</span></div></div>'
            % (k, ws, win, 4 + k, k, cls, key, label,
               ('<br><span class="step-c">正确做法：%s</span>' % c["correct"]) if c.get("correct") else ''))
        next_start = cue_meta[k + 1]["start"] if k + 1 < len(cue_meta) else None
        exit_at = ce + 0.1 if next_start is None else min(ce + 0.1, next_start - 0.35)
        tweens.append('tl.to("#stepin%d", {opacity:1, y:0, duration:0.35, ease:"power3.out"}, %.2f);' % (k, cs - 0.1))
        tweens.append('tl.to("#stepin%d", {opacity:0, y:-8, duration:0.15, ease:"power2.in"}, %.2f);' % (k, exit_at))
        tweens.append('tl.set("#stepin%d", {opacity:0}, %.2f);' % (k, exit_at + 0.16))
    html = TEMPLATE.read_text(encoding="utf-8")
    rep = {
        "{{DUR}}": "%.3f" % dur, "{{FW}}": str(fw), "{{FH}}": str(fh),
        "{{CX}}": str(crop[0]), "{{CY}}": str(crop[1]),
        "{{CW}}": str(crop[2] - crop[0]), "{{CH}}": str(crop[3] - crop[1]),
        "{{SERIES}}": a.series, "{{LABEL}}": a.crux_label or crux["tech"],
        "{{STEP_CLIPS}}": "\n        ".join(clips), "{{STEP_TWEENS}}": "\n      ".join(tweens),
        "{{PROG}}": "", "{{ADUR}}": "%.3f" % float(cues[-1]["end"]),
    }
    for k_, v_ in rep.items():
        html = html.replace(k_, v_)
    return html


# ----------------------------------------------------------------------------- boulder overlay
def build_boulder_overlay(a, payload, cues, beats, holds, anchors, principle, crop, image_size,
                          frames_src, src_fps, out, cam_dx=None):
    """Precompute and gate the boulder-style overlay (scripts/boulder_style.py).

    Called BEFORE the footage is rendered, so a broken piece of evidence fails in
    seconds. Writes <out>/boulder_audit.json and exits non-zero when a gate is
    broken: nothing invalid reaches data.js or index.html.
    """
    import boulder_style
    if beats.get("kind", "explainer") == "review":
        raise SystemExit("--style boulder 暂不支持教练点评片（beats.kind=review）；点评片用默认的 skeleton 风格")
    extra = boulder_style.load_extra_holds(a.holds_extra, image_size) if a.holds_extra else {}

    def dynamic_reveal_error(index, hold_id):
        reveal_error(a, "boulder_force_contact_outside_reveal",
                     "$.arrows[%d].from" % index, hold_id, "references/real.md#boulder")

    try:
        B, audit = boulder_style.build(
            payload, cues, beats, holds, extra, anchors, principle, crop, (CANVAS_W, CANVAS_H),
            (ANCHOR_X, ANCHOR_Y), float(beats.get("arrow_scale", 1.0)), a.hud_top, FPS, frames_src, src_fps,
            speed_pill=bool(beats.get("speed_pill", True)),
            reveal_hold_ids=a.reveal_hold_ids, reveal_error=dynamic_reveal_error, cam_dx=cam_dx)
    except (TypeError, KeyError, ValueError, IndexError, AttributeError) as exc:
        B = None
        audit = {"ok": False, "style": "boulder", "hud_top": int(max(0, a.hud_top)),
                 "errors": ["boulder 叠加层无法计算：%s: %s" % (type(exc).__name__, exc)],
                 "warnings": [], "arrows": [], "highlights": 0, "contacts": [], "principle": None,
                 "layout": None}
    if not a.check_only:
        (out / "boulder_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=1), encoding="utf-8")
    if B is None or audit["errors"]:
        if a.check_only:
            reveal_error(a, "boulder_gate_failed", "$.beats", doc_anchor="references/real.md#boulder")
        raise SystemExit("boulder 门禁未通过（%d 项，详见 %s）：\n  - %s"
                         % (len(audit["errors"]), out / "boulder_audit.json",
                            "\n  - ".join(audit["errors"][:12])))
    if not a.check_only:
        for w in audit["warnings"]:
            print("  boulder warning:", w)
        print("boulder style: %d highlights, %d arrows (%d labelled), gates ok -> boulder_audit.json"
              % (len(B["highlights"]), len(B["arrows"]),
                 sum(1 for x in B["arrows"] if x["label"] and "home" in x)))
    return B


# ----------------------------------------------------------------------------- final segment
def probe_video(executable, path):
    """Return the six-field media description except path/sha256."""
    result = run([executable, "-v", "error", "-select_streams", "v:0",
                  "-show_entries", "stream=width,height,avg_frame_rate,duration:format=duration",
                  "-of", "json", str(path)])
    doc = json.loads(result.stdout)
    stream = (doc.get("streams") or [{}])[0]
    rate = str(stream.get("avg_frame_rate") or "0/1")
    num, den = rate.split("/", 1) if "/" in rate else (rate, "1")
    fps = float(num) / float(den)
    duration = float(stream.get("duration") or doc.get("format", {}).get("duration"))
    return {"duration": duration, "width": int(stream["width"]),
            "height": int(stream["height"]), "fps": fps}


def run_hf(segment_dir, args):
    command = [sys.executable, str(HERE / "hf.py"), "--cwd", str(segment_dir), "--", *args]
    result = subprocess.run(command)
    if result.returncode:
        raise SystemExit("HyperFrames %s failed with exit %d" % (args[0], result.returncode))


def sha256_file(path):
    import hashlib
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def finalize_segment(a, out, beats, data, principle_card, cues, hf_runner=None, media_prober=None):
    """Public render seam: check → render → final.mp4 → validated meta.json."""
    import shutil
    hf_runner = hf_runner or run_hf
    media_prober = media_prober or probe_video
    hf_runner(out, ["check"])
    hf_runner(out, ["render"])
    candidates = [p for p in (out / "renders").glob("**/*.mp4") if p.is_file()] if (out / "renders").is_dir() else []
    if not candidates:
        candidates = [p for p in out.glob("*.mp4") if p.name not in ("retimed.mp4", "final.mp4")]
    if not candidates:
        raise SystemExit("HyperFrames render produced no MP4")
    rendered = max(candidates, key=lambda p: p.stat().st_mtime_ns)
    final = out / "final.mp4"
    shutil.copyfile(rendered, final)
    media = media_prober(a.ffprobe, final)
    if not math.isclose(media["duration"], float(data["dur"]), abs_tol=1.5 / FPS):
        raise SystemExit("final.mp4 duration %.4f != planned %.4f" % (media["duration"], data["dur"]))
    source_times = [float(frame["t"]) for frame in data["frames"]]
    if source_times != sorted(source_times):
        raise SystemExit("source time rewinds; refusing to write a segment contract")
    citation = str((principle_card or {}).get("citation") or "")
    if not citation:
        citation = "；".join(dict.fromkeys(str(b.get("source")) for b in beats["beats"].values() if b.get("source")))
    if not citation:
        raise SystemExit("segment has no principle/review citation")
    import hf
    meta = {
        "schema": "climbing_explain_segment_v1", "crux_id": data["crux"]["id"],
        "branch": "analysis" if beats["style"] == "analysis" else "real",
        "style": data.get("style", beats["style"]), "timing": data["timing"],
        "video": {"path": "final.mp4", "sha256": sha256_file(final), **media},
        "beats": "beats.json",
        "tokens": {"schema": TOKENS["schema"], "tiles": data["tiles"]},
        "hyperframes": {"version": hf.selected_version()},
        "source_time_monotonic": True, "n_frames": len(data["frames"]),
        "screen_reserved": ([{"id": "chapter_hud", "rect": [0, 0, CANVAS_W, int(max(0, data.get("top_offset", 0)))]}]
                            if data.get("top_offset", 0) else []),
        "segments": data["segment_contract"], "citation": citation,
    }
    import jsonschema
    jsonschema.Draft202012Validator(load(HERE.parent / "contracts" / "segment.schema.json")).validate(meta)
    jsonschema.Draft202012Validator(load(HERE.parent / "contracts" / "beats.schema.json")).validate(beats)
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("wrote", final, "and meta.json")


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--biomech", required=True, help="climbing-pose-tracking biomech.json")
    ap.add_argument("--holds", required=True, help="climbing-grip-contact holds.json")
    ap.add_argument("--contacts", required=True, help="climbing-grip-contact contacts.jsonl")
    ap.add_argument("--cues", required=True, help="climbing-narration narration_timed.json")
    ap.add_argument("--beats", required=True)
    ap.add_argument("--crux", required=True, help="confirmed raw crux object")
    ap.add_argument("--out-dir", required=True, help="project segments/<crux_id>")
    ap.add_argument("--series", default="攀岩讲解")
    ap.add_argument("--crux-label", default="", help="short HUD label, e.g. 难点 1 · 折膝")
    ap.add_argument("--skip-ffmpeg", action="store_true", help="prepare only; no final.mp4/meta.json")
    ap.add_argument("--render", action="store_true", help="after ffmpeg, run hf check+render and finalize the segment contract")
    ap.add_argument("--duration", type=float, default=None, help="cap final duration including the 1 s tail (short smoke renders)")
    ap.add_argument("--principle", default=None, help="optional principle.json; narration_timed.citation is the default source")
    ap.add_argument("--tech", default=None, help="climbing-pose-tracking techniques.json (required for analysis)")
    ap.add_argument("--font", default=None, help="bold font for boulder label metrics; otherwise CLIMBING_BOLD_FONT")
    ap.add_argument("--ffprobe", default="ffprobe")
    ap.add_argument("--hold-labels", choices=("all", "narration", "none"), default="narration")
    ap.add_argument("--timing", choices=("flow", "window"), default=None)
    ap.add_argument("--min-speed", type=float, default=None)
    ap.add_argument("--max-speed", type=float, default=None)
    ap.add_argument("--style", choices=STYLES, default=None)
    ap.add_argument("--camera", choices=("auto", "static", "track"), default=None,
                    help="机位模式：auto（横向跨度超竖屏画幅时自动平滑追踪，否则锁定）/ static / track")
    ap.add_argument("--hud-top", type=int, default=0)
    ap.add_argument("--holds-extra", default=None)
    ap.add_argument("--reveal", default=None, help="climbing-grip-contact reveal.json; required for real explainer/boulder")
    ap.add_argument("--check-only", action="store_true", help="validate reveal and overlay gates without decoding or writing the segment")
    ap.add_argument("--no-resume", action="store_true", help="忽略输入匹配的 retimed 缓存")
    a = ap.parse_args()
    log = (lambda *args, **kwargs: None) if a.check_only else print
    timed = load(a.cues)
    if timed.get("schema") != "climbing_narration_timed_v1":
        raise SystemExit("--cues must be climbing_narration_timed_v1")
    beats, crux = load(a.beats), load(a.crux)
    style = a.style or beats.get("style") or "explainer"
    if style in ("explainer", "boulder") and not a.reveal:
        reveal_error(a, "reveal_required", "$.reveal",
                     doc_anchor="references/real.md#boulder" if style == "boulder" else "references/real.md#explainer默认")
    if a.check_only and style not in ("explainer", "boulder"):
        reveal_error(a, "check_only_style_unsupported", "$.style")
    if a.style and beats.get("style") and a.style != beats["style"]:
        raise SystemExit("--style disagrees with beats.style")
    if style == "analysis" and not a.tech:
        raise SystemExit("--style analysis requires --tech techniques.json")
    beats = dict(beats)
    beats.update({"schema": "climbing_explain_beats_v1", "crux_id": crux["id"], "style": style})
    beats.setdefault("kind", "review" if timed.get("kind") == "review" else "explainer")
    beats.setdefault("timing", "flow")
    beats.setdefault("window", [crux["t0"], crux["t1"]])
    beats.setdefault("window_limits", [max(0.0, crux["t0"] - 1.5), crux["t1"] + 1.5])
    beats.setdefault("tiles", TOKENS["tiles"])
    beats.setdefault("arrows", [])
    import jsonschema
    if style != "analysis":
        jsonschema.Draft202012Validator(load(HERE.parent / "contracts" / "beats.schema.json")).validate(beats)
    a.style = style
    if a.font:
        import boulder_style
        boulder_style._BOLD_FONT = Path(a.font)
    principle_card = None
    if timed.get("kind") == "principle":
        principle_beat = beats["beats"].get("principle", {})
        principle_cue = next((c for c in timed["cues"] if c["role"] == "principle"), {})
        principle_card = {"id": timed.get("principle_id"),
                          "short": str(principle_beat.get("label") or principle_cue.get("text") or "原理"),
                          "text": principle_cue.get("text"), "citation": str(timed.get("citation") or "")}
    if a.principle:
        _p = load(a.principle)
        if not (str(_p.get("principle_short") or "").strip() and str(_p.get("citation") or "").strip()):
            raise SystemExit("--principle 需要 principle_short 与 citation")
        principle_card = {"id": _p.get("id"), "short": str(_p["principle_short"]).strip(),
                          "text": _p.get("principle"), "citation": str(_p["citation"]).strip()}
    if timed.get("kind") == "principle" and not principle_card["citation"]:
        raise SystemExit("narration_timed.citation is required for the principle source bar")
    an, route, anchors = load_real_inputs(a.biomech, a.holds, a.contacts)
    reveal_hold_ids = load_reveal_allowlist(a, route) if style in ("explainer", "boulder") else set()
    a.reveal_hold_ids = reveal_hold_ids
    if style in ("explainer", "boulder"):
        validate_real_reveal_references(a, beats, reveal_hold_ids)
    if a.check_only and style == "explainer":
        print(json.dumps({"ok": True, "rule": "reveal_gates_passed", "json_path": "$.reveal_hold_ids",
                          "hold_id": None, "doc_anchor": "references/real.md#explainer默认",
                          "reveal_hold_ids": sorted(reveal_hold_ids)},
                         ensure_ascii=False, separators=(",", ":")))
        return
    cues = [dict(c) for c in timed["cues"]]
    if a.duration is not None:
        main_end = a.duration - TAIL
        if main_end <= 0:
            raise SystemExit("--duration must exceed the 1 s tail")
        cues = [dict(c, end=min(float(c["end"]), main_end)) for c in cues if float(c["start"]) < main_end]
        if not cues:
            raise SystemExit("--duration ends before the first cue")
    techniques = None
    if style == "analysis":
        import analysis_style
        beats = analysis_style.normalize_beats(beats, cues)
        jsonschema.Draft202012Validator(load(HERE.parent / "contracts" / "beats.schema.json")).validate(beats)
        techniques = load(a.tech)
        if techniques.get("schema") != "climbing_techniques_v1":
            raise SystemExit("--tech must be climbing_techniques_v1")
    frames_src, fps, torso = an["frames"], an["stats"]["fps"], an["stats"]["torso_px"]
    fw, fh = route["image_size"]
    out = Path(a.out_dir)
    if out.name != crux["id"] or out.parent.name != "segments":
        raise SystemExit("--out-dir must be <project>/segments/<crux_id>")
    if not a.check_only:
        out.mkdir(parents=True, exist_ok=True)
        (out / "beats.json").write_text(json.dumps(beats, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    timing = a.timing or beats.get("timing") or "flow"
    defaults = speed_defaults(a, beats)

    if timing == "flow":
        specs, last_limits = flow_specs(cues, beats, defaults)
        window = beats.get("window") or [crux["t0"], crux["t1"]]
        limits = beats.get("window_limits") or [max(0.0, crux["t0"] - 1.5),
                                                min(len(frames_src) / fps, crux["t1"] + 1.5)]
        pieces, report = flow_solve(specs, last_limits, cues, window, limits, defaults)
        segs = flow_render_segments(pieces, tail=TAIL)
        rows = seg_frame_table(segs)
        log("flow plan · window %.2f-%.2f (limits %.2f-%.2f) · cost %.2f"
              % (report["window"][0], report["window"][1], limits[0], limits[1], report["cost"]))
        for p in pieces:
            log("  piece %d → %-9s out %6.2f-%6.2f  src %.2f-%.2f  %.3fx%s%s"
                  % (p["k"], p["beat"], p["o0"], p["o1"], p["s0"], p["s1"], p["speed"],
                     ("  hold %.2fs" % p["hold"]) if p["hold"] > 1e-6 else "",
                     ("  cut %.2fs (%s)" % (p["cut"], p["cut_mode"])) if p["cut"] > 1e-6 else ""))
        for an_ in report["anchors"]:
            log("  anchor %-9s src %.2f → out %.2f (%.0f%% of cue, %s)"
                  % (an_["role"], an_["src"], an_["out"], an_["at"] * 100, an_["moment_source"]))
    else:
        segs = build_segments(cues, beats, tail=TAIL)
        rows = frame_table(segs)
        pieces, report = [], {"window": None, "anchors": [], "cost": None}
    dur = len(rows) / FPS
    log("timing: %s  segments: %d  frames: %d  duration: %.2fs" % (timing, len(segs), len(rows), dur))

    # relevant holds (GRIP bboxes) that must stay in frame with the climber
    hold_ids = set(crux["evidence"].get("route_hold_ids", []))
    holds = {h["id"]: h for h in route.get("candidate_holds", []) + route.get("holds", [])}
    scene_holds = None
    for hid in hold_ids:
        h = holds.get(hid)
        if h:
            b = h["bbox"]
            scene_holds = [b[0], b[1], b[2], b[3]] if scene_holds is None else \
                [min(scene_holds[0], b[0]), min(scene_holds[1], b[1]),
                 max(scene_holds[2], b[2]), max(scene_holds[3], b[3])]
    BODY_TORSO[0] = torso
    BONE_MED[0] = bone_medians(frames_src, rows)

    # camera selection: static for compact/vertical cruxes, smooth horizontal track for wide traverses
    cam_opt = a.camera or beats.get("camera") or "auto"
    if style != "boulder" and cam_opt == "auto":
        cam_opt = "static"
    (cx, cy, wh), scene, crop, cam_dx, cam_mode = tracking_camera(
        frames_src, rows, scene_holds, torso, fw, fh, mode=cam_opt)
    ww = wh * CANVAS_W / CANVAS_H
    log("scene:", None if scene is None else [round(v) for v in scene],
          "| camera=%s window %.0fx%.0f @ (%.0f,%.0f)" % (cam_mode, ww, wh, cx, cy),
          "| crop:", crop, "size", crop[2] - crop[0], "x", crop[3] - crop[1])
    cam = [(cx, cy, wh)] * len(rows)

    # per-frame payload (source frame keypoint/contacts/com + camera)
    payload = []
    interp = timing == "flow"
    for n, (si, src_t) in enumerate(rows):
        fi = int(round(src_t * fps))
        fr, k, com = pose_at(frames_src, fps, src_t, interp)
        ev = fr.get("contact_evidence") or {}
        payload.append({
            "fi": fi, "t": round(src_t, 3), "k": k, "com": com,
            "c": {k_: {"s": (ev.get(k_) or {}).get("status"), "h": (ev.get(k_) or {}).get("hold_id")}
                  for k_ in ("lh", "rh", "lf", "rf")},
            "support": fr.get("support"), "support_poly": fr.get("support_poly"),
            "state": fr.get("state"), "n_support": fr.get("n_support"),
            "com_in_support": fr.get("com_in_support"),
            "cam": [round(cam[n][0], 1), round(cam[n][1], 1), round(cam[n][2], 1)],
            "seg": si,
        })

    # boulder style: every arrow and label is precomputed and gated here, before the
    # footage is rendered (the gates need only the per-frame payload)
    analysis_overlay = None
    if a.style == "analysis":
        import analysis_style
        analysis_overlay = analysis_style.build_analysis(
            rows, an.get("events"), techniques, beats, cues, FPS, dur,
        )
    boulder = None
    if a.style == "boulder":
        boulder = build_boulder_overlay(a, payload, cues, beats, holds, anchors, principle_card, crop,
                                        (fw, fh), frames_src, fps, out, cam_dx=cam_dx)
    if a.check_only:
        print(json.dumps({"ok": True, "rule": "reveal_gates_passed", "json_path": "$.reveal_hold_ids",
                          "hold_id": None, "doc_anchor": "references/real.md#boulder",
                          "reveal_hold_ids": sorted(reveal_hold_ids)},
                         ensure_ascii=False, separators=(",", ":")))
        return

    if not a.skip_ffmpeg:
        reused = render_retimed(Path(a.video), segs, crop, out / "retimed.mp4",
                                scale=min(1.0, CANVAS_H / wh), resume=not a.no_resume)
        if not reused:
            print("wrote retimed.mp4")

    # holds to outline: crux holds + every hold touched in the used frames
    touched = set(hold_ids)
    for p in payload:
        for v in p["c"].values():
            if isinstance(v["h"], int):
                touched.add(v["h"])
    if style in ("explainer", "boulder"):
        touched &= reveal_hold_ids
    hold_geo = []
    for hid in sorted(touched):
        h = holds.get(hid)
        if not h:
            continue
        contact = h.get("contact_pixel")
        if contact is None and isinstance(h.get("contact_point"), list) and len(h["contact_point"]) == 2:
            contact = h["contact_point"]
        hold_geo.append({"id": hid, "contour": h.get("contour"), "bbox": h["bbox"],
                         "contact": contact, "x": h.get("x"), "y": h.get("y"),
                         "route": (hid in reveal_hold_ids) if style in ("explainer", "boulder") else h.get("status") == "confirmed",
                         "color": h.get("color_hex")})
    spans = ([(p["s0"], p["s1"]) for p in pieces] if pieces
             else [(s["src_t0"], s["src_t1"]) for s in segs])
    anc_geo = [{"id": z["id"], "x": z["x"], "y": z["y"], "r": z["r"],
                "t0": z["t0"], "t1": z["t1"]} for z in anchors
               if (style not in ("explainer", "boulder") or z["id"] in reveal_hold_ids)
               and any(s0 - 0.5 <= z["t1"] and z["t0"] <= s1 + 0.5 for s0, s1 in spans)]

    def piece_speed_at(t):
        for p in pieces:
            if p["o0"] <= t < p["o1"]:
                return round(p["speed"], 2)
        return None

    # cue windows and beat metadata for the HUD
    kind = beats.get("kind", "explainer")
    validate_kind(kind, beats, cues)
    cue_meta = [{"role": c["role"], "text": c["text"], "start": c["start"], "end": c["end"],
                 "label": beats["beats"].get(c["role"], {}).get("label", ""),
                 "kicker": beats["beats"].get(c["role"], {}).get("kicker"),
                 "tone": beats["beats"].get(c["role"], {}).get("tone"),
                 "source": beats["beats"].get(c["role"], {}).get("source"),
                 "quote": beats["beats"].get(c["role"], {}).get("quote"),
                 "correct": beats["beats"].get(c["role"], {}).get("correct"),
                 "focus": beats["beats"].get(c["role"], {}).get("focus", ["body"]),
                 "speed": (piece_speed_at((c["start"] + c["end"]) / 2) if pieces else
                           next((round(s["speed"], 2) for s in segs
                                 if s["beat"] == c["role"] and s["mode"] == "play"), None))}
                for c in cues]
    # source time shown per output frame (for the timecode pill)
    data = {"fps": FPS, "dur": round(dur, 3), "n": len(payload), "frames": payload,
            "timing": timing, "kind": kind, "tokens": TOKENS, "style": style,
            # arrow prominence multiplier (canvas px): wide shots read as "no arrows" at 1.0
            "arrow_scale": round(float(beats.get("arrow_scale", 1.0)), 2),
            "seg": [{"beat": s["beat"], "mode": s["mode"], "t0": round(s["out_t0"], 3),
                     "t1": round(s["out_t1"], 3), "src0": round(s["src_t0"], 3),
                     "speed": round(s.get("v", s.get("speed", 0.0)), 3)} for s in segs],
            "pieces": [{"beat": p["beat"], "t0": p["o0"], "t1": p["o1"], "src0": p["s0"], "src1": p["s1"],
                        "speed": p["speed"], "hold": p["hold"], "cut": p["cut"]} for p in pieces],
            "anchors": report.get("anchors", []),
            "cues": cue_meta, "holds": hold_geo, "anchors_geo": anc_geo, "arrows": beats.get("arrows", []),
            "crop": crop,
            "magnify": beats.get("magnify", []),
    "principle": principle_card,
            "spotlight": beats.get("spotlight", True),
    # "top-right": the move itself occupies the lower-left of the window (wide
    # scene: a swing that travels across the wall), so the tiles move off it
    "tiles": beats.get("tiles", TOKENS["tiles"]),
            "fw": fw, "fh": fh, "torso": torso, "canvas": [CANVAS_W, CANVAS_H],
            "anchor_x": ANCHOR_X, "anchor_y": ANCHOR_Y, "scene_holds": scene_holds,
            "hold_labels": beats.get("hold_labels", a.hold_labels),
            "label": a.crux_label or crux["tech"],
            "series": a.series, "crux": {"id": crux["id"], "tech": crux["tech"],
                                          "t0": crux["t0"], "t1": crux["t1"]}}
    data["segment_contract"] = [{"beat": s["beat"], "mode": s["mode"],
                                  "out_t0": round(s["out_t0"], 5), "out_t1": round(s["out_t1"], 5),
                                  "src_t0": round(s["src_t0"], 5), "src_t1": round(s["src_t1"], 5),
                                  "speed": round(s.get("speed", 0.0), 5)} for s in segs]
    # keep the field name the template already reads for inferred anchors
    data["anchors"] = data.pop("anchors_geo")
    data["flow_anchors"] = report.get("anchors", [])
    if boulder is not None:
        # boulder style: the precomputed overlay (boulder_style.py) and the shift the
        # template applies to the whole top panel stack (room for a chapter band)
        data["boulder"] = boulder
        data["top_offset"] = int(max(0, a.hud_top))
    if analysis_overlay is not None:
        data["analysis"] = analysis_overlay
    (out / "data.js").write_text("window.__EXPL = " + json.dumps(data, ensure_ascii=False,
                                                                  separators=(",", ":")) + ";",
                                 encoding="utf-8")
    if analysis_overlay is not None:
        import analysis_style
        html = analysis_style.render_html(ANALYSIS_TEMPLATE, a, crux, (fw, fh), crop,
                                          dur, float(cues[-1]["end"]))
    elif boulder is not None:
        import boulder_style
        html = boulder_style.render_html(BOULDER_TEMPLATE.read_text(encoding="utf-8"), boulder, dur,
                                         float(cues[-1]["end"]), a.hud_top)
    else:
        html = skeleton_html(a, crux, fw, fh, crop, dur, cue_meta, cues)
    (out / "index.html").write_text(html, encoding="utf-8")
    # narration track = the deterministic audio preview (same cue layout)
    import shutil
    src_wav = Path(a.cues).with_name("narration_preview.wav")
    shutil.copyfile(src_wav, out / "narration_track.wav")
    # Offline GSAP ships inside this skill; never borrow another skill's assets.
    if not GSAP_ASSET.is_file():
        raise SystemExit("assets/gsap.min.js is missing")
    shutil.copyfile(GSAP_ASSET, out / "gsap.min.js")
    # narration.json for the director's native caption track (anim-local time)
    (out / "narration.json").write_text(json.dumps(cues, ensure_ascii=False, indent=1), encoding="utf-8")
    speeds = ([p["speed"] for p in pieces] if pieces
              else [s["speed"] for s in segs if s["mode"] == "play"])
    meta = {"kind": "pose_overlay_explainer_2d", "crux": data["crux"], "label": data["label"],
            "timing": timing,
            "duration_s": data["dur"], "n_frames": len(payload), "fps": FPS,
            "canvas": [CANVAS_W, CANVAS_H], "crop_source_px": crop, "camera_mode": cam_mode, "segments": data["seg"],
            "pieces": data["pieces"], "flow_anchors": data["flow_anchors"],
            "cues": cue_meta, "holds_source": "GRIP (route.json) + inferred anchors",
            "speed_range": [round(min(speeds), 3), round(max(speeds), 3)] if speeds else [0.0, 0.0],
            "hold_seconds_total": round(sum(p["hold"] for p in pieces), 3),
            "cut_seconds_total": round(sum(p["cut"] for p in pieces), 3),
            # hook slice for the opening: centred on the last narrated instant
            # (the latch / apex), 1.4 s before and 1.2 s after it
            "hook_window": (next(([round(an_["out"] - 1.4, 2), round(an_["out"] + 1.2, 2)]
                                  for an_ in reversed(report.get("anchors", []))), None)
                            if timing == "flow" else
                            next(([c["start"], c["end"]] for c in cues if c["role"] == "step3"),
                                 [cues[0]["start"], cues[0]["end"]])),
            "narration_timed": str(Path(a.cues).resolve()),
            "mechanics": {"support_hull": "explicit on contacts only", "com_plumb": True,
                          "moment_arm": "horizontal geometric offset, not a force estimate",
                          "arrow_kinds": ["force", "motion", "torque"]},
            "magnify": data["magnify"], "spotlight": data["spotlight"],
            "contact_anchors": "reviewed contact_pixel when present, otherwise GRIP centre with joint connector",
            "retimed_footage": "retimed.mp4 (source crop, mci slow motion, no audio)",
            "flow_note": ("one continuous forward pass: anchors from beats.json, no replay, holds only on "
                          "narrated instants when the footage cannot fill a cue"
                          if timing == "flow" else "legacy per-cue windows with end freezes"),
            "note": "real footage + 2D pose/contact/hold overlays; no 3D model, no synthetic body"}
    if boulder is not None:
        # the composition shows the boulder-style overlay: say what it really draws
        meta.update({
            "style": "boulder", "hud_top": data["top_offset"],
            "boulder": {"highlights": len(boulder["highlights"]), "arrows": len(boulder["arrows"]),
                        "audit": "boulder_audit.json"},
            "mechanics": {"support_hull": "not drawn", "com_plumb": False, "moment_arm": "not drawn",
                          "arrow_kinds": ["force", "motion"],
                          "arrow_anchor": "force: edge of the hold the limb is really on when the arrow lights up"},
            "note": "real footage + boulder-style hold highlights / arrows / labels; no skeleton, no 3D model"})
    if analysis_overlay is not None:
        meta["analysis"] = {"panels": analysis_overlay["panels"],
                            "events": len(analysis_overlay["events"]),
                            "arrow_track": len(analysis_overlay["arrow_track"]),
                            "event_source": "per-limb debounced support stream"}
    if a.style in ("explainer", "boulder"):
        meta["reveal_gate"] = {
            "status": "pass", "scope": "input_and_static_overlay",
            "reveal_hold_ids": sorted(reveal_hold_ids),
            "source_colour": "code_path_no_greyscale", "encoded_pixel_audit": "not_run",
        }
    meta["style"] = a.style
    (out / "meta.draft.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote", out / "index.html", "data.js, meta.draft.json")
    if a.render:
        if a.skip_ffmpeg:
            raise SystemExit("--render cannot be combined with --skip-ffmpeg")
        finalize_segment(a, out, beats, data, principle_card, cues)


if __name__ == "__main__":
    main()
