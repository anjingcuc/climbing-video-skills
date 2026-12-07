"""climbing-narration 测试共用的小夹具：合成的小 PDF、临时书源清单、命令行调用。

夹具里的页文本全是测试自己写的英文短句，不含任何书页内容；PDF 在临时目录里现做，
所以单元测试既不加载整本 PDF，也不碰运行工作区里的书源。
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf

SKILL = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL / "scripts"

MAIN_PAGES = [
    "Chapter One introduces balance. Keep the weight over the feet.",
    "Turn the hips into the wall to reach further. A drop knee is an extreme twist.",
    "Pushing the knee down and inwards saves power on a high foothold.",
    "The drop-knee position loads the hip in internal rotation.",
    "Flagging means using one leg for balance without holding a hold.",
    "Glossary.",
]
MAIN_TOC = [[1, "Chapter One", 1], [2, "Twisting", 2], [1, "Chapter Two", 4]]
EXERCISE_PAGES = [
    "Practical exercises for twisting and drop knees on a slab.",
    "Nothing relevant here about crimps.",
    "More drills.",
]
INJURY_PAGES = ["Knee injuries can happen when a drop knee is forced.", "Rehabilitation."]
CLASSIC_PAGES = [
    "In the year 1894 climbers favoured balance over strength.",
    "The knee may be dropped beneath the level of the foot.",
]
UNREGISTERED_PAGES = ["Free to share, keep my name on the front. Drop knee advice."]
STRANGER_PAGES = ["Mystery book about drop knees."]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_pdf(path: Path, pages: list[str], toc: list[list] | None = None) -> None:
    """做一份小 PDF：每页一段会自动折行的文本；toc 是 PyMuPDF 书签 [层级, 标题, 页码]。"""
    doc = pymupdf.open()
    for text in pages:
        doc.new_page().insert_textbox(pymupdf.Rect(72, 72, 540, 700), text, fontsize=11)
    if toc:
        doc.set_toc(toc)
    doc.save(str(path))
    doc.close()


def catalog_entry(pdf: Path, **fields) -> dict:
    """按夹具 PDF 的真实 sha256 生成一条书源登记；未给的必填字段用占位值补齐。"""
    entry = {
        "title": pdf.stem,
        "authors": "Test Author",
        "year": "2000",
        "language": "en",
        "file": pdf.name,
        "sha256": sha256_file(pdf),
        "license": "all-rights-reserved",
        "source": "测试夹具，自己写的句子。",
        "default": False,
    }
    entry.update(fields)
    return entry


class Workspace:
    """临时「运行工作区」：<root>/climbing-books 里放着六本合成 PDF，外加一份临时书源清单。"""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.books_dir = root / "climbing-books"
        self.cache_dir = self.books_dir / "extracted"
        self.catalog = root / "catalog.json"
        self.books_dir.mkdir(parents=True)
        self.main = self.books_dir / "main.pdf"
        self.exercises = self.books_dir / "exercises.pdf"
        self.injuries = self.books_dir / "injuries.pdf"
        self.classic = self.books_dir / "classic.pdf"
        self.unregistered = self.books_dir / "unregistered.pdf"
        self.stranger = self.books_dir / "stranger.pdf"
        make_pdf(self.main, MAIN_PAGES, MAIN_TOC)
        make_pdf(self.exercises, EXERCISE_PAGES)
        make_pdf(self.injuries, INJURY_PAGES)
        make_pdf(self.classic, CLASSIC_PAGES)
        make_pdf(self.unregistered, UNREGISTERED_PAGES)
        make_pdf(self.stranger, STRANGER_PAGES)
        self.write_catalog()

    def write_catalog(self, **overrides: dict) -> None:
        """重写书源清单；overrides 按书 id 覆盖登记字段，id 里的连字符写成下划线（如 climbing_bible=dict(sha256=...)）。"""
        entries = {
            "climbing-bible": catalog_entry(self.main, title="The Climbing Bible", title_zh="攀岩圣经", default=True),
            "climbing-bible-practical-exercises": catalog_entry(
                self.exercises, title="The Climbing Bible: Practical Exercises", title_zh="攀岩圣经·实用练习",
                default=True),
            "climbing-bible-managing-injuries": catalog_entry(self.injuries, title="The Climbing Bible: Managing Injuries"),
            "mountain-craft-1920": catalog_entry(self.classic, title="Mountain Craft", license="public-domain"),
            "training-for-bouldering-102": catalog_entry(
                self.unregistered, title="Training for Bouldering 102", license="unregistered",
                source="书内自述免费传播，没有正式许可文本。"),
        }
        for name, fields in overrides.items():
            entries[name.replace("_", "-")].update(fields)
        self.catalog.write_text(
            json.dumps({"schema": "climbing_book_catalog_v1", "books": entries}, ensure_ascii=False, indent=2),
            encoding="utf-8")

    def cache_files(self) -> list[str]:
        return sorted(p.name for p in self.cache_dir.iterdir()) if self.cache_dir.exists() else []

    def index(self) -> dict:
        return json.loads((self.cache_dir / "index.json").read_text(encoding="utf-8"))

    def pages(self, book_id: str) -> list[dict]:
        lines = (self.cache_dir / f"{book_id}.pages.jsonl").read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines]


class WorkspaceCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ws = Workspace(Path(self._tmp.name))

    def run_cli(self, script: str, *args: str, env: dict | None = None):
        """跑技能里的一条命令行，返回 (退出码, stdout, stderr)。"""
        base_env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        base_env.pop("CLIMBING_WORKSPACE", None)
        base_env.update(env or {})
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / script), *args],
            capture_output=True, text=True, encoding="utf-8", env=base_env, cwd=self.ws.root,
        )
        return proc.returncode, proc.stdout, proc.stderr
