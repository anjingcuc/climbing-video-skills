#!/usr/bin/env python3
"""Shared file and JSON-Schema helpers for the crux-breakdown CLIs."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator


CAPABILITIES = Path(__file__).resolve().parents[2]
SKILL_ROOT = Path(__file__).resolve().parents[1]


class ContractError(ValueError):
    """An input or output does not honour its contract."""


def schema_path(skill: str, contract: str) -> Path:
    if skill == "climbing-crux-breakdown":
        return SKILL_ROOT / "contracts" / f"{contract}.schema.json"
    return CAPABILITIES / skill / "contracts" / f"{contract}.schema.json"


def validator(skill: str, contract: str) -> Draft202012Validator:
    path = schema_path(skill, contract)
    schema = json.loads(path.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def validate(data: Any, skill: str, contract: str) -> None:
    errors = sorted(validator(skill, contract).iter_errors(data), key=lambda e: list(e.path))
    if errors:
        details = "; ".join(
            f"{contract}{'/' + '/'.join(map(str, e.path)) if e.path else ''}: {e.message}"
            for e in errors[:8]
        )
        raise ContractError(details)


def load_json(path: Path, skill: str | None = None, contract: str | None = None) -> Any:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"无法读取 JSON {path}: {exc}") from exc
    if skill and contract:
        validate(data, skill, contract)
    return data


def load_jsonl(path: Path, skill: str, contract: str) -> list[Any]:
    records = []
    try:
        with path.open("r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ContractError(f"{path}:{line_number}: {exc}") from exc
                validate(record, skill, contract)
                records.append(record)
    except OSError as exc:
        raise ContractError(f"无法读取 JSON Lines {path}: {exc}") from exc
    if not records or records[0].get("kind") != "meta":
        raise ContractError(f"{path}: 首行必须是 meta")
    return records


def write_json(path: Path, data: Any, skill: str | None = None, contract: str | None = None) -> None:
    if skill and contract:
        validate(data, skill, contract)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        raise ContractError(f"无法写入 {path}: {exc}") from exc
