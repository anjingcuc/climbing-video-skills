"""reveal: colour candidates ∩ contacts -> reveal.json (the line, for the read-the-route segment).

Behind `run.py reveal`:

    python scripts/run.py reveal holds.json contacts.jsonl -o reveal.json --color 黑 [--min-frames 4]
    python scripts/run.py reveal … --cluster 2,7        # GRIP cluster ids instead of a colour word
    python scripts/run.py reveal … --color all          # spray wall: every colour is a candidate
    python scripts/run.py reveal … --t0 3 --t1 10       # one attempt of several in the video: source seconds

The line is decided twice over: a hold belongs to it only if GRIP put it in a
colour cluster of the route colour (a colour candidate) AND the main climber
had a limb on it for at least --min-frames frames (contact-confirmed). Neither
half alone is the line: a colour that was never touched is a candidate on the
wall, a hold of another colour that was touched is a real touch off the line.
The read-the-route segment keeps exactly this intersection in colour on a grey
background and lets its laser light up nothing else.

With --t0/--t1 only the contact frames inside the window [t0, t1] count; the
event times stay absolute source seconds. The window is recorded in
params.window (null = the whole clip).
"""
from __future__ import annotations

import argparse
import re
import sys

import grip_common as common

LIMBS = common.LIMBS
MIN_FRAMES = 4                     # frames of contact before a hold counts as climbed on


def name_matches(name, token):
    """A colour word matches a GRIP cluster name: a Latin word as a whole word
    ("red" matches "红 red ①", "lack" does not), anything else as a substring."""
    low = name.lower()
    if re.fullmatch(r"[a-z0-9 ]+", token):
        return re.search(r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])", low) is not None
    return token in low


def select_clusters(holds_doc, color=None, cluster=None):
    """(cluster ids, selection record): --cluster, then --color, then the
    selection stored in the GRIP session; a spray wall takes every colour."""
    clusters = sorted(holds_doc.get("clusters") or [], key=lambda c: c["id"])
    listed = ", ".join("%s (%d)" % (c["name"], c["n_holds"]) for c in clusters) or "none"
    if cluster:
        try:
            wanted = sorted({int(part) for part in str(cluster).split(",") if part.strip()})
        except ValueError:
            raise common.InputError(f"--cluster takes GRIP cluster ids like 2 or 2,7, got {cluster!r}") from None
        unknown = [cid for cid in wanted if cid not in {c["id"] for c in clusters}]
        if unknown:
            raise common.InputError(f"--cluster {cluster}: no such colour cluster {unknown}; the clusters are: {listed}")
        return wanted, {"by": "cluster", "value": wanted}
    if color:
        token = color.strip().lower()
        if token == "all":
            return [c["id"] for c in clusters], {"by": "all", "value": None}
        matched = [c["id"] for c in clusters if name_matches(c["name"], token)]
        if not matched:
            raise common.InputError(f"no colour cluster matches {color!r}; the clusters are: {listed} "
                                    f"(or --color all on a spray wall)")
        return matched, {"by": "color", "value": color.strip()}
    selected = (holds_doc.get("source") or {}).get("selected_cluster")
    if isinstance(selected, int) and selected in {c["id"] for c in clusters}:
        return [selected], {"by": "session", "value": selected}
    raise common.InputError("no line chosen: pass --color <颜色> (or --cluster <id>, or --color all), "
                            f"or select the line in the GRIP session; the clusters are: {listed}")


def contact_hits(frames):
    """Per GRIP hold a limb was on: limbs, frames, first and last time."""
    hits = {}
    for frame in frames:
        for limb in LIMBS:
            e = frame[limb]
            if e.get("status") == "on" and isinstance(e.get("hold_id"), int):
                hit = hits.setdefault(e["hold_id"], {"limbs": set(), "n": 0, "t": frame["t"], "t_end": frame["t"]})
                hit["limbs"].add(limb)
                hit["n"] += 1
                hit["t_end"] = frame["t"]
    return hits


def in_window(frames, window):
    """The frames whose time lies inside [t0, t1]; all of them without a window."""
    if window is None:
        return frames
    return [frame for frame in frames if window[0] <= frame["t"] <= window[1]]


