"""One launcher for the pose-tracking engine.

    python scripts/run.py [--python <interpreter>] <command> [engine arguments ...]

`<command>` is one of: extract, select, biomech, tech, check. Everything after
it is forwarded to the engine script unchanged, including `--help`.

Which Python runs the engine: `--python` first, then the environment variable
CLIMBING_PYTHON_POSE, then the current interpreter. The engine needs numpy and
scipy; extract additionally needs ultralytics with a CUDA build of torch.
"""
from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ENV_PYTHON = "CLIMBING_PYTHON_POSE"
SCRIPTS = Path(__file__).resolve().parent
COMMANDS = {
    "extract": "extract_pose",
    "select": "select_subject",
    "biomech": "biomech",
    "tech": "tech_moves",
    "check": "validate",
}
HELP = f"""姿态与生物力学引擎启动器

用法：python scripts/run.py [--python <解释器>] <命令> [引擎参数 ...]

命令：
  extract   固定机位视频 -> 姿态账本 pose.jsonl（YOLO11x-pose，需要 GPU）
  select    姿态账本 -> 主跟踪记录 subject.json（自动选轨，或 --track-id 指定）
  biomech   姿态账本 + 主跟踪记录 -> 生物力学摘要 biomech.json
  tech      生物力学摘要 -> 技术动作 techniques.json（相位与事件）
  check     产物质量门禁：check ledger|subject|biomech <路径>

解释器：--python 优先，其次环境变量 {ENV_PYTHON}，都没有就用当前解释器。
权重：extract 的 --model 优先，其次环境变量 CLIMBING_YOLO_WEIGHTS。
命令后的参数原样转交；`<命令> --help` 看引擎自己的参数。
"""


def resolve_python(flag, env):
    """The interpreter that will run the engine: flag, then env, then this one."""
    return flag or env.get(ENV_PYTHON) or sys.executable


def _same_file(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _split(argv):
    """(python_flag, command, rest): the launcher's own options come before the command."""
    flag, i = None, 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--python":
            if i + 1 >= len(argv):
                print("--python needs a path", file=sys.stderr)
                raise SystemExit(2)
            flag, i = argv[i + 1], i + 2
        elif arg.startswith("--python="):
            flag, i = arg.split("=", 1)[1], i + 1
        else:
            break
    rest = argv[i:]
    return flag, (rest[0] if rest else None), rest[1:]


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(HELP)
        return 0 if argv else 2
    flag, command, rest = _split(argv)
    if command not in COMMANDS:
        print(f"unknown command: {command!r}. Commands: {', '.join(COMMANDS)}", file=sys.stderr)
        raise SystemExit(2)

    python = resolve_python(flag, os.environ)
    script = SCRIPTS / f"{COMMANDS[command]}.py"
    if _same_file(python, sys.executable):
        return importlib.import_module(COMMANDS[command]).main(rest) or 0
    if not (shutil.which(python) or Path(python).is_file()):
        print(f"engine interpreter not found: {python}\n"
              f"point --python or env {ENV_PYTHON} at the pose environment", file=sys.stderr)
        raise SystemExit(2)
    # The engine shares this console: no new window while the caller has one,
    # and the engine's own output reaches the caller. (CREATE_NO_WINDOW would
    # leave the child without a console and silently drop everything it prints.)
    return subprocess.call([python, str(script), *rest])


if __name__ == "__main__":
    sys.exit(main())
