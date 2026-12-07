"""highlight.py：账本词 × glossary → terms.json（术语高亮，供 HUD 用）。

用法：python -B -m unittest discover -s skills/capabilities/climbing-transcribe/tests
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from support import load_script, read_json, run_cli, write, write_json

highlight = load_script("highlight")

GLOSSARY = "三点平衡、贴墙、挂脚、高脚、侧身高脚、换脚、勾脚、交叉脚、Dyno\n"


def word(gid, text, start, end, **extra):
    return {"gid": gid, "text": text, "start": start, "end": end, **extra}


def ledger(*words):
    return {"engine": "whisperx", "words": list(words)}


def cue(cid, *words):
    return {"id": cid, "start": words[0]["start"], "end": words[-1]["end"],
            "reason": "start", "text": "", "words": list(words)}


WORDS = [
    word(0, "我们", 0.431, 1.112), word(1, "先", 1.112, 1.252),
    word(2, "挂脚", 1.252, 1.6), word(3, "再", 1.7, 1.8), word(4, "贴墙", 1.8, 2.2),
]


class FindHits(unittest.TestCase):
    def test_each_kept_word_containing_a_term_yields_one_hit(self):
        """账本里出现热词的词各记一条：词本身、它的 gid 与时间原样带过来；单个词的 gid_end 就是 gid。"""
        doc = highlight.find_hits(ledger(*WORDS), [cue(1, *WORDS)], GLOSSARY)
        self.assertEqual(doc["terms"], [
            {"term": "挂脚", "gid": 2, "gid_end": 2, "start": 1.252, "end": 1.6, "cue": 1},
            {"term": "贴墙", "gid": 4, "gid_end": 4, "start": 1.8, "end": 2.2, "cue": 1},
        ])
        self.assertEqual((doc["n_glossary"], doc["n_kept"]), (9, 5))

    def test_longest_term_wins_inside_a_word_and_punctuation_is_ignored(self):
        """一个词命中多个热词时取最长的；词尾标点不影响命中；已删词不算。"""
        words = [word(0, "侧身高脚，", 0.1, 0.5), word(1, "挂脚", 0.6, 0.8, dropped=True, reason="filler_a")]
        doc = highlight.find_hits(ledger(*words), [], GLOSSARY)
        self.assertEqual([hit["term"] for hit in doc["terms"]], ["侧身高脚"])
        self.assertEqual(doc["terms"][0]["gid_end"], 0)
        self.assertIsNone(doc["terms"][0]["cue"])           # 没给字幕条就是 None
        self.assertEqual(doc["n_kept"], 1)

    def test_two_terms_in_one_word_are_listed_left_to_right(self):
        """同一个词里两处不重叠的热词各记一条，按出现先后。"""
        words = [word(0, "换脚勾脚", 0.0, 0.9)]
        doc = highlight.find_hits(ledger(*words), [], GLOSSARY)
        self.assertEqual([hit["term"] for hit in doc["terms"]], ["换脚", "勾脚"])
        self.assertEqual({(hit["gid"], hit["gid_end"], hit["start"], hit["end"]) for hit in doc["terms"]},
                         {(0, 0, 0.0, 0.9)})

    def test_term_split_by_segmentation_is_matched_over_the_adjacent_words(self):
        """分词把热词切开（交叉｜脚）时，相邻的词拼起来恰好是热词也算命中：
        时间跨这几词，gid 记首词、gid_end 记末词，cue 取首词所在的字幕条。"""
        words = [word(0, "然后", 0.0, 0.2), word(1, "交叉", 0.2, 0.4), word(2, "脚", 0.4, 0.6),
                 word(3, "回来", 0.6, 0.9)]
        cues = [cue(1, words[0]), cue(2, *words[1:])]
        doc = highlight.find_hits(ledger(*words), cues, GLOSSARY)
        self.assertEqual(doc["terms"], [
            {"term": "交叉脚", "gid": 1, "gid_end": 2, "start": 0.2, "end": 0.6, "cue": 2}])

    def test_longest_adjacent_match_wins(self):
        """「侧身｜高脚」既能拼成「侧身高脚」，单独的「高脚」也是热词：取最长的，不重复记。"""
        words = [word(0, "侧身", 0.0, 0.3), word(1, "高脚", 0.3, 0.6)]
        doc = highlight.find_hits(ledger(*words), [], GLOSSARY)
        self.assertEqual([(hit["term"], hit["gid"], hit["gid_end"], hit["start"], hit["end"])
                          for hit in doc["terms"]], [("侧身高脚", 0, 1, 0.0, 0.6)])

    def test_split_term_still_matches_across_a_dropped_filler(self):
        """词与词之间夹着一个被删的语气词，说出来的仍是连着的一句，照样拼得上。"""
        words = [word(0, "交叉", 0.0, 0.2), word(1, "那个", 0.2, 0.4, dropped=True, reason="filler_a"),
                 word(2, "脚", 0.4, 0.6)]
        doc = highlight.find_hits(ledger(*words), [], GLOSSARY)
        self.assertEqual([(hit["term"], hit["gid"], hit["gid_end"]) for hit in doc["terms"]],
                         [("交叉脚", 0, 2)])

    def test_partial_words_are_not_glued(self):
        """只有整词相接才算：「地站｜起来」里藏着「站起来」，但「站」不在词首，不记。"""
        words = [word(0, "往下沉", 0.0, 0.3), word(1, "地站", 0.3, 0.5), word(2, "起来", 0.5, 0.7)]
        doc = highlight.find_hits(ledger(*words), [], GLOSSARY + "站起来\n")
        self.assertEqual(doc["terms"], [])

    def test_latin_terms_ignore_case_and_width(self):
        """拉丁词不分大小写、全半角。"""
        words = [word(0, "dyno", 0.0, 0.3), word(1, "Ｄｙｎｏ", 0.4, 0.7)]
        doc = highlight.find_hits(ledger(*words), [], GLOSSARY)
        self.assertEqual([(hit["term"], hit["gid_end"]) for hit in doc["terms"]], [("Dyno", 0), ("Dyno", 1)])


class HighlightCli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        write_json(self.tmp / "transcript.json", ledger(*WORDS))
        write_json(self.tmp / "cues.json", [cue(1, *WORDS)])
        (self.tmp / "glossary.txt").write_text(GLOSSARY, encoding="utf-8", newline="\n")

    def test_cli_writes_terms_json_next_to_the_ledger(self):
        result = run_cli("highlight", "--transcript", str(self.tmp / "transcript.json"),
                         "--cues", str(self.tmp / "cues.json"),
                         "--glossary", str(self.tmp / "glossary.txt"), "--outdir", str(self.tmp))
        self.assertEqual(result.returncode, 0, result.stderr)
        doc = read_json(self.tmp / "terms.json")
        self.assertEqual([hit["term"] for hit in doc["terms"]], ["挂脚", "贴墙"])

    def test_cli_exit_1_on_unreadable_inputs(self):
        """账本读不出、字幕条不是数组：退出码 1，不写 terms.json。"""
        write(self.tmp / "bad.json", "{not json")
        (self.tmp / "object_cues.json").write_text('{"cues": []}', encoding="utf-8")
        common = ("--glossary", str(self.tmp / "glossary.txt"), "--outdir", str(self.tmp / "out"))
        result = run_cli("highlight", "--transcript", str(self.tmp / "bad.json"),
                         "--cues", str(self.tmp / "cues.json"), *common)
        self.assertEqual(result.returncode, 1)
        result = run_cli("highlight", "--transcript", str(self.tmp / "transcript.json"),
                         "--cues", str(self.tmp / "object_cues.json"), *common)
        self.assertEqual(result.returncode, 1)
        self.assertIn("cues", result.stderr)
        self.assertFalse((self.tmp / "out" / "terms.json").exists())

    def test_malformed_cue_or_word_is_reported_not_crashed(self):
        """字幕条缺 words、账本词缺时间：退出码 1 并指到第几条，而不是抛一屏 traceback。"""
        common = ("--glossary", str(self.tmp / "glossary.txt"), "--outdir", str(self.tmp / "out"))
        write_json(self.tmp / "no_words.json", [cue(1, WORDS[0]), {"id": 2, "start": 0.0, "end": 1.0}])
        result = run_cli("highlight", "--transcript", str(self.tmp / "transcript.json"),
                         "--cues", str(self.tmp / "no_words.json"), *common)
        self.assertEqual(result.returncode, 1)
        self.assertIn("第 2 条", result.stderr)
        write_json(self.tmp / "no_time.json", {"words": [{"gid": 0, "text": "挂脚", "start": 1.0}]})
        result = run_cli("highlight", "--transcript", str(self.tmp / "no_time.json"),
                         "--cues", str(self.tmp / "cues.json"), *common)
        self.assertEqual(result.returncode, 1)
        self.assertIn("gid 0", result.stderr)


if __name__ == "__main__":
    unittest.main()
