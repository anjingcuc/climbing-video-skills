"""One launcher for the grip-contact engine.

    python scripts/run.py <command> [arguments ...]

`command` is one of: holds, contacts, phases, supplements, reveal, check. Everything after it is
forwarded to the engine script unchanged, including `--help`:

  holds     grip_analyze.py    one frame -> holds.json (calls GRIP)
  contacts  grip_contacts.py   holds + biomech + raw ledger -> contacts.jsonl (--motion: camera micro-shift)
  phases    grip_phases.py     biomech + contacts + evidence -> reviewed phases/reference pass
  supplements grip_supplements.py reference-pass contact evidence -> supplement candidates/review application
  reveal    grip_reveal.py     reviewed climbing contacts -> reveal v2 (v1 without phases; optional --t0/--t1)
  check     grip_validate.py   quality gates: check holds|contacts|reveal <path>

The engine runs on the current interpreter and needs numpy, OpenCV and
jsonschema (the base Python has them). GRIP itself is found through --grip-cli
or the environment variable CLIMBING_GRIP_CLI; the shared vocabulary and
product I/O live in grip_common.py (schema names, limb codes, exit-code classes).
"""
from __future__ import annotations

import importlib
import sys

COMMANDS = {
    "holds": "grip_analyze",
    "contacts": "grip_contacts",
    "phases": "grip_phases",
    "supplements": "grip_supplements",
    "reveal": "grip_reveal",
    "check": "grip_validate",
}
HELP = """岩点与接触引擎启动器

用法：python scripts/run.py <命令> [参数 ...]

命令：
  holds     一帧岩壁 -> holds.json：GRIP 岩点与颜色候选（--grip-cli 或 CLIMBING_GRIP_CLI）
  contacts  holds.json + biomech.json + pose.jsonl -> contacts.jsonl：遮挡感知逐肢接触三态（机位微动加 --motion motion.jsonl）
  phases    biomech + contacts + 证据帧 -> 阶段候选；经 reviews 选择唯一参考攀爬遍
  supplements 参考遍内的漏点/可疑接触候选与复核补点
  reveal    holds + contacts + phases + 可选 contact reviews -> reveal v2；无 phases 保留 legacy v1；可用 --t0/--t1 限时段
  check     产物质量门禁：check holds|contacts|reveal <路径>

命令后的参数原样转交；`<命令> --help` 看引擎自己的参数。
"""


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(HELP)
        return 0 if argv else 2
    command, rest = argv[0], argv[1:]
    if command not in COMMANDS:
        print(f"unknown command: {command!r}. Commands: {', '.join(COMMANDS)}", file=sys.stderr)
        return 2
    return importlib.import_module(COMMANDS[command]).main(rest) or 0


if __name__ == "__main__":
    sys.exit(main())
