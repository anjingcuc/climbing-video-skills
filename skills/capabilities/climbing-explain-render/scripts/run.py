# -*- coding: utf-8 -*-
"""Three.js branch of climbing-explain-render; all engines live in this skill."""
from __future__ import annotations

import sys
from pathlib import Path

from build_scene import SceneContractError
from build_scene import main as scene_main


SKILL_ROOT = Path(__file__).resolve().parent.parent


class AdapterError(RuntimeError):
    """A scene, asset, narration or delivery gate failed."""


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw[:1] == ["scene"]:
        return scene_main(raw[1:])
    print("用法：run.py scene --route … --crux … --camera … --avatar … --out … [--mode preview|final]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
