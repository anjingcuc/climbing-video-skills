#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""highlight.py：账本词 × glossary → terms.json（术语高亮，供 HUD 用）。

对词级账本（transcript.json）里每个没被删掉的词，看它是否包含 glossary 里的热词；
命中一条记一条：词、它的 gid 与起止时间、所在的字幕条 id。只按词匹配，不跨词拼词。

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
from pathlib import Path

sys.dont_write_bytecode = True            # 技能目录里不留 __pycache__（套件校验 R7）
sys.path.insert(0, str(Path(__file__).resolve().parent))     # 被别的脚本导入时也找得到同目录
from lexicon import norm, split_terms     # noqa: E402

class HighlightError(Exception):
    """账本、字幕条或 glossary 读不出、形状不对。"""


def find_hits(ledger: dict, cues: list, glossary_text: str) -> dict:
    """账本词 × glossary → {"n_glossary", "n_kept", "terms": [...]}。

    一个词里命中多个热词时取最长的；同一词里不重叠的几处各记一条，按出现先后。"""
    terms = sorted(set(split_terms(glossary_text)), key=lambda term: (-len(term), term))
    cue_of = {}
    for item in cues:
        for word in item.get("words", []):
            cue_of[word["gid"]] = item["id"]
    hits, kept = [], 0
    for word in ledger.get("words", []):
        if word.get("dropped"):
            continue
        kept += 1
        core = norm(word.get("text", ""))            # 子串匹配：词尾标点不影响命中
        found, claimed = [], []
        for term in terms:
            key = norm(term)
            for match in re.finditer(re.escape(key), core):
                if any(start < match.end() and match.start() < end for start, end in claimed):
                    continue
                claimed.append((match.start(), match.end()))
                found.append((match.start(), term))
        for _, term in sorted(found):
            hits.append({"term": term, "gid": word["gid"], "start": word["start"],
                         "end": word["end"], "cue": cue_of.get(word["gid"])})
    return {"n_glossary": len(terms), "n_kept": kept, "terms": hits}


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


def terms_for(transcript, cues, glossary) -> dict:
    """读三份输入求高亮：账本 transcript.json、字幕条 cues.json、glossary.txt。"""
    ledger, cue_list = load_inputs(transcript, cues)
    try:
        glossary_text = Path(glossary).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise HighlightError(f"glossary 读不出来：{glossary}（{error}）") from error
    return find_hits(ledger, cue_list, glossary_text)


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
        doc = terms_for(args.transcript, args.cues, args.glossary)
    except HighlightError as error:
        print(f"FAIL {error}", file=sys.stderr)
        return 1
    out = write(args.outdir, doc)
    print(f"terms {len(doc['terms'])} 处命中（{doc['n_kept']} 个有效词 × "
          f"{doc['n_glossary']} 个热词）→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
