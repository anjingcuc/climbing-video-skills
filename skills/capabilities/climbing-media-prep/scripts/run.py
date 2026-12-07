#!/usr/bin/env python3
"""climbing-media-prep 的命令行：源片探测（probe）、本地副本与身份记录（copy）、取帧（frames）。

每个子命令把结果以 JSON 写到 stdout，失败时把原因写到 stderr 并非零退出：
  0 成功；2 输入错误（参数、文件不存在、时间点越界）；3 工具失败或文件不可用。
ffprobe / ffmpeg 默认取 PATH 上的，可用 --ffprobe / --ffmpeg 显式指定。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

EXIT_INPUT = 2
EXIT_TOOL = 3

# 条目式查询：只问要用的字段。本机 ffprobe 的 `--show_format --show_streams` 组合会 exit 1 且无输出。
SHOW_ENTRIES = (
    "format=duration"
    ":stream=width,height,duration,r_frame_rate,avg_frame_rate"
    ":stream_tags=rotate:stream_side_data=rotation"
)


class PrepError(Exception):
    """带退出码的失败；message 写到 stderr。"""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def sha256_file(path: Path, chunk_size: int = 8 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            block = handle.read(chunk_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def run_tool(cmd: list[str], tool: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError as error:
        raise PrepError(EXIT_TOOL, "找不到或无法运行 %s：%s" % (tool, cmd[0])) from error


def tool_output(run: subprocess.CompletedProcess, tool: str) -> str:
    """工具的非零退出码必须当失败：返回码不为 0 就带着它的 stderr 失败。"""
    if run.returncode:
        raise PrepError(EXIT_TOOL, "%s 退出码 %s：%s" % (tool, run.returncode, (run.stderr or "").strip()[-400:]))
    return run.stdout or ""


def frame_rate(stream: dict) -> float:
    """平均帧率（帧数 ÷ 时长）；容器不报时退到基础帧率；都没有就不是可用的视频流。"""
    for key in ("avg_frame_rate", "r_frame_rate"):
        num, _, den = str(stream.get(key) or "0/0").partition("/")
        try:
            value = int(num) / int(den) if int(den) else 0.0
        except ValueError:
            value = 0.0
        if value > 0:
            return value
    raise PrepError(EXIT_TOOL, "ffprobe 没有报出帧率，无法描述这个视频流")


def display_size(stream: dict) -> tuple[int, int]:
    """显示尺寸：手机竖拍是「横着存的码流 + 旋转」，旋转 90°/270° 时宽高对调。

    旋转有两种写法：流侧数据里的 rotation（数值，度）与旧式标签 rotate，两个都读。
    """
    width, height = int(stream["width"]), int(stream["height"])
    turns = [side.get("rotation") for side in stream.get("side_data_list") or []]
    turns.append((stream.get("tags") or {}).get("rotate"))
    for turn in turns:
        if turn not in (None, "") and int(float(turn)) % 180:
            return height, width
    return width, height


def probe_media(video: Path, ffprobe: str) -> dict:
    """探测一个媒体文件，返回媒体描述（契约 media_description）。"""
    if not video.is_file():
        raise PrepError(EXIT_INPUT, "不是存在的文件：%s" % video)
    cmd = [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", SHOW_ENTRIES, "-of", "json", str(video)]
    data = json.loads(tool_output(run_tool(cmd, "ffprobe"), "ffprobe"))
    streams = data.get("streams") or []
    if not streams:
        raise PrepError(EXIT_TOOL, "ffprobe 没有找到视频流：%s" % video)
    stream = streams[0]
    duration = float((data.get("format") or {}).get("duration") or stream["duration"])
    width, height = display_size(stream)
    return {
        "path": str(video.resolve()),
        "sha256": sha256_file(video),
        "duration": duration,
        "width": width,
        "height": height,
        "fps": frame_rate(stream),
    }


def emit(document) -> None:
    json.dump(document, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


def cmd_probe(args: argparse.Namespace) -> int:
    emit(probe_media(Path(args.video), args.ffprobe or "ffprobe"))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    probe = commands.add_parser("probe", help="探测一个媒体文件，输出媒体描述")
    probe.add_argument("video")
    probe.add_argument("--ffprobe", default=None, help="ffprobe 可执行文件（默认取 PATH 上的）")
    probe.set_defaults(handler=cmd_probe)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except PrepError as error:
        print("run.py %s: %s" % (args.command, error), file=sys.stderr)
        return error.code


if __name__ == "__main__":
    sys.exit(main())
