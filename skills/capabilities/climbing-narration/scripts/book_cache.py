# -*- coding: utf-8 -*-
"""book_cache.py — 书源缓存的公共部分：书源清单、路径解析、缓存的读写。

book_pages.py（建缓存、出页图）、retrieve.py（检索）与 write_principle.py（引用回溯）共用这一份，
所以缓存长什么样只在这里定义一次；清单与版权规则写在 references/books.md。只用标准库。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any

EXIT_USAGE = 2       # 参数不对、书没登记、版权门没过
EXIT_NO_CACHE = 3    # 缓存还没建，或要的书不在缓存里

CATALOG_FILE = Path(__file__).with_name("book_catalog.json")
WORKSPACE_ENV = "CLIMBING_WORKSPACE"
BOOKS_DIR_NAME = "climbing-books"
CACHE_DIR_NAME = "extracted"
INDEX_NAME = "index.json"
INDEX_SCHEMA = "climbing_book_cache_index_v1"
LICENSED = ("all-rights-reserved", "public-domain")


class BookError(Exception):
    """一条说清楚原因的失败；exit_code 是命令行的退出码。"""

    def __init__(self, message: str, exit_code: int = EXIT_USAGE) -> None:
        super().__init__(message)
        self.exit_code = exit_code


def resolve_dirs(books_dir_option: str | None, cache_dir_option: str | None) -> tuple[Path | None, Path]:
    """定出书源目录与缓存目录，返回 (书源目录或 None, 缓存目录)。

    书源目录：显式参数优先，否则取环境变量 CLIMBING_WORKSPACE 下的 climbing-books/。
    缓存目录：显式参数优先，否则是书源目录下的 extracted/（这时必须定得出书源目录）。
    """
    explicit_books = books_dir_option.strip() if books_dir_option else ""
    workspace = os.environ.get(WORKSPACE_ENV, "").strip()
    if explicit_books:
        books_dir: Path | None = Path(explicit_books)
    elif workspace:
        books_dir = Path(workspace) / BOOKS_DIR_NAME
    else:
        books_dir = None
    if cache_dir_option:
        return books_dir, Path(cache_dir_option)
    if books_dir is None:
        raise BookError(
            f"不知道书源目录在哪：传 --books-dir，或设环境变量 {WORKSPACE_ENV}"
            f"（书源目录 = 工作区下的 {BOOKS_DIR_NAME}/）。")
    return books_dir, books_dir / CACHE_DIR_NAME


def require_books_dir(books_dir: Path | None) -> Path:
    """要读 PDF 的步骤（建缓存、出页图）必须拿得到书源目录。"""
    if books_dir is None:
        raise BookError(f"这一步要读 PDF：传 --books-dir，或设环境变量 {WORKSPACE_ENV}。")
    if not books_dir.is_dir():
        raise BookError(f"书源目录不存在：{books_dir}")
    return books_dir


def load_catalog(explicit: str | None = None) -> dict[str, Any]:
    """读书源清单；缺文件、不是 JSON、没有 books 都算用法错误。"""
    path = Path(explicit) if explicit else CATALOG_FILE
    try:
        catalog = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise BookError(f"读不到书源清单 {path}：{error}") from error
    except ValueError as error:
        raise BookError(f"书源清单 {path} 不是合法 JSON：{error}") from error
    books = catalog.get("books") if isinstance(catalog, dict) else None
    if not isinstance(books, dict) or not books:
        raise BookError(f"书源清单 {path} 里没有 books。")
    return catalog


def require_known(catalog: dict[str, Any], book_id: str) -> dict[str, Any]:
    """按 id 取一条登记；没登记过就是用法错误。"""
    entry = catalog["books"].get(book_id)
    if entry is None:
        known = "、".join(catalog["books"])
        raise BookError(f"书源清单里没有「{book_id}」。已登记：{known}")
    return entry


def require_licensed(catalog: dict[str, Any], book_id: str) -> dict[str, Any]:
    """取一条登记，并且它的 license 必须有依据；查不到依据的书拒绝，--include 也一样。"""
    entry = require_known(catalog, book_id)
    if entry.get("license") not in LICENSED:
        raise BookError(
            f"「{book_id}」的 license 是 {entry.get('license')}：没有可查的版权依据，不是合法书源，不提取也不检索。"
            f"要用它，先在 {CATALOG_FILE.name} 补 license 与 source（写明依据），并同步 references/books.md。")
    return entry


def default_book_ids(catalog: dict[str, Any]) -> list[str]:
    """默认检索范围：清单里 default 为真的书，按清单顺序。"""
    return [book_id for book_id, entry in catalog["books"].items() if entry.get("default")]


CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
VOWELS = "aeiou"


def normalize(text: str) -> str:
    """页文本与检索词、引文比对前共同的归一化：兼容等价、弯引号与各种连字符、小写、空白压成一个空格。

    连字符当空格，所以 drop-knee 与 drop knee 是同一个词；弯单引号当直单引号，isn’t 与 isn't 相同。
    """
    text = unicodedata.normalize("NFKC", text)
    text = (text.replace("\u2018", "'").replace("\u2019", "'")
                .replace("\u201c", '"').replace("\u201d", '"'))
    text = re.sub(r"[\u2010-\u2015\u2212\-]", " ", text)
    return re.sub(r"\s+", " ", text.lower()).strip()


def keyword_pattern(keyword: str) -> re.Pattern[str]:
    """把检索词编译成在归一化文本上用的正则。

    含中文的词按子串匹配；英文词按整词匹配（flag 不命中 flagstone，hold 不命中 foothold），
    并容忍末尾词的屈折：-s/-es/-ed/-ing，以及辅音加倍（flag → flagging、grip → gripping）。
    """
    key = normalize(keyword)
    if not key:
        raise BookError("检索词不能为空或只有空白。")
    if CJK.search(key):
        return re.compile(re.escape(key))
    head, _, last = key.rpartition(" ")
    endings = "|".join(_endings(last))
    pattern = re.escape(last) + (f"(?:{endings})?" if endings else "")
    return re.compile(r"(?<!\w)" + (re.escape(head) + " " if head else "") + pattern + r"(?!\w)")


def _endings(word: str) -> list[str]:
    """英文词尾的常见屈折：复数、过去式、进行时，含辅音加倍与去 e。"""
    if len(word) < 3 or not word.isalpha():
        return []
    endings = ["s", "es", "ed", "ing"]
    if word.endswith("e"):
        endings.append(word[:-1] + "ing")       # balance → balancing
    elif word[-1] not in VOWELS + "y":
        endings += [word[-1] + "ed", word[-1] + "ing"]   # flag → flagged / flagging
    return endings


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def index_path(cache_dir: Path) -> Path:
    return cache_dir / INDEX_NAME


def pages_path(cache_dir: Path, book_id: str) -> Path:
    return cache_dir / f"{book_id}.pages.jsonl"


def load_index(cache_dir: Path) -> dict[str, Any] | None:
    """读缓存索引；没建过缓存返回 None，坏了当没建过（下次 extract 会重建）。"""
    try:
        index = json.loads(index_path(cache_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(index, dict) or not isinstance(index.get("books"), dict):
        return None
    return index


def cached_book(cache_dir: Path, book_id: str) -> dict[str, Any]:
    """取一本书的缓存索引项；没建过缓存，或缓存里没有这本书，退出码 3。"""
    index = load_index(cache_dir)
    entry = index["books"].get(book_id) if index else None
    if entry is None:
        known = "、".join(index["books"]) if index else "无"
        raise BookError(
            f"缓存里没有「{book_id}」（已缓存：{known}）。先建缓存：python scripts/book_pages.py extract",
            EXIT_NO_CACHE)
    return entry


def load_pages(cache_dir: Path, book_id: str) -> list[dict[str, Any]]:
    """读一本书的页文本（每行一页），按页码升序；文件缺失或行数对不上索引都当没有缓存。"""
    entry = cached_book(cache_dir, book_id)
    path = pages_path(cache_dir, book_id)
    try:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, ValueError) as error:
        raise BookError(f"缓存文件 {path} 读不了：{error}；重新建缓存：book_pages.py extract --force", EXIT_NO_CACHE) from error
    if len(rows) != entry.get("pages"):
        raise BookError(
            f"缓存文件 {path} 有 {len(rows)} 行，索引记的是 {entry.get('pages')} 页；重新建缓存：book_pages.py extract --force",
            EXIT_NO_CACHE)
    return sorted(rows, key=lambda row: row.get("page", 0))


def write_text(path: Path, text: str) -> None:
    """先写临时文件再替换，缓存里不会留下写了一半的文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(temp, path)


def write_json_if_changed(path: Path, payload: dict[str, Any]) -> bool:
    """索引内容没变就不动文件（幂等时文件时间戳也保持不变）；返回是否写了。"""
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    try:
        if path.read_text(encoding="utf-8") == text:
            return False
    except OSError:
        pass
    write_text(path, text)
    return True
