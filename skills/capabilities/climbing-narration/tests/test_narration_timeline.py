"""timeline.py 的接缝：口播稿 + 逐句交付音频的实测时长 → narration_timed.json 与整段预览。

夹具是标准库 wave 现做的静音 WAV（1000 Hz，帧数 = 毫秒数），起止时间手算；不加载 IndexTTS2、不碰 GPU。
合成记录 wav/takes.json 在夹具里直接写：模拟 tts.py 已经跑过的目录。
"""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

import jsonschema

from audio_fixtures import (
    CONTRACTS, TIMED_SCHEMA, AudioCase, load_script, read_json, silent_wav, wav_shape, write_json, write_takes,
)

FIXTURE_SECONDS = {"hook": 0.2, "step1": 0.3, "step2": 0.25, "zoom": 0.1, "step3": 0.35, "principle": 0.5}
# 首句 0.30 s 起始、句间 0.45 s，按上面每句的实测时长手算出来的起止。
EXPECTED_LAYOUT = [
    ("hook", 0.3, 0.5), ("step1", 0.95, 1.25), ("step2", 1.7, 1.95),
    ("zoom", 2.4, 2.5), ("step3", 2.95, 3.3), ("principle", 3.75, 4.25),
]


def timed_errors(document: dict) -> list[str]:
    schema = json.loads((CONTRACTS / TIMED_SCHEMA).read_text(encoding="utf-8"))
    validator = jsonschema.validators.validator_for(schema)(schema)
    return [error.message for error in validator.iter_errors(document)]


class TimelineCase(AudioCase):
    def setUp(self) -> None:
        super().setUp()
        self.narration = self.tmp / "narration"
        self.wav = self.narration / "wav"
        self.timed = self.narration / "narration_timed.json"
        self.preview = self.narration / "narration_preview.wav"

    def prepare(self, script: dict | None = None) -> dict:
        """写好 script.json、每句一个静音 WAV 与合成记录，返回口播稿。"""
        script = script or load_script()
        write_json(self.narration / "script.json", script)
        for cue in script["cues"]:
            silent_wav(self.wav / f"cue_{cue['role']}.wav", FIXTURE_SECONDS.get(cue["role"], 0.2))
        write_takes(self.wav, script["cues"])
        return script

    def time(self) -> tuple[int, str, str]:
        return self.run_cli("timeline.py", str(self.narration / "script.json"), "--out-dir", str(self.narration))


class TimelineLayoutTest(TimelineCase):
    def test_times_a_script_from_measured_wavs_and_writes_a_verified_preview(self) -> None:
        script = self.prepare()
        code, out, err = self.time()
        self.assertEqual((code, err), (0, ""), out)

        timed = read_json(self.timed)
        self.assertEqual(timed_errors(timed), [])
        self.assertEqual([(cue["role"], cue["start"], cue["end"]) for cue in timed["cues"]], EXPECTED_LAYOUT)
        self.assertEqual([cue["dur"] for cue in timed["cues"]], [0.2, 0.3, 0.25, 0.1, 0.35, 0.5])
        self.assertEqual([cue["text"] for cue in timed["cues"]], [cue["text"] for cue in script["cues"]])
        self.assertEqual([cue["wav"] for cue in timed["cues"]], [f"wav/cue_{cue['role']}.wav" for cue in script["cues"]])
        self.assertEqual(
            (timed["schema"], timed["kind"], timed["principle_id"], timed["citation"], timed["speed"], timed["total"]),
            ("climbing_narration_timed_v1", "principle", "drop_knee", "《示例书》p.12", 1.15, 4.25))
        self.assertEqual(timed["cues"][1]["focus"], ["lf"])
        self.assertEqual(timed["cues"][1]["zoom"], 1.8)
        self.assertEqual(timed["cues"][2]["focus_at"], "peak")

        # 预览 = 0.30 起始 + 六句 + 五个 0.45 间隔 = 4.25 s = 4250 帧，单声道 16 位。
        self.assertEqual(wav_shape(self.preview), (1000, 1, 2, 4250))
        self.assertIn("4.25", out)


class TimelineGateTest(TimelineCase):
    """任何一句有问题都整体失败：不落时间轴、不落预览，也不留临时文件。"""

    def assert_refused(self, code: int, *words: str) -> None:
        status, out, err = self.time()
        self.assertEqual(status, code, err)
        for word in words:
            self.assertIn(word, err)
        self.assertFalse(self.timed.exists(), "时间轴不该落盘")
        self.assertFalse(self.preview.exists(), "预览不该落盘")
        self.assertEqual([p.name for p in self.narration.glob("*.tmp.*")], [])

    def test_a_missing_cue_wav_means_tts_has_not_run_for_it(self) -> None:
        self.prepare()
        (self.wav / "cue_zoom.wav").unlink()
        self.assert_refused(3, "zoom", "tts.py")

    def test_text_edited_after_synthesis_is_refused(self) -> None:
        """稿子改了没重新合成：新文案配上旧音频，正是这张时间轴最不能出的错。"""
        script = self.prepare()
        script["cues"][1]["text"] = "改过的文案没重新合成"
        write_json(self.narration / "script.json", script)
        self.assert_refused(3, "step1", "tts.py")

    def test_a_missing_or_unreadable_takes_record_means_run_tts_first(self) -> None:
        self.prepare()
        nc_takes = self.wav / "takes.json"
        nc_takes.unlink()
        self.assert_refused(3, "合成记录", "tts.py")
        write_json(nc_takes, {"schema": "climbing_narration_takes_v0", "speed": 1.15, "trim": True, "takes": {}})
        self.assert_refused(3, "合成记录", "tts.py")
        nc_takes.write_text("{ 坏掉的", encoding="utf-8")
        self.assert_refused(3, "合成记录", "tts.py")

    def test_a_takes_record_without_a_real_speed_is_refused(self) -> None:
        self.prepare()
        write_takes(self.wav, load_script()["cues"], speed="fast")
        self.assert_refused(2, "合成记录")

    def test_a_script_that_breaks_the_contract_is_refused(self) -> None:
        script = self.prepare()
        script["cues"][1]["dur"] = 1.0
        write_json(self.narration / "script.json", script)
        self.assert_refused(2, "script 契约")
        (self.narration / "script.json").write_text("[1, 2", encoding="utf-8")
        self.assert_refused(2, "JSON")
        (self.narration / "script.json").unlink()
        self.assert_refused(2, "读不到口播稿")

    def test_cue_wavs_must_be_audible_mono_16_bit_at_one_rate(self) -> None:
        self.prepare()
        silent_wav(self.wav / "cue_step1.wav", 0.3, channels=2)
        self.assert_refused(2, "单声道 16 位")
        silent_wav(self.wav / "cue_step1.wav", 0.3)
        silent_wav(self.wav / "cue_step2.wav", 0.25, rate=2000)
        self.assert_refused(2, "采样率")
        silent_wav(self.wav / "cue_step2.wav", 0.25)
        silent_wav(self.wav / "cue_zoom.wav", 0)
        self.assert_refused(2, "zoom", "没有声音")

    def test_duplicate_roles_are_refused_before_they_share_a_wav(self) -> None:
        script = self.prepare()
        script["cues"][3]["role"] = "step1"
        write_json(self.narration / "script.json", script)
        self.assert_refused(2, "step1", "重复")


if __name__ == "__main__":
    unittest.main()
