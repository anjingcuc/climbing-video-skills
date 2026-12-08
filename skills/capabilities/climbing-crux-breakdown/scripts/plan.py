#!/usr/bin/env python3
"""Turn a confirmed crux and timed narration into a direction plan and render beats."""
from __future__ import annotations

import argparse
import copy
from pathlib import Path
import sys

from crux_common import ContractError, load_json, validate, write_json
from export_manifest import confirmed_manifest


OWN = "climbing-crux-breakdown"


def anchors(cues: list[dict], t0: float, peak: float, t1: float) -> list[float]:
    count = len(cues)
    step_indexes = [i for i, cue in enumerate(cues) if cue["role"] in ("step1", "step2", "step3")]
    peak_index = next((i for i in step_indexes if cues[i].get("focus_at") == "peak"),
                      step_indexes[0] if step_indexes else count // 2)
    if not t0 < peak < t1:
        return [t0 + (t1 - t0) * (i + 1) / (count + 1) for i in range(count)]
    moments = [0.0] * count
    moments[peak_index] = peak
    for i in range(peak_index):
        moments[i] = t0 + (peak - t0) * (i + 1) / (peak_index + 1)
    after = count - peak_index - 1
    for offset in range(1, after + 1):
        moments[peak_index + offset] = peak + (t1 - peak) * offset / (after + 1)
    return moments


def review_details(role: str, content: dict) -> dict:
    item = content.get(role, {})
    if role.startswith("g"):
        tone, default_label = "good", "做得好的"
    elif role.startswith("f"):
        tone, default_label = "fix", "可以改进的"
    else:
        tone, default_label = "info", ("练习" if role == "r9" else "教练点评")
    result = {
        "label": item.get("label", default_label),
        "tone": tone,
        "source": item.get("source", "本项目姿态与接触证据"),
    }
    if role.startswith(("g", "f")) and not item.get("label"):
        raise ContractError(f"点评 {role} 需要在 --review-content 写 label")
    if role.startswith(("g", "f")) and not item.get("source"):
        raise ContractError(f"点评 {role} 需要在 --review-content 写 source（书源或通用生物力学）")
    if role.startswith("f"):
        if not item.get("correct"):
            raise ContractError(f"点评 {role} 需要 correct（正确做法）")
        result["correct"] = item["correct"]
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--crux-id", required=True)
    parser.add_argument("--narration", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--kind", choices=("explainer", "review"), default="explainer")
    parser.add_argument("--style", choices=("explainer", "boulder"), default="explainer")
    parser.add_argument("--tiles", choices=("top-right", "hidden"), default="top-right")
    parser.add_argument("--min-speed", type=float, default=0.25)
    parser.add_argument("--max-speed", type=float, default=1.0)
    parser.add_argument("--review-content", type=Path)
    args = parser.parse_args(argv)
    try:
        if not 0 < args.min_speed <= args.max_speed <= 1:
            raise ContractError("速度需满足 0 < min-speed <= max-speed <= 1")
        manifest = confirmed_manifest(args.manifest)
        hits = [item for item in manifest["selected"] if item["id"] == args.crux_id]
        if len(hits) != 1:
            raise ContractError(f"必须恰好找到一个 crux_id={args.crux_id}")
        crux = copy.deepcopy(hits[0])
        timed = load_json(args.narration, "climbing-narration", "narration_timed")
        expected_kind = "principle" if args.kind == "explainer" else "review"
        if timed["kind"] != expected_kind:
            raise ContractError(f"{args.kind} 段需要 narration_timed.kind={expected_kind}")
        if args.kind == "explainer" and timed["principle_id"] != crux["tech"]:
            raise ContractError("narration_timed.principle_id 与已确认 tech 不一致")
        content = load_json(args.review_content) if args.review_content else {}
        if args.kind == "explainer" and args.review_content:
            raise ContractError("--review-content 只用于 kind=review")
        segment_id = args.crux_id if args.kind == "explainer" else f"review_{args.crux_id}"
        if (args.output.name != "direction.json" or args.output.parent.name != segment_id
                or args.output.parent.parent.name != "plan"
                or args.output.parent.parent.parent.name != "crux"):
            raise ContractError(f"--output 必须是 crux/plan/{segment_id}/direction.json")
        raw_crux_path = args.output.parent.parent.parent / f"{segment_id}.json"
        t0, peak, t1 = crux["t0"], crux["t_peak"], crux["t1"]
        moments = anchors(timed["cues"], t0, peak, t1)
        boundaries = [t0] + [(a + b) / 2 for a, b in zip(moments, moments[1:])] + [t1]
        direction_cues = []
        beat_map = {}
        for index, (cue, moment) in enumerate(zip(timed["cues"], moments)):
            if args.kind == "review":
                details = review_details(cue["role"], content)
            else:
                if cue["role"] == "principle":
                    label = "原理"
                elif cue["role"] == "hook":
                    label = crux["tech"]
                else:
                    label = cue["text"][:80]
                details = {"label": label}
                if cue["role"] == "principle":
                    details["source"] = timed["citation"]
            refs = copy.deepcopy(crux["evidence"]["refs"])
            for ref in content.get(cue["role"], {}).get("evidence_refs", []):
                if ref not in refs:
                    refs.append(ref)
            refs.append({"artifact": "narration", "path": str(args.narration), "pointer": f"/cues/{index}"})
            src = [round(boundaries[index], 6), round(boundaries[index + 1], 6)]
            planned = {
                "role": cue["role"], "text": cue["text"], "wav": cue["wav"],
                "dur": cue["dur"], "start": cue["start"], "end": cue["end"],
                "moment": round(moment, 6),
                "slow_motion": {"src": src, "min_speed": args.min_speed, "max_speed": args.max_speed},
                "evidence_refs": refs,
                **details,
            }
            if "focus" in cue:
                planned["focus"] = cue["focus"] if isinstance(cue["focus"], list) else [cue["focus"]]
            for key in ("zoom", "focus_at"):
                if key in cue:
                    planned[key] = cue[key]
            direction_cues.append(planned)
            beat = {
                "moment": planned["moment"], "src": src,
                "min_speed": args.min_speed, "max_speed": args.max_speed,
                "label": planned["label"],
            }
            for key in ("focus", "tone", "source", "correct"):
                if key in planned:
                    beat[key] = planned[key]
            beat_map[cue["role"]] = beat
        raw_crux = copy.deepcopy(crux)
        raw_crux["id"] = segment_id
        window = [t0, t1]
        window_limits = [max(0.0, t0 - 1.5), t1 + 1.5]
        direction = {
            "schema": "climbing_crux_direction_v1", "kind": args.kind,
            "crux_id": args.crux_id, "segment_id": segment_id, "style": args.style,
            "manifest": str(args.manifest), "narration": str(args.narration),
            "crux": f"crux/{segment_id}.json", "beats": "beats.json", "segment": f"segments/{segment_id}",
            "window": window, "window_limits": window_limits,
            "speed": {"min": args.min_speed, "max": args.max_speed},
            "tokens": {"schema": "climbing_design_tokens_v1", "tiles": args.tiles},
            "cues": direction_cues,
        }
        if args.kind == "explainer":
            direction["citation"] = timed["citation"]
        beats = {
            "schema": "climbing_explain_beats_v1", "crux_id": segment_id,
            "kind": args.kind, "style": args.style, "timing": "flow",
            "window": window, "window_limits": window_limits,
            "speed": {"min": args.min_speed, "max": args.max_speed},
            "tiles": args.tiles, "beats": beat_map, "arrows": [],
        }
        validate(direction, OWN, "direction")
        validate(beats, "climbing-explain-render", "beats")
        write_json(raw_crux_path, raw_crux)
        write_json(args.output.parent / "beats.json", beats, "climbing-explain-render", "beats")
        write_json(args.output, direction, OWN, "direction")
    except (ContractError, KeyError, TypeError) as exc:
        print(f"plan failed: {exc}", file=sys.stderr)
        return 2
    print(f"OK direction: {segment_id} -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
