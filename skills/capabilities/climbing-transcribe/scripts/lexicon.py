#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lexicon.py：攀岩词典 DICT.md + 项目 fixes.json → glossary.txt + corrections.json + sections.json。

把攀岩词典的热词节与纠错映射节、连同项目 fixes 文件，转成转写引擎
（whisperx-subtitles）认得的两个文件：

  glossary.txt     一行、顿号分隔的热词。引擎把文件开头原样当 whisper 的提示词，
                   一行一个词的清单会让 whisper 输出乱码，所以不能那样写
  corrections.json 扁平的 {错写: 正写}（引擎文本层的词典轨 + LLM 白名单）

再加一份引擎不读、只给 highlight.py 的：

  sections.json    {词: 分节}，词序与 glossary.txt 一致。分节是「术语」（口播高频术语）、
                   「专名」（线路 / 人名）或「项目」（项目 fixes.json 的热词，词典管不到它属于
                   哪一节）。术语高亮按它给每个命中标 section，合集的术语药丸只取「术语」。

用法：
  python lexicon.py --dict DICT.md [--fixes subs/fixes.json] --outdir subs/lexicon
  --dict 省略时取环境变量 CLIMBING_WORKSPACE 目录下的 DICT.md。

格式规则见 references/dict-format.md。只用标准库。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

SEPARATORS = re.compile(r"[\s·•，,、;；|]+")          # 引擎的切词符 + 词典的「·」
ANNOTATION = re.compile(r"[（(][^（）()]*[）)]")       # 词条后的括注
MIN_TERM_CHARS = 2
PROMPT_CHARS = 300        # 引擎 wxasr.PROMPT_MAX_CHARS：initial_prompt 只取 glossary 开头这么多个字
ENVELOPE_KEYS = ("glossary", "corrections")          # fixes.json 信封写法认的两个键
# 词典两节在 sections.json 里的分节名；项目 fixes.json 的热词是第三种——词典管不到它属于哪一节
SECTION_OF = {"terms": "术语", "names": "专名"}
PROJECT_SECTION = "项目"
SECTIONS_FILE = "sections.json"
FULLWIDTH = {ord(full): ord(ascii) for full, ascii in zip(
    "０１２３４５６７８９ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺ"
    "ａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ",
    "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")}


class LexiconError(Exception):
    """词典或 fixes 文件读不出、格式不对。"""


def split_terms(text: str) -> list[str]:
    """一行热词 → 词条：去括注，按切词符分开，丢掉单字与纯数字。"""
    tokens = []
    for token in SEPARATORS.split(ANNOTATION.sub("", text)):
        token = token.strip()
        if len(token) >= MIN_TERM_CHARS and not token.isdigit():
            tokens.append(token)
    return tokens


def kind_of(heading: str) -> str | None:
    """节标题 → terms / names / corrections / None（不认识的节）。

    标题名沿用旧解析器的写法：带「术语」的是口播高频术语，带「人名」的是线路/人名，
    带「纠错」的是纠错映射。"""
    if "纠错" in heading:
        return "corrections"
    if "术语" in heading:
        return "terms"
    if "人名" in heading:
        return "names"
    return None


def parse_dict(text: str) -> dict:
    """DICT.md 正文 → {"glossary": [...], "sections": {...}, "corrections": {...}, "notices": [...]}。

    口播高频术语在前、线路/人名在后：引擎的 initial_prompt 只取前 300 字，
    节内顺序就是提示词里的优先级。sections 按归一写法记每个词来自哪一节；两节都写了的词
    按口播高频术语算，不管文件里哪一节在前。不认识的节只记一条提示。"""
    sections = {"terms": [], "names": []}
    section_of = {"terms": {}, "names": {}}
    corrections: dict[str, str] = {}
    first_seen: dict[str, int] = {}
    notices: list[str] = []
    kind = None
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("#"):
            kind = None
            if stripped.startswith("##"):
                heading = stripped.lstrip("#").strip()
                kind = kind_of(heading)
                if kind is None:
                    notices.append(section_notice(heading, number))
            continue
        if not stripped:
            continue
        if kind in sections:
            for term in split_terms(stripped):
                sections[kind].append(term)
                section_of[kind].setdefault(norm(term), SECTION_OF[kind])
        elif kind == "corrections":
            add_correction(corrections, first_seen, stripped, number)
    return {"glossary": sections["terms"] + sections["names"],
            # 口播高频术语盖过线路 / 人名：同一个词两节都写了，它是术语
            "section_of": {**section_of["names"], **section_of["terms"]},
            "corrections": corrections, "notices": notices}


