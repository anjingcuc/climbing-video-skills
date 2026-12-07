"""书源清单的接缝：scripts/book_catalog.json（机器读）与 references/books.md（人读）是同一份事实的两面。"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
CATALOG = SKILL / "scripts" / "book_catalog.json"
BOOKS_MD = SKILL / "references" / "books.md"
LICENSES = {"all-rights-reserved", "public-domain", "unregistered"}
REQUIRED = ("title", "authors", "year", "language", "file", "sha256", "license", "source", "default")


def load_catalog() -> dict:
    return json.loads(CATALOG.read_text(encoding="utf-8"))


def mentions(text: str, token: str) -> bool:
    return re.search(r"(?<![A-Za-z0-9_.-])" + re.escape(token) + r"(?![A-Za-z0-9_.-])", text) is not None


class BookCatalogTest(unittest.TestCase):
    def test_every_book_is_fully_registered(self) -> None:
        books = load_catalog()["books"]
        self.assertGreaterEqual(len(books), 6)
        for book_id, entry in books.items():
            with self.subTest(book=book_id):
                self.assertRegex(book_id, r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
                self.assertEqual(tuple(sorted(set(REQUIRED) - set(entry))), (), "缺字段")
                self.assertIn(entry["license"], LICENSES)
                self.assertIsInstance(entry["default"], bool)
                self.assertRegex(entry["sha256"], r"^[0-9a-f]{64}$")
                self.assertRegex(entry["file"], r"\.pdf$")
                self.assertTrue(entry["source"].strip())

    def test_default_books_are_the_two_climbing_bible_volumes(self) -> None:
        books = load_catalog()["books"]
        defaults = [book_id for book_id, entry in books.items() if entry["default"]]
        self.assertEqual(len(defaults), 2, defaults)
        for book_id in defaults:
            self.assertTrue(books[book_id]["title"].startswith("The Climbing Bible"), book_id)
            self.assertEqual(books[book_id]["license"], "all-rights-reserved")
        injuries = [entry for entry in books.values() if "Managing Injuries" in entry["title"]]
        self.assertEqual(len(injuries), 1)
        self.assertFalse(injuries[0]["default"])

    def test_books_reference_lists_every_catalog_book(self) -> None:
        text = BOOKS_MD.read_text(encoding="utf-8")
        for book_id, entry in load_catalog()["books"].items():
            with self.subTest(book=book_id):
                self.assertTrue(mentions(text, book_id), "books.md 没点名书 id")
                self.assertIn(entry["sha256"], text)
        for license_name in LICENSES:
            self.assertIn(license_name, text)


if __name__ == "__main__":
    unittest.main()
