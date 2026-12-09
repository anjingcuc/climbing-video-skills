#!/usr/bin/env python3
"""Return the minimal operating documents and separate design-only context."""

import argparse
import hashlib
import json
from pathlib import Path
import sys


DESIGN_ONLY = [
    "GLOSSARY.md",
    "docs/adr/0004-contact-evidence-and-route-overlays.md",
    "docs/adr/0005-caption-segmentation-and-terminology.md",
]
SUBTITLE_RECUT = [
    "skills/capabilities/climbing-transcribe/SKILL.md",
    "skills/capabilities/climbing-transcribe/references/contract.md",
    "skills/capabilities/climbing-transcribe/references/recut.md",
    "skills/capabilities/climbing-jianying-draft/SKILL.md",
    "skills/capabilities/climbing-jianying-draft/references/draft-gates.md",
]
CRUX_COMMON = [
    "skills/capabilities/climbing-crux-breakdown/SKILL.md",
    "skills/capabilities/climbing-crux-breakdown/references/contract.md",
]
EXPLAIN_CRUX = [
    "skills/capabilities/climbing-explain-render/SKILL.md",
    "skills/capabilities/climbing-explain-render/references/real.md",
    "skills/capabilities/climbing-explain-render/references/contract.md",
]
TASKS = {
    "contact-review": CRUX_COMMON
    + [
        "skills/capabilities/climbing-grip-contact/SKILL.md",
        "skills/capabilities/climbing-grip-contact/references/contract.md",
        "skills/capabilities/climbing-grip-contact/references/labels.md",
        "skills/capabilities/climbing-grip-contact/references/occlusion.md",
    ],
    "crux-render": CRUX_COMMON
    + ["skills/capabilities/climbing-crux-breakdown/references/direction.md"]
    + EXPLAIN_CRUX,
    "difficulty-with-boulder-crux": [
        "skills/entries/climbing-difficulty-explainer/SKILL.md",
        "skills/entries/climbing-difficulty-explainer/references/readline.md",
        "skills/entries/climbing-difficulty-explainer/references/blueprint-hud.md",
    ]
    + CRUX_COMMON
    + ["skills/capabilities/climbing-crux-breakdown/references/direction.md"]
    + EXPLAIN_CRUX
    + ["skills/capabilities/climbing-explain-render/references/readline.md"],
    "readline": [
        "skills/entries/climbing-difficulty-explainer/SKILL.md",
        "skills/entries/climbing-difficulty-explainer/references/readline.md",
        "skills/capabilities/climbing-explain-render/SKILL.md",
        "skills/capabilities/climbing-explain-render/references/readline.md",
    ],
    "subtitle-recut": SUBTITLE_RECUT,
}


def document_metadata(root, relative):
    raw = (root / relative).read_bytes()
    return {
        "path": relative,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "lines": len(raw.decode("utf-8").splitlines()),
    }


def build_report(root, task):
    documents = [document_metadata(root, path) for path in TASKS[task]]
    design_only = [document_metadata(root, path) for path in DESIGN_ONLY]
    return {
        "task": task,
        "documents": documents,
        "totals": {
            "documents": len(documents),
            "bytes": sum(item["bytes"] for item in documents),
            "lines": sum(item["lines"] for item in documents),
        },
        "suggested_cli": f"python scripts/skill_context.py {task}",
        "design_only": design_only,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=sorted(TASKS))
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="repository root (default: the repository containing this script)",
    )
    args = parser.parse_args(argv)
    try:
        report = build_report(args.root.resolve(), args.task)
    except (OSError, UnicodeError) as error:
        parser.exit(2, f"skill_context: {error}\n")
    json.dump(report, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
