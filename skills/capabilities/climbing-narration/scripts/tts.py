# -*- coding: utf-8 -*-
"""tts.py — 用 IndexTTS2 以全系列固定的音色逐句合成口播，交出每句的交付音频与实测时长。

  python scripts/tts.py <script.json> --out-dir <项目>/narration \
      [--python <IndexTTS2 venv 的 python>] [--repo <index-tts 引擎仓>] [--voice-ref <音色参考>]

流程：
  1. 对契约：口播稿必须符合 script 契约；
  2. 参考音：wav/ref.wav 在就复用，不在就从固定的音色参考截一段 10 s 的（截取规则与旧系列一致）；
  3. 合成：文本指纹变了、或还没有原始录音的句子才交给引擎，一次子进程合成完（tts_engine.py，
     在 IndexTTS2 的 venv 里跑，只装一次模型）。引擎的解码是随机采样：同一句不重复合成；
  4. 交付：原始录音按语速（默认 1.15，保持音高与共振峰）变速、裁掉首尾静音（各留 40 ms），
     得到 wav/cue_<role>.wav，时长在它上面实测；
  5. 记录：wav/takes.json 记语速、裁剪、滤镜与每句的文本指纹，timeline.py 靠它认出过期的音频。
只改语速或裁剪：复用原始录音重新拉伸，不碰引擎。退出码：0 成功；2 口播稿、参数或合成记录不合规；
3 依赖不在（venv、引擎仓、音色参考、ffmpeg）或引擎失败。
本脚本用 base Python（要 jsonschema 与 ffmpeg）；引擎子进程用 --python 指定的 venv。
参数、坑与预览见 references/tts.md。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

import book_cache as bc
import narration_common as nc

DEFAULT_SPEED = 1.15            # 全系列唯一的默认语速（用户 2026-11-25：口播速度加快一些）
SPEED_RANGE = (0.5, 2.0)
EDGE_SILENCE_DB = "-45dB"       # 低于它的算静音
EDGE_KEEP_S = 0.04              # 裁静音时首尾各留 40 ms，别削掉轻起的气声
REF_SECONDS = 10.0              # 参考音的长度
REF_RATE = 22050                # 引擎的采样率，参考音与交付音频都是它
SILENCE_LEVEL = "-30dB"         # 静音检测：低于它算静音
SILENCE_MIN_S = 0.6             # 静音检测：短于它的停顿不算段落的分界

PYTHON_ENV = "CLIMBING_PYTHON_TTS"
REPO_ENV = "CLIMBING_INDEXTTS_REPO"
VOICE_ENV = "CLIMBING_VOICE_REF"

SCRIPT_SCHEMA = "script.schema.json"
ENGINE_SCRIPT = Path(__file__).with_name("tts_engine.py")

Engine = Callable[..., dict[str, Any]]


class Runtime:
    """引擎在哪：显式参数优先，回退环境变量。用到哪一项才解析哪一项，
    所以「全部复用现成音频」的一次运行什么都不用给。"""

    def __init__(self, python: str | None = None, repo: str | None = None,
                 voice_ref: str | None = None, ffmpeg: str | None = None) -> None:
        self._python = python
        self._repo = repo
        self._voice_ref = voice_ref
        self._ffmpeg = ffmpeg

    @staticmethod
    def _setting(option: str | None, env: str, what: str, flag: str) -> str:
        value = (option or os.environ.get(env, "")).strip()
        if not value:
            raise nc.NarrationError(
                f"不知道{what}在哪：传 {flag}，或设环境变量 {env}", nc.EXIT_NOT_READY)
        return value

    @staticmethod
    def _executable(value: str, what: str) -> str:
        if Path(value).is_file():
            return value
        found = shutil.which(value)
        if not found:
            raise nc.NarrationError(f"找不到{what}：{value}", nc.EXIT_NOT_READY)
        return found

    def python(self) -> str:
        """IndexTTS2 venv 的 Python：引擎子进程的解释器。"""
        return self._executable(
            self._setting(self._python, PYTHON_ENV, "IndexTTS2 venv 的 Python", "--python"),
            "IndexTTS2 venv 的 Python")

    def repo(self) -> Path:
        """IndexTTS2 引擎仓的根目录，里面要有 checkpoints/。"""
        repo = Path(self._setting(self._repo, REPO_ENV, "IndexTTS2 引擎仓", "--repo")).expanduser()
        if not repo.is_dir():
            raise nc.NarrationError(f"IndexTTS2 引擎仓目录不存在：{repo}", nc.EXIT_NOT_READY)
        if not (repo / "checkpoints").is_dir():
            raise nc.NarrationError(
                f"{repo} 下没有 checkpoints/：--repo 要指向 IndexTTS2 引擎仓的根目录", nc.EXIT_NOT_READY)
        return repo

    def voice_source(self) -> Path | None:
        """固定的音色参考文件（全系列同一份）；没给就是没给，已有参考音时不需要它。"""
        value = (self._voice_ref or os.environ.get(VOICE_ENV, "")).strip()
        return Path(value).expanduser() if value else None

    def ffmpeg(self) -> str:
        """ffmpeg：变速、裁静音、截参考音都靠它；缺省从 PATH 找，可用 --ffmpeg 指定。"""
        if self._ffmpeg:
            return self._executable(self._ffmpeg, "ffmpeg")
        found = shutil.which("ffmpeg")
        if not found:
            raise nc.NarrationError("PATH 里找不到 ffmpeg：装上 ffmpeg，或用 --ffmpeg 指到可执行文件", nc.EXIT_NOT_READY)
        return found


def _run_ffmpeg(ffmpeg: str, arguments: list[str], what: str, quiet: bool = True) -> subprocess.CompletedProcess:
    command = [ffmpeg, "-hide_banner"]
    command += ["-v", "error"] if quiet else []
    try:
        result = subprocess.run(command + arguments, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", check=False)
    except OSError as error:
        raise nc.NarrationError(f"运行不了 ffmpeg（{ffmpeg}）：{error}", nc.EXIT_NOT_READY) from error
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "没有报错信息").strip()
        raise nc.NarrationError(f"{what}失败（ffmpeg 退出码 {result.returncode}）：{detail[-600:]}", nc.EXIT_NOT_READY)
    return result


def _has_rubberband(ffmpeg: str) -> bool:
    return " rubberband " in (_run_ffmpeg(ffmpeg, ["-filters"], "查询 ffmpeg 滤镜").stdout or "")


def repace(raw: Path, out: Path, speed: float, trim: bool, ffmpeg: str) -> str:
    """原始录音 → 交付音频：保持音高与共振峰的变速（rubberband，退而求其次用 atempo），
    再把首尾静音裁到各留 EDGE_KEEP_S。返回用到的 ffmpeg 滤镜链。"""
    if abs(speed - 1.0) < 1e-6 and not trim:
        shutil.copyfile(raw, out)
        return "copy"
    chain: list[str] = []
    if abs(speed - 1.0) >= 1e-6:
        if _has_rubberband(ffmpeg):
            chain.append(f"rubberband=tempo={speed:.4f}:pitch=1:formant=preserved")
        else:
            chain.append(f"atempo={speed:.4f}")
    if trim:
        edge = (f"silenceremove=start_periods=1:start_threshold={EDGE_SILENCE_DB}"
                f":start_silence={EDGE_KEEP_S:.3f}")
        chain += [edge, "areverse", edge, "areverse"]
    temporary = out.with_name(out.stem + ".tmp.wav")
    _run_ffmpeg(ffmpeg, ["-y", "-i", str(raw), "-af", ",".join(chain),
                         "-ac", "1", "-c:a", "pcm_s16le", str(temporary)], "变速与裁静音")
    temporary.replace(out)
    return ",".join(chain)


def pick_speech_run(silence_starts: list[float], silence_ends: list[float], want_s: float) -> float | None:
    """在静音检测的结果里挑一段够长的连续讲话，返回它的起点（秒）。

    一段讲话 = 上一段静音结束 → 下一段静音开始（开头那一段从 0 算起）。只看真有 want_s 那么长的；
    够长的里取居中的一段——中间的话速更稳。一段都不够长返回 None。
    """
    runs: list[float] = []
    previous_end = 0.0
    for silence_start, silence_end in zip(silence_starts, silence_ends):
        if silence_start - previous_end >= want_s:
            runs.append(previous_end)
        previous_end = silence_end
    return runs[len(runs) // 2] if runs else None


def cut_reference(source: Path, target: Path, ffmpeg: str) -> dict[str, Any]:
    """从音色参考里截一段 REF_SECONDS 秒的连续讲话当参考音；返回截取信息（记进合成记录）。

    静音检测的口径与截取命令沿用旧系列：同一份音色参考截出的是同一枚参考音，前后期数音色一致。
    """
    if not source.is_file():
        raise nc.NarrationError(f"音色参考不存在：{source}", nc.EXIT_NOT_READY)
    detection = _run_ffmpeg(
        ffmpeg, ["-i", str(source), "-af", f"silencedetect=n={SILENCE_LEVEL}:d={SILENCE_MIN_S}", "-f", "null", "-"],
        "分析音色参考", quiet=False)
    log = detection.stderr or ""
    offset = pick_speech_run(
        [float(value) for value in re.findall(r"silence_start:\s*(-?[\d.]+)", log)],
        [float(value) for value in re.findall(r"silence_end:\s*(-?[\d.]+)", log)], REF_SECONDS)
    if offset is None:
        raise nc.NarrationError(
            f"音色参考 {source} 里找不到一段 {REF_SECONDS:.0f} s 以上的连续讲话，截不出参考音：换一份音色参考")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.stem + ".tmp.wav")
    _run_ffmpeg(ffmpeg, ["-y", "-ss", "%.2f" % offset, "-t", "%.2f" % REF_SECONDS, "-i", str(source),
                         "-ar", str(REF_RATE), "-ac", "1", str(temporary)], "截参考音")
    temporary.replace(target)
    return {"source_sha256": bc.sha256_file(source), "source_offset_s": float("%.2f" % offset),
            "ref_seconds": round(nc.wav_seconds(target), 3)}


def ensure_reference(out_dir: Path, runtime: Runtime, ffmpeg: str) -> tuple[Path, dict[str, Any]]:
    """参考音：口播目录里已有就复用（全系列同一枚）；没有就从音色参考截一枚。"""
    reference = nc.reference_wav(out_dir)
    if reference.is_file():
        return reference, {"ref_sha256": bc.sha256_file(reference), "ref_seconds": round(nc.wav_seconds(reference), 3)}
    source = runtime.voice_source()
    if source is None:
        raise nc.NarrationError(
            f"没有参考音 {reference}，也没给音色参考：把别处的 wav/ref.wav 复制过来，"
            f"或传 --voice-ref（或设环境变量 {VOICE_ENV}）", nc.EXIT_NOT_READY)
    return reference, cut_reference(source, reference, ffmpeg)


def _load_record(out_dir: Path) -> dict[str, Any]:
    """读上一次的合成记录；没有就当空，坏了就报出来（删掉重跑会重新合成全部）。"""
    path = nc.takes_path(out_dir)
    if not path.is_file():
        return {}
    record = nc.read_json(path, "合成记录")
    if not isinstance(record, dict) or record.get("schema") != nc.TAKES_SCHEMA or not isinstance(record.get("takes"), dict):
        raise nc.NarrationError(f"合成记录 {path} 不合规：删掉它重跑会重新合成全部句子")
    return record


def check_lines(lines: Any) -> list[dict[str, Any]]:
    """要合成的句子：非空列表，每条 role 合规且唯一、text 是非空单行。"""
    if not isinstance(lines, list) or not lines:
        raise nc.NarrationError("没有要合成的句子")
    seen: set[str] = set()
    for index, line in enumerate(lines):
        if not isinstance(line, dict):
            raise nc.NarrationError(f"第 {index + 1} 条句子不是对象")
        role = nc.require_safe_role(line.get("role"))
        if role in seen:
            raise nc.NarrationError(f"role「{role}」重复：每句一个角色，交付音频按它命名")
        seen.add(role)
        text = line.get("text")
        if not isinstance(text, str) or not text.strip() or "\n" in text or "\r" in text:
            raise nc.NarrationError(f"「{role}」要念的话必须是非空的单行文本")
    return lines


def run_index_tts(plan: list[dict[str, Any]], *, ref: Path, device: str, runtime: Runtime) -> dict[str, Any]:
    """真引擎：在 IndexTTS2 的 venv 里起一个 tts_engine.py 子进程，把计划里的句子一次合成完。

    引擎日志直接透到本进程的输出上（装模型、逐句进度都在那里）；结构化结果走 report.json。
    """
    python, repo = runtime.python(), runtime.repo()
    with tempfile.TemporaryDirectory(prefix="climbing-tts-") as scratch:
        plan_path, report_path = Path(scratch) / "plan.json", Path(scratch) / "report.json"
        plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        command = [python, str(ENGINE_SCRIPT), "--repo", str(repo), "--ref", str(Path(ref).resolve()),
                   "--plan", str(plan_path), "--report", str(report_path), "--device", device]
        environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")    # 别在引擎仓与本技能里留缓存
        try:
            result = subprocess.run(command, check=False, env=environment)
        except OSError as error:
            raise nc.NarrationError(f"起不了 IndexTTS2 引擎子进程：{error}", nc.EXIT_NOT_READY) from error
        if result.returncode != 0:
            raise nc.NarrationError(
                f"IndexTTS2 引擎子进程失败（退出码 {result.returncode}），原因见上面的引擎日志。"
                "缺模块说明 --python 指的不是 IndexTTS2 的 venv。", nc.EXIT_NOT_READY)
        if not report_path.is_file():
            raise nc.NarrationError("引擎子进程说成功了，却没写报告", nc.EXIT_NOT_READY)
        return nc.read_json(report_path, "引擎报告")


def synthesize(lines: Any, out_dir: str | Path, *, speed: float = DEFAULT_SPEED, keep_silence: bool = False,
               device: str = "auto", runtime: Runtime | None = None,
               engine: Engine | None = None) -> dict[str, Any]:
    """一组句子 → wav/ 下的原始录音、交付音频与合成记录。返回本次合成与复用了哪些句子、各句实测时长。

    engine 是引擎子进程的替身（测试用）；不给就是真引擎。
    """
    if not SPEED_RANGE[0] <= speed <= SPEED_RANGE[1]:
        raise nc.NarrationError(f"语速要在 {SPEED_RANGE[0]}–{SPEED_RANGE[1]} 之间，收到 {speed}")
    lines = check_lines(lines)
    runtime = runtime or Runtime()
    ffmpeg = runtime.ffmpeg()
    out_dir = Path(out_dir)
    nc.wav_dir(out_dir).mkdir(parents=True, exist_ok=True)
    record = _load_record(out_dir)
    trim = not keep_silence
    same_pace = (isinstance(record.get("speed"), (int, float)) and abs(record["speed"] - speed) < 1e-9
                 and record.get("trim") is trim)
    takes: dict[str, Any] = dict(record.get("takes") or {})

    todo = [line for line in lines
            if not (nc.raw_take(out_dir, line["role"]).is_file() and takes.get(line["role"]) == nc.text_id(line["text"]))]
    voice = record.get("voice") or {}
    report = record.get("engine") or {}
    if todo:
        reference, voice = ensure_reference(out_dir, runtime, ffmpeg)
        runner = engine or (lambda plan, ref, device: run_index_tts(plan, ref=ref, device=device, runtime=runtime))
        plan = [{"role": line["role"], "text": line["text"],
                 "out": str(nc.raw_take(out_dir, line["role"]).resolve())} for line in todo]
        report = runner(plan, ref=reference, device=device)
        for line in todo:
            raw = nc.raw_take(out_dir, line["role"])
            if not raw.is_file():
                raise nc.NarrationError(f"引擎没有写出「{line['role']}」的原始录音 {raw}", nc.EXIT_NOT_READY)
            takes[line["role"]] = nc.text_id(line["text"])

    fresh = {line["role"] for line in todo}       # 本次刚（重新）合成的：交付音频必须重新拉伸
    chains = set(record.get("chain") or [])
    durations: dict[str, float] = {}
    for line in lines:
        role = line["role"]
        delivered = nc.cue_wav(out_dir, role)
        if role in fresh or not (same_pace and delivered.is_file()):
            chains.add(repace(nc.raw_take(out_dir, role), delivered, speed, trim, ffmpeg))
        durations[role] = round(nc.wav_seconds(delivered), 6)

    nc.write_json_atomic(nc.takes_path(out_dir), {
        "schema": nc.TAKES_SCHEMA,
        "speed": speed,
        "trim": trim,
        "chain": sorted(chains),
        "voice": voice,
        "engine": report,
        "takes": {line["role"]: takes[line["role"]] for line in lines},
    })
    return {"synthesized": [line["role"] for line in todo],
            "reused": [line["role"] for line in lines if line["role"] not in {item["role"] for item in todo}],
            "speed": speed,
            "durations": durations}


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """三个脚本共用的引擎与语速参数：review_lines.py 也用这一份。"""
    parser.add_argument("--speed", type=float, default=DEFAULT_SPEED,
                        help=f"语速，大于 1 更快（保持音高与共振峰）；默认 {DEFAULT_SPEED}，用户不提就不改")
    parser.add_argument("--device", choices=["auto", "cpu", "cuda"], default="auto", help="合成用 GPU 还是 CPU")
    parser.add_argument("--keep-silence", action="store_true", help="保留每句首尾的静音（默认裁掉，各留 40 ms）")
    parser.add_argument("--python", help=f"IndexTTS2 venv 的 Python；缺省取环境变量 {PYTHON_ENV}")
    parser.add_argument("--repo", help=f"IndexTTS2 引擎仓的根目录（含 checkpoints/）；缺省取环境变量 {REPO_ENV}")
    parser.add_argument("--voice-ref", help=f"固定的音色参考文件；缺省取环境变量 {VOICE_ENV}。参考音 wav/ref.wav 已在时不需要")
    parser.add_argument("--ffmpeg", help="ffmpeg 可执行文件；缺省从 PATH 找")


def synthesize_script(script_path: str | Path, out_dir: str | Path, **options: Any) -> dict[str, Any]:
    """口播稿 → 合成：先对 script 契约，再逐句合成。"""
    script = nc.read_json(script_path, "口播稿")
    if not isinstance(script, dict):
        raise nc.NarrationError(f"口播稿 {script_path} 必须是一个 JSON 对象")
    errors = nc.schema_errors(nc.load_validator(SCRIPT_SCHEMA), script)
    if errors:
        raise nc.NarrationError(f"口播稿 {script_path} 不符合 script 契约：\n  - " + "\n  - ".join(errors))
    return synthesize(script["cues"], out_dir, **options)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tts.py", description="用 IndexTTS2 以全系列固定的音色逐句合成口播。")
    parser.add_argument("script", help="口播稿 script.json（书源口播·上的产物）")
    parser.add_argument("--out-dir", required=True, help="口播目录，一般是项目里的 narration/：写 wav/ 下的音频与合成记录")
    add_arguments(parser)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    try:
        summary = synthesize_script(
            args.script, args.out_dir, speed=args.speed, keep_silence=args.keep_silence, device=args.device,
            runtime=Runtime(args.python, args.repo, args.voice_ref, args.ffmpeg))
        made, reused = len(summary["synthesized"]), len(summary["reused"])
        print(f"wav/ 下 {made + reused} 句交付音频（本次合成 {made}、复用 {reused}；语速 {args.speed:g}）→ {args.out_dir}")
        for role, seconds in summary["durations"].items():
            print(f"  {role} {seconds:.2f} s")
        return 0
    except nc.NarrationError as error:
        print(f"错误：{error}", file=sys.stderr)
        return error.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
