"""retrieve.py 的接缝：书源检索只通过命令行观察——范围、命中结构、排序、输出文件与退出码。"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from narration_fixtures import WorkspaceCase  # noqa: E402


class RetrieveTest(WorkspaceCase):
    def setUp(self) -> None:
        super().setUp()
        code, out, err = self.run_cli("book_pages.py", "extract", "--catalog", str(self.ws.catalog),
                                      "--books-dir", str(self.ws.books_dir))
        self.assertEqual(code, 0, out + err)
        self.out = self.ws.root / "project" / "knowledge"

    def retrieve(self, *args: str, env: dict | None = None):
        return self.run_cli("retrieve.py", "--catalog", str(self.ws.catalog), "--books-dir", str(self.ws.books_dir),
                            *args, env=env)

    def retrieve_json(self, *args: str) -> tuple[int, str, str, dict, str]:
        target = self.out / "retrieval.json"
        code, out, err = self.retrieve(*args, "-o", str(target))
        return code, out, err, json.loads(target.read_text(encoding="utf-8")), err

    def test_default_search_covers_only_the_two_default_volumes(self) -> None:
        """默认只搜两卷：伤病管理与公版书即使缓存里有、页上有这个词也不出现。"""
        code, out, err, result, _ = self.retrieve_json("--tech", "drop_knee")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(result["books"], ["climbing-bible", "climbing-bible-practical-exercises"])
        self.assertEqual({hit["book"] for hit in result["hits"]},
                         {"climbing-bible", "climbing-bible-practical-exercises"})
        self.assertNotIn("forced", json.dumps(result, ensure_ascii=False))

    def test_a_hit_names_the_pages_it_covers_and_the_pages_that_matched(self) -> None:
        """命中页各带一页上下文，重叠的合成一段；引用时用得到书 id、页码范围、章节与原文。"""
        code, out, err, result, _ = self.retrieve_json("--keyword", "drop knee", "--context", "1")
        self.assertEqual(code, 0, out + err)
        main = [hit for hit in result["hits"] if hit["book"] == "climbing-bible"]
        self.assertEqual(len(main), 1)
        hit = main[0]
        self.assertEqual((hit["page"], hit["page_to"], hit["hit_pages"]), (1, 5, [2, 4]))
        self.assertEqual(hit["chapter"], "Twisting")
        self.assertEqual(hit["keywords"], ["drop knee"])
        self.assertIn("[p.2 · Twisting]\nTurn the hips into the wall to reach further. A drop knee is an extreme twist.", hit["text"])
        self.assertIn("[p.4 · Chapter Two]\nThe drop-knee position loads the hip in internal rotation.", hit["text"])
        exercises = [hit for hit in result["hits"] if hit["book"] == "climbing-bible-practical-exercises"][0]
        self.assertEqual((exercises["page"], exercises["page_to"], exercises["chapter"]), (1, 2, ""))

    def test_english_keywords_match_whole_words_and_tolerate_endings(self) -> None:
        """英文词按整词匹配并容忍词尾（flag 命中 Flagging、twist 命中 twisting、drop knee 命中 drop-knee），
        但不命中合成词（hold 不命中 foothold）。"""
        code, out, err, result, _ = self.retrieve_json("--keyword", "flag", "hold", "--context", "0")
        self.assertEqual(code, 0, out + err)
        self.assertEqual([(hit["book"], hit["hit_pages"], hit["keywords"]) for hit in result["hits"]],
                         [("climbing-bible", [5], ["flag", "hold"])])
        code, out, err, result, _ = self.retrieve_json("--keyword", "twist", "--context", "0")
        self.assertEqual(code, 0, out + err)
        self.assertEqual([(hit["book"], hit["hit_pages"]) for hit in result["hits"]],
                         [("climbing-bible", [2]), ("climbing-bible-practical-exercises", [1])])
        code, out, err, result, _ = self.retrieve_json("--keyword", "drop-knee", "--context", "0")
        self.assertEqual(code, 0, out + err)
        # 不带上下文时两个命中页各成一段
        self.assertEqual([hit["hit_pages"] for hit in result["hits"] if hit["book"] == "climbing-bible"], [[2], [4]])

    def test_pages_with_more_matches_rank_first_and_max_hits_keeps_the_best(self) -> None:
        code, out, err, result, _ = self.retrieve_json("--keyword", "balance", "hold", "--context", "0", "--max-hits", "1")
        self.assertEqual(code, 0, out + err)
        hit = result["hits"][0]
        self.assertEqual((hit["book"], hit["hit_pages"], hit["keywords"]), ("climbing-bible", [5], ["balance", "hold"]))

    def test_include_adds_other_licensed_books_and_exclude_drops_one(self) -> None:
        code, out, err, result, _ = self.retrieve_json("--keyword", "drop knee", "--context", "0",
                                                       "--include", "climbing-bible-managing-injuries", "mountain-craft-1920")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(result["books"], ["climbing-bible", "climbing-bible-practical-exercises",
                                           "climbing-bible-managing-injuries", "mountain-craft-1920"])
        # 公版书 mountain-craft-1920 在范围里但页上没有这个词，所以不出现在命中里
        self.assertEqual(list(dict.fromkeys(hit["book"] for hit in result["hits"])),
                         ["climbing-bible", "climbing-bible-practical-exercises", "climbing-bible-managing-injuries"])
        code, out, err, result, _ = self.retrieve_json("--keyword", "drop knee", "--exclude", "climbing-bible")
        self.assertEqual(result["books"], ["climbing-bible-practical-exercises"])

    def test_include_refuses_a_book_without_a_license_basis(self) -> None:
        code, out, err = self.retrieve("--keyword", "drop knee", "--include", "training-for-bouldering-102")
        self.assertEqual(code, 2, out + err)
        self.assertIn("book_catalog.json", err)
        self.assertNotIn("Drop knee advice", out)

    def test_unknown_book_id_is_a_usage_error(self) -> None:
        for option in ("--include", "--exclude"):
            with self.subTest(option=option):
                code, out, err = self.retrieve("--keyword", "drop knee", option, "nobody")
                self.assertEqual(code, 2, out + err)
                self.assertIn("书源清单里没有「nobody」", err)

    def test_a_searched_book_without_cache_tells_you_to_extract_first(self) -> None:
        (self.ws.cache_dir / "climbing-bible-practical-exercises.pages.jsonl").unlink()
        code, out, err = self.retrieve("--keyword", "drop knee")
        self.assertEqual(code, 3, out + err)
        self.assertIn("book_pages.py extract", err)

    def test_without_search_terms_it_is_a_usage_error(self) -> None:
        code, out, err = self.retrieve()
        self.assertEqual(code, 2, out + err)
        self.assertIn("--tech", err)
        code, out, err = self.retrieve("--tech", "no_such_tech")
        self.assertEqual(code, 2, out + err)

    def test_no_hit_is_not_an_error_and_says_so(self) -> None:
        target = self.out / "nothing.md"
        code, out, err = self.retrieve("--keyword", "snowstorm", "-o", str(target))
        self.assertEqual(code, 0, out + err)
        self.assertIn("snowstorm", out)
        self.assertIn("通用生物力学", out)
        self.assertIn("没有命中", target.read_text(encoding="utf-8"))

    def test_markdown_output_reads_page_by_page(self) -> None:
        target = self.out / "retrieval.md"
        code, out, err = self.retrieve("--keyword", "drop knee", "--context", "0", "-o", str(target))
        self.assertEqual(code, 0, out + err)
        text = target.read_text(encoding="utf-8")
        self.assertIn("检索词：drop knee", text)
        self.assertIn("## The Climbing Bible · p.2", text)
        self.assertIn("[p.2 · Twisting]", text)
        self.assertIn("A drop knee is an extreme twist.", text)
        self.assertIn("## The Climbing Bible: Practical Exercises · p.1", text)

    def test_list_books_shows_what_is_default_and_what_is_refused(self) -> None:
        code, out, err = self.retrieve("--list-books")
        self.assertEqual(code, 0, out + err)
        self.assertIn("climbing-bible", out)
        self.assertIn("all-rights-reserved", out)
        self.assertIn("unregistered", out)
        self.assertIn("training-for-bouldering-102", out)


if __name__ == "__main__":
    unittest.main()
