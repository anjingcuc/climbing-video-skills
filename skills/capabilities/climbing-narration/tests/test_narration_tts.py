"""tts.py 的接缝：一组句子 → wav/ 下的交付音频与合成记录。

IndexTTS2 子进程被 FakeEngine 替掉（站在子进程的位置上，给每句写一段单音原始录音）：
单测验证的是「引擎产出原始录音之后」的那一半——变速、裁静音、按文本指纹复用、改语速不重新合成。
要 ffmpeg 的用例在没装 ffmpeg 时跳过；不加载模型、不碰 GPU。
"""
from __future__ import annotations

import hashlib
import sys
import unittest
from pathlib import Path

from audio_fixtures import (
    AudioCase, FakeEngine, has_ffmpeg, load_script, load_scripts, read_json, silent_wav, speech_wav, text_id,
    wav_seconds, wav_shape, write_json,
)

load_scripts()
import narration_common as nc  # noqa: E402
import tts  # noqa: E402

DEFAULT_SPEED = 1.15
ONE_SECOND_AT_DEFAULT_SPEED = 1.0 / 1.15     # 1 s 的原始录音按 1.15 倍速交付 ≈ 0.870 s
TOLERANCE = 0.03                             # 变速滤镜带来的几毫秒误差


class SynthesizeCase(AudioCase):
    def setUp(self) -> None:
        super().setUp()
        self.out = self.tmp / "narration"
        self.wav = self.out / "wav"
        self.lines = load_script()["cues"]

    def place_reference(self) -> Path:
        """目录里已有一枚参考音：引擎要的就是它，不需要再去截音色参考。"""
        return silent_wav(nc.reference_wav(self.out), 10.0, rate=22050)

    def takes(self) -> dict:
        return read_json(nc.takes_path(self.out))


