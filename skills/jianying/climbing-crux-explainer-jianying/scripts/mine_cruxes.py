# -*- coding: utf-8 -*-
"""mine_cruxes.py — deterministic crux (难点) candidate mining from
climbing-pose-analysis outputs.

Scores technique phases/events by teaching value, boosts candidates that
overlap difficulty-mentioning speech captions and large-displacement CoM
transfers, suppresses near-duplicates, and writes a ranked candidate list.
The director (LLM + user) picks 1-3 from it — see references/DIRECTION.md.

Usage:
  python mine_cruxes.py <analysis.json> <tech.json>
      [--captions caps.json] [--top 6] [--min-gap 3.0]
      [-o crux_candidates.json]

Output entries: {tech, t0, t1, dur_s, score, evidence:{...}} — times are
absolute source seconds (same convention as tech_moves.py output).
"""
import argparse
import json
from pathlib import Path

# Teaching value of each detector (TECHNIQUES.md detector set). Rare +
# principle-rich moves score high; trivial/recovery moves score low.
WEIGHTS = {
    "heel_hook": 3.0, "drop_knee": 3.0, "knee_bar": 3.0, "dyno": 3.0,
    "mantle": 2.6, "lock_off": 2.4, "flagging": 2.2, "side_on": 1.8,
    "high_step": 1.5, "rock_over": 1.4, "foot_swap": 1.0,
    "match_hands": 1.0, "cross_hands": 1.0, "cross_feet": 0.9,
    "straight_arm": 0.4,
}
FALLBACK_TECH = "重心转移"

# Speech tokens that mark a moment as difficult for the climber themselves.
DIFFICULTY_TOKENS = ("难", "卡", "掉", "滑", "不敢", "关键", "搞不定",
                     "没办法", "够不着", "试了好")

CAPTION_BONUS = 2.0        # per overlapping difficulty caption (capped)
DISP_BONUS = 0.8           # overlapping CoM transfer with disp >= DISP_MIN
DISP_MIN = 0.24            # body lengths (身位)
DUR_BONUS_CAP = 1.5        # max duration bonus


def rank(frames, tech, captions=None, top=6, min_gap=3.0):
    """Pure scoring. frames/tech are loaded analysis.json/tech.json dicts;
    captions is an optional list of {start,end,text}. Returns candidates."""
    fps = frames["stats"]["fps"]
    climbing = [(f["i"], bool(f["climbing"])) for f in frames["frames"]]
    climb_idx = {i for i, c in climbing if c}

    def in_climb(a, b):
        mid = int((a + b) / 2 * fps)
        return mid in climb_idx

    cands = []

    def add(name, t0, t1, base, ev):
        if t1 - t0 < 0.5 or not in_climb(t0, t1):
            return
        score = base + min((t1 - t0) / 4.0, DUR_BONUS_CAP)
        if captions:
            hits = [c["text"] for c in captions
                    if c["start"] < t1 + 1.5 and c["end"] > t0 - 1.5
                    and any(k in c["text"] for k in DIFFICULTY_TOKENS)]
            if hits:
                score += CAPTION_BONUS
                ev["caption_hits"] = hits[:3]
        cands.append({"tech": name, "t0": round(t0, 2), "t1": round(t1, 2),
                      "dur_s": round(t1 - t0, 2), "score": round(score, 2),
                      "evidence": ev})

    for p in tech.get("phases", []):
        ev = {"kind": "phase", "dur_s": round(p["t1"] - p["t0"], 2)}
        if p.get("side"):
            ev["side"] = p["side"]
        add(p["name"], p["t0"], p["t1"], WEIGHTS.get(p["name"], 1.0), ev)
    for e in tech.get("events", []):
        t = e["t"]
        ev = {"kind": "event"}
        if e.get("side"):
            ev["side"] = e["side"]
        add(e["name"], t - 1.0, t + 1.5, WEIGHTS.get(e["name"], 1.0), ev)

    if not cands:  # no technique detected — fall back to big transfers
        for ev0 in frames.get("events", []):
            d = ev0.get("disp") or 0.0
            if d >= DISP_MIN + 0.06:
                add(FALLBACK_TECH, ev0["t0"], ev0["t1"], 1.2,
                    {"kind": "transfer", "disp": round(d, 2)})

    # transfer-overlap bonus for every candidate
    for c in cands:
        big = [e for e in frames.get("events", [])
               if (e.get("disp") or 0) >= DISP_MIN
               and e["t0"] < c["t1"] + 1.0 and e["t1"] > c["t0"] - 1.0]
        if big:
            c["score"] = round(c["score"] + DISP_BONUS, 2)
            c["evidence"]["max_disp"] = round(
                max(e["disp"] for e in big), 2)

    # cluster: suppress lower-score candidates within min_gap of a kept one
    cands.sort(key=lambda c: -c["score"])
    kept = []
    for c in cands:
        near = next((k for k in kept
                     if c["t0"] < k["t1"] + min_gap
                     and k["t0"] < c["t1"] + min_gap), None)
        if near:
            near.setdefault("merged", []).append(c["tech"])
            continue
        kept.append(c)
    return kept[:top]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("analysis")
    ap.add_argument("tech")
    ap.add_argument("--captions", default=None,
                    help="caption_fix.py json (list of {start,end,text})")
    ap.add_argument("--top", type=int, default=6)
    ap.add_argument("--min-gap", type=float, default=3.0)
    ap.add_argument("-o", default="crux_candidates.json")
    a = ap.parse_args()

    frames = json.loads(Path(a.analysis).read_text(encoding="utf-8"))
    tech = json.loads(Path(a.tech).read_text(encoding="utf-8"))
    caps = None
    if a.captions:
        caps = json.loads(Path(a.captions).read_text(encoding="utf-8"))

    cands = rank(frames, tech, caps, a.top, a.min_gap)
    Path(a.o).write_text(
        json.dumps(cands, ensure_ascii=False, indent=1), encoding="utf-8")
    print("candidates: %d -> %s" % (len(cands), a.o))
    for c in cands:
        print("  %-12s %6.1f-%6.1fs  score %.2f  %s" %
              (c["tech"], c["t0"], c["t1"], c["score"],
               ",".join(sorted(c["evidence"]))))


if __name__ == "__main__":
    main()
