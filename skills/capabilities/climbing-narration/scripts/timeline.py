# -*- coding: utf-8 -*-
"""timeline.py — 把口播稿与逐句交付音频的实测时长排成口播时间轴 narration_timed.json，并拼出整段预览。

  python scripts/timeline.py <script.json> --out-dir <项目>/narration

先跑 tts.py 合成（wav/cue_<role>.wav 与合成记录 wav/takes.json），再跑这一步。它只做四件事：
  1. 对契约：口播稿必须符合 script 契约；合成记录里每句的文本指纹必须与口播稿一致；
  2. 实测：用标准库 wave 量每一句交付音频的真实秒数，不估时；
  3. 排布：首句 0.30 s 起始，句间 0.45 s，按口播顺序互不重叠；
  4. 预览：把各句按起点拼成 narration_preview.wav（单声道 16 位 PCM），写完再量一遍总时长，
     必须等于最后一句的 end；最后用 narration_timed 契约校验。任何一步不过都不落盘。
退出码：0 成功；2 口播稿或 WAV 不合规；3 缺交付音频或文案改过没重新合成（先跑 tts.py）。
只用标准库与 jsonschema。字段与布局见 references/tts.md。
"""
from __future__ import annotations

import argparse
import sys
import wave
from pathlib import Path
from typing import Any

import narration_common as nc

SCRIPT_SCHEMA = "script.schema.json"
TIMED_SCHEMA = "narration_timed.schema.json"
TIMED_CONTRACT = "climbing_narration_timed_v1"
TIMED_FILE = "narration_timed.json"
PREVIEW_FILE = "narration_preview.wav"

LEAD_S = 0.30     # 首句前的留白
GAP_S = 0.45      # 句间间隔


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="timeline.py", description="把口播稿与逐句交付音频的实测时长排成口播时间轴与预览。")
    parser.add_argument("script", help="口播稿 script.json（书源口播·上的产物）")
    parser.add_argument("--out-dir", required=True,
                        help="口播目录，一般是项目里的 narration/：读 wav/，写 narration_timed.json 与预览")
    return parser


def lay_out(cues: list[dict[str, Any]], lead: float = LEAD_S, gap: float = GAP_S) -> list[dict[str, Any]]:
    """每条 cue 已带实测 dur；按口播顺序排 start/end：首句 lead 起始，句间 gap。"""
    cursor = lead
    timed: list[dict[str, Any]] = []
    for cue in cues:
        entry = dict(cue)
        entry["start"] = round(cursor, 6)
        entry["end"] = round(entry["start"] + cue["dur"], 6)
        timed.append(entry)
        cursor = entry["end"] + gap
    return timed


def read_takes(out_dir: Path) -> dict[str, Any]:
    """读合成记录；没有它就不知道交付音频是不是现在这句文案的。"""
    path = nc.takes_path(out_dir)
    if not path.is_file():
        raise nc.NarrationError(
            f"没有合成记录 {path}：先跑 python scripts/tts.py <script.json> --out-dir {out_dir}", nc.EXIT_NOT_READY)
    try:
        record = nc.read_json(path, "合成记录")
    except nc.NarrationError as error:
        raise nc.NarrationError(f"{error}；删掉它重跑 tts.py", nc.EXIT_NOT_READY) from error
    if not isinstance(record, dict) or record.get("schema") != nc.TAKES_SCHEMA:
        raise nc.NarrationError(
            f"合成记录 {path} 不认识（schema 应为 {nc.TAKES_SCHEMA}）：删掉它重跑 tts.py", nc.EXIT_NOT_READY)
    speed, trim = record.get("speed"), record.get("trim")
    if (isinstance(speed, bool) or not isinstance(speed, (int, float)) or not 0.5 <= speed <= 2.0
            or not isinstance(trim, bool)):
        raise nc.NarrationError(
            f"合成记录 {path} 不合规（speed 应是 0.5–2.0 的数，trim 应是真或假）：删掉它重跑 tts.py")
    return record


def measure_cues(out_dir: Path, script: dict[str, Any], takes: dict[str, Any]) -> list[dict[str, Any]]:
    """逐句核对合成记录并实测交付音频的时长，返回带 dur 的 cue 列表。"""
    fingerprints = takes.get("takes")
    if not isinstance(fingerprints, dict):
        raise nc.NarrationError(f"合成记录里没有 takes：删掉 {nc.takes_path(out_dir)} 重跑 tts.py", nc.EXIT_NOT_READY)
    cues: list[dict[str, Any]] = []
    seen: set[str] = set()
    for cue in script["cues"]:
        role = nc.require_safe_role(cue["role"])
        if role in seen:
            raise nc.NarrationError(f"口播稿里 role「{role}」重复：每句一个角色，交付音频按它命名。")
        seen.add(role)
        if fingerprints.get(role) != nc.text_id(cue["text"]):
            raise nc.NarrationError(
                f"「{role}」的交付音频不是现在这句文案合成的（或没合成过）："
                f"先重跑 tts.py，再排时间轴", nc.EXIT_NOT_READY)
        path = nc.cue_wav(out_dir, role)
        if not path.is_file():
            raise nc.NarrationError(f"缺「{role}」的交付音频 {path}：先跑 tts.py", nc.EXIT_NOT_READY)
        rate, _channels, _width, frames = nc.wav_shape(path)
        if rate <= 0 or frames <= 0:
            raise nc.NarrationError(f"「{role}」的交付音频没有声音（{path}，{frames} 帧）：重新合成这一句")
        entry = {"role": role, "text": cue["text"], "wav": f"{nc.WAV_DIR_NAME}/{path.name}", "dur": round(frames / rate, 6)}
        for field in nc.CAMERA_FIELDS:
            if field in cue:
                entry[field] = cue[field]
        cues.append(entry)
    return cues


