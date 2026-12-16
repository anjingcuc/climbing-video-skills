# -*- coding: utf-8 -*-
"""Entry-local producer schema loading and cross-file JSON Schema validation."""
import json
from pathlib import Path

import jsonschema
from referencing import Registry, Resource


class ContractError(RuntimeError):
    """A producer schema or its referenced dependency cannot be read."""


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ContractError("JSON 读不了 %s：%s" % (path, exc))


def optional_json_document(path):
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ContractError("输入读不了 %s：%s" % (path, exc))
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not text.lstrip().startswith(("{", "[")):
        return None
    return load_json(path)


def producer_schema(script, producer, schema_name):
    script = Path(script).resolve()
    candidates = [
        script.parents[3] / "capabilities" / producer / "contracts" / schema_name,
        script.parents[2] / producer / "contracts" / schema_name,
    ]
    path = next((candidate for candidate in candidates if candidate.is_file()), None)
    if path is None:
        raise ContractError("找不到 %s 的契约 schema %s" % (producer, schema_name))
    return load_json(path)


def schema_errors(document, schema, *dependencies):
    resources = [item for item in dependencies if item.get("$id")]
    registry = Registry().with_resources(
        (item["$id"], Resource.from_contents(item)) for item in resources)
    validator = jsonschema.Draft202012Validator(schema, registry=registry)
    return ["schema: %s：%s" % (error.json_path, error.message)
            for error in validator.iter_errors(document)]
