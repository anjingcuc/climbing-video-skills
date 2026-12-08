#!/usr/bin/env python3
"""climbing-caption-motion 的公开命令行。"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys


EXIT_MISSING = 2
EXIT_INVALID = 3
EXIT_RUNTIME = 4


class CaptionMotionError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def cmd_prepare(args: argparse.Namespace) -> int:
    prerequisites = (
        ("视频", Path(args.video)),
        ("带时间码字幕", Path(args.subtitles)),
        ("设计方案", Path(args.design)),
    )
    missing = [label for label, path in prerequisites if not path.is_file()]
    if missing:
        raise CaptionMotionError(EXIT_MISSING, "缺少前置，不起跑：" + "、".join(missing))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="检查三个前置并准备字幕动效项目")
    prepare.add_argument("--project", required=True)
    prepare.add_argument("--video", required=True)
    prepare.add_argument("--subtitles", required=True)
    prepare.add_argument("--design", required=True)
    prepare.set_defaults(handler=cmd_prepare)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except CaptionMotionError as error:
        print(f"run.py {args.command}: {error}", file=sys.stderr)
        return error.code


if __name__ == "__main__":
    sys.exit(main())
