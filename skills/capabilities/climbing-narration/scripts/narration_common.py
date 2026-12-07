# -*- coding: utf-8 -*-
"""narration_common.py — 合成与时间轴三个脚本（tts.py、timeline.py、review_lines.py）的公共部分。

放的是它们都要用的几样：带退出码的错误、契约校验、WAV 实测、文本指纹。只用标准库；
契约校验要 jsonschema，缺了会报出模块名。写文件与算文件哈希复用 book_cache.py 里现成的。
退出码三个脚本一致：0 成功；2 输入本身不合规（参数、草稿、WAV 格式）；3 上一步没做或依赖不在；
1 是脚本自己的错。
"""
from __future__ import annotations

import hashlib
import json
import re
import wave
from pathlib import Path
from typing import Any

import book_cache as bc

EXIT_INTERNAL = 1    # 脚本自己出了错
EXIT_USAGE = 2       # 参数、草稿、合成记录或 WAV 本身不合规
EXIT_NOT_READY = 3   # 上一步没做（缺音频、文案改过没重新合成）或依赖不在

CONTRACTS = Path(__file__).resolve().parent.parent / "contracts"
CAMERA_FIELDS = ("focus", "zoom", "focus_at")

# 合成产物在一个口播目录里的固定位置；tts.py 写、timeline.py 读，名字只在这里定一次。
WAV_DIR_NAME = "wav"
TAKES_SCHEMA = "climbing_narration_takes_v1"     # 合成记录 wav/takes.json 的版本常量（不是契约）
ROLE_PATTERN = re.compile(r"^[a-z][a-z0-9]*$")


def wav_dir(out_dir: str | Path) -> Path:
    return Path(out_dir) / WAV_DIR_NAME


def takes_path(out_dir: str | Path) -> Path:
    return wav_dir(out_dir) / "takes.json"


def cue_wav(out_dir: str | Path, role: str) -> Path:
    """一句的交付音频：计时、拼预览、进成片用的都是它。"""
    return wav_dir(out_dir) / f"cue_{role}.wav"


def raw_take(out_dir: str | Path, role: str) -> Path:
    """一句的原始录音：引擎直接合成的，留着想改语速时重新拉伸、不必重新合成。"""
    return wav_dir(out_dir) / f"cue_{role}.raw.wav"


def reference_wav(out_dir: str | Path) -> Path:
    """参考音：从固定的音色参考截一次，之后全系列复用。"""
    return wav_dir(out_dir) / "ref.wav"


def require_safe_role(role: Any) -> str:
    """role 会进文件名：只许小写字母开头的小写字母数字，别让 ../ 之类混进路径。"""
    if not isinstance(role, str) or not ROLE_PATTERN.match(role):
        raise NarrationError(f"role 不合规：{role!r}（只许小写字母与数字，如 step1、g1、r0）")
    return role


class NarrationError(Exception):
    """一条说清楚原因的失败；exit_code 是命令行的退出码。"""

    def __init__(self, message: str, exit_code: int = EXIT_USAGE) -> None:
        super().__init__(message)
        self.exit_code = exit_code


def load_validator(filename: str) -> Any:
    """取一份契约 schema 的校验器；schema 自己坏了也算脚本的错。"""
    try:
        import jsonschema
    except ImportError as error:
        raise NarrationError(
            "校验契约需要 jsonschema：用装了 jsonschema 的 Python 运行（pip install jsonschema）。",
            EXIT_NOT_READY) from error
    try:
        schema = json.loads((CONTRACTS / filename).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise NarrationError(f"读不到契约 {filename}：{error}", EXIT_INTERNAL) from error
    return jsonschema.validators.validator_for(schema)(schema)


def schema_errors(validator: Any, document: Any) -> list[str]:
    """把校验错误写成「字段路径: 说明」，按路径排序。"""
    errors = sorted(validator.iter_errors(document), key=lambda error: [str(part) for part in error.path])
    return [f"{'/'.join(str(part) for part in error.path) or '(根)'}: {error.message}" for error in errors]


def read_json(path: str | Path, what: str = "文件") -> Any:
    """读一个 JSON 文件；读不到或不是 JSON 都是输入的问题。"""
    path = Path(path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise NarrationError(f"读不到{what} {path}：{error}") from error
    except ValueError as error:
        raise NarrationError(f"{what} {path} 不是合法 JSON：{error}") from error


def text_id(text: str) -> str:
    """一句文本的指纹：合成记录靠它认出「这一句的音频是不是现在这句文案合成的」。"""
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def wav_shape(path: str | Path) -> tuple[int, int, int, int]:
    """一个 WAV 的 (采样率, 声道数, 采样宽度字节, 帧数)；打不开按输入不合规报。"""
    path = Path(path)
    try:
        with wave.open(str(path), "rb") as wav:
            return wav.getframerate(), wav.getnchannels(), wav.getsampwidth(), wav.getnframes()
    except (wave.Error, EOFError, OSError) as error:
        raise NarrationError(f"WAV 读不了 {path}：{error}") from error


def wav_seconds(path: str | Path) -> float:
    """一个 WAV 的实测秒数 = 帧数 / 采样率。"""
    rate, _channels, _width, frames = wav_shape(path)
    if rate <= 0:
        raise NarrationError(f"WAV 采样率不对 {path}：{rate}")
    return frames / rate


def pcm16_mono(path: str | Path) -> tuple[int, bytes]:
    """读出单声道 16 位 PCM WAV 的 (采样率, 全部帧)；别的格式读不了，报出实际格式。"""
    path = Path(path)
    rate, channels, width, frames = wav_shape(path)
    if channels != 1 or width != 2:
        raise NarrationError(
            f"{path.name} 不是单声道 16 位 PCM（实际 {channels} 声道、{width * 8} 位）："
            "交付音频与预览只认这一种格式。")
    try:
        with wave.open(str(path), "rb") as wav:
            return rate, wav.readframes(frames)
    except (wave.Error, EOFError, OSError) as error:
        raise NarrationError(f"WAV 读不了 {path}：{error}") from error


def write_json_atomic(path: str | Path, payload: Any) -> None:
    """先写临时文件再替换，不会留下写了一半的产物。"""
    bc.write_text(Path(path), json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
