#!/usr/bin/env python3
"""One CLI for the climbing analysis/director adapters.

Only argv[0] (the subcommand) is interpreted here. Every following argument is
forwarded unchanged to the selected shared engine, whose exit code is returned.
"""
from __future__ import annotations

import sys

from engine_adapter import (
    ENGINES,
    EXIT_LAUNCH_ERROR,
    EXIT_MISSING_ENGINE,
    EngineNotFound,
    canonical_command,
    run_engine,
)

HELP = """攀岩视频分析与导演编排适配器

用法：
  python run.py <子命令> [原引擎参数...]
  python run.py check-contract <route|analysis|crux|plan|staging> <路径> [选项]
  python run.py export-crux <manifest> --crux-id <id> -o <instance.json>

共享引擎子命令（参数与退出码原样透传）：
  grip-route    GRIP 全线岩点 + 逐肢 on/off/unknown 接触
  contact-v2    接触模型 v2：地面锚点、驻留推断脚点、掠过清理、跟踪离群保护
  tech-holds    GRIP 岩点几何 + 骨骼的技术检测（rail_hang / leg_hook / barndoor）
  qa-strip      难点窗口「岩点框 + 接触圈」抽帧核对条带
  mine-cruxes   挖掘难点候选
  refine-tech   技术候选几何复核（dyno 正向腾空证据）
  build-draft   plan.json -> 剪映 staging（不安装）
  title-card    生成标题卡 PNG

上游 climbing-pose-analysis：
  transcribe / caption / caption-llm / extract-pose / biomech /
  tech-moves / validate

显式安装（与 staging 分离）：
  install-draft <staging_dir> <新草稿名>

环境变量覆盖：
  CLIMBING_DIRECTOR_PYTHON             执行引擎的 Python（默认当前解释器）
  CLIMBING_DIRECTOR_CRUX_SCRIPTS       climbing-crux-explainer-jianying/scripts
  CLIMBING_DIRECTOR_POSE_SCRIPTS       climbing-pose-analysis/scripts
  CLIMBING_DIRECTOR_JIANYING_SCRIPTS   climbing-collection-jianying/scripts

示例：
  python run.py grip-route work/analysis.json --grip-session session/state.json \
      --pose work/pose.json --route orange --out work/route.json \
      --analysis-out work/analysis_route.json
  python run.py build-draft . work 难点讲解_v1

说明：run.py <子命令> --help 会把 --help 交给原引擎；查看本帮助请用
python run.py --help。下划线命令别名（如 extract_pose）也可使用。
"""


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in ("-h", "--help", "help"):
        print(HELP)
        return 0
    if not args:
        print(HELP, file=sys.stderr)
        return 2

    command = canonical_command(args[0])
    forwarded = args[1:]
    if command == "export-crux":
        from export_crux import main as export_main

        return export_main(forwarded)
    if command == "check-contract":
        from contract_check import main as contract_main

        return contract_main(forwarded)
    if command not in ENGINES:
        print(f"未知子命令：{args[0]}\n", file=sys.stderr)
        print(HELP, file=sys.stderr)
        return 2

    try:
        return run_engine(command, forwarded)
    except EngineNotFound as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_MISSING_ENGINE
    except OSError as exc:
        print(
            "ERROR: 无法启动共享引擎进程："
            f"{exc}\n请检查 CLIMBING_DIRECTOR_PYTHON 是否指向可运行的 Python，"
            "并确认当前账号可执行该脚本。",
            file=sys.stderr,
        )
        return EXIT_LAUNCH_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
