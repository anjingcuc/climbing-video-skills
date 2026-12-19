#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""recut.py：不重跑 ASR，按审核文本与词级时间重切字幕条。

公共 CLI：
  python recut.py --transcript subs/transcript.json --cues subs/cues.json \
      --audio subs/audio_16k.wav --glossary subs/lexicon/glossary.txt \
      --outdir subs --font <字体文件> --font-px 108 --content-width-px 920 \
      --max-lines 2 --max-dur 7

只读 transcript；--cues 提供经审核的显示文本（可缺省，缺省用账本逐词文本）。输出
cues.json、subtitles.srt、terms.json、recut_report.json。每条最多两行；词组、标点、
真实停顿优先，长静音只有“正词间 gap + 音频静音证据”同时成立才会标记。任何不可拆
项都会在写文件前报出 source cue / token / gid，整批失败，不留下半套新产物。
terms 按新 cue id 重算；glossary 旁边有 lexicon 写的 sections.json 时命中带分节 section。

中文词组沿用 writer 的 jieba.lcut 口径（使用现有依赖，不自动安装）；指定 --font 时用
Pillow 的 ImageFont.getlength 做真实字体测量。
"""
from __future__ import annotations

import argparse
from collections import Counter
from difflib import SequenceMatcher
from functools import lru_cache
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata

import jieba

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import highlight  # noqa: E402

jieba.setLogLevel(logging.ERROR)

REASONS = {"start", "cut_punct", "cut_pause", "cut_long_silence", "cut_overflow"}
TRAILING_PUNCT = set("，。！？；：、,.!?;:…")
STRONG_PUNCT = set("。！？!?；;")
CLAUSE_PUNCT = set("，,、：:")
PHRASE_STARTS = (
    "然后", "接着", "所以", "但是", "不过", "而且", "如果", "就是", "你看",
    "现在", "这边", "这里", "这个", "我们", "大家",
)
PHRASE_ENDS = ("对吧", "吧", "啊", "呢", "了")
URL_RE = r"https?://[^\s<>\"'，。！？；\u4e00-\u9fff]+"
EMAIL_RE = r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"
NUMBER_RE = r"(?<![A-Za-z0-9_])\d+(?:\.\d+)+[A-Za-z]*|(?<![A-Za-z0-9_])\d+[A-Za-z]+|(?<![A-Za-z0-9_])\d+"
ENGLISH_RE = r"[A-Za-z]+(?:[-_][A-Za-z0-9]+)*"
PROTECTED_RE = re.compile("|".join(f"(?:{part})" for part in (URL_RE, EMAIL_RE, NUMBER_RE, ENGLISH_RE)))
DIRECTIONAL_BODY_RE = re.compile(r"[左右][手脚]")  # 避免通用分词在攀岩语境把左脚误成 左｜脚蹬
EPS = 1e-6


class RecutError(Exception):
    """输入、排版或完整性错误；details 可带不可拆项。"""

    def __init__(self, message: str, *, code: int = 1, details: list | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or []


def load_json(path: Path, what: str):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise RecutError(f"{what}读不出来：{path}（{error}）") from error
    except ValueError as error:
        raise RecutError(f"{what}不是合法 JSON：{path}（{error}）") from error


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def clean_number(value: float) -> int | float:
    value = round(float(value), 6)
    return int(value) if value.is_integer() else value


class TextMeasurer:
    """真实字体优先；未指定字体时使用确定性的保守字宽估计。"""

    def __init__(self, font_path: str = "", font_px: int = 108):
        self.font_path = str(Path(font_path).resolve()) if font_path else None
        self.font_px = font_px
        self.font = None
        self.family = None
        if font_path:
            path = Path(font_path)
            if not path.is_file():
                raise RecutError(f"字体文件不存在：{path}")
            try:
                from PIL import ImageFont
                self.font = ImageFont.truetype(str(path), font_px)
                self.family = list(self.font.getname())
            except ImportError as error:
                raise RecutError("指定 --font 做真实测量需要 Pillow（PIL）") from error
            except Exception as error:
                raise RecutError(f"字体无法加载：{path}（{error}）") from error

    @property
    def method(self) -> str:
        return "Pillow ImageFont.getlength" if self.font is not None else "deterministic_character_width_estimate"

    def width(self, text: str) -> float:
        if self.font is not None:
            return float(self.font.getlength(text))
        total = 0.0
        for char in text:
            if char.isspace():
                factor = 0.28
            elif unicodedata.east_asian_width(char) in {"W", "F"}:
                factor = 1.0
            elif char.isascii() and char.isalnum():
                factor = 0.56
            else:
                factor = 0.55
            total += self.font_px * factor
        return total


def validate_ledger(ledger) -> tuple[dict, list[dict]]:
    if not isinstance(ledger, dict) or not isinstance(ledger.get("words"), list):
        raise RecutError("transcript 顶层要是带 words 数组的对象")
    seen = set()
    previous_end = None
    for index, word in enumerate(ledger["words"]):
        if not isinstance(word, dict):
            raise RecutError(f"transcript 第 {index} 个词不是对象")
        missing = [key for key in ("gid", "text", "start", "end") if key not in word]
        if missing:
            raise RecutError(f"transcript 第 {index} 个词缺字段 {missing}")
        gid = word["gid"]
        if not isinstance(gid, int) or isinstance(gid, bool) or gid < 0:
            raise RecutError(f"transcript 第 {index} 个词 gid 非法：{gid!r}")
        if gid in seen:
            raise RecutError(f"transcript 自身有重复 gid {gid}；不能靠重编号伪造修复")
        seen.add(gid)
        if not isinstance(word["text"], str):
            raise RecutError(f"gid {gid} 的 text 不是字符串")
        start, end = word["start"], word["end"]
        if not all(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
                   for value in (start, end)):
            raise RecutError(f"gid {gid} 的 start/end 要是有限数值")
        if start < 0 or end < start:
            raise RecutError(f"gid {gid} 的时间非法：{start}–{end}")
        if previous_end is not None and start < previous_end - 0.002:
            raise RecutError(f"gid {gid} 的起点早于前词终点：{start} < {previous_end}")
        previous_end = end
    kept = [word for word in ledger["words"] if not word.get("dropped")]
    if not kept:
        raise RecutError("transcript 没有可上屏的词")
    return ledger, kept


def validate_old_cues(value) -> list[dict]:
    if value is None:
        return []
    if not isinstance(value, list) or not value:
        raise RecutError("旧 cues 要是非空数组；没有旧字幕时省略 --cues")
    ids = set()
    for index, cue in enumerate(value, 1):
        if not isinstance(cue, dict) or not isinstance(cue.get("text"), str) or not isinstance(cue.get("words"), list):
            raise RecutError(f"旧 cues 第 {index} 条缺 text 或 words")
        cid = cue.get("id", index)
        if cid in ids:
            raise RecutError(f"旧 cues 有重复 id：{cid}")
        ids.add(cid)
        if "\n" in cue["text"] or "\r" in cue["text"]:
            raise RecutError(f"旧 cue {cid} 的 text 含换行；请先保留原文换行信息再重切")
    return value


def word_display(word: dict) -> str:
    text = word.get("mask_text", "") if word.get("masked") else word.get("text", "")
    punct = word.get("punct_after", "")
    return text + (punct if isinstance(punct, str) else "")


def reviewed_sequence(kept: list[dict], old_cues: list[dict]):
    """审核文本优先；同时记下每个字符属于哪条旧 cue，供证据回指。"""
    if not old_cues:
        text = "".join(word_display(word) for word in kept)
        return text, [None] * len(text), []
    pieces, owners, spans = [], [], []
    offset = 0
    for index, cue in enumerate(old_cues, 1):
        cid = cue.get("id", index)
        text = cue["text"]
        pieces.append(text)
        owners.extend([cid] * len(text))
        spans.append({"cue": cue, "id": cid, "offset": offset, "end": offset + len(text)})
        offset += len(text)
    return "".join(pieces), owners, spans


def raw_sequence(kept: list[dict]):
    chars = []
    for word in kept:
        chars.extend((char, word["gid"]) for char in word_display(word))
    return "".join(char for char, _ in chars), chars


def source_ids(owners: list, start: int, end: int) -> list:
    if start == end:
        end = min(len(owners), start + 1)
        start = max(0, start - 1) if start == end else start
    return list(dict.fromkeys(owner for owner in owners[start:end] if owner is not None))


def align_reviewed(kept: list[dict], reviewed: str, owners: list[int | None]):
    """字符级对齐，审核改字不回写账本；插入标点归前词，所有 gid 保持原序。"""
    raw, raw_chars = raw_sequence(kept)
    if not reviewed:
        raise RecutError("审核文本为空，无法生成字幕")
    char_gids: list[int | None] = [None] * len(reviewed)
    operations = []
    matcher = SequenceMatcher(None, raw, reviewed, autojunk=False)
    for tag, a1, a2, b1, b2 in matcher.get_opcodes():
        if tag != "equal":
            gid_span = list(dict.fromkeys(gid for _, gid in raw_chars[a1:a2]))
            operations.append({
                "op": tag,
                "raw": raw[a1:a2],
                "reviewed": reviewed[b1:b2],
                "gids": gid_span,
                "source_cues": source_ids(owners, b1, b2),
            })
        if tag == "equal":
            for offset in range(b2 - b1):
                char_gids[b1 + offset] = raw_chars[a1 + offset][1]
            continue
        if tag in {"replace", "delete"} and a2 > a1 and b2 > b1:
            raw_width, reviewed_width = a2 - a1, b2 - b1
            # SequenceMatcher 会把上一句新标点与下一字改字合并成 replace（如 点→。蹬）。
            # 前导句末标点属于上一句，必须锚定前词，不能显示成下一 cue 的“。蹬”。
            leading = 0
            if a1 > 0:
                while b1 + leading < b2 and reviewed[b1 + leading] in TRAILING_PUNCT:
                    char_gids[b1 + leading] = raw_chars[a1 - 1][1]
                    leading += 1
            for offset in range(leading, reviewed_width):
                relative = offset - leading
                raw_index = a1 + min(raw_width - 1, (relative * raw_width) // max(1, reviewed_width - leading))
                char_gids[b1 + offset] = raw_chars[raw_index][1]
            continue
        if tag == "insert" or (tag == "replace" and a1 == a2):
            if raw_chars:
                anchor = raw_chars[a1 - 1][1] if a1 > 0 else raw_chars[0][1]
                for index in range(b1, b2):
                    char_gids[index] = anchor
    missing = [index for index, gid in enumerate(char_gids) if gid is None]
    if missing:
        raise RecutError(f"审核文本对齐失败：{len(missing)} 个字符没有 gid 锚点")
    return char_gids, operations


def protected_spans(text: str, glossary_text: str = "") -> list[dict]:
    """不可切、不可折行的原子：ASCII 特殊 token、glossary 术语与 jieba 中文词。

    与 jianying_writer.caption_units 一样使用 jieba.lcut；这里先对纯中文连续段分词，
    避免 URL/邮箱的内部字符被中文分词拆开。重叠证据取并集，宁可保护完整词组，
    也不让“这样/后面/然后”等词被 cue 或 line 从中间截断。
    """
    spans = []

    def add(start: int, end: int, kind: str):
        if end > start:
            spans.append({"start": start, "end": end, "text": text[start:end], "kind": kind})

    for match in PROTECTED_RE.finditer(text):
        start, end = match.span()
        # URL 正则为了容纳 query 会吃进句末标点；句末标点仍归前词，不纳入 URL。
        if match.group(0).lower().startswith(("http://", "https://")):
            while end > start and text[end - 1] in ".,;:!?，。！？；：":
                end -= 1
        add(start, end, "ascii")

    for match in DIRECTIONAL_BODY_RE.finditer(text):
        add(match.start(), match.end(), "phrase")

    # 词典中的写法是领域原子，即使 jieba 的通用词典不认识“反提/交叉脚”也不拆。
    for term in sorted(set(highlight.split_terms(glossary_text)), key=lambda value: (-len(value), value)):
        if len(term) > 1:
            for match in re.finditer(re.escape(term), text):
                add(match.start(), match.end(), "glossary")

    for run in re.finditer(r"[\u3400-\u9fff]+", text):
        offset = run.start()
        for token in jieba.lcut(run.group(0)):
            if len(token) > 1:
                add(offset, offset + len(token), "chinese")
            offset += len(token)

    # 同一范围可能同时有 glossary/jieba 证据；相交范围也必须共享同一组 gid。
    merged = []
    for span in sorted(spans, key=lambda item: (item["start"], item["end"], item["text"])):
        if merged and span["start"] < merged[-1]["end"]:
            previous = merged[-1]
            previous["end"] = max(previous["end"], span["end"])
            previous["text"] = text[previous["start"]:previous["end"]]
            previous["kind"] = "+".join(sorted(set(previous["kind"].split("+")) | {span["kind"]}))
        else:
            merged.append(dict(span))
    return merged


def make_units(kept: list[dict], reviewed: str, char_gids: list[int], owners: list, spans: list[dict]):
    """以 gid 为最小所有权；保护 token 跨 gid 时合成一个不可分单元。"""
    chars_by_gid = {word["gid"]: [] for word in kept}
    for index, (char, gid) in enumerate(zip(reviewed, char_gids)):
        protected = any(span["start"] <= index < span["end"] for span in spans)
        chars_by_gid[gid].append({"char": char, "protected": protected, "offset": index})

    join_next = [False] * len(kept)
    index_of = {word["gid"]: index for index, word in enumerate(kept)}
    for span in spans:
        gids = list(dict.fromkeys(char_gids[span["start"]:span["end"]]))
        if len(gids) > 1:
            first, last = index_of[gids[0]], index_of[gids[-1]]
            for index in range(first, last):
                join_next[index] = True
    # 审核文本删去的原词也保留 gid/时间，但不单独形成空字幕单元。
    for index, word in enumerate(kept):
        if not chars_by_gid[word["gid"]]:
            if index > 0:
                join_next[index - 1] = True
            elif len(kept) > 1:
                join_next[index] = True

    units, current = [], []
    for index, word in enumerate(kept):
        current.append(word)
        if not join_next[index]:
            units.append(current)
            current = []
    if current:
        units.append(current)

    result = []
    for words in units:
        output_words = []
        unit_offsets = []
        for word in words:
            entries = chars_by_gid[word["gid"]]
            unit_offsets.extend(entry["offset"] for entry in entries)
            core = list(entries)
            punctuation = []
            while core and not core[-1]["protected"] and core[-1]["char"] in TRAILING_PUNCT:
                punctuation.insert(0, core.pop())
            output_words.append({
                "gid": word["gid"],
                "text": "".join(entry["char"] for entry in core),
                "punct_after": "".join(entry["char"] for entry in punctuation),
                "start": word["start"],
                "end": word["end"],
            })
        text = "".join(word["text"] + word["punct_after"] for word in output_words)
        if not text:
            raise RecutError(f"内部对齐错误：gid {words[0]['gid']} 形成空单元")
        result.append({
            "words": output_words,
            "text": text,
            "start": output_words[0]["start"],
            "end": output_words[-1]["end"],
            "source_cues": source_ids(owners, min(unit_offsets), max(unit_offsets) + 1) if unit_offsets else [],
        })
    return result


def is_phrase_boundary(previous: str, following: str) -> bool:
    return following.startswith(PHRASE_STARTS) or previous.endswith(PHRASE_ENDS)


def detect_silence(audio: str, threshold_db: float, min_duration: float, media_duration: float):
    """ffmpeg silencedetect 只提供证据；失败时不伪造长静音。"""
    result = {"status": "not_provided", "path": None, "threshold_db": threshold_db,
              "min_duration": min_duration, "intervals": [], "warning": None}
    if not audio:
        return result
    path = Path(audio)
    if not path.is_file():
        raise RecutError(f"音频不存在：{path}")
    result["path"] = str(path.resolve())
    executable = shutil.which("ffmpeg")
    if not executable:
        result.update(status="unavailable", warning="找不到 ffmpeg；cut_long_silence 禁用")
        return result
    command = [executable, "-hide_banner", "-nostats", "-i", str(path),
               "-af", f"silencedetect=noise={threshold_db}dB:d={min_duration}", "-f", "null", "-"]
    try:
        completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError as error:
        result.update(status="unavailable", warning=f"ffmpeg 无法启动：{error}；cut_long_silence 禁用")
        return result
    if completed.returncode != 0:
        tail = (completed.stderr or "").strip().splitlines()
        result.update(status="unavailable", warning=f"音频静音检测失败：{tail[-1] if tail else 'ffmpeg error'}")
        return result
    intervals, pending = [], None
    for line in (completed.stderr or "").splitlines():
        start_match = re.search(r"silence_start:\s*([0-9.]+)", line)
        end_match = re.search(r"silence_end:\s*([0-9.]+)\s*\|\s*silence_duration:\s*([0-9.]+)", line)
        if start_match:
            pending = float(start_match.group(1))
        if end_match and pending is not None:
            intervals.append({"start": pending, "end": float(end_match.group(1)),
                              "duration": float(end_match.group(2))})
            pending = None
    if pending is not None and media_duration > pending:
        intervals.append({"start": pending, "end": media_duration,
                          "duration": media_duration - pending})
    result.update(status="ok", intervals=intervals)
    return result


def boundary_information(units: list[dict], index: int, pause: float, long_silence: float, audio: dict):
    """切点前一个单元是 index-1；gap=0 永远不能成为 pause / long_silence 证据。"""
    previous, following = units[index - 1], units[index]
    raw_gap = float(following["start"]) - float(previous["end"])
    gap = max(0.0, raw_gap)
    overlap, matched = 0.0, None
    if gap > 0 and audio["status"] == "ok":
        gap_start, gap_end = previous["end"], following["start"]
        for interval in audio["intervals"]:
            candidate = max(0.0, min(gap_end, interval["end"]) - max(gap_start, interval["start"]))
            if candidate > overlap:
                overlap, matched = candidate, interval
    is_long = bool(gap + EPS >= long_silence and matched is not None
                   and matched["duration"] + EPS >= long_silence
                   and overlap + EPS >= min(long_silence, gap) * 0.5)
    ends_punct = bool(previous["text"]) and previous["text"][-1] in STRONG_PUNCT | CLAUSE_PUNCT
    previous_context = "".join(unit["text"] for unit in units[max(0, index - 3):index])
    following_context = "".join(unit["text"] for unit in units[index:index + 3])
    phrase = is_phrase_boundary(previous_context, following_context)
    if is_long:
        reason, kind, cost = "cut_long_silence", "long_silence", 0.0
    elif ends_punct:
        reason, kind, cost = "cut_punct", "punct", 0.10
    elif gap + EPS >= pause and gap > 0:
        reason, kind, cost = "cut_pause", "pause", 0.35
    elif phrase:
        # 词组是真实边界特征，但没有标点/停顿时 reason 仍诚实记 overflow。
        reason, kind, cost = "cut_overflow", "phrase", 0.75
    else:
        reason, kind, cost = "cut_overflow", "overflow", 5.0
    evidence = {
        "gap_seconds": clean_number(gap),
        "raw_gap_seconds": clean_number(raw_gap),
        "audio_status": audio["status"],
        "matched_silence": matched,
        "silence_overlap_seconds": clean_number(overlap),
        "meets_long_silence": is_long,
        "basis": ("positive word gap + overlapping ffmpeg silencedetect interval" if is_long
                  else "no long-silence claim"),
    }
    return {"reason": reason, "boundary_kind": kind, "cost": cost,
            "phrase_boundary": phrase, "silence_evidence": evidence}


def duration(units: list[dict], segment: tuple[int, int]) -> float:
    start, end = segment
    return float(units[end - 1]["end"]) - float(units[start]["start"])


def build_recut(ledger: dict, old_cues: list[dict] | None = None, *, glossary_text: str = "",
                sections: dict | None = None,
                measurer: TextMeasurer | None = None, content_width: float = 920,
                max_lines: int = 2, max_dur: float = 7.0, min_dur: float = 1.0,
                pause: float = 0.30, long_silence: float = 0.80,
                audio: dict | None = None):
    """纯计算主入口；在所有门禁通过前不写任何文件。sections 是 lexicon 的分节表（见 highlight）。"""
    ledger, kept = validate_ledger(ledger)
    old_cues = validate_old_cues(old_cues)
    if max_lines not in {1, 2}:
        raise RecutError("--max-lines 只能是 1 或 2（2 是硬上限）", code=2)
    if content_width <= 0 or max_dur <= 0 or min_dur < 0 or pause <= 0 or long_silence <= 0:
        raise RecutError("content-width/max-dur/pause/long-silence 要为正数，min-dur 可为 0", code=2)
    measurer = measurer or TextMeasurer()
    audio = audio or detect_silence("", -40.0, long_silence, float(ledger.get("duration", 0)))
    reviewed, owners, source_spans = reviewed_sequence(kept, old_cues)
    char_gids, operations = align_reviewed(kept, reviewed, owners)
    spans = protected_spans(reviewed, glossary_text)
    units = make_units(kept, reviewed, char_gids, owners, spans)

    @lru_cache(maxsize=None)
    def layout(start: int, end: int):
        selected = units[start:end]
        texts = [unit["text"] for unit in selected]
        widths = [measurer.width(text) for text in texts]
        if any(width > content_width + EPS for width in widths):
            return None
        whole = "".join(texts)
        whole_width = sum(widths)
        if whole_width <= content_width + EPS:
            return {"lines": [whole], "line_widths": [clean_number(whole_width)]}
        if max_lines == 1:
            return None
        candidates = []
        for cut in range(1, len(texts)):
            left, right = "".join(texts[:cut]), "".join(texts[cut:])
            left_width, right_width = measurer.width(left), measurer.width(right)
            if left_width > content_width + EPS or right_width > content_width + EPS:
                continue
            left_text, right_text = left, right
            if left_text and left_text[-1] in STRONG_PUNCT | CLAUSE_PUNCT:
                preference = 0.0
            elif is_phrase_boundary(left_text, right_text):
                preference = 0.12
            else:
                preference = 0.25
            score = abs(left_width - right_width) / content_width + preference
            candidates.append((score, cut, left, right, left_width, right_width))
        if not candidates:
            return None
        _, _, left, right, left_width, right_width = min(candidates, key=lambda item: (item[0], item[1]))
        return {"lines": [left, right], "line_widths": [clean_number(left_width), clean_number(right_width)]}

    unsplittable = []
    for index, unit in enumerate(units):
        problems = []
        token_width = measurer.width(unit["text"])
        if token_width > content_width + EPS:
            problems.append(f"保护 token/原子单元宽 {token_width:.1f}px > {content_width:g}px，不能截断")
        if duration(units, (index, index + 1)) > max_dur + EPS:
            problems.append(f"原子单元时长 {duration(units, (index, index + 1)):.3f}s > --max-dur {max_dur:g}s")
        if problems:
            first, last = unit["words"][0], unit["words"][-1]
            unsplittable.append({
                "source_cues": unit["source_cues"],
                "source_cue": unit["source_cues"][0] if unit["source_cues"] else None,
                "token": unit["text"],
                "gid": first["gid"], "gid_end": last["gid"],
                "start": first["start"], "end": last["end"],
                "measured_width_px": clean_number(token_width),
                "reasons": problems,
            })
    if unsplittable:
        item = unsplittable[0]
        raise RecutError(
            f"无法拆条：source cue {item['source_cue']}，gid {item['gid']}–{item['gid_end']}，"
            f"token {item['token']!r}：{'；'.join(item['reasons'])}",
            code=2, details=unsplittable)

    @lru_cache(maxsize=None)
    def boundary(index: int):
        return boundary_information(units, index, pause, long_silence, audio)

    count = len(units)
    # 句末标点是优先切点；很短的下一句仍可由后面的阅读地板安全合并。
    forced_cuts = {index for index in range(1, count)
                   if units[index - 1]["text"] and units[index - 1]["text"][-1] in STRONG_PUNCT}
    best = [math.inf] * (count + 1)
    choice = [None] * count
    best[count] = 0.0
    for start in range(count - 1, -1, -1):
        cut_cost = 0.0 if start == 0 else boundary(start)["cost"]
        for end in range(start + 1, count + 1):
            current_duration = duration(units, (start, end))
            if current_duration > max_dur + EPS:
                break
            if any(start < cut < end for cut in forced_cuts):
                continue
            current_layout = layout(start, end)
            if current_layout is None:
                continue
            short_penalty = max(0.0, min_dur - current_duration) * 0.20
            value = 1.0 + cut_cost + short_penalty + best[end]
            if value < best[start] - EPS:
                best[start] = value
                choice[start] = end
    if choice[0] is None:
        raise RecutError("无法拆条：没有同时满足时长与两行硬上限的分段", code=2,
                         details=[{"source_cue": None, "token": units[0]["text"], "gid": units[0]["words"][0]["gid"]}])
    segments, cursor = [], 0
    while cursor < count:
        end = choice[cursor]
        if end is None:
            raise RecutError(f"无法拆条：gid {units[cursor]['words'][0]['gid']} 之后没有可行分段", code=2)
        segments.append((cursor, end))
        cursor = end

    # 阅读地板只在合并且仍满足所有硬门时执行；长静音边界不为了地板被抹掉。
    merges = []
    changed = True
    while changed:
        changed = False
        for index in range(len(segments) - 1):
            left, right = segments[index], segments[index + 1]
            if min_dur <= 0 or (duration(units, left) + EPS >= min_dur
                                and duration(units, right) + EPS >= min_dur):
                continue
            if boundary(right[0])["reason"] == "cut_long_silence":
                continue
            merged = (left[0], right[1])
            if duration(units, merged) <= max_dur + EPS and layout(*merged) is not None:
                merges.append({"from": [list(left), list(right)], "to": list(merged)})
                segments[index:index + 2] = [merged]
                changed = True
                break

    cues, cue_reports, text_offset = [], [], 0
    for cue_id, segment in enumerate(segments, 1):
        start, end = segment
        selected = units[start:end]
        words = [dict(word) for unit in selected for word in unit["words"]]
        text = "".join(word["text"] + word["punct_after"] for word in words)
        current_layout = layout(start, end)
        if current_layout is None:
            raise RecutError(f"内部错误：输出 cue {cue_id} 超过行数硬上限", code=2)
        reason = "start" if cue_id == 1 else boundary(start)["reason"]
        cue = {
            "id": cue_id,
            "start": words[0]["start"],
            "end": words[-1]["end"],
            "reason": reason,
            "text": text,
            "words": words,
            "lines": current_layout["lines"],
            "line_count": len(current_layout["lines"]),
        }
        cues.append(cue)
        source_list = source_ids(owners, text_offset, text_offset + len(text))
        excerpts = []
        for source in source_spans:
            overlap_start = max(text_offset, source["offset"])
            overlap_end = min(text_offset + len(text), source["end"])
            if overlap_start < overlap_end:
                excerpts.append({"source_cue": source["id"], "text": reviewed[overlap_start:overlap_end]})
        info = None if cue_id == 1 else boundary(start)
        cue_reports.append({
            "id": cue_id,
            "start": cue["start"], "end": cue["end"],
            "duration": clean_number(cue["end"] - cue["start"]),
            "reason": reason,
            "boundary_kind": "start" if info is None else info["boundary_kind"],
            "phrase_boundary": False if info is None else info["phrase_boundary"],
            "line_count": len(current_layout["lines"]),
            "lines": current_layout["lines"],
            "line_widths_px": current_layout["line_widths"],
            "gid": words[0]["gid"], "gid_end": words[-1]["gid"], "word_count": len(words),
            "source_cues": source_list,
            "source_excerpts": excerpts,
            "silence_evidence": ({"gap_seconds": None, "audio_status": audio["status"],
                                  "meets_long_silence": False, "basis": "first cue"}
                                 if info is None else info["silence_evidence"]),
            "text": text,
        })
        text_offset += len(text)

    output_text = "".join(cue["text"] for cue in cues)
    output_gids = [word["gid"] for cue in cues for word in cue["words"]]
    expected_gids = [word["gid"] for word in kept]
    text_ok = output_text == reviewed
    gids_ok = output_gids == expected_gids and len(output_gids) == len(set(output_gids))
    punct_ok = all(cue["text"] == "".join(word["text"] + word["punct_after"] for word in cue["words"])
                   for cue in cues)
    timing_ok = all(cue["start"] == cue["words"][0]["start"] and cue["end"] == cue["words"][-1]["end"]
                    and cue["end"] - cue["start"] <= max_dur + EPS for cue in cues)
    layout_ok = all(len(cue["lines"]) <= max_lines and "".join(cue["lines"]) == cue["text"]
                    and all(measurer.width(line) <= content_width + EPS for line in cue["lines"])
                    for cue in cues)

    protected_records, protected_ok = [], True
    cue_offsets = []
    offset = 0
    for cue in cues:
        cue_offsets.append((cue, offset, offset + len(cue["text"])))
        offset += len(cue["text"])
    for span in spans:
        containing = next(((cue, start, end) for cue, start, end in cue_offsets
                           if start <= span["start"] and span["end"] <= end), None)
        line_number = None
        if containing is not None:
            cue, cue_start, _ = containing
            local_start, local_end = span["start"] - cue_start, span["end"] - cue_start
            line_start = 0
            for index, line in enumerate(cue["lines"], 1):
                line_end = line_start + len(line)
                if line_start <= local_start and local_end <= line_end:
                    line_number = index
                    break
                line_start = line_end
        intact = containing is not None and line_number is not None
        protected_ok = protected_ok and intact
        protected_records.append({
            "text": span["text"], "kind": span["kind"], "offset": span["start"], "end": span["end"],
            "gids": list(dict.fromkeys(char_gids[span["start"]:span["end"]])),
            "cue": containing[0]["id"] if containing else None,
            "line": line_number, "intact": intact,
        })
    if not all((text_ok, gids_ok, punct_ok, timing_ok, layout_ok, protected_ok)):
        raise RecutError("内部完整性门禁未过；未写产物", code=2, details=[{
            "text": text_ok, "gids": gids_ok, "punct_after": punct_ok,
            "timing": timing_ok, "layout": layout_ok, "protected": protected_ok,
        }])

    source_output = {source["id"]: [] for source in source_spans}
    for report in cue_reports:
        for cid in report["source_cues"]:
            source_output.setdefault(cid, []).append(report["id"])
    source_records = []
    for source in source_spans:
        cue = source["cue"]
        unique_words = list({word.get("gid"): word for word in cue["words"] if isinstance(word, dict)}.values())
        raw_text = "".join(word_display(word) for word in unique_words)
        source_records.append({
            "id": source["id"], "start": cue.get("start"), "end": cue.get("end"),
            "reason": cue.get("reason"), "text": cue["text"],
            "raw_words_text": raw_text,
            "text_matches_raw_words": cue["text"] == raw_text,
            "reviewed_text_preserved": True,
            "original_gids": [word.get("gid") for word in cue["words"] if isinstance(word, dict)],
            "output_cues": source_output.get(source["id"], []),
        })

    duplicate_details = []
    if old_cues:
        old_gid_cues = {}
        for source in source_spans:
            for word in source["cue"]["words"]:
                if isinstance(word, dict) and "gid" in word:
                    old_gid_cues.setdefault(word["gid"], []).append(source["id"])
        for gid, cue_ids in sorted(old_gid_cues.items(), key=lambda item: str(item[0])):
            if len(cue_ids) > 1:
                new_cues = [cue["id"] for cue in cues if any(word["gid"] == gid for word in cue["words"])]
                duplicate_details.append({"gid": gid, "old_cues": cue_ids, "new_cues": new_cues,
                                          "resolution": "single ledger gid owner after reviewed-text alignment"})

    terms = highlight.find_hits(ledger, cues, glossary_text, sections)
    reason_counts = Counter(cue["reason"] for cue in cues)
    cut_total = max(0, len(cues) - 1)
    long_count = reason_counts.get("cut_long_silence", 0)
    below_floor = [cue["id"] for cue in cues if cue["end"] - cue["start"] + EPS < min_dur]
    with_section = sum("section" in hit for hit in terms["terms"])
    report = {
        "schema": "climbing_transcribe_recut_report_v1",
        "original_cue_count": len(old_cues),
        "new_cue_count": len(cues),
        "counts": {
            "original_cues": len(old_cues), "new_cues": len(cues),
            "ledger_words": len(ledger["words"]), "kept_words": len(kept),
            "output_words": len(output_gids), "unique_output_gids": len(set(output_gids)),
            "duplicate_input_gid_occurrences": sum(item["old_cues"].__len__() - 1 for item in duplicate_details),
            "unsplittable": 0,
        },
        "parameters": {"font_px": measurer.font_px, "content_width_px": content_width,
                       "max_lines": max_lines, "max_dur_seconds": max_dur,
                       "min_dur_seconds": min_dur, "pause_seconds": pause,
                       "long_silence_seconds": long_silence},
        "font": {"path": measurer.font_path, "family": measurer.family, "method": measurer.method},
        "source_cues": source_records,
        "cues": cue_reports,
        "alignment": {"reviewed_text_is_authoritative": bool(old_cues), "changes": operations},
        "repairs": {"duplicate_gids": duplicate_details, "reading_floor_merges": merges},
        "checks": {
            "layout": {"passed": layout_ok, "pass_rate": 1.0, "max_lines": max_lines,
                       "max_line_count": max(len(cue["lines"]) for cue in cues)},
            "protected_tokens": {"passed": protected_ok, "pass_rate": 1.0,
                                 "total": len(spans), "intact": len(spans),
                                 "segmenter": "jieba.lcut + glossary + Chinese compounds + ASCII atoms",
                                 "jieba_version": getattr(jieba, "__version__", "unknown"),
                                 "chinese_word_count": sum("chinese" in span["kind"] for span in spans),
                                 "tokens": protected_records},
            "text_integrity": {"passed": text_ok and punct_ok, "pass_rate": 1.0,
                               "source_sha256": sha256_text(reviewed), "output_sha256": sha256_text(output_text),
                               "source_characters": len(reviewed), "output_characters": len(output_text)},
            "gid_integrity": {"passed": gids_ok, "pass_rate": 1.0,
                              "expected": len(expected_gids), "output": len(output_gids),
                              "unique": len(set(output_gids)), "order_preserved": True},
            "word_derived_timing": {"passed": timing_ok, "pass_rate": 1.0,
                                    "max_duration_seconds": max_dur},
        },
        "semantic_quality": {"status": "not_automatically_verified", "pass_rate": None,
                             "note": "只保证审核文本逐字、顺序与 gid 证据不变；语义切分质量需人工复核，不宣称 100%。"},
        "silence_quality": {
            "audio_status": audio["status"], "detected_intervals": len(audio["intervals"]),
            "cut_boundaries": cut_total, "cut_long_silence": long_count,
            "long_silence_cut_rate": (long_count / cut_total if cut_total else None),
            "cut_pause": reason_counts.get("cut_pause", 0),
            "zero_gap_long_silence_claims": 0,
            "note": "比率是输出切点中长静音切点的真实占比，不是全部长静音召回率；长静音不是成功必要条件。",
        },
        "reason_counts": dict(sorted(reason_counts.items())),
        "reading_floor": {"min_duration_seconds": min_dur, "merge_count": len(merges),
                          "below_floor_cue_ids": below_floor,
                          "note": "低于地板且不能在不违反两行/时长/长静音边界时合并的条会如实保留并列出。"},
        "unsplittable": [],
        "terms": {"hit_count": len(terms["terms"]), "recomputed_with_highlight": True,
                  "with_section": with_section},
        "outputs": ["cues.json", "subtitles.srt", "terms.json", "recut_report.json"],
    }
    return {"cues": cues, "terms": terms, "report": report,
            "reviewed_text": reviewed, "source_spans": source_spans}


def srt_time(value: float) -> str:
    milliseconds = int(round(float(value) * 1000))
    hours, milliseconds = divmod(milliseconds, 3600000)
    minutes, milliseconds = divmod(milliseconds, 60000)
    seconds, milliseconds = divmod(milliseconds, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{milliseconds:03d}"


def make_srt(cues: list[dict]) -> str:
    blocks = []
    for cue in cues:
        lines = "\n".join(cue["lines"])
        blocks.append(f"{cue['id']}\n{srt_time(cue['start'])} --> {srt_time(cue['end'])}\n{lines}")
    return "\n\n".join(blocks) + "\n"


def json_text(value) -> str:
    return json.dumps(value, ensure_ascii=False, indent=1) + "\n"


def commit_outputs(outdir: Path, payloads: dict[str, str]):
    """同文件系统暂存；任一替换失败则恢复旧文件并撤掉本次已提交文件。"""
    outdir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".recut-", dir=str(outdir.parent)))
    committed, backups = [], {}
    try:
        for name, content in payloads.items():
            (staging / name).write_text(content, encoding="utf-8", newline="\n")
        outdir.mkdir(parents=True, exist_ok=True)
        for name in payloads:
            target = outdir / name
            if target.exists():
                backup = staging / f"{name}.old"
                os.replace(target, backup)
                backups[name] = backup
            os.replace(staging / name, target)
            committed.append(name)
    except Exception:
        for name in reversed(committed):
            try:
                (outdir / name).unlink()
            except OSError:
                pass
        for name, backup in backups.items():
            if backup.exists():
                os.replace(backup, outdir / name)
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def resolve_glossary(explicit: str, transcript_path: Path, ledger: dict):
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise RecutError(f"glossary 不存在：{path}")
        return path
    candidates = []
    declared = ledger.get("inputs", {}).get("glossary", "") if isinstance(ledger.get("inputs"), dict) else ""
    if declared:
        declared_path = Path(declared)
        if declared_path.is_absolute():
            candidates.append(declared_path)
        else:
            candidates.extend((transcript_path.parent.parent / declared_path,
                               transcript_path.parent / declared_path,
                               Path.cwd() / declared_path))
    candidates.append(transcript_path.parent / "lexicon" / "glossary.txt")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="climbing-transcribe producer 重切：审核文本 + 词时间 → 最多两行字幕")
    parser.add_argument("--transcript", required=True, help="词级账本 transcript.json（只读，不重跑 ASR）")
    parser.add_argument("--cues", default="", help="可选旧 cues.json；其 text 是经审核显示证据")
    parser.add_argument("--audio", default="", help="可选音频/媒体；用于真实 silencedetect 长静音证据")
    parser.add_argument("--glossary", default="", help="可选 glossary.txt；缺省按 transcript 声明或旁边 lexicon/ 查找")
    parser.add_argument("--outdir", required=True, help="四件产物输出目录")
    parser.add_argument("--font", default=os.environ.get("CLIMBING_SUBTITLE_FONT", ""),
                        help="可选真实字体文件（如新青年体）；指定后用 Pillow 测量")
    parser.add_argument("--font-px", type=int, default=108, help="字幕字号，默认 108")
    parser.add_argument("--content-width-px", type=float, default=920, help="单行内容宽，默认 920")
    parser.add_argument("--max-lines", type=int, choices=[1, 2], default=2,
                        help="每条最大行数，默认 2；2 是不可突破的硬上限")
    parser.add_argument("--max-dur", type=float, default=7.0, help="每条词派生时长上限秒，默认 7")
    parser.add_argument("--min-dur", type=float, default=1.0, help="阅读地板秒；只在合并后仍过全部门禁时合并，默认 1")
    parser.add_argument("--pause", type=float, default=0.30, help="正词间 gap 达到此秒数才可记 cut_pause，默认 0.30")
    parser.add_argument("--long-silence", type=float, default=0.80,
                        help="正词间 gap 且有重叠音频静音证据才可记 cut_long_silence，默认 0.80")
    parser.add_argument("--silence-db", type=float, default=-40.0, help="ffmpeg silencedetect 噪声门限 dB，默认 -40")
    args = parser.parse_args(argv)
    try:
        if args.font_px <= 0:
            raise RecutError("--font-px 要是正整数", code=2)
        transcript_path = Path(args.transcript)
        if not transcript_path.is_file():
            raise RecutError(f"transcript 不存在：{transcript_path}")
        ledger = load_json(transcript_path, "transcript")
        old_cues = load_json(Path(args.cues), "旧 cues") if args.cues else None
        glossary_path = resolve_glossary(args.glossary, transcript_path, ledger if isinstance(ledger, dict) else {})
        try:
            glossary_text = glossary_path.read_text(encoding="utf-8") if glossary_path else ""
        except (OSError, UnicodeDecodeError) as error:
            raise RecutError(f"glossary 读不出来：{glossary_path}（{error}）") from error
        # 分节表与 glossary 并排（lexicon.py 写的 sections.json）：有就按它给 terms 的命中标 section
        sections_path = (glossary_path.parent / highlight.SECTIONS_FILE
                         if glossary_path and (glossary_path.parent / highlight.SECTIONS_FILE).is_file()
                         else None)
        try:
            sections = highlight.load_sections(glossary_path) if sections_path else None
        except highlight.HighlightError as error:
            raise RecutError(str(error)) from error
        measurer = TextMeasurer(args.font, args.font_px)
        validate_ledger(ledger)
        media_duration = float(ledger.get("duration", 0)) if isinstance(ledger, dict) else 0
        audio = detect_silence(args.audio, args.silence_db, args.long_silence, media_duration)
        result = build_recut(
            ledger, old_cues, glossary_text=glossary_text, sections=sections, measurer=measurer,
            content_width=args.content_width_px, max_lines=args.max_lines,
            max_dur=args.max_dur, min_dur=args.min_dur, pause=args.pause,
            long_silence=args.long_silence, audio=audio,
        )
        report = result["report"]
        report["inputs"] = {
            "transcript": {"path": str(transcript_path.resolve()), "sha256": sha256_file(transcript_path)},
            "cues": ({"path": str(Path(args.cues).resolve()), "sha256": sha256_file(Path(args.cues))}
                     if args.cues else None),
            "audio": audio["path"],
            "glossary": ({"path": str(glossary_path.resolve()), "sha256": sha256_file(glossary_path)}
                         if glossary_path else None),
            "sections": ({"path": str(sections_path.resolve()), "sha256": sha256_file(sections_path)}
                         if sections_path else None),
        }
        if audio.get("warning"):
            report["silence_quality"]["warning"] = audio["warning"]
        if glossary_path is None:
            report["terms"]["warning"] = "未找到 glossary；按现有 highlight 以空词表重算，命中为 0。"
        payloads = {
            "cues.json": json_text(result["cues"]),
            "subtitles.srt": make_srt(result["cues"]),
            "terms.json": json_text(result["terms"]),
            "recut_report.json": json_text(report),
        }
        commit_outputs(Path(args.outdir), payloads)
    except RecutError as error:
        print(f"[climbing-transcribe recut] FAIL {error}", file=sys.stderr)
        for item in error.details[1:]:
            print(f"  无法拆项：{json.dumps(item, ensure_ascii=False)}", file=sys.stderr)
        return error.code
    except (OSError, ValueError) as error:
        print(f"[climbing-transcribe recut] FAIL 写产物或读取参数失败：{error}", file=sys.stderr)
        return 1
    cues = result["cues"]
    silence = result["report"]["silence_quality"]
    print(f"[climbing-transcribe recut] {result['report']['original_cue_count']} → {len(cues)} 条；"
          f"最大 {max(cue['line_count'] for cue in cues)} 行；"
          f"cut_long_silence {silence['cut_long_silence']}/{silence['cut_boundaries']}；"
          f"terms {len(result['terms']['terms'])} → {Path(args.outdir).resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