def write_preview(timed: list[dict[str, Any]], out_dir: Path) -> Path:
    """把各句按起点铺开、空处补静音，拼成整段预览并写成临时 WAV；返回这个临时文件。

    各句必须是同一采样率的单声道 16 位 PCM。总帧数取最后一句 end 对应的帧数，不多不少。
    """
    if not timed:
        raise nc.NarrationError("没有可拼的句子")
    pieces: list[bytes] = []
    rate = 0
    cursor = 0
    for cue in timed:
        cue_rate, frames = nc.pcm16_mono(out_dir / cue["wav"])
        if rate and cue_rate != rate:
            raise nc.NarrationError(f"「{cue['role']}」的采样率是 {cue_rate}，与前面的 {rate} 不一致：交付音频要重新合成")
        rate = cue_rate
        start = round(cue["start"] * rate)
        if start < cursor:
            raise nc.NarrationError(f"「{cue['role']}」与上一句重叠了（这是脚本的错，请报给维护者）", nc.EXIT_INTERNAL)
        pieces.append(b"\x00\x00" * (start - cursor))
        pieces.append(frames)
        cursor = start + len(frames) // 2
    total = round(timed[-1]["end"] * rate)
    joined = b"".join(pieces)
    joined = joined[:total * 2].ljust(total * 2, b"\x00")
    target = out_dir / PREVIEW_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.stem + ".tmp.wav")
    with wave.open(str(temporary), "wb") as preview:
        preview.setnchannels(1)
        preview.setsampwidth(2)
        preview.setframerate(rate)
        preview.writeframes(joined)
    return temporary


def finish(out_dir: Path, document: dict[str, Any]) -> dict[str, Any]:
    """排布 → 拼预览并实测核对 → 对契约 → 落盘；返回最终的口播时间轴。"""
    out_dir = Path(out_dir)
    document["cues"] = lay_out(document["cues"])
    document["total"] = document["cues"][-1]["end"]
    temporary = write_preview(document["cues"], out_dir)
    measured_rate, _channels, _width, measured = nc.wav_shape(temporary)
    expected = round(document["total"] * measured_rate)
    if abs(measured - expected) > 1:
        temporary.unlink(missing_ok=True)
        raise nc.NarrationError(
            f"预览时长对不上：时间轴说 {document['total']:.3f} s，预览实测 {measured / measured_rate:.3f} s"
            "（这是脚本的错，请报给维护者）", nc.EXIT_INTERNAL)
    errors = nc.schema_errors(nc.load_validator(TIMED_SCHEMA), document)
    if errors:
        temporary.unlink(missing_ok=True)
        raise nc.NarrationError(
            "排出的口播时间轴不符合 narration_timed 契约（这是脚本的错，请报给维护者）：\n  - "
            + "\n  - ".join(errors), nc.EXIT_INTERNAL)
    temporary.replace(out_dir / PREVIEW_FILE)
    nc.write_json_atomic(out_dir / TIMED_FILE, document)
    return document


def time_script(script_path: str | Path, out_dir: str | Path) -> dict[str, Any]:
    """口播稿 + 实测时长 → kind = principle 的口播时间轴。"""
    out_dir = Path(out_dir)
    script = nc.read_json(script_path, "口播稿")
    if not isinstance(script, dict):
        raise nc.NarrationError(f"口播稿 {script_path} 必须是一个 JSON 对象")
    errors = nc.schema_errors(nc.load_validator(SCRIPT_SCHEMA), script)
    if errors:
        raise nc.NarrationError(f"口播稿 {script_path} 不符合 script 契约：\n  - " + "\n  - ".join(errors))
    takes = read_takes(out_dir)
    document = {
        "schema": TIMED_CONTRACT,
        "kind": "principle",
        "principle_id": script["principle_id"],
        "citation": script["citation"],
        "speed": takes["speed"],
        "cues": measure_cues(out_dir, script, takes),
    }
    return finish(out_dir, document)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    try:
        timed = time_script(args.script, args.out_dir)
        measured = nc.wav_seconds(Path(args.out_dir) / PREVIEW_FILE)
        print(f"{TIMED_FILE} 与 {PREVIEW_FILE} → {args.out_dir}（{len(timed['cues'])} 句，"
              f"共 {timed['total']:.2f} s；语速 {timed['speed']:g}；预览实测 {measured:.3f} s）")
        return 0
    except nc.NarrationError as error:
        print(f"错误：{error}", file=sys.stderr)
        return error.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