def section_notice(heading: str, number: int) -> str:
    """不认识的节的提示语。"""
    if "initial-prompt" in heading:
        return (f"DICT.md 第 {number} 行「{heading}」节已废弃，不会被用到"
                "（引擎没有独立的提示词通道；视频专属的词写进项目 fixes.json 的 glossary）")
    return f"DICT.md 第 {number} 行的「{heading}」节不认识，已跳过"


def add_correction(corrections: dict[str, str], first_seen: dict[str, int],
                   line: str, number: int) -> None:
    """把「错 => 对」一行并入映射；同一错听只能有一个规范词。"""
    wrong, arrow, right = line.partition("=>")
    if not arrow:
        raise LexiconError(f"DICT.md 第 {number} 行在纠错映射里却没有「=>」：{line}")
    wrong, right = wrong.strip(), right.strip()
    if not wrong or not right:
        raise LexiconError(f"DICT.md 第 {number} 行纠错映射两边都不能为空：{line}")
    if wrong == right:
        raise LexiconError(
            f"DICT.md 第 {number} 行「{wrong} => {right}」左右相同，不是纠错；"
            "要让它被认出来，写进热词节")
    if wrong in corrections and corrections[wrong] != right:
        raise LexiconError(
            f"DICT.md 第 {number} 行「{wrong} => {right}」与第 {first_seen[wrong]} 行的"
            f"「{wrong} => {corrections[wrong]}」冲突，同一个错听只能有一个规范词")
    first_seen.setdefault(wrong, number)
    corrections[wrong] = right


