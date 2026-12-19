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
    "difficulty-assemble": [],
    "cover-simple": [],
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
        "skills/entries/climbing-difficulty-explainer/references/execution.md",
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


CODE_ENTRYPOINTS = {
    "difficulty-assemble": [
        "skills/entries/climbing-difficulty-explainer/scripts/build_plan.py",
        "skills/entries/climbing-difficulty-explainer/contracts/difficulty_direction.schema.json",
        "skills/capabilities/climbing-jianying-draft/scripts/build_draft.py",
        "skills/capabilities/climbing-jianying-draft/scripts/audit_draft.py",
        "skills/capabilities/climbing-jianying-draft/contracts/chapter_plan_v1.schema.json",
    ],
    "cover-simple": [
        "skills/entries/climbing-cover/scripts/cover_prompt.py",
        "skills/entries/climbing-cover/scripts/cover_manifest.py",
        "skills/entries/climbing-cover/scripts/crop.py",
        "skills/entries/climbing-cover/scripts/make-cover.ps1",
        "skills/entries/climbing-cover/contracts/cover_manifest.schema.json",
    ],
}


def document_metadata(root, relative):
    raw = (root / relative).read_bytes()
    return {
        "path": relative,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "lines": len(raw.decode("utf-8").splitlines()),
    }


def context_role(relative):
    if relative.endswith("tests/README.md"):
        return "test_guide"
    if relative == "GLOSSARY.md":
        return "domain_glossary"
    if relative == "DICT.md":
        return "machine_lexicon"
    if relative.endswith("/SKILL.md"):
        return "entry_instruction"
    if relative.startswith("skills/") and "/references/" in relative:
        return "task_reference"
    if relative.startswith("docs/adr/"):
        return "decision_record"
    if relative.startswith("docs/verification/"):
        return "historical_evidence"
    if relative.startswith("docs/agents/"):
        return "workflow_reference"
    if relative in ("AGENTS.md", "runs/README.md"):
        return "workspace_contract"
    return "repo_guide"


def build_inventory(root, workspace=None):
    documents = []
    fixtures = []
    templates = []
    for path in sorted(root.rglob("*.md")):
        relative = path.relative_to(root).as_posix()
        if ".git" in path.parts:
            continue
        if "fixtures" in path.parts:
            fixtures.append(relative)
            continue
        if relative.startswith("skills/") and "/assets/" in relative:
            templates.append(document_metadata(root, relative))
            continue
        documents.append({**document_metadata(root, relative), "role": context_role(relative)})
    if workspace is not None:
        for relative in ("AGENTS.md", "DICT.md", "runs/README.md"):
            path = workspace / relative
            if path.is_file():
                documents.append({**document_metadata(workspace, relative),
                                  "path": "workspace/" + relative,
                                  "role": context_role(relative)})
    return {
        "task": "inventory",
        "scope": {"suite": "climbing", "other_skills": "excluded",
                  "structured_templates": "listed separately from agent prose"},
        "documents": documents,
        "totals": {"documents": len(documents), "bytes": sum(item["bytes"] for item in documents),
                   "lines": sum(item["lines"] for item in documents)},
        "structured_templates": templates,
        "excluded_test_fixtures": fixtures,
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
        "code_entrypoints": [document_metadata(root, path)
                             for path in CODE_ENTRYPOINTS.get(task, [])],
        "design_only": design_only,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=sorted(TASKS) + ["inventory"])
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="repository root (default: the repository containing this script)",
    )
    parser.add_argument("--workspace", type=Path, default=None,
                        help="optional climbing-videos workspace; only AGENTS.md, DICT.md and runs/README.md are inventoried")
    args = parser.parse_args(argv)
    try:
        report = (build_inventory(args.root.resolve(), args.workspace)
                  if args.task == "inventory" else build_report(args.root.resolve(), args.task))
    except (OSError, UnicodeError) as error:
        parser.exit(2, f"skill_context: {error}\n")
    json.dump(report, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
