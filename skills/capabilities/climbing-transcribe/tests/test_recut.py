"""recut.py 公共 CLI：审核文本保留、两行/时长硬门、原子失败与 terms 联动。"""
from __future__ import annotations

import hashlib
import json
import math
import tempfile
import unittest
from pathlib import Path

from support import load_script, read_json, run_cli, write, write_json

recut = load_script("recut")


def make_ledger(texts, step=0.5, start=0.0):
    words = []
    for index, text in enumerate(texts):
        words.append({"gid": index, "text": text,
                      "start": round(start + index * step, 3),
                      "end": round(start + (index + 1) * step, 3)})
    return {"engine": "whisperx", "model": "test", "language": "zh",
            "audio": "unused", "duration": start + len(texts) * step,
            "stats": {"n_words": len(words)}, "inputs": {}, "words": words}


def old_cue(cid, text, ledger, first, last=None):
    selected = ledger["words"][first:(last + 1 if last is not None else first + 1)]
    return {"id": cid, "start": selected[0]["start"], "end": selected[-1]["end"],
            "reason": "start", "text": text,
            "words": [dict(word, punct_after="") for word in selected]}


class RecutCli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.outdir = self.tmp / "out"
        self.glossary = write(self.tmp / "glossary.txt", "挂脚、贴墙、反提、交叉脚\n")

    def call(self, ledger, *extra, cues=None, outdir=None):
        transcript = write_json(self.tmp / "transcript.json", ledger)
        args = ["--transcript", str(transcript), "--glossary", str(self.glossary),
                "--outdir", str(outdir or self.outdir), "--font-px", "100",
                "--content-width-px", "300", "--max-lines", "2", "--max-dur", "7",
                "--min-dur", "0"]
        if cues is not None:
            old_path = write_json(self.tmp / "old-cues.json", cues)
            args += ["--cues", str(old_path)]
        return run_cli("recut", *args, *extra)

    def test_public_cli_writes_four_outputs_with_two_line_and_word_time_gates(self):
        ledger = make_ledger(list("甲 乙 丙 丁 戊 己 庚 辛 壬 癸"), step=0.75)
        result = self.call(ledger, "--content-width-px", "250", "--max-dur", "3.2")
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ("cues.json", "subtitles.srt", "terms.json", "recut_report.json"):
            self.assertTrue((self.outdir / name).is_file(), name)
        cues = read_json(self.outdir / "cues.json")
        self.assertGreater(len(cues), 1)
        self.assertLessEqual(max(cue["line_count"] for cue in cues), 2)
        self.assertLessEqual(max(cue["end"] - cue["start"] for cue in cues), 3.2 + 1e-6)
        self.assertTrue(all(cue["start"] == cue["words"][0]["start"] and
                            cue["end"] == cue["words"][-1]["end"] for cue in cues))
        self.assertTrue(all(cue["text"] == "".join(word["text"] + word["punct_after"]
                                                   for word in cue["words"]) for cue in cues))
        self.assertTrue(all(cue["reason"] in recut.REASONS for cue in cues))
        self.assertNotIn("cut_long_silence", {cue["reason"] for cue in cues})  # gap=0，无音频证据
        report = read_json(self.outdir / "recut_report.json")
        self.assertEqual(report["checks"]["layout"]["pass_rate"], 1.0)
        self.assertEqual(report["checks"]["text_integrity"]["passed"], True)
        self.assertEqual(report["silence_quality"]["zero_gap_long_silence_claims"], 0)
        self.assertIsNone(report["semantic_quality"]["pass_rate"])
        srt = (self.outdir / "subtitles.srt").read_text(encoding="utf-8")
        self.assertIn(f"00:00:00,000 --> {recut.srt_time(cues[0]['end'])}", srt)

    def test_overlong_cue_is_split_by_word_derived_duration(self):
        ledger = make_ledger(list("甲 乙 丙 丁 戊"), step=0.6)
        result = self.call(ledger, "--max-dur", "1.1", "--content-width-px", "1000")
        self.assertEqual(result.returncode, 0, result.stderr)
        cues = read_json(self.outdir / "cues.json")
        self.assertEqual(len(cues), 9)  # 两个 ASR 单元已 1.2s，必须逐单元一条
        self.assertTrue(all(cue["end"] - cue["start"] <= 1.1 for cue in cues))
        self.assertEqual([cue["end"] for cue in cues], [word["end"] for word in ledger["words"]])

    def test_protected_tokens_never_cross_a_cue_or_line(self):
        text = "难度5.10c和10c见https://x.cn/a?x=1.2或a@b.co与Dyno。"
        ledger = make_ledger(list(text), step=0.04)
        result = self.call(ledger, "--content-width-px", "1120", "--max-dur", "7")
        self.assertEqual(result.returncode, 0, result.stderr)
        cues = read_json(self.outdir / "cues.json")
        self.assertEqual("".join(cue["text"] for cue in cues), text)
        for token in ("5.10c", "10c", "1.2", "https://x.cn/a?x=1.2", "a@b.co", "Dyno"):
            with self.subTest(token):
                self.assertEqual(sum(token in cue["text"] for cue in cues), 1)
                self.assertEqual(sum(token in line for cue in cues for line in cue["lines"]), 1)
        report = read_json(self.outdir / "recut_report.json")
        self.assertTrue(report["checks"]["protected_tokens"]["passed"])
        self.assertTrue(all(item["intact"] for item in report["checks"]["protected_tokens"]["tokens"]))

    def test_jieba_chinese_words_never_cross_a_cue_or_line(self):
        """这样/后面/然后都是完整原子；窄行宽也不能把它们按 ASR 单字拆开。"""
        text = "甲这样乙后面丙然后丁左脚"
        ledger = make_ledger(list(text), step=0.1)
        result = self.call(ledger, "--content-width-px", "250", "--max-dur", "7")
        self.assertEqual(result.returncode, 0, result.stderr)
        cues = read_json(self.outdir / "cues.json")
        self.assertEqual("".join(cue["text"] for cue in cues), text)
        self.assertLessEqual(max(cue["line_count"] for cue in cues), 2)
        for token in ("这样", "后面", "然后", "左脚"):
            with self.subTest(token):
                self.assertEqual(sum(token in cue["text"] for cue in cues), 1)
                self.assertEqual(sum(token in line for cue in cues for line in cue["lines"]), 1)
        report = read_json(self.outdir / "recut_report.json")
        tokens = {item["text"]: item for item in report["checks"]["protected_tokens"]["tokens"]}
        self.assertEqual(report["checks"]["protected_tokens"]["segmenter"],
                         "jieba.lcut + glossary + Chinese compounds + ASCII atoms")
        for token in ("这样", "后面", "然后"):
            self.assertIn("chinese", tokens[token]["kind"])
            self.assertTrue(tokens[token]["intact"])
        self.assertIn("phrase", tokens["左脚"]["kind"])
        self.assertTrue(tokens["左脚"]["intact"])

    def test_reviewed_text_wins_and_common_duplicate_gid_is_repaired(self):
        ledger = make_ledger(list("嗯点墙"), step=0.3)
        # 旧 cue 1/2 都把 gid 1 装进 words，但审核文本没有重复字。
        cues = [old_cue(10, "嗯。", ledger, 0, 1), old_cue(20, "蹬墙", ledger, 1, 2)]
        result = self.call(ledger, "--content-width-px", "250", cues=cues)
        self.assertEqual(result.returncode, 0, result.stderr)
        output = read_json(self.outdir / "cues.json")
        self.assertEqual("".join(cue["text"] for cue in output), "嗯。蹬墙")
        gids = [word["gid"] for cue in output for word in cue["words"]]
        self.assertEqual(gids, [0, 1, 2])
        self.assertFalse(any(cue["text"].startswith("。") for cue in output))
        report = read_json(self.outdir / "recut_report.json")
        self.assertEqual(report["original_cue_count"], 2)
        self.assertEqual([item["text"] for item in report["source_cues"]], ["嗯。", "蹬墙"])
        self.assertEqual(report["repairs"]["duplicate_gids"][0]["gid"], 1)
        self.assertFalse(report["source_cues"][1]["text_matches_raw_words"])

    def test_terms_are_recomputed_against_new_sequential_cue_ids(self):
        ledger = make_ledger(["挂", "脚", "贴", "墙"], step=0.5)
        cues = [old_cue(99, "挂脚贴墙", ledger, 0, 3)]
        result = self.call(ledger, "--max-dur", "1.0", "--content-width-px", "1000", cues=cues)
        self.assertEqual(result.returncode, 0, result.stderr)
        output = read_json(self.outdir / "cues.json")
        terms = read_json(self.outdir / "terms.json")
        self.assertEqual([cue["id"] for cue in output], [1, 2])
        self.assertEqual([(hit["term"], hit["cue"]) for hit in terms["terms"]],
                         [("挂脚", 1), ("贴墙", 2)])
        self.assertNotIn(99, {hit["cue"] for hit in terms["terms"]})

    def test_terms_are_recomputed_with_their_sections_from_the_lexicon(self):
        """recut 重算 terms 时也读 glossary 旁边的 sections.json（lexicon 写的分节表）：命中带 section，
        报告记下分节表的路径与哈希、带分节的命中数；没有 sections.json 的项目照旧不带 section。"""
        ledger = make_ledger(["挂", "脚", "贴", "墙"], step=0.5)
        cues = [old_cue(99, "挂脚贴墙", ledger, 0, 3)]
        result = self.call(ledger, "--max-dur", "1.0", "--content-width-px", "1000", cues=cues)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(all("section" not in hit for hit in read_json(self.outdir / "terms.json")["terms"]))
        report = read_json(self.outdir / "recut_report.json")
        self.assertEqual((report["terms"]["with_section"], report["inputs"]["sections"]), (0, None))

        write_json(self.tmp / "sections.json", {"挂脚": "术语", "贴墙": "术语", "交叉脚": "专名"})
        result = self.call(ledger, "--max-dur", "1.0", "--content-width-px", "1000", cues=cues,
                           outdir=self.tmp / "with-sections")
        self.assertEqual(result.returncode, 0, result.stderr)
        terms = read_json(self.tmp / "with-sections" / "terms.json")
        self.assertEqual([(hit["term"], hit["section"]) for hit in terms["terms"]],
                         [("挂脚", "术语"), ("贴墙", "术语")])
        report = read_json(self.tmp / "with-sections" / "recut_report.json")
        self.assertEqual(report["terms"]["with_section"], 2)
        self.assertEqual(report["inputs"]["sections"], {
            "path": str((self.tmp / "sections.json").resolve()),
            "sha256": hashlib.sha256((self.tmp / "sections.json").read_bytes()).hexdigest()})

    def test_a_malformed_sections_json_fails_the_batch_before_writing(self):
        """sections.json 坏了：退出码 1、指到文件，四件产物一个都不写。"""
        write(self.tmp / "sections.json", '["挂脚"]')
        ledger = make_ledger(["挂", "脚"], step=0.5)
        result = self.call(ledger, cues=[old_cue(1, "挂脚", ledger, 0, 1)], outdir=self.tmp / "fresh")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("sections.json", result.stderr)
        self.assertFalse((self.tmp / "fresh").exists() and any((self.tmp / "fresh").iterdir()))

    def test_reading_floor_merges_only_when_merge_does_not_need_three_lines(self):
        # 强句号先形成短 cue；合并后两行容得下，阅读地板执行一次真实合并。
        short = make_ledger(list("短。然后好"), step=0.2)
        result = self.call(short, "--min-dur", "1", "--content-width-px", "350")
        self.assertEqual(result.returncode, 0, result.stderr)
        cues = read_json(self.outdir / "cues.json")
        self.assertEqual(len(cues), 1)
        self.assertLessEqual(cues[0]["line_count"], 2)
        self.assertEqual(read_json(self.outdir / "recut_report.json")["reading_floor"]["merge_count"], 1)

        # 合并“短。”与下一段会超过两行：短条如实保留，绝不为了地板回到三行。
        crowded = make_ledger(list("短。然后山水风花月雪"), step=0.2)
        other = self.tmp / "crowded"
        result = self.call(crowded, "--min-dur", "1", "--content-width-px", "250", outdir=other)
        self.assertEqual(result.returncode, 0, result.stderr)
        cues = read_json(other / "cues.json")
        self.assertLessEqual(max(cue["line_count"] for cue in cues), 2)
        self.assertLessEqual(max(len(cue["lines"]) for cue in cues), 2)
        report = read_json(other / "recut_report.json")
        self.assertTrue(report["checks"]["layout"]["passed"])

    def test_unsplittable_token_fails_atomically_and_names_cue_token_gid(self):
        token = "https://example.com/very/long"
        ledger = make_ledger([token])
        cues = [old_cue(77, token, ledger, 0)]
        for name in ("cues.json", "subtitles.srt", "terms.json", "recut_report.json"):
            write(self.outdir / name, f"old-{name}")
        before = {path.name: path.read_bytes() for path in self.outdir.iterdir()}
        result = self.call(ledger, "--content-width-px", "100", cues=cues)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("source cue 77", result.stderr)
        self.assertIn("gid 0", result.stderr)
        self.assertIn(token, result.stderr)
        after = {path.name: path.read_bytes() for path in self.outdir.iterdir()}
        self.assertEqual(after, before)

        fresh = self.tmp / "fresh"
        result = self.call(ledger, "--content-width-px", "100", cues=cues, outdir=fresh)
        self.assertEqual(result.returncode, 2)
        self.assertFalse(any(fresh.iterdir()) if fresh.exists() else False)

    def test_single_atom_longer_than_max_duration_fails_without_new_outputs(self):
        ledger = make_ledger(["太长"], step=8.0)
        result = self.call(ledger, "--max-dur", "7", "--content-width-px", "1000")
        self.assertEqual(result.returncode, 2)
        self.assertIn("原子单元时长", result.stderr)
        self.assertFalse(self.outdir.exists() and any(self.outdir.iterdir()))


class SilenceEvidence(unittest.TestCase):
    def units(self, gap):
        return [{"text": "甲", "start": 0.0, "end": 1.0, "words": []},
                {"text": "乙", "start": 1.0 + gap, "end": 2.0 + gap, "words": []}]

    def audio(self):
        return {"status": "ok", "intervals": [{"start": 1.0, "end": 2.0, "duration": 1.0}]}

    def test_positive_gap_with_overlapping_detected_silence_is_long_silence(self):
        info = recut.boundary_information(self.units(1.0), 1, 0.3, 0.8, self.audio())
        self.assertEqual(info["reason"], "cut_long_silence")
        self.assertTrue(info["silence_evidence"]["meets_long_silence"])

    def test_zero_gap_is_never_long_silence_even_with_audio_interval(self):
        info = recut.boundary_information(self.units(0.0), 1, 0.3, 0.8, self.audio())
        self.assertNotEqual(info["reason"], "cut_long_silence")
        self.assertEqual(info["silence_evidence"]["gap_seconds"], 0)
        self.assertFalse(info["silence_evidence"]["meets_long_silence"])


if __name__ == "__main__":
    unittest.main()