def compute(holds_doc, meta, frames, selection, cluster_ids, min_frames=MIN_FRAMES, window=None):
    """The reveal document for one colour of one climb."""
    width, height = int(holds_doc["width"]), int(holds_doc["height"])
    if (meta.get("width"), meta.get("height")) != (width, height):
        raise common.InputError(f"the contacts were measured on a {meta.get('width')}x{meta.get('height')} frame but the "
                                f"holds frame is {width}x{height}: not the same picture")
    by_id = {h["id"]: h for h in holds_doc["holds"]}
    stray = sorted(set(contact_hits(frames)) - set(by_id))     # the whole ledger, whatever the window
    if stray:
        raise common.InputError(f"contacts name holds {stray} which holds.json does not list: not the same wall")
    candidates = {hid for hid, h in by_id.items() if h["cluster"] in cluster_ids}
    hits = contact_hits(in_window(frames, window))
    confirmed = {hid for hid, hit in hits.items() if hit["n"] >= min_frames}
    reveal = sorted(candidates & confirmed)
    events = []
    for order, hid in enumerate(sorted(reveal, key=lambda h: (hits[h]["t"], h)), 1):
        hit, hold = hits[hid], by_id[hid]
        events.append({"order": order, "hold_id": hid, "t": hit["t"], "t_end": hit["t_end"],
                       "limbs": [c for c in LIMBS if c in hit["limbs"]], "n_frames": hit["n"],
                       "x": hold["x"], "y": hold["y"], "bbox": hold["bbox"], "color_hex": hold["color_hex"]})
    return {
        "schema": common.REVEAL_SCHEMA, "selection": selection,
        "clusters": [{"id": c["id"], "name": c["name"], "n_holds": c["n_holds"]}
                     for c in sorted(holds_doc["clusters"], key=lambda c: c["id"]) if c["id"] in cluster_ids],
        "source": None, "image_size": [width, height],
        "params": {"min_frames": min_frames, "window": list(window) if window is not None else None},
        "counts": {"candidates": len(candidates), "contacted": len(confirmed), "reveal": len(reveal)},
        "reveal_hold_ids": reveal, "events": events,
        "unconfirmed_hold_ids": sorted(candidates - confirmed),
        "contacted_other_color": [{"hold_id": hid, "cluster": by_id[hid]["cluster"],
                                   "limbs": [c for c in LIMBS if c in hits[hid]["limbs"]], "n_frames": hits[hid]["n"]}
                                  for hid in sorted(confirmed - candidates)],
    }


def run(holds_path, contacts_path, out, color=None, cluster=None, min_frames=MIN_FRAMES, window=None):
    """Read the inputs, write reveal.json, return the document."""
    holds_doc = common.read_json(holds_path)
    if holds_doc.get("schema") != common.HOLDS_SCHEMA:
        raise common.InputError(f"{holds_path} is not a {common.HOLDS_SCHEMA} product")
    records = common.read_jsonl(contacts_path)
    if not records or records[0].get("schema") != common.CONTACTS_SCHEMA:
        raise common.InputError(f"{contacts_path} does not start with the meta record of {common.CONTACTS_SCHEMA}")
    if min_frames < 1:
        raise common.InputError(f"--min-frames must be at least 1, got {min_frames}")
    if window is not None:
        t0, t1 = window
        if t0 is None or t1 is None:
            raise common.InputError("--t0 and --t1 go together: give both bounds of the analysis window (source seconds)")
        if not (t0 >= 0 and t1 > t0):
            raise common.InputError(f"--t0/--t1 must satisfy 0 <= t0 < t1 (source seconds), got {t0} .. {t1}")
    cluster_ids, selection = select_clusters(holds_doc, color, cluster)
    doc = compute(holds_doc, records[0], records[1:], selection, cluster_ids, min_frames, window)
    doc["source"] = {"holds": str(holds_path), "contacts": str(contacts_path)}
    common.write_json(out, doc, indent=1)
    return doc


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(
        prog="run.py reveal",
        description="岩点 + 接触 -> reveal.json：颜色候选 ∩ 主攀爬者接触确认线路（供读线段）。")
    parser.add_argument("holds", help="holds.json（本技能的岩点清单）")
    parser.add_argument("contacts", help="contacts.jsonl（本技能的接触三态）")
    parser.add_argument("-o", "--out", required=True, help="reveal.json 的路径")
    parser.add_argument("--color", default=None,
                        help="线路颜色，中文或英文（黑 / black / red …；一个颜色被拆成几簇时全取）；all = 每种颜色都是候选")
    parser.add_argument("--cluster", default=None, help="直接给 GRIP 颜色簇 id（多个用逗号分开），优先于 --color")
    parser.add_argument("--min-frames", type=int, default=MIN_FRAMES,
                        help=f"一只手脚在岩点上累计多少帧才算摸过这个点（默认 {MIN_FRAMES}）")
    parser.add_argument("--t0", type=float, default=None,
                        help="可选分析窗口起点（源片秒）：一条视频多次尝试时，只有 --t0 <= t <= --t1 的接触帧算数")
    parser.add_argument("--t1", type=float, default=None, help="可选分析窗口终点（源片秒），与 --t0 一起给")
    args = parser.parse_args(argv)
    window = (args.t0, args.t1) if args.t0 is not None or args.t1 is not None else None
    try:
        doc = run(args.holds, args.contacts, args.out, args.color, args.cluster, args.min_frames, window)
    except common.InputError as exc:
        print(f"run.py reveal: {exc}", file=sys.stderr)
        return 2
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        print(f"run.py reveal: malformed input ({exc!r})", file=sys.stderr)
        return 2
    names = " + ".join(c["name"] for c in doc["clusters"])
    print("reveal: %d of %d colour candidates revealed (%s); %d touched of other colours%s -> %s"
          % (doc["counts"]["reveal"], doc["counts"]["candidates"], names,
             len(doc["contacted_other_color"]),
             "; window %g-%g s" % tuple(window) if window is not None else "", args.out))
    if not doc["reveal_hold_ids"]:
        print("warning: no hold of the line was touched: check the colour, the holds and the main track "
              "before reading a route into this", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
