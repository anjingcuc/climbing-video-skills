"""CLI 接缝测试的公共件：调用 run.py、现场生成测试用的小媒体、读 PNG 尺寸、按契约校验。

测试用的小媒体由 PATH 里的 ffmpeg 现场生成（128×96、10 fps、2 s），不依赖运行工作区的
夹具；PATH 里没有 ffmpeg / ffprobe 时相关测试跳过。全部在临时目录里进行，不碰项目目录。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

SKILL = Path(__file__).resolve().parents[1]
CONTRACTS = SKILL / "contracts"
RUN = SKILL / "scripts" / "run.py"
MEDIA_FIELDS = {"path", "sha256", "duration", "width", "height", "fps"}
HAVE_MEDIA_TOOLS = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
needs_media_tools = unittest.skipUnless(HAVE_MEDIA_TOOLS, "需要 PATH 里有 ffmpeg 与 ffprobe")


def run_cli(*args: str):
    """跑一次 run.py，返回 (退出码, stdout, stderr)。"""
    proc = subprocess.run(
        [sys.executable, str(RUN), *args],
        capture_output=True, text=True, encoding="utf-8",
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1"),
    )
    return proc.returncode, proc.stdout, proc.stderr


def contract_errors(name: str, instance) -> list[str]:
    validator = Draft202012Validator(json.loads((CONTRACTS / f"{name}.schema.json").read_text(encoding="utf-8")))
    return [error.message for error in validator.iter_errors(instance)]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True, capture_output=True)


def make_video(path: Path, seconds: float = 2.0, faststart: bool = False, rotation: int | None = None) -> Path:
    """生成一段 128×96、10 fps 的 H.264 小视频。

    faststart=True 把索引（moov）写在文件头，默认写在文件尾；
    rotation 给定时在流上写显示矩阵（手机竖拍就是「横着存的码流 + 旋转 90°」）。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    options = ["-movflags", "+faststart"] if faststart else []
    target = path if rotation is None else path.with_name("unrotated-" + path.name)
    ffmpeg("-f", "lavfi", "-i", f"testsrc=duration={seconds}:size=128x96:rate=10",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", *options, str(target))
    if rotation is not None:
        ffmpeg("-display_rotation", str(rotation), "-i", str(target), "-c", "copy", str(path))
        target.unlink()
    return path


def truncate(path: Path, keep: float = 0.6) -> Path:
    """人为截断：只留前 keep 比例的字节。"""
    data = path.read_bytes()
    path.write_bytes(data[: int(len(data) * keep)])
    return path


def png_size(path: Path) -> tuple[int, int]:
    """读 PNG 的 IHDR：返回 (宽, 高)；不是 PNG 直接失败。"""
    head = path.read_bytes()[:24]
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        raise AssertionError(f"不是 PNG 文件：{path}")
    return struct.unpack(">II", head[16:24])


def write_stub(path: Path, script: str) -> Path:
    """写一个可执行的假 ffprobe / ffmpeg：POSIX 用 sh 脚本，Windows 用 .cmd。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        path = path.with_suffix(".cmd")
        lines = [line if line[:1] in ("@", ":") else "@" + line for line in script.splitlines() if line.strip()]
        path.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    else:
        path.write_text("#!/bin/sh\n" + script, encoding="utf-8")
        path.chmod(0o755)
    return path


def write_probing_ffprobe(path: Path, report: str, decode_report: str | None = None, decode_stderr: str = "") -> Path:
    """假 ffprobe，分两条路：默认探测打印 report；被要求解码（参数里有 count_frames，即 --decode）时
    先把 decode_stderr 写到 stderr，再打印 decode_report。用来分别模拟两条路径的结果。"""
    if os.name == "nt":
        asked = 'echo %* | find /i "count_frames" >nul'
        script = [
            asked + ' && echo ' + decode_stderr + " 1>&2" if decode_stderr else "",
            asked + " && (echo " + (decode_report or report) + ") || (echo " + report + ")",
        ]
    else:
        script = [
            'case "$*" in *count_frames*)',
            *(["echo '" + decode_stderr + "' >&2"] if decode_stderr else []),
            "echo '" + (decode_report or report) + "'",
            ";;",
            "*)",
            "echo '" + report + "'",
            ";;",
            "esac",
        ]
    return write_stub(path, "\n".join(line for line in script if line))


class TempDirCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
