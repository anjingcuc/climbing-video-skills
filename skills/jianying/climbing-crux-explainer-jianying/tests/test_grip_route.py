# -*- coding: utf-8 -*-
"""GRIP route/contact evidence and dyno veto regression tests."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from grip_route import (apply_contacts, refine_contacts, route_cluster,  # noqa: E402
                        select_route_holds, state_holds)
from refine_tech import refine  # noqa: E402


def synthetic(n=30):
    frames, raw = [], []
    for i in range(n):
        k = [None] * 17
        for j in (9, 10, 15, 16):
            k[j] = [100.0, 100.0, 0.9]
        frames.append({"i": i, "t": i / 30, "kpts": k, "com": [100, 200],
                       "contacts": {}, "climbing": True})
        kr = [list(p) if p else None for p in k]
        if i == 5:
            kr[15] = [100.0, 100.0, 0.1]  # occluded ankle: UNKNOWN, not off
        raw.append({"i": i, "kpts": kr})
    return ({"frames": frames, "stats": {"fps": 30, "torso_px": 100}},
            {"frames": raw})


def state():
    return {"fw": 200, "fh": 200, "aw": 100, "ah": 100, "selected": 1,
            "holds": [{"id": 7, "cluster": 1, "kind": "Colored", "area": 200,
                       "centroid": [50, 50], "bbox": [25, 25, 75, 75]}],
            "clusters": [{"id": 1, "name": None}]}


def test_contact_recovery_unknown_and_route_confirmation():
    analysis, pose = synthetic()
    holds = state_holds(state())
    assert holds[0]["x"] == 100 and holds[0]["bbox"] == [50, 50, 150, 150]
    assert route_cluster(state(), "orange") == 1
    ev, corrected = refine_contacts(analysis, holds, pose)
    assert corrected["lf"][10]                       # velocity False recovered
    assert ev[5]["lf"]["status"] == "unknown"       # low raw confidence
    route = select_route_holds(holds, 1, ev)
    assert [h["id"] for h in route] == [7]
    derived = apply_contacts(analysis, ev, corrected)
    assert derived["frames"][5]["contacts"]["lf"] is False
    assert derived["frames"][5]["contact_evidence"]["lf"]["status"] == "unknown"


def candidate_analysis(with_evidence=False):
    a, _ = synthetic(30)
    if with_evidence:
        for f in a["frames"][:9]:
            f["contact_evidence"] = {
                "lf": {"status": "off"}, "rf": {"status": "off"}}
    return a


def test_dyno_requires_positive_off_evidence():
    cand = [{"tech": "dyno", "t0": 0.0, "t1": 0.8}]
    no_ev = refine(candidate_analysis(False), cand)[0]
    assert no_ev["tech"] != "dyno"
    assert no_ev["refine"]["dyno_evidence_sufficient"] is False
    positive = refine(candidate_analysis(True), cand)[0]
    assert positive["tech"] == "dyno"
    assert positive["refine"]["both_feet_off_s"] >= 0.20


def swap_case(a_key, unknown=False):
    b_key = "rf" if a_key == "lf" else "lf"
    a_j, b_j = (15, 16) if a_key == "lf" else (16, 15)
    frames = []
    for i in range(20):
        k = [None] * 17
        k[a_j], k[b_j] = [100, 300], [104, 300]
        a_status = "on" if i < 6 else "off"
        if i == 6 and unknown:
            a_status = "unknown"
        b_status = "on" if i >= 9 else "off"
        frames.append({"i": i, "kpts": k, "climbing": True,
                       "contact_evidence": {a_key: {"status": a_status},
                                            b_key: {"status": b_status}},
                       "contacts": {}})
    a = {"frames": frames, "stats": {"fps": 30, "torso_px": 100}}
    return refine(a, [{"tech": "dyno", "t0": 0.0, "t1": 0.6}])[0]


def test_foot_swap_both_directions_and_unknown_barrier():
    for limb in ("lf", "rf"):
        assert swap_case(limb)["tech"] == "foot_swap"
        assert swap_case(limb, unknown=True)["tech"] != "foot_swap"
