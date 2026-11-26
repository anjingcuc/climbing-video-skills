# -*- coding: utf-8 -*-
"""Build the deterministic narration script from a distilled principle.json.

The LLM owns the wording in principle.json; this module owns cue order and
validation. It deliberately never estimates or writes audio timing.
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
from typing import Any


class NarrationScriptError(ValueError):
    """The principle or generated narration script violates the contract."""


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise NarrationScriptError(f"{field} must be non-empty text")
    return value.strip()


def validate_script(cues: Any) -> list[dict[str, Any]]:
    """Validate role/text integrity and reject timing in a pre-TTS script."""
    if not isinstance(cues, list) or not cues:
        raise NarrationScriptError("narration script must be a non-empty JSON array")
    seen: set[str] = set()
    for index, cue in enumerate(cues):
        if not isinstance(cue, dict):
            raise NarrationScriptError(f"cue {index} must be a JSON object")
        role = _text(cue.get("role"), f"cue {index}.role")
        _text(cue.get("text"), f"cue {role}.text")
        if role in seen:
            raise NarrationScriptError(f"duplicate role: {role}")
        seen.add(role)
        for key in ("start", "end", "dur", "duration", "estimated_duration"):
            if key in cue:
                raise NarrationScriptError(
                    f"pre-TTS cue {role} must not contain timing field {key}"
                )
    return cues


def build_narration_script(principle: Any) -> list[dict[str, Any]]:
    """Return hook → steps 1/2 → optional coach zoom → step 3 → principle."""
    if not isinstance(principle, dict):
        raise NarrationScriptError("principle.json must contain a JSON object")
    steps = principle.get("steps", [])
    if not isinstance(steps, list):
        raise NarrationScriptError("principle.steps must be a JSON array")
    if len(steps) > 3:
        raise NarrationScriptError("principle.steps must contain at most 3 steps")

    def step_cue(step: Any, index: int) -> dict[str, Any]:
        if not isinstance(step, dict):
            raise NarrationScriptError(f"principle.steps[{index}] must be an object")
        role = f"step{index + 1}"
        cue: dict[str, Any] = {
            "role": role,
            "text": _text(step.get("d"), f"principle.steps[{index}].d"),
        }
        for key in ("focus", "zoom", "focus_at"):
            if key in step and step[key] is not None:
                cue[key] = copy.deepcopy(step[key])
        return cue

    cues: list[dict[str, Any]] = [
        {"role": "hook", "text": _text(principle.get("hook"), "principle.hook")}
    ]
    cues.extend(step_cue(step, index) for index, step in enumerate(steps[:2]))

    coach = principle.get("coach") or {}
    if not isinstance(coach, dict):
        raise NarrationScriptError("principle.coach must be a JSON object")
    if "cue" in coach and coach["cue"] is not None:
        cues.append({"role": "zoom", "text": _text(coach["cue"], "principle.coach.cue")})

    if len(steps) == 3:
        cues.append(step_cue(steps[2], 2))
    cues.append({
        "role": "principle",
        "text": _text(principle.get("principle"), "principle.principle"),
    })
    return validate_script(cues)


def write_narration_script(principle_path: str | Path, output_path: str | Path) -> list[dict[str, Any]]:
    principle_file = Path(principle_path)
    principle = json.loads(principle_file.read_text(encoding="utf-8"))
    cues = build_narration_script(principle)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(cues, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return cues


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("principle", help="distilled principle.json")
    parser.add_argument("-o", "--output", required=True, help="pre-TTS narration.json")
    args = parser.parse_args()
    cues = write_narration_script(args.principle, args.output)
    print(f"wrote {args.output} ({len(cues)} cues; no estimated timing)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
