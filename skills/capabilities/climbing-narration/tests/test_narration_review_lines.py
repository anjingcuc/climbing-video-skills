"""review_lines.py 的接缝：教练点评草稿 → 固定口播结构的逐句点评 → WAV + 时间轴。

点评的结构句（开场报个数、「做得比较好的是…」、「第N个可以改进的…：你现在…，正确的做法是…」）
只在这个脚本里有一份，草稿只写内容。合成与时间轴复用 tts.py 与 timeline.py；
单测用假引擎与单音夹具，不加载 IndexTTS2、不碰 GPU。
"""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

import jsonschema

from audio_fixtures import (
    CONTRACTS, ENGINE_RATE, TIMED_SCHEMA, AudioCase, FakeEngine, has_ffmpeg, load_scripts, read_json, silent_wav,
    wav_seconds, wav_shape, write_json,
)

load_scripts()
import narration_common as nc  # noqa: E402
import review_lines  # noqa: E402

ONE_SECOND_AT_DEFAULT_SPEED = 1.0 / 1.15
TOLERANCE = 0.03


def timed_errors(document: dict) -> list[str]:
    schema = json.loads((CONTRACTS / TIMED_SCHEMA).read_text(encoding="utf-8"))
    validator = jsonschema.validators.validator_for(schema)(schema)
    return [error.message for error in validator.iter_errors(document)]


def sample_draft(**changes) -> dict:
    draft = {
        "good": [{"point": "脚点踩得稳", "detail": "右脚全程踩在岩点上，没有虚点"}],
        "improve": [
            {"point": "出手时机", "now": "脚还没蹬直就先出手了", "correct": "先蹬直右腿，身体上去了再松手"},
            {"point": "重心跟进", "now": "手已经抓到点了，髋还留在下面", "correct": "手一到位就把髋转过去，让重心跟着上来"},
        ],
        "drill": "练习时先在地面做三遍慢动作，再上墙",
    }
    draft.update(changes)
    return draft


class BuildReviewTest(unittest.TestCase):
    """草稿 → 逐句点评：结构句由脚本生成，文案逐字来自草稿。"""

    def test_assembles_the_fixed_spoken_structure_in_order(self) -> None:
        review = review_lines.build_review(sample_draft())
        lines = review_lines.review_lines(review)

        self.assertEqual([line["role"] for line in lines], ["r0", "g1", "f1", "f2", "r9"])
        self.assertEqual(lines[0]["text"], "做得好的有一点，可以改进的有两点，我分开说。")
        self.assertEqual(lines[1]["text"], "做得比较好的是脚点踩得稳：右脚全程踩在岩点上，没有虚点。")
        self.assertEqual(lines[2]["text"], "第一个可以改进的，是出手时机：你现在脚还没蹬直就先出手了，"
                                          "正确的做法是先蹬直右腿，身体上去了再松手。")
        self.assertEqual(lines[3]["text"], "第二个可以改进的，是重心跟进：你现在手已经抓到点了，髋还留在下面，"
                                          "正确的做法是手一到位就把髋转过去，让重心跟着上来。")
        self.assertEqual(lines[4]["text"], "练习时先在地面做三遍慢动作，再上墙。")
        self.assertEqual([item["role"] for item in review["good"]], ["g1"])
        self.assertEqual([item["role"] for item in review["improve"]], ["f1", "f2"])

    def test_counts_and_ordinals_follow_the_draft_and_stray_punctuation_is_normalised(self) -> None:
        draft = sample_draft(
            good=[{"point": "脚点踩得稳。", "detail": " 右脚全程踩在岩点上。 "},
                  {"point": "节奏", "detail": "出手前停了半秒"}],
            improve=[{"point": "重心跟进", "now": "髋还留在下面。", "correct": "手一到位就把髋转过去"}],
            drill=None,
        )
        draft.pop("drill")
        lines = review_lines.review_lines(review_lines.build_review(draft))
        self.assertEqual([line["role"] for line in lines], ["r0", "g1", "g2", "f1"])
        self.assertEqual(lines[0]["text"], "做得好的有两点，可以改进的有一点，我分开说。")
        self.assertEqual(lines[1]["text"], "做得比较好的是脚点踩得稳：右脚全程踩在岩点上。")
        self.assertEqual(lines[2]["text"], "做得比较好的是节奏：出手前停了半秒。")
        self.assertEqual(lines[3]["text"], "第一个可以改进的，是重心跟进：你现在髋还留在下面，"
                                          "正确的做法是手一到位就把髋转过去。")

        three = sample_draft(
            good=[{"point": "甲", "detail": "好的一"}] * 3,
            improve=[{"point": "乙", "now": "现状", "correct": "改正"}] * 3)
        lines = review_lines.review_lines(review_lines.build_review(three))
        self.assertEqual(lines[0]["text"], "做得好的有三点，可以改进的有三点，我分开说。")
        self.assertEqual([line["role"] for line in lines], ["r0", "g1", "g2", "g3", "f1", "f2", "f3", "r9"])
        self.assertEqual(lines[6]["text"], "第三个可以改进的，是乙：你现在现状，正确的做法是改正。")


