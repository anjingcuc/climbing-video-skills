# -*- coding: utf-8 -*-
"""build_plan.py — assemble the zero-gap edit plan from agent-authored data.

Inputs (beside the videos):
  routes.json  {"series": str, "routes":[{"n":1,"srcs":["v01"],"color":"黄","hex":"#FFD24A"}...],
                "hooks":[{"src":"v08","in":74.6,"out":80.9,"overlay":"shoudao"}...],
                "title_dur":2.8}
  cuts.json    {"v01":[[in,out,role],...], ...}   (keep ranges per source)
  probe.json   (from struct.py)

Usage: python build_plan.py <project_dir> <work_dir>
Writes <project>/data/plan.json + timeline.json. ZERO gaps by construction:
clips butt-join; the only reserved slot is the title card after the hooks.
"""
import json
import sys
from pathlib import Path


def clamp(v, dur):
    return max(0.0, min(v, dur - 0.25))


def main():
    proj, work = Path(sys.argv[1]), Path(sys.argv[2])
    (proj / "data").mkdir(parents=True, exist_ok=True)
    routes_cfg = json.loads((proj / "routes.json").read_text(encoding="utf-8"))
    cuts = json.loads((proj / "cuts.json").read_text(encoding="utf-8"))
    probe = {p["name"]: p for p in json.loads(
        (work / "probe.json").read_text(encoding="utf-8"))}
    order = sorted(probe.values(), key=lambda p: p["name"])
    dur_of = {"v%02d" % (i + 1): p["dur"] for i, p in enumerate(order)}

    segs, at = [], 0.0
    for h in routes_cfg.get("hooks", []):
        i, o = clamp(h["in"], dur_of[h["src"]]), clamp(h["out"], dur_of[h["src"]])
        segs.append({"id": "hook_%s" % h["overlay"], "src": h["src"],
                     "in": round(i, 3), "out": round(o, 3),
                     "at": round(at, 3), "speed": 1.0, "role": "hook"})
        at += o - i                      # zero gap between hooks
    title_at = round(at, 3)
    title_dur = routes_cfg.get("title_dur", 2.8)
    at += title_dur
    content_start = round(at, 3)

    routes_tl = []
    for r in routes_cfg["routes"]:
        r_start = at
        for src in r["srcs"]:
            for (i, o, role) in cuts[src]:
                i, o = clamp(i, dur_of[src]), clamp(o, dur_of[src])
                if o - i < 0.4:
                    continue
                segs.append({"id": "%s_%s" % (src, role), "src": src,
                             "in": round(i, 3), "out": round(o, 3),
                             "at": round(at, 3), "speed": 1.0,
                             "route": r["n"], "role": role})
                at += o - i                # zero gap between routes/climbs
        routes_tl.append({"n": r["n"], "color": r["color"], "hex": r["hex"],
                          "src": "+".join(r["srcs"]),
                          "start": round(r_start, 3), "end": round(at, 3)})
    total = round(at, 3)

    plan = {"segments": segs, "total": total, "title_at": title_at,
            "title_dur": title_dur, "content_start": content_start,
            "hooks": routes_cfg.get("hooks", [])}
    (proj / "data" / "plan.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    tl = {"total": total, "content_start": content_start,
          "series": routes_cfg["series"], "routes": routes_tl}
    (proj / "data" / "timeline.json").write_text(
        json.dumps(tl, ensure_ascii=False, indent=1), encoding="utf-8")

    # verify butt-join (allow only the title slot)
    bad = []
    for a, b in zip(segs, segs[1:]):
        exp = a["at"] + a["out"] - a["in"]
        if abs(b["at"] - exp) > 0.034:            # > 1 frame @30fps
            bad.append((a["id"], b["id"], round(b["at"] - exp, 3)))
    print("segments=%d total=%.1fs content_start=%.1fs" %
          (len(segs), total, content_start))
    for r in routes_tl:
        print("  route %2d %-2s %-10s %7.1f-%7.1f (%.0fs)" %
              (r["n"], r["color"], r["src"], r["start"], r["end"],
               r["end"] - r["start"]))
    print("gap check:", bad if bad else "OK (only title slot may gap)")


if __name__ == "__main__":
    main()
