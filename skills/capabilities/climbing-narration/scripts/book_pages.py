# -*- coding: utf-8 -*-
"""book_pages.py — 共享书源缓存：页文本只提取一次，页图按需渲染。

  extract  把书源目录里登记过的 PDF 逐页提取成 <缓存>/<书 id>.pages.jsonl：每行一页，
           {"book": 书 id, "page": PDF 页码，"chapter": 所属书签标题，"text": 页文本}。
           同一份 PDF 只提取一次；重跑只报告 cached，不动文件。
  page     从缓存读某几页的原文（核对一条引用时用）。
  render   把某几页渲染成 PNG，放进项目 knowledge/；一次最多 --max-pages 页，不整本出图。

缓存目录默认是书源目录下的 extracted/；书源目录由 --books-dir 给出，回退环境变量
CLIMBING_WORKSPACE 下的 climbing-books/。缓存只有 extract 会写，别的命令只读。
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
DEFAULT_DPI = 110
DEFAULT_MAX_PAGES = 20


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="book_pages.py", description="共享书源缓存：页文本只提取一次，页图按需渲染。")
    commands = parser.add_subparsers(dest="command", required=True)

    extract = commands.add_parser("extract", help="把登记过的 PDF 逐页提取进缓存；已有的只报告 cached")
    _add_path_options(extract)
    extract.add_argument("--force", action="store_true", help="缓存即使有效也重新提取")
    extract.set_defaults(func=cmd_extract)

    page = commands.add_parser("page", help="从缓存读某几页的原文")
    _add_path_options(page)
    _add_page_options(page)
    page.set_defaults(func=cmd_page)

    render = commands.add_parser("render", help="按需把某几页渲染成 PNG，放进项目 knowledge/")
    _add_path_options(render)
    _add_page_options(render)
    render.add_argument("--out", required=True, help="页图目录，一般是项目里的 knowledge/pages/")
    render.add_argument("--dpi", type=_dpi, default=DEFAULT_DPI, help=f"分辨率，默认 {DEFAULT_DPI}")
    render.add_argument("--max-pages", type=int, default=DEFAULT_MAX_PAGES,
                        help=f"一次最多出几页图，默认 {DEFAULT_MAX_PAGES}；页图按需出，不整本出图")
    render.set_defaults(func=cmd_render)
    return parser


def _add_path_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--books-dir", help="书源目录；缺省取环境变量 CLIMBING_WORKSPACE 下的 climbing-books/")
    parser.add_argument("--cache-dir", help="缓存目录；缺省是书源目录下的 extracted/")
    parser.add_argument("--catalog", help=f"书源清单；缺省用技能自带的 {bc.CATALOG_FILE.name}")


def _add_page_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--book", required=True, help="书 id，如 climbing-bible")
    parser.add_argument("--pages", required=True, help="PDF 页码（从 1 起），如 78 或 78,81-82")


def _dpi(value: str) -> int:
    number = int(value)
    if not 36 <= number <= 300:
        raise argparse.ArgumentTypeError("dpi 要在 36 到 300 之间")
    return number


def parse_pages(spec: str) -> list[int]:
    """'78'、'78,81-82' → 升序去重的页码列表。"""
    pages: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            if "-" in part:
                first, last = part.split("-", 1)
                pages.update(range(int(first), int(last) + 1))
            else:
                pages.add(int(part))
        except ValueError as error:
            raise bc.BookError(f"页码写法不对：{part!r}（写成 78 或 78,81-82）") from error
    if not pages or min(pages) < 1:
        raise bc.BookError(f"页码要从 1 起：{spec!r}")
    return sorted(pages)


def cmd_extract(args: argparse.Namespace) -> int:
    catalog = bc.load_catalog(args.catalog)
    books_dir, cache_dir = bc.resolve_dirs(args.books_dir, args.cache_dir)
    books_dir = bc.require_books_dir(books_dir)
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
    with _open_pdf(pdf) as doc:
        outline = doc.get_toc()
        chapters = chapter_titles(doc.page_count, outline)
        rows = [{"book": book_id, "page": number, "chapter": chapters[number - 1], "text": page_text(page)}
                for number, page in enumerate(doc, start=1)]
    return rows, len(outline)


def _open_pdf(pdf: Path):
    try:
        import pymupdf
    except ImportError as error:
        raise bc.BookError("读写 PDF 需要 pymupdf：用装了 pymupdf 的 Python 运行（pip install pymupdf）。") from error
    return pymupdf.open(str(pdf))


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


def cmd_page(args: argparse.Namespace) -> int:
    bc.require_licensed(bc.load_catalog(args.catalog), args.book)
    _books, cache_dir = bc.resolve_dirs(args.books_dir, args.cache_dir)
    pages = parse_pages(args.pages)
    rows = bc.load_pages(cache_dir, args.book)
    by_number = {row["page"]: row for row in rows}
    for number in pages:
        row = by_number.get(number)
        if row is None:
            raise bc.BookError(f"{args.book} 没有第 {number} 页（共 {len(rows)} 页）。")
        chapter = f" · {row['chapter']}" if row.get("chapter") else ""
        print(f"### {args.book} p.{number}{chapter}")
        print(row.get("text") or "（这一页没有可提取的文字，要看图：book_pages.py render）")
        print()
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    bc.require_licensed(bc.load_catalog(args.catalog), args.book)
    books_dir, cache_dir = bc.resolve_dirs(args.books_dir, args.cache_dir)
    books_dir = bc.require_books_dir(books_dir)
    pages = parse_pages(args.pages)
    if len(pages) > args.max_pages:
        raise bc.BookError(
            f"一次最多出 {args.max_pages} 页图，这次要出 {len(pages)} 页：页图按需渲染，不整本出图；"
            "只挑要看的页，确要更多就分批并调大 --max-pages。")
    entry = bc.cached_book(cache_dir, args.book)
    beyond = [number for number in pages if number > entry["pages"]]
    if beyond:
        raise bc.BookError(f"{args.book} 共 {entry['pages']} 页，没有第 {beyond[0]} 页。")
    pdf = books_dir / entry["file"]
    if not pdf.is_file():
        raise bc.BookError(f"缓存记的 PDF 不在书源目录里：{pdf}")
    if bc.sha256_file(pdf) != entry["sha256"]:
        raise bc.BookError(
            f"{pdf.name} 的内容与缓存对不上（缓存建好后文件换过），页码已经对不上："
            "先 book_pages.py extract --force 重建缓存，再出图。")
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    with _open_pdf(pdf) as doc:
        for number in pages:
            target = out_dir / f"{args.book}-p{number:03d}.png"
            doc[number - 1].get_pixmap(dpi=args.dpi).save(str(target))
    print(f"已出 {len(pages)} 页图 → {out_dir}")
    return 0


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
