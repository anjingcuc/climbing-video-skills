#!/usr/bin/env python3
"""climbing-media-prep 的命令行：源片探测（probe）、本地副本与身份记录（copy）、取帧（frames）。

每个子命令把结果以 JSON 写到 stdout，失败时把原因写到 stderr 并非零退出：
  0 成功；2 输入错误（参数、文件不存在、时间点越界）；3 工具失败或文件不可用；4 复制核对失败。
ffprobe / ffmpeg 默认取 PATH 上的，可用 --ffprobe / --ffmpeg 显式指定。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
from datetime import datetime
from pathlib import Path

EXIT_INPUT = 2
EXIT_TOOL = 3
EXIT_VERIFY = 4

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
        try:
            degrees = float(turn) if turn not in (None, "") else 0.0
        except ValueError:
            continue  # 读不懂的旋转值当没有
        if degrees % 180:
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
    output = checked_output(run_tool(cmd, "ffprobe"), "ffprobe")
    try:
        data = json.loads(output)
    except ValueError as error:
        raise PrepError(EXIT_TOOL, "ffprobe 的输出不是 JSON：%s" % output.strip()[-200:]) from error
    streams = data.get("streams") or []
    if not streams:
        raise PrepError(EXIT_TOOL, "ffprobe 没有找到视频流：%s" % video)
    stream = streams[0]
    check_complete(stream)
    if decode:
        check_decodable(video, ffmpeg)
    duration = float((data.get("format") or {}).get("duration") or stream.get("duration") or 0)
    if duration <= 0:
        raise PrepError(EXIT_TOOL, "ffprobe 没有报出时长，无法描述这个视频：%s" % video)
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


def is_same_bytes(path: Path, size: int, sha: str) -> bool:
    """已有的文件是不是这一份字节：先比字节数，再比 sha256。"""
    return path.is_file() and path.stat().st_size == size and sha256_file(path) == sha


def copy_bytes(source: Path, target: Path, tool: str) -> str:
    """字节复制，返回记进身份记录的 copy_tool 名。

    auto：Windows 上有 robocopy 就用 `robocopy /J`（无缓冲 I/O，并保留修改时间），
    否则退到流式复制；python 强制流式复制（没有 robocopy 的机器、或要可重复的测试）。
    """
    if tool == "robocopy" or (tool == "auto" and os.name == "nt" and shutil.which("robocopy")):
        cmd = ["robocopy", str(source.parent), str(target.parent), source.name,
               "/J", "/COPY:DAT", "/R:1", "/W:1", "/NP", "/NFL", "/NDL", "/NJH", "/NJS"]
        run = run_tool(cmd, "robocopy")
        if run.returncode >= 8:  # 0–7 都是成功（1 = 已复制，2 = 有多余文件……），≥ 8 才是失败
            raise PrepError(EXIT_TOOL, "robocopy 退出码 %s：%s" % (run.returncode, (run.stdout or run.stderr or "").strip()[-400:]))
        return "robocopy /J"
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as reader, target.open("wb") as writer:
        shutil.copyfileobj(reader, writer, 8 << 20)
    shutil.copystat(source, target)
    return "python-stream"


def load_identity(path: Path) -> list:
    """读现有的 identity.json；不存在就当空数组，存在但不是身份记录的数组就不碰它。"""
    if not path.is_file():
        return []
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise PrepError(EXIT_INPUT, "%s 不是合法的 JSON，没有改动它：%s" % (path, error)) from error
    if not isinstance(document, list) or not all(isinstance(record, dict) for record in document):
        raise PrepError(EXIT_INPUT, "%s 不是身份记录的数组，没有改动它" % path)
    return document


def same_path(left, right) -> bool:
    return os.path.normcase(str(left)) == os.path.normcase(str(right))


def cmd_copy(args: argparse.Namespace) -> int:
    """复制源片到项目 assets/，核对 sha256，写身份记录。

    identity.json 是身份记录的数组：同一份本地副本只留一条，重做时替换自己那条，别的源片的记录不动。
    这次调用复制出来的副本，核对或探测不过就删掉——不在坏副本上分析，也不留半成品。
    """
    source = Path(args.source)
    if not source.is_file():
        raise PrepError(EXIT_INPUT, "不是存在的文件：%s" % source)
    dest = Path(args.dest)
    if dest.exists() and not dest.is_dir():
        raise PrepError(EXIT_INPUT, "--dest 要是目录（项目目录的 assets/）：%s" % dest)
    target = dest / source.name
    if dest.exists() and same_path(target.resolve(), source.resolve()):
        raise PrepError(EXIT_INPUT, "源片与副本是同一个文件：%s；副本要落在项目目录的 assets/ 里" % source)
    identity_path = dest / "identity.json"
    records = load_identity(identity_path)
    source_sha = sha256_file(source)
    if is_same_bytes(target, source.stat().st_size, source_sha):
        copy_tool = "reused"  # 已经有一份逐字节相同的副本：不再复制
        copied = False
    else:
        if target.exists() and not args.overwrite:
            raise PrepError(EXIT_VERIFY, "目标已存在且与源片不一致：%s；确认它可以丢弃再加 --overwrite" % target)
        copy_tool = copy_bytes(source, target, args.copy_tool)
        copied = True
    try:
        local_sha = sha256_file(target)
        if local_sha != source_sha:
            raise PrepError(EXIT_VERIFY, "副本与源片的 sha256 不一致：源 %s，副本 %s" % (source_sha, local_sha))
        media = probe_media(target, args.ffprobe or "ffprobe")
    except PrepError:
        if copied:
            target.unlink(missing_ok=True)
        raise
    record = {
        "source": str(source.resolve()),
        "local_copy": str(target.resolve()),
        "bytes": target.stat().st_size,
        "source_sha256": source_sha,
        "local_sha256": local_sha,
        "match": True,
        "copy_tool": copy_tool,
        "verified_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_mtime": datetime.fromtimestamp(source.stat().st_mtime).astimezone().isoformat(timespec="seconds"),
        "media": media,
    }
    kept, replaced = [], False
    for old in records:
        if same_path(str(old.get("local_copy")), record["local_copy"]):
            kept.append(record)
            replaced = True
        else:
            kept.append(old)
    if not replaced:
        kept.append(record)
    emit(write_json(identity_path, kept))
    return 0


def png_size(path: Path) -> tuple[int, int]:
    """读 PNG 的 IHDR：宽、高。"""
    return struct.unpack(">II", path.read_bytes()[:24][16:24])


def extract_frame(video: Path, when: float, out: Path, media: dict, max_side: int | None, ffmpeg: str) -> dict:
    """在 when 秒解一张 PNG。ffmpeg 默认按显示矩阵自动旋转，所以出的是显示方向。"""
    cmd = [ffmpeg, "-v", "error", "-y", "-ss", "%.3f" % when, "-i", str(video)]
    if max_side:
        # 长边缩到 max_side，短边按比例（-2 保证偶数）
        cmd += ["-vf", "scale=%d:-2" % max_side if media["width"] >= media["height"] else "scale=-2:%d" % max_side]
    cmd += ["-frames:v", "1", "-update", "1", str(out)]
    checked_output(run_tool(cmd, "ffmpeg"), "ffmpeg")
    if not out.is_file() or out.stat().st_size < 24:
        raise PrepError(EXIT_TOOL, "时间点 %.3f s 之后没有解出帧（视频长 %.3f s）" % (when, media["duration"]))
    width, height = png_size(out)
    return {"t": when, "path": str(out.resolve()), "width": width, "height": height}


def parse_times(text: str) -> list[float]:
    """--at 的一个值：一个秒数，或逗号分隔的几个秒数。"""
    try:
        return [float(piece) for piece in text.split(",") if piece.strip()]
    except ValueError:
        raise argparse.ArgumentTypeError("时间点要是秒数（可逗号分隔），如 --at 1 5.5,80；收到 %r" % text)


def cmd_frames(args: argparse.Namespace) -> int:
    """按时间点列表取帧：每个时间点一张 PNG，文件名带序号与时间。"""
    video = Path(args.video)
    ffprobe, ffmpeg = args.ffprobe or "ffprobe", args.ffmpeg or "ffmpeg"
    times = [when for group in args.at for when in group]
    media = probe_media(video, ffprobe)  # 先探测：文件不可用就不取帧，时长也用来判时间点越界
    outside = [when for when in times if not 0 <= when < media["duration"]]
    if outside:
        raise PrepError(EXIT_INPUT, "时间点超出视频时长 %.3f s：%s" % (media["duration"], ", ".join("%g" % t for t in outside)))
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    report = [
        extract_frame(video, when, out_dir / ("%s_%03d_%.3fs.png" % (args.prefix, index, when)),
                      media, args.max_side, ffmpeg)
        for index, when in enumerate(times)
    ]
    emit(report)
    return 0


def write_json(path: Path, document) -> None:
    """原子写出 UTF-8 JSON（先写临时文件再替换），返回写出的内容。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    temporary.replace(path)
    return document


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
    copy = commands.add_parser("copy", help="复制源片为本地副本并核对，写出身份记录")
    copy.add_argument("source", help="源片")
    copy.add_argument("--dest", required=True, help="项目目录的 assets/（目录）")
    copy.add_argument("--copy-tool", choices=("auto", "robocopy", "python"), default="auto",
                      help="字节复制的工具：auto（Windows 有 robocopy 就用 robocopy /J，否则流式复制）、robocopy、python")
    copy.add_argument("--ffprobe", default=None, help="ffprobe 可执行文件（默认取 PATH 上的）")
    copy.add_argument("--overwrite", action="store_true",
                      help="目标已存在且与源片不同内容时照常覆盖（默认拒绝，退出码 4）")
    copy.set_defaults(handler=cmd_copy)
    frames = commands.add_parser("frames", help="按时间点列表取帧，每个时间点一张 PNG")
    frames.add_argument("video")
    frames.add_argument("--at", nargs="+", type=parse_times, required=True,
                        help="时间点（秒），空格或逗号分隔，如 --at 1 5.5,80")
    frames.add_argument("--out-dir", required=True, help="PNG 写到这个目录（项目目录内）")
    frames.add_argument("--prefix", default="frame", help="文件名前缀（默认 frame）：<前缀>_<序号>_<时间>s.png")
    frames.add_argument("--max-side", type=int, default=None, help="长边缩到这么多像素（默认原分辨率）")
    frames.add_argument("--ffprobe", default=None, help="ffprobe 可执行文件（默认取 PATH 上的）")
    frames.add_argument("--ffmpeg", default=None, help="ffmpeg 可执行文件（默认取 PATH 上的）")
    frames.set_defaults(handler=cmd_frames)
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
