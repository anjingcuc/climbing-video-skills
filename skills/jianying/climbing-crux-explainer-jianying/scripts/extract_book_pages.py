# -*- coding: utf-8 -*-
"""extract_book_pages.py — locate technique-related pages in the climbing
books PDFs and dump page-referenced text for LLM distillation.

One-time (per technique) helper of the knowledge-base flow in
references/KNOWLEDGE.md. Text caches land beside the output so re-runs are
cheap. Only the 6 legally-free PDFs in climbing-books/ are ever read —
copyrighted modern books are purchase-only and must NOT be sourced (see
climbing-books/README-书籍来源与版权说明.md).

Usage:
  python extract_book_pages.py <books_dir> --tech side_on heel_hook \
      [--keyword 重心 力臂 ...] [-o knowledge/raw_extracts.md] [--pages 2]

Output: markdown, one section per (book, page-range) hit, with the matched
keywords listed and the page text verbatim (trimmed to ±--pages context).
"""
import argparse
import json
import re
from pathlib import Path

# detector vocabulary (tech id -> zh/en search terms)
TECH_KEYWORDS = {
    "side_on": ["侧身", "侧拉", "侧对", "扭转", "twist", "side"],
    "drop_knee": ["内扣", "落膝", "drop knee", "内旋"],
    "heel_hook": ["挂脚", "脚跟", "heel hook", "勾脚"],
    "toe_hook": ["勾脚尖", "toe hook"],
    "foot_hook_finish": ["勾脚", "挂脚", "脚跟", "脚尖", "heel hook", "toe hook"],
    "undercling_barndoor": ["反提", "反把", "undercling", "重心", "平衡"],
    "knee_bar": ["膝勾", "knee bar", "膝盖锁"],
    "flagging": ["旗式", "伸腿", "平衡腿", "flag"],
    "lock_off": ["锁臂", "lock off", "屈臂"],
    "dyno": ["动态", "跳跃", "dyno"],
    "mantle": ["翻上", "mantle", "撑上"],
    "high_step": ["高脚", "高抬脚", "high step", "highstepping"],
    "foot_swap": ["换脚", "foot swap"],
    "match_hands": ["并手", "同点", "match"],
    "cross_hands": ["交叉手", "cross"],
    "rock_over": ["压重心", "重心上移", "rock over"],
    "straight_arm": ["直臂", "straight arm", "悬垂"],
    "balance": ["重心", "平衡", "balance", "centre of mass", "center of mass"],
    "grip": ["抓握", "握点", "grip", "open hand", "crimp"],
    "footwork": ["脚法", "踩点", "footwork", "贴墙"],
    "route_reading": ["读线", "观察线路", "beta"],
}


def load_pages(pdf, cache):
    """Extract per-page text once, cached beside the output."""
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    from pypdf import PdfReader
    pages = []
    for pg in PdfReader(str(pdf)).pages:
        try:
            pages.append(pg.extract_text() or "")
        except Exception:
            pages.append("")
    cache.write_text(json.dumps(pages, ensure_ascii=False), encoding="utf-8")
    return pages


def norm(t):
    return re.sub(r"\s+", "", t).lower()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("books_dir")
    ap.add_argument("--tech", nargs="*", default=[],
                    help="tech ids from TECH_KEYWORDS")
    ap.add_argument("--keyword", nargs="*", default=[],
                    help="extra raw keywords")
    ap.add_argument("-o", default="knowledge/raw_extracts.md")
    ap.add_argument("--pages", type=int, default=1,
                    help="context pages around each hit")
    ap.add_argument("--max-hits-per-book", type=int, default=8)
    a = ap.parse_args()

    kws = list(a.keyword)
    for t in a.tech:
        kws += TECH_KEYWORDS.get(t, [])
    if not kws:
        ap.error("give --tech and/or --keyword")
    kws = sorted(set(kws), key=len, reverse=True)
    kws_n = [norm(k) for k in kws]

    books = sorted(Path(a.books_dir).glob("*.pdf"))
    out = Path(a.o)
    out.parent.mkdir(parents=True, exist_ok=True)
    cache_dir = out.parent / ".bookcache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    md = ["# 书籍原文定位（关键词：%s）\n" % " / ".join(kws), ""]
    for pdf in books:
        pages = load_pages(pdf, cache_dir / (pdf.stem + ".json"))
        hits = []
        for i, txt in enumerate(pages):
            n = norm(txt)
            matched = [k for kn, k in zip(kws_n, kws) if kn in n]
            if matched:
                hits.append((i, matched))
        # merge hits within --pages of each other, keep best keywords
        merged = []
        for i, mk in hits:
            if merged and i - merged[-1][1] <= a.pages:
                merged[-1] = (merged[-1][0], max(merged[-1][1], i),
                              sorted(set(merged[-1][2]) | set(mk)))
            else:
                merged.append((i, i, mk))
        merged = merged[:a.max_hits_per_book]
        if not merged:
            continue
        md.append("## %s\n" % pdf.name)
        for p0, p1, mk in merged:
            body = "\n\n".join(pages[p0:p1 + 1]).strip()
            md.append("- p%d–p%d 命中 %s" % (p0 + 1, p1 + 1, ",".join(mk)))
        md.append("")
        for p0, p1, mk in merged:
            body = "\n\n".join(pages[p0:p1 + 1]).strip()
            md.append("### %s p%d–p%d（%s）\n\n```text\n%s\n```\n"
                      % (pdf.name, p0 + 1, p1 + 1, ",".join(mk), body[:4000]))
    out.write_text("\n".join(md), encoding="utf-8")
    print("wrote %s (%d books scanned, %d keywords)" % (out, len(books), len(kws)))


if __name__ == "__main__":
    main()
