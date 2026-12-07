"""highlight.py：账本词 × glossary → terms.json（术语高亮，供 HUD 用）。

用法：python -B -m unittest discover -s skills/capabilities/climbing-transcribe/tests
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from support import load_script, read_json, run_cli, write, write_json

highlight = load_script("highlight")

GLOSSARY = "三点平衡\n贴墙\n挂脚\n高脚\n侧身高脚\n换脚\n勾脚\nDyno\n"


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
        """账本里出现热词的词各记一条：词本身、它的 gid 与时间原样带过来。"""
        doc = highlight.find_hits(ledger(*WORDS), [cue(1, *WORDS)], GLOSSARY)
        self.assertEqual(doc["terms"], [
            {"term": "挂脚", "gid": 2, "start": 1.252, "end": 1.6, "cue": 1},
            {"term": "贴墙", "gid": 4, "start": 1.8, "end": 2.2, "cue": 1},
        ])
        self.assertEqual((doc["n_glossary"], doc["n_kept"]), (8, 5))

    def test_longest_term_wins_inside_a_word_and_punctuation_is_ignored(self):
        """一个词命中多个热词时取最长的；词尾标点不影响命中；已删词不算。"""
        words = [word(0, "侧身高脚，", 0.1, 0.5), word(1, "挂脚", 0.6, 0.8, dropped=True, reason="filler_a")]
        doc = highlight.find_hits(ledger(*words), [], GLOSSARY)
        self.assertEqual([hit["term"] for hit in doc["terms"]], ["侧身高脚"])
        self.assertIsNone(doc["terms"][0]["cue"])           # 没给字幕条就是 None
        self.assertEqual(doc["n_kept"], 1)

    def test_two_terms_in_one_word_are_listed_left_to_right(self):
        """同一个词里两处不重叠的热词各记一条，按出现先后。"""
        words = [word(0, "换脚勾脚", 0.0, 0.9)]
        doc = highlight.find_hits(ledger(*words), [], GLOSSARY)
        self.assertEqual([hit["term"] for hit in doc["terms"]], ["换脚", "勾脚"])
        self.assertEqual({(hit["gid"], hit["start"], hit["end"]) for hit in doc["terms"]}, {(0, 0.0, 0.9)})

    def test_terms_are_not_matched_across_words(self):
        """只按词匹配：「侧身」「高脚」分成两个词时，不拼成「侧身高脚」。"""
        words = [word(0, "侧身", 0.0, 0.3), word(1, "高脚", 0.3, 0.6)]
        doc = highlight.find_hits(ledger(*words), [], GLOSSARY)
        self.assertEqual([hit["term"] for hit in doc["terms"]], ["高脚"])

    def test_latin_terms_ignore_case_and_width(self):
        """拉丁词不分大小写、全半角。"""
        words = [word(0, "dyno", 0.0, 0.3), word(1, "Ｄｙｎｏ", 0.4, 0.7)]
        doc = highlight.find_hits(ledger(*words), [], GLOSSARY)
        self.assertEqual([hit["term"] for hit in doc["terms"]], ["Dyno", "Dyno"])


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
