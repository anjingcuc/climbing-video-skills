"""book_pages.py 的接缝：共享书源缓存的建立（只提取一次）与读取，只通过命令行观察。"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from narration_fixtures import MAIN_PAGES, MAIN_TOC, WorkspaceCase, make_pdf, sha256_file  # noqa: E402

EXTRACT = ("book_pages.py", "extract", "--catalog", "{catalog}", "--books-dir", "{books}")


class ExtractTest(WorkspaceCase):
    def extract(self, *extra: str, env: dict | None = None):
        args = [part.format(catalog=self.ws.catalog, books=self.ws.books_dir) for part in EXTRACT]
        return self.run_cli(args[0], *args[1:], *extra, env=env)

    def test_extract_writes_one_line_per_page_with_book_page_chapter_text(self) -> None:
        code, out, err = self.extract()
        self.assertEqual(code, 0, out + err)
        rows = self.ws.pages("climbing-bible")
        self.assertEqual([row["page"] for row in rows], list(range(1, len(MAIN_PAGES) + 1)))
        self.assertEqual(list(rows[0]), ["book", "page", "chapter", "text"])
        self.assertEqual(rows[0]["book"], "climbing-bible")
        # chapter = 该页所属书签里最深一级的标题；书签之前的页与没有书签的书都是空串
        self.assertEqual([row["chapter"] for row in rows],
                         ["Chapter One", "Twisting", "Twisting", "Chapter Two", "Chapter Two", "Chapter Two"])
        self.assertEqual(rows[0]["text"], MAIN_PAGES[0])
        self.assertIn("A drop knee is an extreme twist", rows[1]["text"])
        self.assertEqual(self.ws.pages("mountain-craft-1920")[0]["chapter"], "")

    def test_extract_is_idempotent_for_the_same_pdf(self) -> None:
        """同一份 PDF 第二次提取只报告 cached：页文本与索引一个字节都不动。"""
        self.extract()
        pages_file = self.ws.cache_dir / "climbing-bible.pages.jsonl"
        index_file = self.ws.cache_dir / "index.json"
        before = (pages_file.stat().st_mtime_ns, index_file.stat().st_mtime_ns,
                  self.ws.index()["books"]["climbing-bible"]["extracted_at"])
        code, out, err = self.extract()
        self.assertEqual(code, 0, out + err)
        statuses = [line.split()[0] for line in out.splitlines() if line.strip() and not line.startswith("缓存")]
        self.assertEqual(statuses.count("cached"), 4, out)
        self.assertNotIn("extracted", statuses, out)
        self.assertEqual((pages_file.stat().st_mtime_ns, index_file.stat().st_mtime_ns, before[2]), before)

    def test_extract_only_touches_licensed_books_and_leaves_no_images(self) -> None:
        """提取所有登记过且 license 有依据的书（不只默认两卷）；未登记与清单外的 PDF 不碰；缓存里只有页文本与索引。"""
        code, out, err = self.extract()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.ws.cache_files(), [
            "climbing-bible-managing-injuries.pages.jsonl",
            "climbing-bible-practical-exercises.pages.jsonl",
            "climbing-bible.pages.jsonl",
            "index.json",
            "mountain-craft-1920.pages.jsonl",
        ])
        self.assertIn("unregistered  training-for-bouldering-102", out)
        self.assertIn("uncatalogued  stranger.pdf", out)
        for path in self.ws.books_dir.rglob("*"):
            self.assertNotEqual(path.suffix.lower(), ".png", path)

    def test_index_records_how_each_book_was_extracted(self) -> None:
        code, out, err = self.extract()
        self.assertEqual(code, 0, out + err)
        index = self.ws.index()
        self.assertEqual(index["schema"], "climbing_book_cache_index_v1")
        entry = index["books"]["climbing-bible"]
        self.assertEqual(entry["file"], "main.pdf")
        self.assertEqual(entry["sha256"], sha256_file(self.ws.main))
        self.assertEqual((entry["pages"], entry["outline_entries"]), (len(MAIN_PAGES), len(MAIN_TOC)))
        self.assertIsInstance(entry["extract_seconds"], (int, float))
        self.assertGreaterEqual(entry["extract_seconds"], 0)
        self.assertTrue(entry["extracted_at"])

    def test_extract_rebuilds_a_book_whose_registered_pdf_changed(self) -> None:
        """换了版本就是另一本书：清单登记新的 sha256 之后，旧的页文本被重新提取。"""
        self.extract()
        make_pdf(self.ws.main, ["A rewritten edition talks about drop knees."])
        self.ws.write_catalog(climbing_bible=dict(sha256=sha256_file(self.ws.main)))
        code, out, err = self.extract()
        self.assertEqual(code, 0, out + err)
        self.assertIn("extracted     climbing-bible", out)
        self.assertEqual([row["text"] for row in self.ws.pages("climbing-bible")],
                         ["A rewritten edition talks about drop knees."])

    def test_extract_refuses_a_changed_pdf_until_it_is_registered_again(self) -> None:
        """文件内容变了但清单没改：这份 PDF 不再是登记过的那本书，旧缓存原样保留。"""
        self.extract()
        make_pdf(self.ws.main, ["An unregistered replacement edition."])
        code, out, err = self.extract()
        self.assertEqual(code, 0, out + err)
        self.assertIn("uncatalogued  main.pdf", out)
        self.assertIn("missing       climbing-bible", out)
        self.assertEqual(len(self.ws.pages("climbing-bible")), len(MAIN_PAGES))

    def test_extract_force_rebuilds_every_licensed_book(self) -> None:
        self.extract()
        code, out, err = self.extract("--force")
        self.assertEqual(code, 0, out + err)
        statuses = [line.split()[0] for line in out.splitlines() if line.strip() and not line.startswith("缓存")]
        self.assertEqual(statuses.count("extracted"), 4, out)

    def test_books_dir_falls_back_to_the_workspace_environment_variable(self) -> None:
        code, out, err = self.run_cli("book_pages.py", "extract", "--catalog", str(self.ws.catalog),
                                      env={"CLIMBING_WORKSPACE": str(self.ws.root)})
        self.assertEqual(code, 0, out + err)
        self.assertTrue((self.ws.cache_dir / "climbing-bible.pages.jsonl").is_file())

    def test_without_books_dir_or_workspace_it_explains_how_to_point_at_the_books(self) -> None:
        code, out, err = self.run_cli("book_pages.py", "extract", "--catalog", str(self.ws.catalog))
        self.assertEqual(code, 2, out + err)
        self.assertIn("CLIMBING_WORKSPACE", err)

    def test_extract_fails_when_no_licensed_pdf_is_present(self) -> None:
        self.ws.write_catalog(climbing_bible=dict(license="unregistered"),
                              climbing_bible_practical_exercises=dict(license="unregistered"),
                              climbing_bible_managing_injuries=dict(license="unregistered"),
                              mountain_craft_1920=dict(license="unregistered"))
        code, out, err = self.extract()
        self.assertEqual(code, 2, out + err)
        self.assertFalse(self.ws.cache_dir.exists() and any(self.ws.cache_dir.glob("*.pages.jsonl")))


if __name__ == "__main__":
    unittest.main()
