#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""highlight.py：账本词 × glossary → terms.json（术语高亮，供 HUD 用）。

对词级账本（transcript.json）里每个没被删掉的词，看它是否包含 glossary 里的热词；相邻的词
拼起来恰好是热词（分词把「交叉脚」切成了「交叉｜脚」）也算。命中一条记一条：热词、所在的词
（gid 与 gid_end，单个词时两者相同）、起止时间、所在的字幕条 id；glossary.txt 旁边有 lexicon.py
写的 sections.json 时，再记这个热词来自词典的哪一节（section：术语 / 专名 / 项目）。

用法：
  python highlight.py --transcript subs/transcript.json --cues subs/cues.json \
      --glossary subs/lexicon/glossary.txt --outdir subs      # 写 subs/terms.json

glossary 的切词与 lexicon.py 完全一致（直接用它的 split_terms），所以这里看到的词
就是转写引擎看到的热词。只用标准库。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True            # 技能目录里不留 __pycache__（套件校验 R7）
sys.path.insert(0, str(Path(__file__).resolve().parent))     # 被别的脚本导入时也找得到同目录
from lexicon import PROJECT_SECTION, SECTION_OF, SECTIONS_FILE, norm, split_terms     # noqa: E402

class HighlightError(Exception):
    """账本、字幕条、glossary 或分节表读不出、形状不对。"""


MAX_SPAN = 4              # 最多几个相邻的词可以拼成一个热词


def find_hits(ledger: dict, cues: list, glossary_text: str, sections: dict | None = None) -> dict:
    """账本词 × glossary → {"n_glossary", "n_kept", "terms": [...]}。

    先看相邻的词拼起来是不是恰好一个热词（分词常把「交叉脚」切成「交叉｜脚」），是就记一条跨词的命中；
    否则看单个词：命中多个热词时取最长的，同一词里不重叠的几处各记一条，按出现先后。
    被删的词不算，也不打断相邻——夹着一个语气词说出来的仍是连着的一句。
    给了分节表（lexicon 的 sections.json，{词: 分节}）时命中带 section；表里没有的词不带，不编一个。"""
    terms = sorted(set(split_terms(glossary_text)), key=lambda term: (-len(term), term))
    spellings = {}
    for term in terms:
        spellings.setdefault(norm(term), term)
    section_of = {norm(term): section for term, section in (sections or {}).items()}

    def hit(term, first, last, cue_of):
        found = {"term": term, "gid": first["gid"], "gid_end": last["gid"],
                 "start": first["start"], "end": last["end"], "cue": cue_of.get(first["gid"])}
        if norm(term) in section_of:
            found["section"] = section_of[norm(term)]
        return found

    cue_of = {}
    for item in cues:
        for word in item.get("words", []):
            cue_of[word["gid"]] = item["id"]
    kept = [word for word in ledger.get("words", []) if not word.get("dropped")]
    cores = [norm(word.get("text", "")) for word in kept]
    hits = []
    index = 0
    while index < len(kept):
        span = longest_spelling(cores, index, spellings)
        if span:
            width, term = span
            first, last = kept[index], kept[index + width - 1]
            hits.append(hit(term, first, last, cue_of))
            index += width
            continue
        hits += single_word_hits(kept[index], cores[index], terms, cue_of, hit)
        index += 1
    return {"n_glossary": len(terms), "n_kept": len(kept), "terms": hits}


def longest_spelling(cores: list, index: int, spellings: dict):
    """从第 index 个词起，相邻的词两两以上相接恰好是个热词时，返回 (词数, 热词)，取词数最多的。"""
    for width in range(min(MAX_SPAN, len(cores) - index), 1, -1):
        joined = "".join(cores[index:index + width])
        if joined in spellings:
            return width, spellings[joined]
    return None


def single_word_hits(word: dict, core: str, terms: list, cue_of: dict, hit) -> list[dict]:
    """一个词里面的命中：热词长者优先，重叠的只留最长的。"""
    found, claimed = [], []
    for term in terms:
        key = norm(term)
        for match in re.finditer(re.escape(key), core):
            if any(start < match.end() and match.start() < end for start, end in claimed):
                continue
            claimed.append((match.start(), match.end()))
            found.append((match.start(), term))
    return [hit(term, word, word, cue_of) for _, term in sorted(found)]


def unsectioned(glossary_text: str, sections: dict | None) -> list[str]:
    """glossary 里在分节表找不到的热词（按 glossary 顺序，取词典里的写法）：多半是 sections.json 旧了。"""
    section_of = {norm(term) for term in (sections or {})}
    seen, missing = set(), []
    for term in split_terms(glossary_text):
        if norm(term) not in section_of and norm(term) not in seen:
            seen.add(norm(term))
            missing.append(term)
    return missing