@unittest.skipUnless(has_ffmpeg(), "需要 ffmpeg（变速与裁静音）")
class SynthesizeTest(SynthesizeCase):
    def test_synthesizes_each_cue_and_delivers_it_at_the_default_speed(self) -> None:
        self.place_reference()
        engine = FakeEngine(seconds=1.0)
        summary = tts.synthesize(self.lines, self.out, engine=engine)

        self.assertEqual(engine.calls, [[cue["role"] for cue in self.lines]])
        for cue in self.lines:
            role = cue["role"]
            self.assertTrue(nc.raw_take(self.out, role).is_file(), role)
            self.assertAlmostEqual(wav_seconds(nc.cue_wav(self.out, role)), ONE_SECOND_AT_DEFAULT_SPEED,
                                   delta=TOLERANCE, msg=role)
            self.assertAlmostEqual(summary["durations"][role], wav_seconds(nc.cue_wav(self.out, role)), places=6)
        self.assertEqual(summary["synthesized"], [cue["role"] for cue in self.lines])
        self.assertEqual(summary["reused"], [])

        record = self.takes()
        self.assertEqual(record["schema"], nc.TAKES_SCHEMA)
        self.assertEqual((record["speed"], record["trim"]), (1.15, True))
        self.assertEqual(record["takes"], {cue["role"]: text_id(cue["text"]) for cue in self.lines})
        self.assertEqual(record["engine"], {"device": "cpu", "use_fp16": False})
        self.assertEqual(engine.refs, [nc.reference_wav(self.out)])

    def test_edge_silence_is_trimmed_down_to_40_ms_each_side(self) -> None:
        """首尾各 0.5 s 静音的原始录音：裁到各留 40 ms，中间 1 s 的话再按 1.15 倍速。"""
        self.place_reference()
        tts.synthesize(self.lines[:2], self.out, engine=FakeEngine(seconds=1.0, lead_silence=0.5, tail_silence=0.5))
        self.assertAlmostEqual(wav_seconds(nc.cue_wav(self.out, "hook")), ONE_SECOND_AT_DEFAULT_SPEED + 0.08,
                               delta=TOLERANCE)

    def test_unchanged_takes_are_reused_without_the_engine(self) -> None:
        """引擎解码是随机采样：同一句不重复合成；交付音频被删了也只是从原始录音重新拉伸。"""
        self.place_reference()
        tts.synthesize(self.lines, self.out, engine=FakeEngine())
        raw_before = {cue["role"]: nc.raw_take(self.out, cue["role"]).read_bytes() for cue in self.lines}
        nc.cue_wav(self.out, "hook").unlink()

        spare = FakeEngine(fail=True)
        summary = tts.synthesize(self.lines, self.out, engine=spare)

        self.assertEqual(spare.calls, [])
        self.assertEqual(summary["synthesized"], [])
        self.assertEqual(summary["reused"], [cue["role"] for cue in self.lines])
        for cue in self.lines:
            self.assertEqual(nc.raw_take(self.out, cue["role"]).read_bytes(), raw_before[cue["role"]])
        self.assertAlmostEqual(wav_seconds(nc.cue_wav(self.out, "hook")), ONE_SECOND_AT_DEFAULT_SPEED, delta=TOLERANCE)

    def test_changed_text_resynthesizes_only_that_cue(self) -> None:
        self.place_reference()
        tts.synthesize(self.lines, self.out, engine=FakeEngine())
        raw_before = {cue["role"]: nc.raw_take(self.out, cue["role"]).read_bytes() for cue in self.lines}
        self.lines[2]["text"] = "膝盖压到脚点以下，别去找墙"

        later = FakeEngine(seconds=2.0)          # 新录音比旧的长一倍：交付音频必须跟着换
        summary = tts.synthesize(self.lines, self.out, engine=later)

        self.assertEqual(later.calls, [["step2"]])
        self.assertEqual(summary["synthesized"], ["step2"])
        for cue in self.lines:
            if cue["role"] != "step2":
                self.assertEqual(nc.raw_take(self.out, cue["role"]).read_bytes(), raw_before[cue["role"]])
                self.assertAlmostEqual(wav_seconds(nc.cue_wav(self.out, cue["role"])), ONE_SECOND_AT_DEFAULT_SPEED,
                                       delta=TOLERANCE)
        self.assertAlmostEqual(wav_seconds(nc.cue_wav(self.out, "step2")), 2.0 / 1.15, delta=TOLERANCE)
        self.assertAlmostEqual(summary["durations"]["step2"], 2.0 / 1.15, delta=TOLERANCE)
        self.assertEqual(self.takes()["takes"]["step2"], text_id("膝盖压到脚点以下，别去找墙"))

    def test_a_new_speed_or_keep_silence_retrims_the_same_takes_without_the_engine(self) -> None:
        """只改语速：复用原始录音重新拉伸，不碰引擎（音色因此不会变）。"""
        self.place_reference()
        tts.synthesize(self.lines, self.out, engine=FakeEngine())
        spare = FakeEngine(fail=True)

        tts.synthesize(self.lines, self.out, speed=1.0, engine=spare)
        self.assertAlmostEqual(wav_seconds(nc.cue_wav(self.out, "hook")), 1.0, delta=TOLERANCE)
        self.assertEqual((self.takes()["speed"], self.takes()["trim"]), (1.0, True))

        tts.synthesize(self.lines, self.out, speed=1.0, keep_silence=True, engine=spare)
        self.assertEqual((self.takes()["speed"], self.takes()["trim"]), (1.0, False))
        self.assertEqual(spare.calls, [])

    def test_speed_outside_the_supported_range_is_refused(self) -> None:
        for speed in (0.4, 2.5):
            with self.subTest(speed=speed):
                with self.assertRaises(nc.NarrationError) as caught:
                    tts.synthesize(self.lines, self.out, speed=speed)
                self.assertEqual(caught.exception.exit_code, 2)
        self.assertFalse(self.wav.exists())

    def test_reference_is_cut_once_from_the_fixed_voice_source_then_reused(self) -> None:
        """参考音从音色参考里截一段 10 s 的连续讲话，只截一次；之后音色参考不在也复用它。"""
        voice = speech_wav(self.tmp / "voice.wav",
                           [(0, 9.6), (10.6, 12.0), (23.6, 9.6), (34.2, 9.6), (44.8, 9.6)])
        voice_sha = hashlib.sha256(voice.read_bytes()).hexdigest()
        engine = FakeEngine()
        tts.synthesize(self.lines[:2], self.out, engine=engine, runtime=tts.Runtime(voice_ref=str(voice)))

        reference = nc.reference_wav(self.out)
        self.assertEqual(wav_shape(reference), (22050, 1, 2, 220500))
        self.assertTrue(any(nc.pcm16_mono(reference)[1]), "参考音不该是静音")
        self.assertEqual(engine.refs, [reference])
        self.assertEqual(self.takes()["voice"],
                         {"source_sha256": voice_sha, "source_offset_s": 10.6, "ref_seconds": 10.0})

        voice.unlink()
        self.lines[1]["text"] = "改一句再合成"
        later = FakeEngine()
        tts.synthesize(self.lines[:2], self.out, engine=later, runtime=tts.Runtime(voice_ref=str(voice)))
        self.assertEqual(later.refs, [reference])

    def test_no_reference_and_no_voice_source_names_both_ways_out(self) -> None:
        with self.assertRaises(nc.NarrationError) as caught:
            tts.synthesize(self.lines[:2], self.out, engine=FakeEngine())
        self.assertEqual(caught.exception.exit_code, 3)
        for word in ("ref.wav", "--voice-ref", "CLIMBING_VOICE_REF"):
            self.assertIn(word, str(caught.exception))


