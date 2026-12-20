"""number: the holds of one route -> numbering.json (line numbers and contact order).

Behind `run.py number`:

    python scripts/run.py number <项目>/holds/holds.json -o <项目>/holds/numbering.json \
        --reveal <项目>/holds/reveal.json [--cluster 2,7 | --color 红 | --hold-ids 3,5,7] \
        [--hold-map <项目>/holds/hold_map.json] [--start 12,13] [--tie 0.06] [--hands-only]

The route hold set is chosen by colour cluster, by hold ids, or taken from a
reveal (the holds the climber touched). Two numbers come out for every hold:

  line_no       the IFSC topo rule: holds further along the smooth route line
                get higher numbers; holds at the same distance along the line that
                are alternatives share a number and differ in alt (a, b: left to
                right seen from the climber). The line starts at the start holds
                (given, else the first two touched, else the two lowest) and runs to
                the hold farthest from the start; its arc length is the distance.
  contact_order the reveal's order of first valid contact (null when untouched).

Route cards draw line_no; progress badges appear in contact order and show the
same line label, so a viewer can match a badge to the card.
"""
from __future__ import annotations

import argparse
import math
import re
import sys

import hold_common as common

DEFAULT_TIE = 0.06
DEFAULT_ALT_PX = 120.0     # alternatives share a number only this close to each other on the wall


def name_matches(name, token):
    """A colour word matches a GRIP cluster name: a Latin word as a whole word, anything else as a substring."""
    low = name.lower()
    if re.fullmatch(r"[a-z0-9 ]+", token):
        return re.search(r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])", low) is not None
    return token in low


def select_route(holds_doc, reveal_doc=None, cluster=None, color=None, hold_ids=None):
    """(route hold ids ascending, selection record, clusters used)."""
    by_id = {h["id"]: h for h in holds_doc["holds"]}
    clusters = sorted(holds_doc.get("clusters") or [], key=lambda c: c["id"])
    if hold_ids:
        wanted = common.parse_ids(hold_ids)
        missing = [i for i in wanted if i not in by_id]
        if missing:
            raise common.InputError(f"--hold-ids names holds {missing} that holds.json does not list")
        return wanted, {"by": "hold_ids", "clusters": [], "hold_ids": wanted}, []
    if cluster or color:
        if cluster:
            wanted = common.parse_ids(cluster)
            unknown = [c for c in wanted if c not in {x["id"] for x in clusters}]
            if unknown:
                raise common.InputError(f"--cluster {cluster}: no such colour cluster {unknown}")
        else:
            token = color.strip().lower()
            if token == "all":
                wanted = [c["id"] for c in clusters]
            else:
                wanted = [c["id"] for c in clusters if name_matches(c["name"], token)]
            if not wanted:
                raise common.InputError(f"no colour cluster matches {color!r}; the clusters are: "
                                        + ", ".join(f"{c['name']} ({c['n_holds']})" for c in clusters))
        route = sorted(h["id"] for h in holds_doc["holds"] if h["cluster"] in wanted)
        return route, {"by": "clusters", "clusters": wanted, "hold_ids": []}, wanted
    if reveal_doc is not None:
        route = sorted(int(v) for v in reveal_doc["reveal_hold_ids"])
        missing = [i for i in route if i not in by_id]
        if missing:
            raise common.InputError(f"the reveal names holds {missing} that holds.json does not list")
        return route, {"by": "reveal", "clusters": [], "hold_ids": []}, []
    raise common.InputError("choose the route: --cluster <ids>, --color <颜色>, --hold-ids <ids> or --reveal <reveal.json>")


def contact_index(reveal_doc):
    """{hold id: (order, t, limbs)} from a reveal document."""
    index = {}
    if reveal_doc is None:
        return index
    for event in reveal_doc.get("events") or []:
        if isinstance(event.get("hold_id"), int):
            index[event["hold_id"]] = (int(event["order"]), float(event["t"]), list(event.get("limbs") or []))
    return index


def start_holds(route, points, contacts, explicit):
    """The start hold ids: given, else the first two touched, else the two lowest."""
    if explicit:
        wanted = common.parse_ids(explicit)
        outside = [i for i in wanted if i not in route]
        if outside:
            raise common.InputError(f"--start names holds {outside} that are not in the route set")
        if not wanted:
            raise common.InputError("--start needs at least one hold id")
        return wanted
    touched = sorted((v[0], hid) for hid, v in contacts.items() if hid in route)
    if len(touched) >= 2:
        return sorted(hid for _, hid in touched[:2])
    if touched:
        lowest = sorted(route, key=lambda h: (points[h][1], points[h][0]))[0]
        return sorted({touched[0][1], lowest})
    lowest = sorted(route, key=lambda h: (points[h][1], points[h][0]))
    return sorted(lowest[:2])