def load_sections(glossary) -> dict | None:
    """glossary.txt 旁边的 sections.json（lexicon.py 写的 {词: 分节}）：没有返回 None，有却读不了抛错。"""
    path = Path(glossary).parent / SECTIONS_FILE
    if not path.is_file():
        return None
    doc = load_json(path, "分节 sections.json")
    if not isinstance(doc, dict) or not all(
            isinstance(term, str) and isinstance(section, str) for term, section in doc.items()):
        raise HighlightError(f"分节 sections.json 要是 {{词: 分节}} 的对象：{path}"
                             "——重跑 lexicon.py 重出它")
    return doc


def load_inputs(transcript, cues) -> tuple[dict, list]:
    """读并按契约的必填字段检查账本与字幕条，形状不对就报出第几个。"""
    ledger = load_json(transcript, "账本 transcript.json")
    if not isinstance(ledger, dict) or not isinstance(ledger.get("words"), list):
        raise HighlightError(f"账本要是一个带 words 数组的对象：{transcript}")
    for index, word in enumerate(ledger["words"]):
        missing = [key for key in ("gid", "text", "start", "end")
                   if not isinstance(word, dict) or key not in word]
        if missing:
            gid = word.get("gid") if isinstance(word, dict) else "?"
            raise HighlightError(
                f"账本第 {index} 个词（gid {gid}）缺字段 {missing}：{transcript}")
    cue_list = load_json(cues, "字幕条 cues.json")
    if not isinstance(cue_list, list):
        raise HighlightError(f"字幕条顶层要是一个数组（whisperx-subtitles 的 cues.json 形状）：{cues}")
    for index, item in enumerate(cue_list, 1):
        if not isinstance(item, dict) or "id" not in item or not isinstance(
                item.get("words"), list):
            raise HighlightError(f"字幕条第 {index} 条缺 id 或 words 数组：{cues}")
    return ledger, cue_list


def load_json(path, what: str):
    path = Path(path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise HighlightError(f"{what}读不出来：{path}（{error}）") from error
    except ValueError as error:
        raise HighlightError(f"{what}不是合法 JSON：{path}（{error}）") from error


def terms_for(transcript, cues, glossary, sections: dict | None = None) -> dict:
    """读三份输入求高亮：账本 transcript.json、字幕条 cues.json、glossary.txt。

    sections 是 lexicon 写的分节表 {词: 分节}；省略时取 glossary.txt 旁边的 sections.json，
    没有就不给命中标分节（旧项目的 terms.json 仍是合法产物）。"""
    ledger, cue_list = load_inputs(transcript, cues)
    try:
        glossary_text = Path(glossary).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise HighlightError(f"glossary 读不出来：{glossary}（{error}）") from error
    if sections is None:
        sections = load_sections(glossary)
    return find_hits(ledger, cue_list, glossary_text, sections)


def write(outdir, doc: dict) -> Path:
    """把高亮结果写成 outdir/terms.json，返回路径。"""
    out = Path(outdir) / "terms.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8", newline="\n")
    return out


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(
        description="账本词 × glossary → terms.json（术语高亮）")
    parser.add_argument("--transcript", required=True, help="词级账本 transcript.json")
    parser.add_argument("--cues", required=True, help="字幕条 cues.json（取每条字幕条的 id）")
    parser.add_argument("--glossary", required=True, help="转写时用的 glossary.txt")
    parser.add_argument("--outdir", required=True, help="terms.json 写到这里")
    args = parser.parse_args(argv)

    try:
        sections = load_sections(args.glossary)
        doc = terms_for(args.transcript, args.cues, args.glossary, sections)
        missing = (unsectioned(Path(args.glossary).read_text(encoding="utf-8"), sections)
                   if sections is not None else [])
    except HighlightError as error:
        print(f"FAIL {error}", file=sys.stderr)
        return 1
    if missing:
        print("WARN glossary 里有 %d 个词在 sections.json 里没有分节：%s"
              % (len(missing), "、".join(missing)), file=sys.stderr)
    out = write(args.outdir, doc)
    print(f"terms {len(doc['terms'])} 处命中（{doc['n_kept']} 个有效词 × "
          f"{doc['n_glossary']} 个热词）→ {out}")
    if sections is not None:
        counted = Counter(hit["section"] for hit in doc["terms"] if "section" in hit)
        print("sections " + "、".join(f"{name} {counted[name]}" for name in
                                      (*SECTION_OF.values(), PROJECT_SECTION))
              + f" ← {Path(args.glossary).parent / SECTIONS_FILE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