def build(dict_path, fixes_paths=()) -> dict:
    """词典 + fixes → {"glossary": [...], "sections": {...}, "corrections": {...}, "notices": [...]}。

    glossary：项目热词在前、词典热词在后（项目专属词最该进提示词），按归一写法去重；
    sections：glossary 里的词 → 分节，词序与 glossary 一致。词典里有的词按词典的节算，
    只有项目才有的词是「项目」；corrections：先词典后项目，同键以项目为准。"""
    dict_path = Path(dict_path)
    try:
        built = parse_dict(dict_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise LexiconError(f"攀岩词典读不出来：{dict_path}（{error}）") from error
    if not built["glossary"] and not built["corrections"]:
        raise LexiconError(
            f"{dict_path} 里没有可识别的节：要有「## 口播高频术语」「## 线路 / 人名」"
            "或「## 纠错映射」之一")
    section_of = built.pop("section_of")
    for path in fixes_paths or ():
        fixes = load_fixes(path)
        built["glossary"] = fixes["glossary"] + built["glossary"]
        built["corrections"].update(fixes["corrections"])
        for term in fixes["glossary"]:
            section_of.setdefault(norm(term), PROJECT_SECTION)
    built["glossary"] = dedupe(built["glossary"])
    built["sections"] = {term: section_of[norm(term)] for term in built["glossary"]}
    built["notices"] += conflicts_with_hot_words(built["glossary"], built["corrections"])
    return built


def conflicts_with_hot_words(glossary, corrections) -> list[str]:
    """错听落在某个热词里面（或恰好就是它）：引擎按词做子串替换，说到那个词就会被改写。"""
    found = []
    for wrong, right in corrections.items():
        for term in glossary:
            if wrong in term:
                found.append(
                    f"纠错「{wrong} => {right}」的错听是热词「{term}」的一部分，说到这个词时会被改写；"
                    "两者只留一个，另一个移到项目 fixes.json")
    return found


def load_fixes(path) -> dict:
    """项目 fixes.json → {"glossary": [...], "corrections": {...}}。

    两种写法：直接写 {错: 对}（与纠错映射同格式），或信封
    {"glossary": [项目热词], "corrections": {错: 对}}（两个键都可省）。"""
    path = Path(path)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise LexiconError(f"fixes 文件读不出来：{path}（{error}）") from error
    except ValueError as error:
        raise LexiconError(f"fixes 文件不是合法 JSON：{path}（{error}）") from error
    if not isinstance(doc, dict):
        raise LexiconError(f"fixes 文件顶层要是一个 JSON 对象：{path}")
    if any(key in ENVELOPE_KEYS for key in doc):
        stray = sorted(set(doc) - set(ENVELOPE_KEYS))
        if stray:
            raise LexiconError(
                f"fixes 文件只认 {ENVELOPE_KEYS} 两个键（或直接写 {{错: 对}}），"
                f"{path} 多出：{stray}")
        glossary, corrections = doc.get("glossary", []), doc.get("corrections", {})
        if not isinstance(glossary, list) or not all(isinstance(t, str) for t in glossary):
            raise LexiconError(f"fixes 文件的 glossary 要是字符串数组：{path}")
    else:
        glossary, corrections = [], doc
    if not isinstance(corrections, dict):
        raise LexiconError(f"fixes 文件的 corrections 要是 {{错: 对}} 对象：{path}")
    for wrong, right in corrections.items():
        if not (isinstance(wrong, str) and wrong.strip()) or not (
                isinstance(right, str) and right.strip()):
            raise LexiconError(f"fixes 文件里的纠错两边都要是非空字符串：{path}「{wrong!r}: {right!r}」")
    return {"glossary": split_terms(" ".join(glossary)),
            "corrections": {w.strip(): r.strip() for w, r in corrections.items()}}


def dedupe(terms) -> list[str]:
    """按归一写法去重，保留第一次出现的写法。"""
    seen, kept = set(), []
    for term in terms:
        key = norm(term)
        if key and key not in seen:
            seen.add(key)
            kept.append(term)
    return kept


def norm(text: str) -> str:
    """归一写法：全角转半角、不分大小写。"""
    return text.translate(FULLWIDTH).casefold()


def terms_in_prompt(terms, limit: int = PROMPT_CHARS) -> tuple[int, int]:
    """(前 limit 字里有几个完整的热词, 热词总数)。引擎只拿 glossary 开头当 initial_prompt。"""
    offset, complete = 0, 0
    for term in terms:
        offset += len(term) + (1 if complete else 0)   # 词，以及它与前一个词之间的顿号
        if offset > limit:
            break
        complete += 1
    return complete, len(terms)


def write(outdir, built: dict) -> tuple[Path, Path, Path]:
    """写出 glossary.txt（一行、顿号分隔）、corrections.json（扁平映射）与 sections.json
    （{词: 分节}），返回三个路径。"""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    glossary = outdir / "glossary.txt"
    glossary.write_text("、".join(built["glossary"]) + "\n", encoding="utf-8", newline="\n")
    corrections = outdir / "corrections.json"
    corrections.write_text(
        json.dumps(built["corrections"], ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8", newline="\n")
    sections = outdir / SECTIONS_FILE
    sections.write_text(
        json.dumps(built["sections"], ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8", newline="\n")
    return glossary, corrections, sections


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(
        description="攀岩词典 DICT.md + 项目 fixes.json → glossary.txt + corrections.json")
    parser.add_argument("--dict", dest="dict_path", default="",
                        help="攀岩词典 DICT.md（省略时取 CLIMBING_WORKSPACE 目录下的 DICT.md）")
    parser.add_argument("--fixes", action="append", default=[],
                        help="项目 fixes.json（可重复）")
    parser.add_argument("--outdir", required=True, help="产物目录，如 subs/lexicon")
    args = parser.parse_args(argv)

    dict_path = args.dict_path
    if not dict_path:
        workspace = os.environ.get("CLIMBING_WORKSPACE", "")
        if not workspace:
            print("FAIL 没给 --dict，环境变量 CLIMBING_WORKSPACE 也没设"
                  "（攀岩词典 DICT.md 在运行工作区根目录）", file=sys.stderr)
            return 1
        dict_path = os.path.join(workspace, "DICT.md")
    try:
        built = build(dict_path, args.fixes)
    except LexiconError as error:
        print(f"FAIL {error}", file=sys.stderr)
        return 1
    for notice in built["notices"]:
        print(f"WARN {notice}", file=sys.stderr)

    glossary, corrections, sections = write(args.outdir, built)
    inside, total = terms_in_prompt(built["glossary"])
    print(f"glossary {total} 词（前 {PROMPT_CHARS} 字进提示词的 {inside} 个）→ {glossary}")
    print(f"corrections {len(built['corrections'])} 条 → {corrections}")
    counted = Counter(built["sections"].values())
    print("sections " + "、".join(f"{name} {counted[name]}" for name in
                                  (*SECTION_OF.values(), PROJECT_SECTION)) + f" → {sections}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