def median(values):
    values = sorted(values)
    return values[len(values) // 2]


def line_axis(points, route, start_ids):
    """The route line through the holds (a smooth polyline from the start to the far end)
    and, per hold, its arc-length position s (0..1) and signed lateral offset (+ = climber's right)."""
    sx = sum(points[h][0] for h in start_ids) / len(start_ids)
    sy = sum(points[h][1] for h in start_ids) / len(start_ids)
    origin = (sx, sy)
    far = max(route, key=lambda h: (points[h][0] - sx) ** 2 + (points[h][1] - sy) ** 2)
    dx, dy = points[far][0] - sx, points[far][1] - sy
    norm = math.hypot(dx, dy)
    u = (dx / norm, dy / norm) if norm > 1e-9 else (0.0, -1.0)
    uperp = (-u[1], u[0])
    progress = {}
    for h in route:
        progress[h] = ((points[h][0] - sx) * u[0] + (points[h][1] - sy) * u[1],
                       (points[h][0] - sx) * uperp[0] + (points[h][1] - sy) * uperp[1])
    ordered = sorted(route, key=lambda h: (progress[h][0], progress[h][1]))
    q_smooth = [median([progress[ordered[k]][1] for k in range(max(0, i - 1), min(len(ordered), i + 2))])
                for i in range(len(ordered))]
    vertices = [origin] + [(sx + progress[h][0] * u[0] + q * uperp[0], sy + progress[h][0] * u[1] + q * uperp[1])
                           for h, q in zip(ordered, q_smooth)]
    lengths = [0.0]
    for a, b in zip(vertices, vertices[1:]):
        lengths.append(lengths[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    total = lengths[-1] or 1.0
    s = {h: lengths[i + 1] / total for i, h in enumerate(ordered)}
    lateral = {h: progress[h][1] - q for h, q in zip(ordered, q_smooth)}
    return {"from": [round(v, 1) for v in origin], "to": [round(points[far][0], 1), round(points[far][1], 1)],
            "points": [[round(x, 1), round(y, 1)] for x, y in vertices], "length_px": round(total, 1),
            "principal": [round(u[0], 4), round(u[1], 4)]}, s, lateral, progress, ordered


def line_groups(ordered, s, start_ids, tie, points, alt_px=DEFAULT_ALT_PX):
    """Group holds by arc-length position: a new number when a hold lies more than tie
    beyond the first hold of the current group, or when it is farther than alt_px from
    every hold of that group (same distance along the line but on the other side of the
    wall is not an alternative); the start holds always share number 1."""
    groups, current, anchor = [], [], None
    for h in ordered:
        far = current and all(math.hypot(points[h][0] - points[g][0], points[h][1] - points[g][1]) > alt_px for g in current)
        if current and h not in start_ids and (s[h] - anchor > tie or far):
            groups.append(current)
            current = []
        if not current:
            anchor = s[h]
        current.append(h)
    if current:
        groups.append(current)
    # start holds forced into the first group, whatever their s
    first = [h for h in ordered if h in start_ids]
    if first and groups and any(h in start_ids for g in groups[1:] for h in g):
        groups = [[h for h in ordered if h in start_ids]] + [[h for h in g if h not in start_ids] for g in groups]
        groups = [g for g in groups if g]
    return groups


def compute(holds_doc, route, selection, clusters_used, contacts, start_ids, tie, hands_only, sources, alt_px=DEFAULT_ALT_PX):
    """The numbering document."""
    width, height = int(holds_doc["width"]), int(holds_doc["height"])
    by_id = {h["id"]: h for h in holds_doc["holds"]}
    warnings = []
    if hands_only:
        feet_only = [h for h in route if contacts.get(h) and all(limb in ("lf", "rf") for limb in contacts[h][2])]
        if feet_only:
            route = [h for h in route if h not in feet_only]
        elif not contacts:
            warnings.append("hands_only had nothing to filter: there is no contact data")
    if len(route) < 1:
        raise common.InputError("the route set is empty")
    if len(route) < 2:
        warnings.append("the route has a single hold; the line is a point")
    start_ids = [h for h in start_ids if h in route]
    if not start_ids:
        start_ids = [route[0]]
    points = {h: (float(by_id[h]["x"]), float(by_id[h]["y"])) for h in route}
    axis, s, lateral, progress, ordered = line_axis(points, route, start_ids)
    groups = line_groups(ordered, s, start_ids, tie, points, alt_px)
    entries = []
    for number, group in enumerate(groups, 1):
        ranked = sorted(group, key=lambda h: (progress[h][1], h))
        for index, h in enumerate(ranked):
            alt = "" if len(ranked) == 1 else chr(ord("a") + index)
            order, t, limbs = contacts.get(h, (None, None, []))
            kind = "unknown"
            if limbs:
                hands, feet = any(l in common.HANDS for l in limbs), any(l not in common.HANDS for l in limbs)
                kind = "both" if hands and feet else ("hand" if hands else "foot")
            entries.append({"hold_id": h, "line_no": number, "alt": alt, "label": str(number),
                            "s": round(s[h], 4), "lateral": round(lateral[h], 1), "kind": kind,
                            "contact_order": order, "t": None if t is None else round(t, 4),
                            "limbs": [l for l in common.LIMBS if l in limbs],
                            "x": by_id[h]["x"], "y": by_id[h]["y"]})
    return {
        "schema": common.NUMBERING_SCHEMA, "source": sources, "image_size": [width, height],
        "selection": selection, "route_hold_ids": sorted(route),
        "params": {"start_hold_ids": sorted(start_ids), "tie": tie, "alt_px": alt_px, "hands_only": bool(hands_only)},
        "axis": axis, "max_line_no": len(groups), "entries": entries,
        "untouched_hold_ids": sorted(h for h in route if h not in contacts), "warnings": warnings,
    }


def run(holds_path, out, reveal_path=None, hold_map_path=None, cluster=None, color=None, hold_ids=None,
        start=None, tie=DEFAULT_TIE, hands_only=False, alt_px=DEFAULT_ALT_PX):
    """Read the inputs, write numbering.json, return the document."""
    holds_doc = common.read_json(holds_path)
    if holds_doc.get("schema") != common.HOLDS_SCHEMA:
        raise common.InputError(f"{holds_path} is not a {common.HOLDS_SCHEMA} product")
    reveal_doc = None
    if reveal_path:
        reveal_doc = common.read_json(reveal_path)
        if reveal_doc.get("schema") != common.REVEAL_SCHEMA:
            raise common.InputError(f"{reveal_path} is not a {common.REVEAL_SCHEMA} product")
        if reveal_doc.get("image_size") != [holds_doc["width"], holds_doc["height"]]:
            raise common.InputError("the reveal was measured on another frame size than holds.json")
    if not 0 < tie <= 1:
        raise common.InputError(f"--tie must be in (0, 1], got {tie}")
    route, selection, _ = select_route(holds_doc, reveal_doc, cluster, color, hold_ids)
    contacts = contact_index(reveal_doc)
    start_ids = start_holds(route, {h["id"]: (h["x"], h["y"]) for h in holds_doc["holds"]}, contacts, start)
    sources = {"holds": str(holds_path), "hold_map": str(hold_map_path) if hold_map_path else None,
               "reveal": str(reveal_path) if reveal_path else None}
    doc = compute(holds_doc, route, selection, [], contacts, start_ids, tie, hands_only, sources, alt_px)
    errors = common.schema_errors(common.load_schema("numbering.schema.json"), doc)
    if errors:
        raise common.ToolError("numbering does not conform to its own contract: " + "; ".join(errors[:3]))
    common.write_json(out, doc, indent=1)
    return doc


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="run.py number", description="线路岩点 -> numbering.json：沿线编号（IFSC 规则）+ 接触顺序")
    parser.add_argument("holds", help="holds.json（climbing_holds_v1）")
    parser.add_argument("-o", "--out", required=True, help="numbering.json 的路径")
    parser.add_argument("--reveal", default=None, help="reveal.json：接触顺序来源；不给 --cluster/--color/--hold-ids 时也定义线路集合")
    parser.add_argument("--hold-map", default=None, help="hold_map.json（只作来源记录）")
    parser.add_argument("--cluster", default=None, help="颜色簇 id（逗号分隔）：这些簇的全部岩点为线路")
    parser.add_argument("--color", default=None, help="线路颜色（中文或英文；all = 全部）")
    parser.add_argument("--hold-ids", default=None, help="直接给线路岩点 id（逗号分隔）")
    parser.add_argument("--start", default=None, help="起步岩点 id（缺省：最先触及的两个，否则最低的两个）")
    parser.add_argument("--tie", type=float, default=DEFAULT_TIE, help=f"沿线距离差不超过线路长度的这个比例的点同号（默认 {DEFAULT_TIE}）")
    parser.add_argument("--alt-px", type=float, default=DEFAULT_ALT_PX, help=f"备选点同号还要求彼此相距不超过这么多像素（默认 {DEFAULT_ALT_PX:g}）")
    parser.add_argument("--hands-only", action="store_true", help="只被脚碰过的点不编号")
    args = parser.parse_args(argv)
    try:
        doc = run(args.holds, args.out, args.reveal, args.hold_map, args.cluster, args.color, args.hold_ids,
                  args.start, args.tie, args.hands_only, args.alt_px)
    except common.InputError as exc:
        print(f"run.py number: {exc}", file=sys.stderr)
        return 2
    except common.ToolError as exc:
        print(f"run.py number: {exc}", file=sys.stderr)
        return 3
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        print(f"run.py number: malformed input ({exc!r})", file=sys.stderr)
        return 2
    shared = sum(1 for e in doc["entries"] if e["alt"])
    print(f"numbering: {len(doc['route_hold_ids'])} holds -> {doc['max_line_no']} line numbers "
          f"({shared} alternatives sharing a number), {len(doc['untouched_hold_ids'])} untouched -> {args.out}")
    for warning in doc["warnings"]:
        print(f"warning: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
