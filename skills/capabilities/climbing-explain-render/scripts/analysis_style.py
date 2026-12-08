"""Analysis-style composition helpers.

Transfer events are deliberately rebuilt from the per-limb support stream instead
of reusing biomech.events: upstream overlap merging is useful for a summary but
can turn several moves into one 3--5 s window and hide three-point transfers.
"""
import copy
import html as html_lib
import json
import math
from pathlib import Path

LIMBS = ("lh", "rh", "lf", "rf")
PANEL_DEFAULTS = {
    "contacts": True,
    "technique": True,
    "events": True,
    "com_trail": True,
    "support_polygon": True,
    "captions": True,
}


def _debounce_stream(values, fps, on_s, off_s):
    """Return a boolean stream; None carries state and short runs never flip it."""
    initial = next((value for value in values if value is not None), False)
    state = bool(initial)
    result = [state] * len(values)
    candidate = None
    since = 0
    for i, value in enumerate(values):
        result[i] = state
        if value is None or bool(value) == state:
            candidate = None
            continue
        value = bool(value)
        if candidate != value:
            candidate, since = value, i
        required = on_s if value else off_s
        if (i - since + 1) / fps + 1e-9 < required:
            continue
        for j in range(since, i + 1):
            result[j] = value
        state = value
        candidate = None
    return result


def _state_name(count):
    return "%dpt" % count


def derive_transfer_events(frames, fps, min_disp, on_s=0.2, off_s=0.2,
                           torso_px=100.0):
    """Build one event per debounced limb-off episode, without overlap merging.

    s0/s1 are the support counts immediately before/after that limb's episode.
    Only episodes bounded by support qualify, and the centre of mass must move
    at least min_disp torso lengths. Two-phase re-detection flicker is absorbed
    by the independent on/off debounce above.
    """
    if not frames or fps <= 0 or torso_px <= 0:
        return []
    streams = {
        limb: _debounce_stream(
            [(frame.get("support") or {}).get(limb) for frame in frames],
            fps, on_s, off_s,
        )
        for limb in LIMBS
    }
    events = []
    for limb in LIMBS:
        stream = streams[limb]
        i = 1
        while i < len(stream) - 1:
            if stream[i] or not stream[i - 1]:
                i += 1
                continue
            start = i
            while i + 1 < len(stream) and not stream[i + 1]:
                i += 1
            end = i + 1  # first frame where support is re-established
            if end >= len(stream):
                break
            before = sum(streams[other][start - 1] for other in LIMBS)
            after = sum(streams[other][end] for other in LIMBS)
            com0 = frames[start].get("com")
            com1 = frames[end].get("com")
            if com0 and com1:
                dx = (com1[0] - com0[0]) / torso_px
                dy = (com1[1] - com0[1]) / torso_px
                disp = math.hypot(dx, dy)
                if disp + 1e-9 >= min_disp:
                    s0, s1 = _state_name(before), _state_name(after)
                    events.append({
                        "limb": limb,
                        "moved": [limb],
                        "t0": round(start / fps, 5),
                        "t1": round(end / fps, 5),
                        "dur": round((end - start) / fps, 5),
                        "dx": round(dx, 5),
                        "dy": round(dy, 5),
                        "disp": round(disp, 5),
                        "s0": s0,
                        "s1": s1,
                        "label": "三点平衡转移" if s0 == s1 == "3pt" else "重心转移",
                    })
            i = end + 1
    events.sort(key=lambda event: (event["t0"], LIMBS.index(event["limb"])))
    return events