class PickSpeechRunTest(unittest.TestCase):
    """截参考音的选段规则：一段讲话 = 上一段静音结束 → 下一段静音开始；够长的里取居中的一段。"""

    def test_only_runs_that_are_really_long_enough_qualify(self) -> None:
        # 五段讲话 9.6 / 12 / 9.6 / 9.6 / 9.6 s，之间各 1 s 静音：够 10 s 的只有第二段（10.6 → 22.6）。
        self.assertEqual(tts.pick_speech_run([9.6, 22.6, 33.2, 43.8], [10.6, 23.6, 34.2, 44.8], 10.0), 10.6)

    def test_the_middle_run_is_preferred_and_nothing_short_qualifies(self) -> None:
        self.assertEqual(tts.pick_speech_run([15.0, 31.0, 47.0], [16.0, 32.0, 48.0], 10.0), 16.0)
        self.assertIsNone(tts.pick_speech_run([5.0], [6.0], 10.0))
        self.assertIsNone(tts.pick_speech_run([], [], 10.0))


class TtsCliTest(SynthesizeCase):
    """命令行：参数与口播稿在碰引擎之前先查；运行时的三项参数先看命令行、再看环境变量。"""

    def write_script(self, **changes) -> Path:
        script = load_script()
        script.update(changes)
        return write_json(self.out / "script.json", script)

    def run_tts(self, *args: str, env: dict | None = None) -> tuple[int, str, str]:
        return self.run_cli("tts.py", str(self.out / "script.json"), "--out-dir", str(self.out), *args, env=env)

    def test_a_script_that_breaks_the_contract_is_refused_before_any_engine_runs(self) -> None:
        script = load_script()
        script["cues"][1]["dur"] = 1.0
        self.write_script(cues=script["cues"])
        code, out, err = self.run_tts()
        self.assertEqual(code, 2)
        self.assertIn("script 契约", err)
        self.assertFalse(self.wav.exists())

    def test_speed_outside_the_supported_range_is_refused(self) -> None:
        self.write_script()
        code, out, err = self.run_tts("--speed", "3")
        self.assertEqual(code, 2)
        self.assertIn("语速", err)

    def test_the_engine_runtime_is_named_when_missing(self) -> None:
        self.place_reference()
        self.write_script()
        code, out, err = self.run_tts()
        self.assertEqual(code, 3)
        self.assertIn("--python", err)
        self.assertIn("CLIMBING_PYTHON_TTS", err)
        code, out, err = self.run_tts(env={tts.PYTHON_ENV: sys.executable})
        self.assertEqual(code, 3)
        self.assertIn("--repo", err)
        self.assertIn("CLIMBING_INDEXTTS_REPO", err)
        code, out, err = self.run_tts("--python", sys.executable, "--repo", str(self.tmp / "nowhere"))
        self.assertEqual(code, 3)
        self.assertIn("不存在", err)
        (self.tmp / "fake-index-tts" / "checkpoints").mkdir(parents=True)
        code, out, err = self.run_tts("--python", sys.executable, "--repo", str(self.tmp / "fake-index-tts"))
        self.assertEqual(code, 3)
        self.assertIn("引擎子进程", err)

    def test_engine_env_fallbacks_reach_the_worker_subprocess(self) -> None:
        """环境变量真的传到了引擎子进程：这里的「引擎仓」是空壳，子进程在导入引擎那一步就报缺依赖。"""
        self.place_reference()
        self.write_script()
        repo = self.tmp / "fake-index-tts"
        (repo / "checkpoints").mkdir(parents=True)
        code, out, err = self.run_tts(env={tts.PYTHON_ENV: sys.executable, tts.REPO_ENV: str(repo)})
        self.assertEqual(code, 3)
        self.assertIn("引擎子进程", err)
        self.assertIn("--python", err)
        self.assertFalse(nc.cue_wav(self.out, "hook").exists())
        self.assertFalse(nc.takes_path(self.out).exists())

    @unittest.skipUnless(has_ffmpeg(), "需要 ffmpeg（变速与裁静音）")
    def test_rerunning_reuses_everything_without_the_engine(self) -> None:
        self.place_reference()
        self.write_script()
        tts.synthesize(self.lines, self.out, engine=FakeEngine())
        code, out, err = self.run_tts()
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("本次合成 0、复用 6", out)


if __name__ == "__main__":
    unittest.main()
