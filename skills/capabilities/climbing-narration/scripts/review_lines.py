# -*- coding: utf-8 -*-
"""review_lines.py — 教练点评口播：点评草稿 → 固定口播结构的逐句点评 → WAV 与时间轴。

  python scripts/review_lines.py <review.draft.json> --out-dir <项目>/narration/review_<crux_id> \
      [--python …] [--repo …] [--voice-ref …]

点评不走原理口播那套顺序，但口播结构是固定的（用户 2026-11-26：不能只说「三点」，要分得清哪个对哪个错）：
  r0  开场，报个数：做得好的有 N 点，可以改进的有 M 点，我分开说
  gN  做得比较好的是<要点>：<好在哪>
  fN  第 N 个可以改进的，是<要点>：你现在<现状>，正确的做法是<改正>
  r9  练习（草稿里写了才有）
结构句只在这个脚本里有一份，草稿只写内容；要改的每一条都先说现在错在哪、再说正确的怎么做。
流程：校验草稿 → 落盘 review.json（每条带 role）→ 用 tts.py 合成 → 用 timeline.py 排时间轴
（kind = review，同一份 narration_timed 契约）并拼预览。
退出码同 tts.py：0 成功；2 草稿不合规；3 依赖不在或引擎失败。字段见 references/tts.md。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import narration_common as nc
import timeline
import tts

REVIEW_FILE = "review.json"
MAX_POINTS = 3
FIELDS = {"good": ("point", "detail"), "improve": ("point", "now", "correct")}
LIMITS = {"point": 20, "detail": 60, "now": 60, "correct": 60, "drill": 120}
COUNTS = {1: "一", 2: "两", 3: "三"}        # 报个数：「可以改进的有两点」
ORDINALS = {1: "一", 2: "二", 3: "三"}      # 数次序：「第二个可以改进的」
TRAILING = "。！？；：，、,.!?;: \t"


def _phrase(value: Any, field: str, where: str) -> str:
    """一段要念的短句：非空单行、不超上限；去掉首尾空白与句末标点，句号由结构句统一加。"""
    if not isinstance(value, str) or not value.strip():
        raise nc.NarrationError(f"{where} 的 {field} 必须是非空文本")
    if "\n" in value or "\r" in value:
        raise nc.NarrationError(f"{where} 的 {field} 必须是单行文本")
    text = value.strip().rstrip(TRAILING)
    if not text:
        raise nc.NarrationError(f"{where} 的 {field} 必须是非空文本")
    if len(text) > LIMITS[field]:
        raise nc.NarrationError(f"{where} 的 {field} 最多 {LIMITS[field]} 字，收到 {len(text)} 字：「{text[:24]}…」")
    return text


def _points(draft: dict[str, Any], key: str, prefix: str) -> list[dict[str, str]]:
    """一组点评要点：1–3 条，每条只许自己的字段；给每条配上它将来的 role。"""
    items = draft.get(key)
    if not isinstance(items, list) or not items:
        raise nc.NarrationError(f"点评草稿的 {key} 至少要有一条")
    if len(items) > MAX_POINTS:
        raise nc.NarrationError(f"点评草稿的 {key} 最多 {MAX_POINTS} 条，收到 {len(items)} 条")
    letter = prefix[0]
    result: list[dict[str, str]] = []
    for index, item in enumerate(items):
        where = f"{key}[{index}]"
        if not isinstance(item, dict):
            raise nc.NarrationError(f"点评草稿的 {where} 必须是对象")
        extra = sorted(set(item) - set(FIELDS[key]))
        if extra:
            raise nc.NarrationError(f"点评草稿的 {where} 里多余的字段：{'、'.join(extra)}")
        missing = [field for field in FIELDS[key] if field not in item]
        if missing:
            raise nc.NarrationError(f"点评草稿的 {where} 缺字段：{'、'.join(missing)}")
        entry = {"role": f"{letter}{index + 1}"}
        for field in FIELDS[key]:
            entry[field] = _phrase(item[field], field, where)
        result.append(entry)
    return result


def build_review(draft: Any) -> dict[str, Any]:
    """校验点评草稿并整理成 review：每条要点带上它的 role，文案去掉句末标点。"""
    if not isinstance(draft, dict):
        raise nc.NarrationError("点评草稿必须是一个 JSON 对象")
    extra = sorted(set(draft) - {"good", "improve", "drill"})
    if extra:
        raise nc.NarrationError(f"点评草稿多余的字段：{'、'.join(extra)}")
    review: dict[str, Any] = {"good": _points(draft, "good", "g"), "improve": _points(draft, "improve", "f")}
    if draft.get("drill") is not None:
        review["drill"] = _phrase(draft["drill"], "drill", "点评草稿")
    return review


def review_lines(review: dict[str, Any]) -> list[dict[str, str]]:
    """按固定口播结构把 review 念成一句一句：开场 → 做得好的 → 可以改进的 → 练习。"""
    good, improve = review["good"], review["improve"]
    lines = [{"role": "r0", "text": (f"做得好的有{COUNTS[len(good)]}点，"
                                     f"可以改进的有{COUNTS[len(improve)]}点，我分开说。")}]
    lines += [{"role": item["role"], "text": f"做得比较好的是{item['point']}：{item['detail']}。"} for item in good]
    lines += [{"role": item["role"],
               "text": (f"第{ORDINALS[number]}个可以改进的，是{item['point']}："
                        f"你现在{item['now']}，正确的做法是{item['correct']}。")}
              for number, item in enumerate(improve, 1)]
    if review.get("drill"):
        lines.append({"role": "r9", "text": f"{review['drill']}。"})
    return lines


def time_review(review: dict[str, Any], out_dir: str | Path, **options: Any) -> dict[str, Any]:
    """合成逐句点评并排时间轴：复用 tts.py 的合成与 timeline.py 的排布，kind = review。"""
    out_dir = Path(out_dir)
    lines = review_lines(review)
    summary = tts.synthesize(lines, out_dir, **options)
    document = {
        "schema": timeline.TIMED_CONTRACT,
        "kind": "review",
        "speed": summary["speed"],
        "cues": [{"role": line["role"], "text": line["text"],
                  "wav": f"{nc.WAV_DIR_NAME}/cue_{line['role']}.wav", "dur": summary["durations"][line["role"]]}
                 for line in lines],
    }
    timed = timeline.finish(out_dir, document)
    return {"synthesized": summary["synthesized"], "reused": summary["reused"],
            "total": timed["total"], "timed": timed}


def produce_review(draft_path: str | Path, out_dir: str | Path, **options: Any) -> dict[str, Any]:
    """命令行的一整趟：读草稿 → 落盘 review.json → 合成 → 时间轴与预览。"""
    review = build_review(nc.read_json(draft_path, "点评草稿"))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    nc.write_json_atomic(out_dir / REVIEW_FILE, review)
    return time_review(review, out_dir, **options)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="review_lines.py", description="把教练点评草稿合成逐句点评口播，并排出时间轴与预览。")
    parser.add_argument("draft", help="点评草稿：good（做得好：point / detail）、improve（可改进：point / now / correct）、drill（练习，可省）")
    parser.add_argument("--out-dir", required=True, help="点评目录，一般是项目里的 narration/review_<crux_id>/")
    tts.add_arguments(parser)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    try:
        summary = produce_review(
            args.draft, args.out_dir, speed=args.speed, keep_silence=args.keep_silence, device=args.device,
            runtime=tts.Runtime(args.python, args.repo, args.voice_ref, args.ffmpeg))
        made, reused = len(summary["synthesized"]), len(summary["reused"])
        print(f"{REVIEW_FILE}、{made + reused} 句点评口播与时间轴 → {args.out_dir}"
              f"（本次合成 {made}、复用 {reused}；语速 {args.speed:g}；共 {summary['total']:.2f} s）")
        return 0
    except nc.NarrationError as error:
        print(f"错误：{error}", file=sys.stderr)
        return error.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
