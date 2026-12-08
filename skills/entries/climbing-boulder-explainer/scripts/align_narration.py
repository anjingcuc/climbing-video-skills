# -*- coding: utf-8 -*-
"""把抱石动作标注对齐到教练原声或接触证据，写出源片秒。

用法：python align_narration.py <annotations.json> --transcript <transcript.json>
       --contacts <contacts.jsonl> --output <annotations.aligned.json>

时间只从 climbing-transcribe 的词级账本与 climbing-grip-contact 的逐帧接触取得；
手写 t0 只作为重复短语的 t_hint。失败时不写输出。
"""
import argparse
import json
import sys
from pathlib import Path


class AnchorError(ValueError):
    """声明的口播或接触锚点在证据里不存在。"""


def load_words(path):
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or not isinstance(doc.get("words"), list):
        raise AnchorError("transcript 不是 climbing-transcribe 的词级账本（缺 words 数组）")
    words = [(float(w["start"]), float(w["end"]), str(w.get("text", "")), int(w["gid"]))
             for w in doc["words"] if not w.get("dropped")]
    words.sort(key=lambda w: (w[0], w[1], w[3]))
    return words


def load_contacts(path):
    """逐帧接触 JSONL → (fps, frames)；meta 行本身不是一帧。"""
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    if not rows or rows[0].get("kind") != "meta":
        raise AnchorError("contacts 不是 climbing-grip-contact 的 JSONL（首行不是 meta）")
    return float(rows[0]["fps"]), rows[1:]


def contact_onset(contacts, limb, hold, near=None, radius=3.0, settle=0.10):
    fps, frames = contacts
    matching = [i for i, frame in enumerate(frames)
                if (frame.get(limb) or {}).get("status") == "on"
                and (frame.get(limb) or {}).get("hold_id") == hold]
    if not matching:
        return None
    runs, start = [], matching[0]
    for previous, current in zip(matching, matching[1:]):
        if current != previous + 1:
            runs.append((start, previous))
            start = current
    runs.append((start, matching[-1]))
    needed = max(1, int(round(settle * fps)))
    onsets = [frames[start]["t"] for start, end in runs if end - start + 1 >= needed]
    if not onsets:
        return None
    if near is None:
        return onsets[0]
    onsets.sort(key=lambda t: abs(t - near))
    return onsets[0] if abs(onsets[0] - near) <= radius else None


def find_cue(words, needles, near=None, radius=6.0, window=16):
    """按顺序找全部 needle；返回首词起点、末词终点与首个词的数组下标。"""
    best = None
    for i in range(len(words)):
        found, j = [], i
        for needle in needles:
            while j < len(words) and needle not in words[j][2]:
                j += 1
            if j >= len(words) or j - i > window:
                break
            found.append(j)
            j += 1
        if len(found) != len(needles):
            continue
        start = words[found[0]][0]
        distance = abs(start - near) if near is not None else 0.0
        if near is not None and distance > radius:
            continue
        candidate = (start, words[found[-1]][1], found[0], distance)
        if best is None or distance < best[3]:
            best = candidate
    return None if best is None else best[:3]


def next_speech_gap(words, t0, pause=0.45):
    for previous, following in zip(words, words[1:]):
        if previous[1] >= t0 and following[0] - previous[1] >= pause:
            return following[0]
    return None


def resolve_cue(spec, words, min_show=1.2):
    hint = spec.get("t_hint", spec.get("t0"))
    near = float(hint) if hint is not None else None
    hit = find_cue(words, spec["cue"], near=near)
    if hit is None:
        hit = find_cue(words, spec["cue"])
    if hit is None:
        raise AnchorError("cue %r 不在词级账本里" % (spec["cue"],))
    t0, t1, index = hit
    if near is not None and abs(t0 - near) > 6.0:
        raise AnchorError("cue %r 在 %.2fs，离提示 %.2fs 超过 6 秒" % (spec["cue"], t0, near))
    detail = list(spec["cue"])
    if spec.get("cue_end"):
        end_hit = find_cue(words[index + 1:], spec["cue_end"])
        if end_hit is None:
            raise AnchorError("cue_end %r 没有出现在 cue 之后" % (spec["cue_end"],))
        t1 = end_hit[1]
        detail += [".."] + list(spec["cue_end"])
    else:
        wanted = max(t1, t0 + float(spec.get("min_show", min_show)))
        gap = next_speech_gap(words, t0)
        t1 = min(wanted, gap - 0.05) if gap else wanted
        t1 = max(t1, t0 + 0.4)
    return t0, t1, {"kind": "cue", "detail": detail}


def align(notes, words, contacts):
    flow = notes.get("flow") or {}
    groups = [("arrows", notes.get("arrows", [])),
              ("facing", flow.get("facing", [])),
              ("tension", flow.get("tension", [])),
              ("flow", flow.get("flow", []))]
    for _group, specs in groups:
        for spec in specs:
            if not (spec.get("cue") or spec.get("contact")):
                continue
            if "t_hint" not in spec and spec.get("t0") is not None:
                spec["t_hint"] = spec["t0"]
            if spec.get("cue"):
                t0, t1, anchor = resolve_cue(spec, words)
                waiting = spec.get("not_before")
                if waiting:
                    landed = contact_onset(contacts, waiting["limb"], waiting["hold"],
                                           near=t1, radius=(t1 - t0) + 4.0)
                    if landed is None:
                        raise AnchorError("%s 没有稳定接触岩点 %s，无法等待后显示" %
                                          (waiting["limb"], waiting["hold"]))
                    if landed > t0:
                        anchor["detail"] += ["waits for %s>%s @%.2f" %
                                             (waiting["limb"], waiting["hold"], landed)]
                        t0 = landed
                        t1 = max(t1, t0 + float(spec.get("min_show", 1.2)))
            else:
                declaration = spec["contact"]
                hint = spec.get("t_hint", spec.get("t0"))
                onset = contact_onset(contacts, declaration["limb"], declaration["hold"],
                                      near=float(hint) if hint is not None else None)
                if onset is None:
                    raise AnchorError("%s 没有稳定接触岩点 %s" %
                                      (declaration["limb"], declaration["hold"]))
                t0 = onset
                t1 = t0 + float(declaration.get("hold_time", 1.6))
                anchor = {"kind": "contact", "detail": [declaration["limb"], declaration["hold"]]}
            spec["t0"], spec["t1"], spec["_anchor"] = round(t0, 3), round(t1, 3), anchor
    bands = sorted(flow.get("flow", []), key=lambda item: item["t0"])
    for previous, following in zip(bands, bands[1:]):
        if previous["t1"] > following["t0"]:
            previous["t1"] = max(round(following["t0"], 3), round(previous["t0"] + 0.4, 3))
            previous.setdefault("_anchor", {})["cut_at"] = following["id"]
    return notes


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("annotations")
    parser.add_argument("--transcript", required=True)
    parser.add_argument("--contacts", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    try:
        notes = json.loads(Path(args.annotations).read_text(encoding="utf-8"))
        words = load_words(args.transcript)
        contacts = load_contacts(args.contacts)
        align(notes, words, contacts)
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(notes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print("align_narration.py: %s" % exc, file=sys.stderr)
        return 2
    print("aligned %d arrows -> %s" % (len(notes.get("arrows", [])), args.output))
    return 0


if __name__ == "__main__":
    sys.exit(main())
