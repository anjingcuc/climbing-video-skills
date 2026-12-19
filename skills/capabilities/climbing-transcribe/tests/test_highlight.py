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

    def test_each_hit_records_the_dictionary_section_of_its_term(self):
        """给了分节表（lexicon 的 sections.json）：命中带上它的热词所属的分节；表里没有的词不带 section，
        不编一个。"""
        sections = {"挂脚": "术语", "Dyno": "专名"}
        words = [word(0, "挂脚", 0.0, 0.3), word(1, "dyno", 0.4, 0.7), word(2, "贴墙", 0.8, 1.1)]
        doc = highlight.find_hits(ledger(*words), [], GLOSSARY, sections=sections)
        self.assertEqual([(hit["term"], hit.get("section")) for hit in doc["terms"]],
                         [("挂脚", "术语"), ("Dyno", "专名"), ("贴墙", None)])
        self.assertEqual(highlight.unsectioned(GLOSSARY, sections), ["三点平衡", "贴墙", "高脚", "侧身高脚", "换脚", "勾脚", "交叉脚"])

    def test_without_sections_nothing_changes(self):
        """不给分节表：命中与从前一字不差，没有 section 键。"""
        self.assertEqual(highlight.find_hits(ledger(*WORDS), [cue(1, *WORDS)], GLOSSARY, sections=None),
                         highlight.find_hits(ledger(*WORDS), [cue(1, *WORDS)], GLOSSARY))
        self.assertNotIn("section", highlight.find_hits(ledger(*WORDS), [], GLOSSARY)["terms"][0])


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

    def test_without_sections_json_the_hits_carry_no_section_key(self):
        """glossary.txt 旁边没有 sections.json（旧项目、手写的 glossary）：产物与从前一字不差。"""
        result = run_cli("highlight", "--transcript", str(self.tmp / "transcript.json"),
                         "--cues", str(self.tmp / "cues.json"),
                         "--glossary", str(self.tmp / "glossary.txt"), "--outdir", str(self.tmp))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(all("section" not in hit for hit in read_json(self.tmp / "terms.json")["terms"]))
        self.assertNotIn("sections", result.stdout)

    def test_cli_marks_hits_with_the_sections_json_beside_the_glossary(self):
        """glossary.txt 旁边有 lexicon 写的 sections.json：命中带上它的热词所属的分节，stdout 报各分节几处；
        表里漏掉的热词提示一句（多半是 sections.json 旧了），命中它时不带 section。"""
        write_json(self.tmp / "sections.json", {"三点平衡": "术语", "贴墙": "术语", "挂脚": "术语",
                                                "高脚": "术语", "侧身高脚": "术语", "换脚": "术语",
                                                "勾脚": "术语", "交叉脚": "术语"})
        result = run_cli("highlight", "--transcript", str(self.tmp / "transcript.json"),
                         "--cues", str(self.tmp / "cues.json"),
                         "--glossary", str(self.tmp / "glossary.txt"), "--outdir", str(self.tmp))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([(hit["term"], hit["section"]) for hit in read_json(self.tmp / "terms.json")["terms"]],
                         [("挂脚", "术语"), ("贴墙", "术语")])
        self.assertIn("sections 术语 2、专名 0、项目 0 ← %s" % (self.tmp / "sections.json"), result.stdout)
        self.assertIn("WARN glossary 里有 1 个词在 sections.json 里没有分节：Dyno", result.stderr)

    def test_lexicon_then_highlight_carries_the_dictionary_sections_through(self):
        """真实流程：lexicon 从带两节的 DICT.md 出 glossary.txt 与 sections.json，highlight 按它标分节——
        口播高频术语是「术语」、线路 / 人名是「专名」、项目 fixes 的热词是「项目」。"""
        write(self.tmp / "DICT.md", "## 线路 / 人名\nTiffany · 霜老师\n\n## 口播高频术语\n挂脚 · 贴墙\n\n"
                                   "## 纠错映射\n点墙 => 蹬墙\n")
        fixes = write_json(self.tmp / "fixes.json", {"glossary": ["黑 V3"]})
        lexicon = run_cli("lexicon", "--dict", str(self.tmp / "DICT.md"), "--fixes", str(fixes),
                          "--outdir", str(self.tmp / "subs" / "lexicon"))
        self.assertEqual(lexicon.returncode, 0, lexicon.stderr)
        self.assertIn("sections 术语 2、专名 2、项目 1", lexicon.stdout)
        words = [word(0, "挂脚", 0.0, 0.3), word(1, "Tiffany", 0.4, 0.9), word(2, "V3", 1.0, 1.3),
                 word(3, "霜老师", 1.4, 2.0)]
        write_json(self.tmp / "transcript.json", ledger(*words))
        write_json(self.tmp / "cues.json", [cue(1, *words)])
        result = run_cli("highlight", "--transcript", str(self.tmp / "transcript.json"),
                         "--cues", str(self.tmp / "cues.json"),
                         "--glossary", str(self.tmp / "subs" / "lexicon" / "glossary.txt"),
                         "--outdir", str(self.tmp / "subs"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([(hit["term"], hit["section"]) for hit in read_json(self.tmp / "subs" / "terms.json")["terms"]],
                         [("挂脚", "术语"), ("Tiffany", "专名"), ("V3", "项目"), ("霜老师", "专名")])

    def test_malformed_sections_json_exits_1_and_writes_nothing(self):
        """sections.json 在却不是 {词: 分节} 对象：退出码 1、指到文件，不写 terms.json。"""
        write(self.tmp / "sections.json", "[\"挂脚\", \"术语\"]\n")
        result = run_cli("highlight", "--transcript", str(self.tmp / "transcript.json"),
                         "--cues", str(self.tmp / "cues.json"),
                         "--glossary", str(self.tmp / "glossary.txt"), "--outdir", str(self.tmp / "out"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("sections.json", result.stderr)
        self.assertFalse((self.tmp / "out" / "terms.json").exists())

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
