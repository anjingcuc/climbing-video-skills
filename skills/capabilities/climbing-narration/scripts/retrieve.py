# -*- coding: utf-8 -*-
"""retrieve.py — 书源检索：命中要能回溯到书 id 与页码。

默认只搜 The Climbing Bible 两卷；--include 加别的书（license 没有依据的书会被拒绝），
--exclude 去掉一本。命中 = 一段连续的页（每个命中页前后各带 --context 页原文），按命中的
多少排序，每本书最多留 --max-hits 段。只读共享缓存，不碰 PDF；只用标准库。

  python scripts/retrieve.py --tech drop_knee -o <项目>/knowledge/retrieval.md
  python scripts/retrieve.py --keyword "heel hook" 挂脚 --include climbing-british-isles-1894
  python scripts/retrieve.py --list-tech | --list-books

--tech 的词表 TECH_TERMS 是各技术主题的中英文检索词；本技能不重新判动作，
检索词来自上游已确认的技术主题。清单与版权见 references/books.md。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import book_cache as bc

TECH_TERMS = {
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

DEFAULT_CONTEXT = 1
DEFAULT_MAX_HITS = 6
COUNT_CAP = 5       # 同一个词在一页里出现再多，也最多算 5 次
NO_HIT = ("检索词（{terms}）没有命中。合法书源没有覆盖这个主题时，用通用生物力学兜底"
          "（principle 的 basis 写 general_biomechanics），不虚构书页。")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="retrieve.py", description="书源检索：默认只搜 The Climbing Bible 两卷，命中可回溯到书 id 与页码。")
    parser.add_argument("--tech", nargs="+", default=[], metavar="ID", help="技术词表里的检索词，可多个；--list-tech 看全部")
    parser.add_argument("--keyword", nargs="+", default=[], metavar="词", help="额外检索词，中英文都行，可多个")
    parser.add_argument("--include", nargs="+", default=[], metavar="书 id", help="默认两卷之外加书；license 没有依据的书会被拒绝")
    parser.add_argument("--exclude", nargs="+", default=[], metavar="书 id", help="从检索范围里去掉的书")
    parser.add_argument("--context", type=int, default=DEFAULT_CONTEXT, help=f"每个命中页前后各带几页原文，默认 {DEFAULT_CONTEXT}")
    parser.add_argument("--max-hits", type=int, default=DEFAULT_MAX_HITS,
                        help=f"每本书最多留几段命中，默认 {DEFAULT_MAX_HITS}，按命中多少排序")
    parser.add_argument("-o", "--output", help="写文件：.json 或 .md，按扩展名定格式；缺省把 markdown 打到标准输出")
    parser.add_argument("--list-tech", action="store_true", help="列出技术词表后退出")
    parser.add_argument("--list-books", action="store_true", help="列出书源清单（含 license、是否默认）后退出")
    parser.add_argument("--books-dir", help="书源目录；缺省取环境变量 CLIMBING_WORKSPACE 下的 climbing-books/")
    parser.add_argument("--cache-dir", help="缓存目录；缺省是书源目录下的 extracted/")
    parser.add_argument("--catalog", help=f"书源清单；缺省用技能自带的 {bc.CATALOG_FILE.name}")
    return parser


def collect_terms(tech_ids: list[str], keywords: list[str]) -> list[str]:
    """--tech 与 --keyword 合成一份去重的检索词，保持给定顺序。"""
    terms: list[str] = []
    for tech_id in tech_ids:
        if tech_id not in TECH_TERMS:
            raise bc.BookError(f"技术词表里没有「{tech_id}」；--list-tech 看全部。")
        terms.extend(TECH_TERMS[tech_id])
    terms.extend(keywords)
    return list(dict.fromkeys(terms))


def resolve_scope(catalog: dict[str, Any], include: list[str], exclude: list[str]) -> list[str]:
    """检索范围：默认两卷 + include（按给定顺序追加）− exclude。"""
    scope = bc.default_book_ids(catalog)
    for book_id in include:
        bc.require_licensed(catalog, book_id)
        if book_id not in scope:
            scope.append(book_id)
    for book_id in exclude:
        bc.require_known(catalog, book_id)
        scope = [kept for kept in scope if kept != book_id]
    if not scope:
        raise bc.BookError("检索范围被 --exclude 清空了。")
    return scope


def search_book(pages: list[dict[str, Any]], patterns: list[tuple[str, Any]], context: int) -> list[dict[str, Any]]:
    """在一本书的页文本里找命中，合成带上下文的连续页段。"""
    by_page = {row["page"]: row for row in pages}
    last_page = max(by_page, default=0)
    scored: list[tuple[int, int, list[str]]] = []
    for row in pages:
        text = bc.normalize(row.get("text") or "")
        matched = [(term, sum(1 for _ in pattern.finditer(text))) for term, pattern in patterns]
        matched = [(term, count) for term, count in matched if count]
        if matched:
            scored.append((row["page"], sum(min(count, COUNT_CAP) for _, count in matched), [term for term, _ in matched]))
    ranges: list[dict[str, Any]] = []
    for page, score, terms in scored:
        start, end = max(1, page - context), min(last_page, page + context)
        if ranges and start <= ranges[-1]["page_to"] + 1:
            target = ranges[-1]
            target["page_to"] = max(target["page_to"], end)
        else:
            ranges.append({"page": start, "page_to": end, "hit_pages": [], "score": 0, "keywords": []})
            target = ranges[-1]
        target["hit_pages"].append(page)
        target["score"] += score
        target["keywords"] = list(dict.fromkeys(target["keywords"] + terms))
    for item in ranges:
        first = by_page[item["hit_pages"][0]]
        item["chapter"] = first.get("chapter") or ""
        item["text"] = "\n\n".join(
            f"[p.{number}" + (f" · {by_page[number]['chapter']}" if by_page[number].get("chapter") else "") + "]\n"
            + (by_page[number].get("text") or "（这一页没有可提取的文字，要看图：book_pages.py render）")
            for number in range(item["page"], item["page_to"] + 1))
    return ranges


def page_label(hit: dict[str, Any]) -> str:
    return f"p.{hit['page']}" if hit["page"] == hit["page_to"] else f"p.{hit['page']}–{hit['page_to']}"


def to_markdown(terms: list[str], titles: list[str], hits: list[dict[str, Any]]) -> str:
    lines = ["# 书源检索", "", "检索词：" + " / ".join(terms), "范围：" + "、".join(titles), ""]
    if not hits:
        lines += [NO_HIT.format(terms=" / ".join(terms)), ""]
    for hit in hits:
        lines += [f"## {hit['title']} · {page_label(hit)}" + (f" · {hit['chapter']}" if hit["chapter"] else ""), "",
                  "命中页 " + "、".join(f"p.{number}" for number in hit["hit_pages"])
                  + "；命中词 " + " / ".join(hit["keywords"]), "", "```text", hit["text"], "```", ""]
    return "\n".join(lines)


def list_books(catalog: dict[str, Any], cache_dir: Path | None) -> str:
    lines = []
    for book_id, entry in catalog["books"].items():
        cached = ""
        if cache_dir is not None:
            index = bc.load_index(cache_dir)
            cached = "  已缓存" if index and book_id in index["books"] else "  未缓存"
        lines.append(f"{book_id}  {entry['title']}  [{entry.get('license')}]"
                     + ("  默认" if entry.get("default") else "") + cached)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    try:
        catalog = bc.load_catalog(args.catalog)
        if args.list_tech:
            for tech_id, terms in TECH_TERMS.items():
                print(f"{tech_id}  {' / '.join(terms)}")
            return 0
        if args.list_books:
            books_dir, cache_dir = bc.resolve_dirs(args.books_dir, args.cache_dir)
            print(list_books(catalog, cache_dir))
            return 0
        terms = collect_terms(args.tech, args.keyword)
        if not terms:
            raise bc.BookError("至少给一个 --tech 或 --keyword（--list-tech 看技术词表）。")
        if args.context < 0 or args.max_hits < 1:
            raise bc.BookError("--context 不能为负，--max-hits 至少为 1。")
        scope = resolve_scope(catalog, args.include, args.exclude)
        _books_dir, cache_dir = bc.resolve_dirs(args.books_dir, args.cache_dir)
        patterns = [(term, bc.keyword_pattern(term)) for term in terms]
        hits: list[dict[str, Any]] = []
        for book_id in scope:
            found = search_book(bc.load_pages(cache_dir, book_id), patterns, args.context)
            if not found:
                continue
            found.sort(key=lambda hit: (-hit["score"], hit["page"]))
            hits += [dict(hit, book=book_id, title=catalog["books"][book_id]["title"]) for hit in found[:args.max_hits]]
        result = {
            "query": {"tech": args.tech, "keywords": terms},
            "books": scope,
            "hits": hits,
        }
        titles = [catalog["books"][book_id]["title"] for book_id in scope]
        if args.output:
            target = Path(args.output)
            if target.suffix.lower() == ".json":
                bc.write_text(target, json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            elif target.suffix.lower() in (".md", ".markdown"):
                bc.write_text(target, to_markdown(terms, titles, hits))
            else:
                raise bc.BookError(f"-o 的扩展名认不出：{target.name}（用 .json 或 .md）。")
            if hits:
                per_book = "、".join(
                    f"{catalog['books'][book_id]['title']} {sum(1 for hit in hits if hit['book'] == book_id)} 段"
                    for book_id in scope if any(hit["book"] == book_id for hit in hits))
                print(f"{len(hits)} 段命中（{per_book}）→ {target}")
            else:
                print(NO_HIT.format(terms=" / ".join(terms)))
        else:
            print(to_markdown(terms, titles, hits))
        return 0
    except bc.BookError as error:
        print(f"错误：{error}", file=sys.stderr)
        return error.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
