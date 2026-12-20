"""Shared vocabulary and I/O for the grip-contact products.

Products and their owners (field-level promises live in ../contracts/):
  holds.json      holds      - GRIP holds and colour candidates of one frame
  contacts.jsonl  contacts   - meta line + one line per video frame (contact tri-state)
  contact_reviews.json       - agent decisions on reveal v2 short-contact candidates
  supplement_candidates.json - reference-pass missing/suspicious contact evidence
  supplement_reviews.json    - agent decisions on those candidates
  supplement_apply.json      - stable hold ids and route decisions after review
  reveal.json     reveal     - the holds of a route colour that the climber touched

Exit codes shared by every command behind run.py:
  0 ok · 1 a product fails its gate · 2 input error (arguments, files, sizes) · 3 tool failure (GRIP)
Standard library only; the geometry that needs numpy / OpenCV imports them locally.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

LIMBS = ("lh", "rh", "lf", "rf")          # left hand, right hand, left foot, right foot
HOLDS_SCHEMA = "climbing_holds_v1"
CONTACTS_SCHEMA = "climbing_contacts_v1"
LEGACY_REVEAL_SCHEMA = "climbing_reveal_v1"
REVEAL_SCHEMA = "climbing_reveal_v2"
PHASES_SCHEMA = "climbing_climb_phases_v1"
LABELS_SCHEMA = "climbing_contact_labels_v1"
CONTACT_REVIEWS_SCHEMA = "climbing_contact_reviews_v1"
SUPPLEMENT_CANDIDATES_SCHEMA = "climbing_supplement_candidates_v1"
SUPPLEMENT_REVIEWS_SCHEMA = "climbing_supplement_reviews_v1"
SUPPLEMENT_APPLY_SCHEMA = "climbing_supplement_apply_v1"
BIOMECH_SCHEMA = "climbing_biomech_v1"    # climbing-pose-tracking's product this skill reads
CONTRACTS = Path(__file__).resolve().parent.parent / "contracts"

ENV_GRIP_CLI = "CLIMBING_GRIP_CLI"


class InputError(ValueError):
    """Arguments or input files are unusable (exit 2)."""


class ToolError(RuntimeError):
    """An external tool failed (exit 3)."""


def read_json(path):
    """Parse a JSON file; a missing or malformed file is an input error."""
    path = Path(path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise InputError(f"cannot read {path}: {exc.strerror or exc}") from exc
    except json.JSONDecodeError as exc:
        raise InputError(f"{path}: not JSON ({exc})") from exc


def write_json(path, obj, indent=None):
    """UTF-8, LF, unescaped non-ASCII; compact unless `indent` is given."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if indent:
        text = json.dumps(obj, ensure_ascii=False, indent=indent)
    else:
        text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    path.write_text(text, encoding="utf-8", newline="\n")


def read_jsonl(path):
    records = []
    try:
        handle = open(path, "r", encoding="utf-8")
    except OSError as exc:
        raise InputError(f"cannot read {path}: {exc.strerror or exc}") from exc
    with handle:
        for number, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise InputError(f"{path}:{number}: not JSON ({exc})") from exc
    return records


def write_jsonl(path, records):
    """JSON Lines with LF endings (also on Windows)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_schema(filename):
    """A contract schema from this skill's contracts/."""
    return read_json(CONTRACTS / filename)


def schema_validator(schema):
    """A Draft 2020-12 validator built once (validate many records against it).
    Needs jsonschema (the base interpreter has it)."""
    try:
        import jsonschema
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise ToolError("schema validation needs the jsonschema package in this Python") from exc
    return jsonschema.Draft202012Validator(schema)


def schema_errors(schema, instance):
    """Messages for every way `instance` violates `schema`; empty when it conforms."""
    return [f"{'/'.join(str(p) for p in error.absolute_path) or '<root>'}: {error.message}"
            for error in schema_validator(schema).iter_errors(instance)]


def hex_color(rgb):
    """[r, g, b] -> '#rrggbb'; anything else -> None."""
    if not isinstance(rgb, (list, tuple)) or len(rgb) != 3:
        return None
    try:
        return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(float(v))))) for v in rgb)
    except (TypeError, ValueError):
        return None


def edge_distance(x, y, bbox):
    """Distance from a point to an axis-aligned box [x0, y0, x1, y1]; 0 inside it."""
    x0, y0, x1, y1 = bbox
    return (max(x0 - x, 0.0, x - x1) ** 2 + max(y0 - y, 0.0, y - y1) ** 2) ** 0.5
