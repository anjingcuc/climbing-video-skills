"""One launcher for the hold-map engine.

    python scripts/run.py <command> [arguments ...]

`command` is one of: sample, detect, map, number, review, check. Everything
after it is forwarded to the engine script unchanged, including `--help`:

  sample   hold_frames.py      frames of the clip, registered -> motion.jsonl
  detect   hold_detect_gpu.py  dense YOLO boxes -> detections.jsonl (needs ultralytics; any GPU box)
  map      hold_dense.py      GRIP keyframes x motion x detections -> hold_map.json + holds.json
  number   hold_number.py     route holds -> numbering.json (line numbers + contact order)
  review   hold_review.py     review packet (`review`) and apply a decision (`apply`)
  check    hold_validate.py   quality gates: check map|numbering|task|decision|motion|detections|holds

The engine runs on the current interpreter and needs numpy, OpenCV and
jsonschema (the base Python has them); `detect` additionally needs
ultralytics. GRIP itself is found through --grip-cli or the environment
variable CLIMBING_GRIP_CLI. Shared vocabulary and product I/O live in
hold_common.py (schema names, exit-code classes).
"""
from __future__ import annotations

import importlib
import sys

COMMANDS = {
    "sample": "hold_frames",
    "detect": "hold_detect_gpu",
    "map": "hold_dense",
    "number": "hold_number",
    "review": "hold_review",
    "check": "hold_validate",
}
HELP = """岩点图引擎启动器

用法：python scripts/run.py <命令> [参数 ...]

命令：
  sample    选帧并配准 -> motion.jsonl（固定机位微动补偿；跟拍拒绝）
  detect    密集 YOLO 检测 -> detections.jsonl（需 ultralytics；可在 cuc.gpu 等GPU机上单独跑）
  map       GRIP 关键帧 × 配准 × 密集检测 -> hold_map.json + holds.json（climbing_holds_v1）
  number    线路岩点 -> numbering.json：沿线编号（IFSC 规则）+ 接触顺序
  review    review 生成复核包；apply 应用 review_decision.json
  check     产物质量门禁：check map|numbering|task|decision|motion|detections|holds <路径>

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
    if command == "detect":
        try:
            import ultralytics  # noqa: F401
        except ImportError:
            print("run.py detect: this Python has no ultralytics; run scripts/hold_detect_gpu.py on a GPU box "
                  "(the base interpreter cannot detect)", file=sys.stderr)
            return 3
    return importlib.import_module(COMMANDS[command]).main(rest) or 0


if __name__ == "__main__":
    sys.exit(main())
