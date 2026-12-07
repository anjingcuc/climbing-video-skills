"""climbing-narration 下半张票（合成与时间轴）测试共用的小夹具：现场做的 PCM WAV、口播稿、命令行调用。

WAV 全用标准库 wave 现做（静音或单音），单元测试不加载 IndexTTS2、不碰 GPU；
要 ffmpeg 的用例在没装 ffmpeg 时跳过。合成记录（wav/takes.json）里的文本哈希在这里
用 hashlib 直接算，不复用被测脚本里的函数。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL / "scripts"
CONTRACTS = SKILL / "contracts"
FIXTURES = Path(__file__).resolve().parent / "fixtures"

TIMED_SCHEMA = "narration_timed.schema.json"
TAKES_SCHEMA = "climbing_narration_takes_v1"
RATE = 1000             # 时间轴夹具用 1000 Hz：帧数与毫秒数相等，起止可以手算
ENGINE_RATE = 8000      # 假引擎产出的采样率（真引擎是 22050，这里不影响被测逻辑）


def has_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def silent_wav(path: Path, seconds: float, rate: int = RATE, channels: int = 1, width: int = 2) -> Path:
    """一段静音；channels / width 可改，用来造格式不对的 cue WAV。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(width)
        wav.setframerate(rate)
        wav.writeframes(b"\x00\x00" * int(round(seconds * rate)))
    return path


def tone_wav(path: Path, seconds: float, rate: int = ENGINE_RATE, frequency: float = 440.0,
             lead_silence: float = 0.0, tail_silence: float = 0.0) -> Path:
    """一段 440 Hz 单音，前后可带静音；静音段用来考验首尾静音裁剪。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = bytearray()
    for count, sounding in ((int(round(lead_silence * rate)), False),
                            (int(round(seconds * rate)), True),
                            (int(round(tail_silence * rate)), False)):
        for index in range(count):
            value = int(12000 * math.sin(2 * math.pi * frequency * index / rate)) if sounding else 0
            frames += struct.pack("<h", value)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(bytes(frames))
    return path


def speech_wav(path: Path, runs: list[tuple[float, float]], rate: int = RATE) -> Path:
    """按 (起点秒, 时长秒) 给出几段单音，其余是静音；仿一段带停顿的讲话，给参考音截取用。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    total = max(start + length for start, length in runs)
    frames = bytearray()
    for index in range(int(round(total * rate))):
        moment = index / rate
        sounding = any(start <= moment < start + length for start, length in runs)
        frames += struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440.0 * index / rate)) if sounding else 0)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(bytes(frames))
    return path


def wav_shape(path: Path) -> tuple[int, int, int, int]:
    """(采样率, 声道数, 采样宽度字节, 帧数)。"""
    with wave.open(str(path), "rb") as wav:
        return wav.getframerate(), wav.getnchannels(), wav.getsampwidth(), wav.getnframes()


def wav_seconds(path: Path) -> float:
    rate, _channels, _width, frames = wav_shape(path)
    return frames / rate


def text_id(text: str) -> str:
    """合成记录里一句文本的指纹（UTF-8 文本的 sha1 前 16 位），在这里独立算，不调被测脚本。"""
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def load_script() -> dict:
    """票 06 的合规口播稿夹具（6 句）的副本；时间轴测试消费的是 script 契约。"""
    return json.loads((FIXTURES / "script.valid.json").read_text(encoding="utf-8"))


def read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path: Path, payload) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def write_takes(wav_dir: Path, cues: list[dict], speed: float = 1.15, trim: bool = True,
                takes: dict | None = None, **changes) -> Path:
    """写一份合成记录 wav/takes.json：每句文本的指纹；takes 整份替换、changes 按键覆盖，用来造对不上的记录。"""
    record = {
        "schema": TAKES_SCHEMA,
        "speed": speed,
        "trim": trim,
        "chain": [],
        "voice": {},
        "engine": {},
        "takes": {cue["role"]: text_id(cue["text"]) for cue in cues},
    }
    record.update(changes)
    if takes is not None:
        record["takes"] = takes
    return write_json(Path(wav_dir) / "takes.json", record)


class FakeEngine:
    """站在 IndexTTS2 子进程的位置上：给计划里的每句写一段单音原始录音，并记下被调用了几次。

    真引擎要 GPU 与 9 GB 权重；单测只验证「引擎产出原始录音之后」的那一半逻辑。
    """

    def __init__(self, seconds: float = 1.0, lead_silence: float = 0.0, tail_silence: float = 0.0,
                 fail: bool = False) -> None:
        self.seconds = seconds
        self.lead_silence = lead_silence
        self.tail_silence = tail_silence
        self.fail = fail
        self.calls: list[list[str]] = []
        self.refs: list[Path] = []

    def __call__(self, plan: list[dict], *, ref: Path, device: str) -> dict:
        self.calls.append([item["role"] for item in plan])
        self.refs.append(Path(ref))
        if self.fail:
            raise RuntimeError("fake engine exploded")
        for item in plan:
            tone_wav(Path(item["out"]), self.seconds, lead_silence=self.lead_silence,
                     tail_silence=self.tail_silence)
        return {"device": "cpu", "use_fp16": False}


class AudioCase(unittest.TestCase):
    """临时目录 + 一条技能命令行的调用；CLIMBING_* 环境变量一律清掉，用例自己设。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def run_cli(self, script: str, *args: str, env: dict | None = None):
        base_env = {key: value for key, value in os.environ.items() if not key.startswith("CLIMBING_")}
        base_env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        base_env.update(env or {})
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / script), *args],
            capture_output=True, text=True, encoding="utf-8", env=base_env, cwd=self.tmp,
        )
        return proc.returncode, proc.stdout, proc.stderr


def load_scripts() -> None:
    """把技能的 scripts/ 放进 import 路径，测试可以直接调它的函数。"""
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
