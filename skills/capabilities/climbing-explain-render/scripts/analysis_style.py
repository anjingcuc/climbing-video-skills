"""Analysis-style composition helpers.

 climbing-pose-tracking owns biomechanics. This module only localises its
 transfer events, maps them onto output time and queues readable captions.
"""
import copy
import html as html_lib
from pathlib import Path

PANEL_DEFAULTS = {
    "contacts": True,
    "technique": True,
    "events": True,
    "com_trail": True,
    "support_polygon": True,
    "captions": False,
}


def display_transfer_event(event):
    """Keep the producer verdict intact while adding display-only labels."""
    moved = list(event["moved"])
    label = {
        "three_point_transfer": "三点平衡转移",
        "weight_shift": "重心转移",
    }[event["kind"]]
    return dict(event, limb=moved[0] if len(moved) == 1 else "", label=label)


def normalize_beats(beats, cues):
    """Fill analysis defaults and resolve its arrow track against narration cues."""
    beats = copy.deepcopy(beats)
    extension = beats.get("analysis") or {}
    panels = dict(PANEL_DEFAULTS)
    panels.update(extension.get("panels") or {})
    # Display lead/gap only; these values never re-detect support or transfers.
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


def schedule_event_captions(events, rows, fps, duration, debounce=None):
    """Map producer events to output time and queue every readable caption."""
    timing = {"on_s": 0.1, "off_s": 0.1}
    timing.update(debounce or {})
    scheduled = []
    cursor = 0.0
    for event in events:
        start = max(cursor, _source_to_output(event["t0"], rows, fps) - timing["on_s"], 0.0)
        source_end = _source_to_output(event["t1"], rows, fps)
        display = min(3.0, max(0.8, source_end - start))
        end = min(duration, start + display)
        if end - start < 0.45:
            continue  # no readable room before the segment ends
        scheduled.append(dict(event, out_t0=round(start, 5), out_t1=round(end, 5)))
        cursor = end + timing["off_s"]
    return scheduled


def build_analysis(rows, source_events, techniques, beats, cues, out_fps, duration):
    """Present producer events; never derive a second biomechanics verdict."""
    extension = beats["analysis"]
    source_start = min(row[1] for row in rows)
    source_end = max(row[1] for row in rows)
    events = [display_transfer_event(event) for event in (source_events or [])
              if event["t1"] >= source_start and event["t0"] <= source_end]
    from gen_tutorial import caption_html
    captions = [{
        "start": float(cue["start"]),
        "end": float(cue["end"]),
        "html": caption_html(cue["text"], cue.get("terms", [])),
    } for cue in cues]
    return {
        "panels": extension["panels"],
        "debounce": extension["debounce"],
        "com_trail_s": extension["com_trail_s"],
        "arrow_track": extension["arrow_track"],
        "techniques": techniques,
        "events": schedule_event_captions(
            events, rows, out_fps, duration, extension["debounce"]),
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
