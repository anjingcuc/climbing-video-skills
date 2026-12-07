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
# 带上 -count_packets：顺手把视频包数完，和索引声明的帧数对一遍，截断的文件在这里露馅。
SHOW_ENTRIES = (
    "format=duration"
    ":stream=width,height,duration,r_frame_rate,avg_frame_rate,nb_frames,nb_read_packets"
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


def checked_output(run: subprocess.CompletedProcess, tool: str) -> str:
    """工具的失败必须当失败：返回码不为 0，或者在 error 级别写了任何东西，都带着它的 stderr 失败。

    ffprobe 数包时遇到截断的文件可能退出码仍为 0、只在 stderr 写一行「partial file」，
    所以退出码与 stderr 两个都要看。
    """
    reason = (run.stderr or "").strip()
    if run.returncode or reason:
        raise PrepError(EXIT_TOOL, "%s：%s" % (tool, reason[-400:] or "退出码 %s" % run.returncode))
    return run.stdout or ""


def check_complete(stream: dict) -> None:
    """索引声明了多少个视频包，就要读到多少个：少了说明文件被截断。

    只对带帧数索引的容器有效（mp4 / mov）；没有 nb_frames 的容器这里不判。
    """
    try:
        declared = int(stream.get("nb_frames"))
        counted = int(stream.get("nb_read_packets"))
    except (TypeError, ValueError):
        return
    if counted < declared:
        raise PrepError(
            EXIT_TOOL, "视频不完整：索引声明 %s 个视频包，只读到 %s 个（文件可能被截断）" % (declared, counted))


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


def check_decodable(video: Path, ffmpeg: str) -> None:
    """整段解码一遍（只解码视频）：解码器在 error 级别写了任何东西都算失败。

    包数核对只看包在不在，看不出包里的字节坏了（映射盘坏读就是这一种）；
    需要确认能完整解码时加 --decode。慢：4K HEVC 每分钟片长约几十秒。
    """
    cmd = [ffmpeg, "-v", "error", "-i", str(video), "-map", "0:v:0", "-f", "null", "-"]
    checked_output(run_tool(cmd, "ffmpeg"), "ffmpeg")


def probe_media(video: Path, ffprobe: str, decode: bool = False, ffmpeg: str = "ffmpeg") -> dict:
    """探测一个媒体文件，返回媒体描述（契约 media_description）。

    查返回码、核对视频包数与索引声明一致；decode=True 时再整段解码一遍。
    """
    if not video.is_file():
        raise PrepError(EXIT_INPUT, "不是存在的文件：%s" % video)
    cmd = [ffprobe, "-v", "error", "-select_streams", "v:0", "-count_packets",
           "-show_entries", SHOW_ENTRIES, "-of", "json", str(video)]
    data = json.loads(checked_output(run_tool(cmd, "ffprobe"), "ffprobe"))
    streams = data.get("streams") or []
    if not streams:
        raise PrepError(EXIT_TOOL, "ffprobe 没有找到视频流：%s" % video)
    stream = streams[0]
    check_complete(stream)
    if decode:
        check_decodable(video, ffmpeg)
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
    emit(probe_media(Path(args.video), args.ffprobe or "ffprobe", args.decode, args.ffmpeg or "ffmpeg"))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    probe = commands.add_parser("probe", help="探测一个媒体文件，输出媒体描述")
    probe.add_argument("video")
    probe.add_argument("--ffprobe", default=None, help="ffprobe 可执行文件（默认取 PATH 上的）")
    probe.add_argument("--decode", action="store_true",
                       help="再整段解码一遍，解码器报任何错都算失败（慢；查包里字节的坏读）")
    probe.add_argument("--ffmpeg", default=None, help="ffmpeg 可执行文件（默认取 PATH 上的）")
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