class BuildReviewGateTest(unittest.TestCase):
    """点评必须两头都说：至少一条做得好、至少一条可以改进，要改的必须有正确做法。"""

    def assert_refused(self, draft, *words: str) -> None:
        with self.assertRaises(nc.NarrationError) as caught:
            review_lines.build_review(draft)
        self.assertEqual(caught.exception.exit_code, 2)
        for word in words:
            self.assertIn(word, str(caught.exception))

    def test_a_draft_must_say_what_is_good_and_what_to_improve(self) -> None:
        for changes, words in (
            ({"good": []}, ("good",)), ({"improve": []}, ("improve",)),
            ({"improve": [{"point": "出手时机", "now": "脚还没蹬直就先出手了"}]}, ("correct",)),
            ({"improve": [{"point": " ", "now": "现状", "correct": "改正"}]}, ("point",)),
            ({"good": [{"point": "甲", "detail": "乙"}] * 4}, ("good", "最多")),
            ({"drill": "  "}, ("drill",)),
            ({"kicker": "多余字段"}, ("多余", "kicker")),
            ({"good": [{"point": "甲", "detail": "乙", "tone": "fix"}]}, ("多余", "tone")),
            ({"good": [{"point": "甲" * 21, "detail": "乙"}]}, ("point", "20")),
        ):
            with self.subTest(changes=changes):
                self.assert_refused(sample_draft(**changes), *words)
        for broken in ([], "点评", None):
            with self.subTest(draft=broken):
                self.assert_refused(broken, "对象")


class ProduceReviewCase(AudioCase):
    def setUp(self) -> None:
        super().setUp()
        self.out = self.tmp / "narration" / "review_crux_01"
        self.draft_path = write_json(self.tmp / "review.draft.json", sample_draft())

    def produce(self, **options):
        return review_lines.produce_review(self.draft_path, self.out, **options)


@unittest.skipUnless(has_ffmpeg(), "需要 ffmpeg（变速与裁静音）")
class ProduceReviewTest(ProduceReviewCase):
    def test_produces_review_json_cue_wavs_and_a_review_timeline(self) -> None:
        silent_wav(nc.reference_wav(self.out), 10.0, rate=22050)
        engine = FakeEngine(seconds=1.0)

        summary = self.produce(engine=engine)

        review = read_json(self.out / "review.json")
        self.assertEqual([item["role"] for item in review["good"] + review["improve"]], ["g1", "f1", "f2"])
        self.assertEqual(engine.calls, [["r0", "g1", "f1", "f2", "r9"]])
        self.assertEqual(summary["synthesized"], ["r0", "g1", "f1", "f2", "r9"])

        timed = read_json(self.out / "narration_timed.json")
        self.assertEqual(timed_errors(timed), [])
        self.assertEqual(timed["kind"], "review")
        self.assertNotIn("principle_id", timed)
        self.assertEqual(timed["speed"], 1.15)
        self.assertEqual([cue["role"] for cue in timed["cues"]], ["r0", "g1", "f1", "f2", "r9"])
        self.assertEqual(timed["cues"][1]["text"], "做得比较好的是脚点踩得稳：右脚全程踩在岩点上，没有虚点。")
        for cue in timed["cues"]:
            self.assertEqual(cue["wav"], f"wav/cue_{cue['role']}.wav")
            self.assertAlmostEqual(cue["dur"], wav_seconds(self.out / cue["wav"]), places=6)
            self.assertAlmostEqual(cue["dur"], ONE_SECOND_AT_DEFAULT_SPEED, delta=TOLERANCE)
        # 布局：0.30 起始 + 五句 + 四个 0.45 间隔；预览帧数 = total × 采样率
        rate, channels, width, frames = wav_shape(self.out / "narration_preview.wav")
        self.assertEqual((rate, channels, width), (ENGINE_RATE, 1, 2))
        self.assertEqual(frames, round(timed["total"] * rate))
        self.assertAlmostEqual(timed["total"], 0.30 + sum(cue["dur"] for cue in timed["cues"]) + 4 * 0.45, places=6)
        self.assertEqual(timed["cues"][1]["start"], round(timed["cues"][0]["end"] + 0.45, 6))


class ReviewCliTest(ProduceReviewCase):
    def test_a_draft_without_a_correction_is_refused_before_any_engine_runs(self) -> None:
        write_json(self.draft_path, sample_draft(improve=[{"point": "出手时机", "now": "脚还没蹬直就先出手了"}]))
        code, out, err = self.run_cli("review_lines.py", str(self.draft_path), "--out-dir", str(self.out))
        self.assertEqual(code, 2)
        self.assertIn("correct", err)
        self.assertFalse(self.out.exists())

    def test_the_engine_runtime_is_named_when_missing(self) -> None:
        silent_wav(nc.reference_wav(self.out), 10.0, rate=22050)
        code, out, err = self.run_cli("review_lines.py", str(self.draft_path), "--out-dir", str(self.out))
        self.assertEqual(code, 3)
        self.assertIn("--python", err)
        self.assertTrue((self.out / "review.json").is_file(), "过得了校验的点评先落盘，下次不必重写")
        self.assertFalse((self.out / "narration_timed.json").exists())


if __name__ == "__main__":
    unittest.main()
