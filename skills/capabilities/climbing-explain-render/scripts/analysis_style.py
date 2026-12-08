"""Analysis-style composition helpers.

Transfer events are deliberately rebuilt from the per-limb support stream instead
of reusing biomech.events: upstream overlap merging is useful for a summary but
can turn several moves into one 3--5 s window and hide three-point transfers.
"""
import math

LIMBS = ("lh", "rh", "lf", "rf")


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
