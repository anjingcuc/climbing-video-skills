# -*- coding: utf-8 -*-
"""realign.py — re-anchor funasr word times onto whisper via char-stream
alignment (difflib matching blocks, bounded interpolation).

The repo's warp step can stretch times beyond video duration on some
files; this re-derives bounded times from the cached raw streams.

Usage: python realign.py <work_dir>
Reads words_<stem>.json.raw.json, overwrites words_<stem>.json.
"""
import difflib
import json
import re
import sys
from pathlib import Path


def core(w):
    return re.sub(r"[，。！？、；：,.!?;:\s]", "", w["word"])


def char_stream(words):
    chars, owner = [], []
    for i, w in enumerate(words):
        for ch in core(w):
            chars.append(ch)
            owner.append(i)
    return "".join(chars), owner


def whisper_time_at(ww, w_owner, ci):
    wi = w_owner[ci]
    w = ww[wi]
    n = len(core(w))
    if n == 0:
        return w["start"]
    start_pos = sum(len(core(ww[k])) for k in range(wi))
    frac = (ci - start_pos) / n
    return w["start"] + (w["end"] - w["start"]) * frac


def realign(fw, ww):
    fa, f_owner = char_stream(fw)
    wa, w_owner = char_stream(ww)
    blocks = [b for b in difflib.SequenceMatcher(
        None, fa, wa, autojunk=False).get_matching_blocks() if b.size >= 4]
    starts = {}
    n = 0
    for i, w in enumerate(fw):
        starts[i] = n
        n += len(core(w))
    out = []
    for i, w in enumerate(fw):
        c0, c1 = starts[i], starts[i] + len(core(w)) - 1
        t0 = t1 = None
        for b in blocks:
            if b.a <= c0 < b.a + b.size:
                t0 = whisper_time_at(ww, w_owner, b.b + (c0 - b.a))
            if b.a <= c1 < b.a + b.size:
                t1 = whisper_time_at(ww, w_owner, b.b + (c1 - b.a))
        if t0 is None or t1 is None or t1 <= t0:
            best = min(blocks, key=lambda b: min(abs(b.a - c0),
                       abs(b.a + b.size - c1)), default=None)
            if best:
                t0 = t0 or whisper_time_at(ww, w_owner,
                                           best.b + max(0, min(c0 - best.a,
                                                       best.size - 1)))
                t1 = t1 or t0
            else:
                t0 = t1 = ww[0]["start"] if ww else 0
        nw = dict(w)
        nw["start"], nw["end"] = round(t0, 3), round(max(t1, t0 + 0.08), 3)
        out.append(nw)
    for k in range(1, len(out)):
        if out[k]["start"] < out[k - 1]["start"]:
            out[k]["start"] = out[k - 1]["start"]
        if out[k]["end"] < out[k]["start"] + 0.05:
            out[k]["end"] = out[k]["start"] + 0.05
    return out


def to_segments(words):
    segs, cur = [], []
    prev_end = None

    def flush():
        if cur:
            segs.append({"start": round(cur[0]["start"], 3),
                         "end": round(cur[-1]["end"], 3),
                         "text": "".join(w["word"] for w in cur),
                         "words": [{"word": w["word"],
                                    "start": round(w["start"], 3),
                                    "end": round(w["end"], 3)}
                                   for w in cur]})
            cur.clear()
    for w in words:
        if prev_end is not None and w["start"] - prev_end > 0.9:
            flush()
        cur.append(w)
        if any(c in w["word"] for c in "。！？!?"):
            flush()
        prev_end = w["end"]
    flush()
    return segs


def main():
    work = Path(sys.argv[1])
    for rf in sorted(work.glob("words_*.json.raw.json")):
        d = json.loads(rf.read_text(encoding="utf-8"))
        fw, ww = d["funasr"], d["whisper"]
        if not fw:
            continue
        words = realign(fw, ww) if ww else fw
        wf = work / (rf.name.replace(".raw.json", ".json"))
        wf.write_text(json.dumps({"segments": to_segments(words)},
                                 ensure_ascii=False, indent=1),
                      encoding="utf-8")
        print("%s: end=%.1f funasr_raw=%.1f" %
              (rf.name.replace("words_", "").replace(".raw.json", ""),
               words[-1]["end"], fw[-1]["end"]))


if __name__ == "__main__":
    main()
