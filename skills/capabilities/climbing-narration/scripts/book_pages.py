# -*- coding: utf-8 -*-
"""book_pages.py — 共享书源缓存：页文本只提取一次。

  extract  把书源目录里登记过的 PDF 逐页提取成 <缓存>/<书 id>.pages.jsonl：每行一页，
           {"book": 书 id, "page": PDF 页码，"chapter": 所属书签标题，"text": 页文本}。
           同一份 PDF 只提取一次；重跑只报告 cached，不动文件。

缓存目录默认是书源目录下的 extracted/；书源目录由 --books-dir 给出，回退环境变量
CLIMBING_WORKSPACE 下的 climbing-books/。缓存只有 extract 会写，别的都只读。
哪些书能提取由 scripts/book_catalog.json 决定，规则见 references/books.md。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import book_cache as bc

# 提取算法变了就加一：旧缓存的 extractor 对不上会被重新提取。
EXTRACTOR_VERSION = 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="book_pages.py", description="共享书源缓存：页文本只提取一次。")
    commands = parser.add_subparsers(dest="command", required=True)
    extract = commands.add_parser("extract", help="把登记过的 PDF 逐页提取进缓存；已有的只报告 cached")
    _add_path_options(extract)
    extract.add_argument("--force", action="store_true", help="缓存即使有效也重新提取")
    extract.set_defaults(func=cmd_extract)
    return parser


def _add_path_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--books-dir", help="书源目录；缺省取环境变量 CLIMBING_WORKSPACE 下的 climbing-books/")
    parser.add_argument("--cache-dir", help="缓存目录；缺省是书源目录下的 extracted/")
    parser.add_argument("--catalog", help=f"书源清单；缺省用技能自带的 {bc.CATALOG_FILE.name}")


def cmd_extract(args: argparse.Namespace) -> int:
    catalog = bc.load_catalog(args.catalog)
    books_dir = bc.resolve_books_dir(args.books_dir)
    if not books_dir.is_dir():
        raise bc.BookError(f"书源目录不存在：{books_dir}")
    cache_dir = bc.resolve_cache_dir(books_dir, args.cache_dir)
    by_name = {entry["file"]: (book_id, entry) for book_id, entry in catalog["books"].items()}
    by_sha = {entry["sha256"]: (book_id, entry) for book_id, entry in catalog["books"].items()}
    index = bc.load_index(cache_dir) or {"books": {}}
    index["schema"] = bc.INDEX_SCHEMA

    report: list[str] = []
    ready: list[str] = []
    found_ids: set[str] = set()
    for pdf in sorted(books_dir.glob("*.pdf")):
        sha = bc.sha256_file(pdf)      # 书按内容认：文件名只是给人看的
        found = by_sha.get(sha)
        if found is None:
            registered = by_name.get(pdf.name)
            if registered is None:
                report.append(f"uncatalogued  {pdf.name}：不在书源清单里，不提取")
            else:
                report.append(f"uncatalogued  {pdf.name}：文件名在清单上，但内容与「{registered[0]}」登记的 sha256 不符"
                              "（换了版本就是另一本书），不提取；要用它先重新登记")
            continue
        book_id, entry = found
        found_ids.add(book_id)
        if entry.get("license") not in bc.LICENSED:
            report.append(f"unregistered  {book_id}（{pdf.name}）：license 是 {entry.get('license')}，"
                          "没有可查的版权依据，不提取")
            continue
        pages_file = bc.pages_path(cache_dir, book_id)
        previous = index["books"].get(book_id)
        if not args.force and _is_fresh(previous, pages_file, sha):
            report.append(f"cached        {book_id}（{previous['pages']} 页）")
            ready.append(book_id)
            continue
        started = time.perf_counter()
        rows, outline_entries = extract_pdf(pdf, book_id)
        seconds = time.perf_counter() - started
        bc.write_text(pages_file, "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
        index["books"][book_id] = {
            "file": pdf.name,
            "sha256": sha,
            "pages": len(rows),
            "outline_entries": outline_entries,
            "extractor": EXTRACTOR_VERSION,
            "extracted_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "extract_seconds": round(seconds, 2),
            "pages_file": pages_file.name,
        }
        report.append(f"extracted     {book_id}（{len(rows)} 页，{seconds:.1f} s）")
        ready.append(book_id)

    for book_id, entry in catalog["books"].items():
        if book_id not in found_ids and entry.get("license") in bc.LICENSED:
            report.append(f"missing       {book_id}：清单里有、书源目录里没有（{entry['file']}）")
    bc.write_json_if_changed(bc.index_path(cache_dir), index)
    print("\n".join(report))
    print(f"缓存：{cache_dir}")
    if not ready:
        raise bc.BookError("书源目录里没有清单内的合法 PDF，缓存是空的。")
    return 0


def _is_fresh(previous: dict[str, Any] | None, pages_file: Path, sha: str) -> bool:
    """同一份 PDF（sha256 相同）、同一版提取算法、页文本文件行数对得上，才算已有缓存。"""
    if not previous or previous.get("sha256") != sha or previous.get("extractor") != EXTRACTOR_VERSION:
        return False
    if not pages_file.is_file():
        return False
    return sum(1 for line in pages_file.read_text(encoding="utf-8").splitlines() if line.strip()) == previous.get("pages")


def extract_pdf(pdf: Path, book_id: str) -> tuple[list[dict[str, Any]], int]:
    """逐页取文本；返回 (每行一页的记录, PDF 书签条数)。"""
    try:
        import pymupdf
    except ImportError as error:
        raise bc.BookError("提取页文本需要 pymupdf：用装了 pymupdf 的 Python 运行（pip install pymupdf）。") from error
    with pymupdf.open(str(pdf)) as doc:
        outline = doc.get_toc()
        chapters = chapter_titles(doc.page_count, outline)
        rows = [{"book": book_id, "page": number, "chapter": chapters[number - 1], "text": page_text(page)}
                for number, page in enumerate(doc, start=1)]
    return rows, len(outline)


def chapter_titles(page_count: int, outline: list[list[Any]]) -> list[str]:
    """每页所属的书签标题：取落在该页上或之前、清单里最靠后的那一条（也就是最深的一级）。"""
    titles = [""] * page_count
    for item in outline:
        try:
            page_number = int(item[2])
        except (IndexError, TypeError, ValueError):
            continue
        if 1 <= page_number <= page_count:
            titles[page_number - 1] = str(item[1]).strip()
    current = ""
    for position, title in enumerate(titles):
        current = title or current
        titles[position] = current
    return titles


def page_text(page: Any) -> str:
    """按版面顺序取页文本（从上到下，同一行从左到右），逐行去首尾空白，连续空行压成一个。"""
    try:
        raw = page.get_text("text", sort=True)
    except Exception:
        try:
            raw = page.get_text()
        except Exception:
            return ""
    text = "\n".join(line.strip() for line in raw.splitlines()).strip()
    return re.sub(r"\n{3,}", "\n\n", text)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except bc.BookError as error:
        print(f"错误：{error}", file=sys.stderr)
        return error.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
