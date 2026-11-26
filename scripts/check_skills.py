#!/usr/bin/env python3
"""Validate every skill directory under skills/<category>/ has a well-formed SKILL.md.

Stdlib only: parses the YAML frontmatter block line-wise and checks that
`name` and `description` exist, and that `name` equals the directory name.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTMATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*", re.S)
REQUIRED = ("name", "description")


def parse_frontmatter(text: str) -> dict[str, str]:
    match = FRONTMATTER.match(text)
    if not match:
        return {}
    fields: dict[str, str] = {}
    for line in match.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep and " " not in key.strip():
            fields[key.strip()] = value.strip()
    return fields


def main() -> int:
    skills = sorted(p for p in ROOT.glob("skills/*/*") if p.is_dir())
    errors: list[str] = []
    if not skills:
        errors.append("no skill directories found under skills/*/")
    for skill in skills:
        doc = skill / "SKILL.md"
        if not doc.is_file():
            errors.append(f"{skill.name}: missing SKILL.md")
            continue
        fields = parse_frontmatter(doc.read_text(encoding="utf-8"))
        if not fields:
            errors.append(f"{skill.name}: SKILL.md has no YAML frontmatter")
            continue
        for key in REQUIRED:
            if not fields.get(key):
                errors.append(f"{skill.name}: frontmatter missing '{key}'")
        if fields.get("name") != skill.name:
            errors.append(
                f"{skill.name}: frontmatter name {fields.get('name')!r} != directory name"
            )
    for err in errors:
        print(f"ERROR: {err}", file=sys.stderr)
    print(f"checked {len(skills)} skills")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