def normalize_beats(beats, cues):
    """Fill analysis defaults and resolve its arrow track against narration cues."""
    beats = copy.deepcopy(beats)
    extension = beats.get("analysis") or {}
    panels = dict(PANEL_DEFAULTS)
    panels.update(extension.get("panels") or {})
    debounce = {"on_s": 0.2, "off_s": 0.2}
    debounce.update(extension.get("debounce") or {})
    cue_by_role = {cue["role"]: cue for cue in cues}
    tracks = []
    derived = []
    for source in extension.get("arrow_track") or []:
        track = dict(source)
        role = track.get("cue")
        cue = cue_by_role.get(role)
        if cue is None:
            raise SystemExit("analysis arrow_track cue %r is absent from narration_timed" % role)
        t0 = float(track.get("t0", cue["start"]))
        t1 = float(track.get("t1", cue["end"]))
        if not (float(cue["start"]) - 1e-6 <= t0 < t1 <= float(cue["end"]) + 1e-6):
            raise SystemExit("analysis arrow_track %r must lie inside its narration cue" % role)
        track["t0"], track["t1"] = round(t0, 5), round(t1, 5)
        tracks.append(track)
        arrow = {"beat": role, "kind": track["kind"]}
        for key in ("from", "to", "motion", "label"):
            if key in track:
                arrow[key] = track[key]
        derived.append(arrow)
    beats["analysis"] = {
        "panels": panels,
        "debounce": debounce,
        "com_trail_s": float(extension.get("com_trail_s", 2.5)),
        "arrow_track": tracks,
    }
    # The base arrow array remains the shared real-footage interchange form;
    # analysis.arrow_track adds the concrete narration timestamps above it.
    beats["arrows"] = derived
    return beats


def _source_to_output(source_t, rows, fps):
    if not rows:
        return 0.0
    index = min(range(len(rows)), key=lambda i: abs(float(rows[i][1]) - source_t))
    return index / fps


def schedule_event_captions(events, rows, fps, duration):
    """Map independent source events to output time and queue every caption."""
    scheduled = []
    cursor = 0.0
    for event in events:
        start = max(cursor, _source_to_output(event["t0"], rows, fps) - 0.1, 0.0)
        source_end = _source_to_output(event["t1"], rows, fps)
        display = min(3.0, max(0.8, source_end - start))
        end = min(duration, start + display)
        if end - start < 0.45:
            continue  # no readable room before the segment ends
        scheduled.append(dict(event, out_t0=round(start, 5), out_t1=round(end, 5)))
        cursor = end + 0.1
    return scheduled


def build_analysis(frames_src, rows, src_fps, torso_px, params, techniques,
                   beats, cues, out_fps, duration):
    """Precompute panel data, debounced events and narration-synced captions."""
    extension = beats["analysis"]
    debounce = extension["debounce"]
    source_start = min(row[1] for row in rows)
    source_end = max(row[1] for row in rows)
    events = derive_transfer_events(
        frames_src, src_fps, float((params or {}).get("transfer_min_disp", 0.08)),
        on_s=float(debounce["on_s"]), off_s=float(debounce["off_s"]),
        torso_px=torso_px,
    )
    events = [event for event in events
              if event["t1"] >= source_start and event["t0"] <= source_end]
    from gen_tutorial import caption_html
    captions = [{
        "start": float(cue["start"]),
        "end": float(cue["end"]),
        "html": caption_html(cue["text"], cue.get("terms", [])),
    } for cue in cues]
    return {
        "panels": extension["panels"],
        "debounce": debounce,
        "com_trail_s": extension["com_trail_s"],
        "arrow_track": extension["arrow_track"],
        "techniques": techniques,
        "events": schedule_event_captions(events, rows, out_fps, duration),
        "captions": captions,
    }


def render_html(template_path, args, crux, image_size, crop, duration, audio_duration):
    """Instantiate the migrated overlay template without runtime CDN assets."""
    html = Path(template_path).read_text(encoding="utf-8")
    replacements = {
        "{{DUR}}": "%.3f" % duration,
        "{{ADUR}}": "%.3f" % audio_duration,
        "{{FW}}": str(image_size[0]),
        "{{FH}}": str(image_size[1]),
        "{{CX}}": str(crop[0]),
        "{{CY}}": str(crop[1]),
        "{{CW}}": str(crop[2] - crop[0]),
        "{{CH}}": str(crop[3] - crop[1]),
        "{{LABEL}}": html_lib.escape(args.crux_label or crux["tech"]),
        "{{SERIES}}": html_lib.escape(args.series),
    }
    for key, value in replacements.items():
        html = html.replace(key, value)
    return html
