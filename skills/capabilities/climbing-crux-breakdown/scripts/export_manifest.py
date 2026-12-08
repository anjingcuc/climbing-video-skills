#!/usr/bin/env python3
"""Build, check and export confirmed crux manifests; confirmation is a hard gate."""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import sys

from crux_common import ContractError, load_json, validate, write_json


OWN = "climbing-crux-breakdown"
CONTRACT = "crux_manifest"


def cross_check(manifest: dict) -> None:
    validate(manifest, OWN, CONTRACT)
    selected = manifest["selected"]
    ids = [item["id"] for item in selected]
    if len(set(ids)) != len(ids):
        raise ContractError("selected.id 必须唯一")
    if manifest["confirmation"]["selected_ids"] != ids:
        raise ContractError("confirmation.selected_ids 必须按顺序等于 selected.id")
    directives = {item["id"] for item in manifest["user_directed"]}
    covered = {item.get("directive_id") for item in selected if item["origin"] == "user"}
    if directives != covered:
        raise ContractError(f"有效用户指定必须全部覆盖：{sorted(directives - covered)}")
    origins = [item["origin"] for item in selected]
    if "user" in origins and "candidate" in origins:
        if origins.index("candidate") < len(origins) - 1 - origins[::-1].index("user"):
            raise ContractError("用户指定难点必须排在自动候选之前")
    selected_by_id = {item["id"]: item for item in selected}
    for old in manifest["superseded"]:
        new = old["superseded_by"]
        if new is not None and (new["id"] not in selected_by_id or selected_by_id[new["id"]]["tech"] != new["tech"]):
            raise ContractError(f"superseded {old['id']} 的 superseded_by 必须引用当前 selected")


def confirmed_manifest(path: Path) -> dict:
    manifest = load_json(path)
    if (manifest.get("confirmation") or {}).get("status") != "confirmed":
        raise ContractError("用户未确认：不导出口播或渲染输入")
    cross_check(manifest)
    return manifest


def build(args: argparse.Namespace) -> None:
    reviewed = load_json(args.candidates)
    confirmation = load_json(args.confirmation)
    if reviewed.get("schema") != "climbing_crux_review_v1":
        raise ContractError("--candidates 需要 climbing_crux_review_v1")
    if confirmation.get("status") != "confirmed":
        raise ContractError("confirmation.status 不是 confirmed：停止，不写 manifest")
    selections = confirmation.get("selected")
    if not isinstance(selections, list) or not 1 <= len(selections) <= 3:
        raise ContractError("confirmation.selected 必须选择 1–3 项")
    candidates = {item["id"]: item for item in reviewed.get("candidates", [])}
    selected = []
    for choice in selections:
        candidate = candidates.get(choice.get("candidate_id"))
        if candidate is None:
            raise ContractError(f"找不到候选 {choice.get('candidate_id')}")
        if (candidate.get("review") or {}).get("status") != "ready":
            raise ContractError(f"候选 {candidate['id']} 几何复核证据不足")
        refine = copy.deepcopy(candidate["review"])
        evidence_refs = copy.deepcopy(candidate["evidence_refs"])
        for ref in choice.get("evidence_refs", []):
            if ref not in evidence_refs:
                evidence_refs.append(ref)
        item = {
            "id": choice["id"],
            "origin": candidate["origin"],
            "tech": choice["tech"],
            "t0": candidate["t0"],
            "t1": candidate["t1"],
            "t_peak": candidate["t_peak"],
            "refine": refine,
            "evidence": {
                "kind": f"{candidate['origin']} + pose + GRIP + visual",
                "route_hold_ids": refine["route_hold_ids"],
                "vision_check": choice["vision_check"],
                "pose_note": (
                    f"几何复核覆盖 {refine['pose_frames']} 帧姿态与 {refine['contact_frames']} 帧接触；"
                    f"{refine['unknown_frames']} 个逐肢 unknown 未计为 off。"
                ),
                "refs": evidence_refs,
            },
        }
        if candidate["origin"] == "user":
            item["directive_id"] = candidate["directive_id"]
        if choice.get("naming_boundary"):
            item["evidence"]["naming_boundary"] = choice["naming_boundary"]
        selected.append(item)
    superseded = []
    for old in confirmation.get("superseded", []):
        record = {key: copy.deepcopy(old[key]) for key in ("id", "tech", "superseded_by", "reason")}
        candidate = candidates.get(old["id"])
        refs = old.get("evidence_refs") or (candidate or {}).get("evidence_refs")
        if not refs:
            raise ContractError(f"superseded {old['id']} 缺证据引用")
        record["evidence_refs"] = copy.deepcopy(refs)
        superseded.append(record)
    superseded_ids = {item["id"] for item in superseded}
    user_directed = [item for item in reviewed.get("user_directed", []) if item["id"] not in superseded_ids]
    manifest = {
        "schema": "climbing_crux_manifest_v1",
        "video": args.video,
        "route_color": args.route_color,
        "route_file": args.route_file,
        "candidates_file": str(args.candidates),
        "user_directed": user_directed,
        "selected": selected,
        "superseded": superseded,
        "confirmation": {
            "status": "confirmed",
            "selected_ids": [item["id"] for item in selected],
            "authorized_by": confirmation["authorized_by"],
            "authorization": confirmation["authorization"],
            "confirmed_at": confirmation["confirmed_at"],
            "note": confirmation["note"],
        },
    }
    cross_check(manifest)
    write_json(args.output, manifest, OWN, CONTRACT)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build_parser = sub.add_parser("build")
    build_parser.add_argument("--candidates", required=True, type=Path)
    build_parser.add_argument("--confirmation", required=True, type=Path)
    build_parser.add_argument("--video", required=True)
    build_parser.add_argument("--route-color", required=True)
    build_parser.add_argument("--route-file", required=True)
    build_parser.add_argument("--output", required=True, type=Path)
    check_parser = sub.add_parser("check")
    check_parser.add_argument("manifest", type=Path)
    instance_parser = sub.add_parser("instance")
    instance_parser.add_argument("manifest", type=Path)
    instance_parser.add_argument("--crux-id", required=True)
    instance_parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            build(args)
            print(f"OK crux manifest -> {args.output}")
        elif args.command == "check":
            confirmed_manifest(args.manifest)
            print(f"OK crux manifest: {args.manifest}")
        else:
            manifest = confirmed_manifest(args.manifest)
            hits = [item for item in manifest["selected"] if item["id"] == args.crux_id]
            if len(hits) != 1:
                raise ContractError(f"必须恰好找到一个 crux_id={args.crux_id}")
            write_json(args.output, hits[0])
            print(f"OK crux instance: {args.crux_id} -> {args.output}")
    except (ContractError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print(f"export_manifest failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
