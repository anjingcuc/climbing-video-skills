"""run.py：转调 whisperx-subtitles 的 run_pipeline.py，透传参数与退出码，成功后出 terms.json。

引擎用假的替身（记下 argv、按环境变量给退出码），不碰 GPU、不碰真引擎。

用法：python -B -m unittest discover -s skills/capabilities/climbing-transcribe/tests
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

from support import load_script, read_json, run_cli, write, write_json

run = load_script("run")


class CallMixin:
    def call(self, *extra, env=None, media=None):
        return run_cli(
            "run", str(media or self.media), "--outdir", str(self.outdir),
            "--glossary", str(self.glossary), "--corrections", str(self.corrections),
            "--python", sys.executable, "--engine-dir", str(self.engine.parents[1]), *extra,
            env=env or self.env)

FAKE_ENGINE = '''import json, os, sys
outdir = sys.argv[sys.argv.index("--outdir") + 1]
os.makedirs(outdir, exist_ok=True)
json.dump(sys.argv[1:], open(os.path.join(outdir, "engine_argv.json"), "w", encoding="utf-8"),
          ensure_ascii=False)
code = int(os.environ.get("FAKE_ENGINE_EXIT") or "0")
if code:
    print("fake engine exiting on purpose")
    sys.exit(code)
json.dump(TRANSCRIPT, open(os.path.join(outdir, "transcript.json"), "w", encoding="utf-8"),
          ensure_ascii=False)
json.dump(CUES, open(os.path.join(outdir, "cues.json"), "w", encoding="utf-8"),
          ensure_ascii=False)
print("fake engine ok")
'''

WORDS = [{"gid": 0, "text": "我们", "start": 0.431, "end": 1.112},
         {"gid": 1, "text": "挂脚", "start": 1.112, "end": 1.6},
         {"gid": 2, "text": "贴墙", "start": 1.7, "end": 2.2}]
CUES = [{"id": 1, "start": 0.431, "end": 2.2, "reason": "start", "text": "我们挂脚贴墙",
         "words": [dict(word, punct_after="") for word in WORDS]}]


class RunCli(CallMixin, unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.media = write(self.tmp / "video.mp4", "not really a video")
        self.glossary = write(self.tmp / "glossary.txt", "挂脚\n贴墙\n")
        self.corrections = write_json(self.tmp / "corrections.json", {"点墙": "蹬墙"})
        fake_source = (FAKE_ENGINE
                       .replace("TRANSCRIPT", json.dumps({"words": WORDS}, ensure_ascii=False))
                       .replace("CUES", json.dumps(CUES, ensure_ascii=False)))
        self.engine = write(self.tmp / "engine" / "scripts" / "run_pipeline.py", fake_source)
        self.outdir = self.tmp / "subs"
        self.env = {**os.environ, "FAKE_ENGINE_EXIT": ""}

    def engine_argv(self):
        return read_json(self.outdir / "engine_argv.json")

    def test_forwards_lexicon_files_and_llm_flags_to_the_engine(self):
        """glossary、corrections、--llm、--config 原样交给引擎总编排。"""
        config = write_json(self.tmp / "llm.json", {"endpoint": "https://example.invalid/v1",
                                                    "api_key": "k", "model": "m"})
        result = self.call("--llm", "never", "--config", str(config))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.engine_argv(), [
            str(self.media), "--outdir", str(self.outdir),
            "--glossary", str(self.glossary), "--corrections", str(self.corrections),
            "--llm", "never", "--config", str(config)])

    def test_llm_defaults_to_never(self):
        """不带 --llm 时默认 never：转写这一步不花 LLM 的钱，也不需要 LLM 配置。"""
        result = self.call()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.engine_argv()[-2:], ["--llm", "never"])

    def test_engine_options_after_double_dash_go_last(self):
        """`--` 之后的参数原样接在后面：修复通道、切条参数都从这里走。"""
        result = self.call("--llm", "never", "--", "--head-context", "a.wav", "40", "15")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.engine_argv()[-6:],
                         ["--llm", "never", "--head-context", "a.wav", "40", "15"])

    def test_engine_exit_code_is_passed_through_and_explained(self):
        """引擎的五个退出码原样返回：3 是 LLM 认证失败，这时不出 terms.json。"""
        result = self.call("--llm", "auto", env={**self.env, "FAKE_ENGINE_EXIT": "3"})
        self.assertEqual(result.returncode, 3)
        self.assertIn("认证", result.stderr)
        self.assertFalse((self.outdir / "terms.json").exists())
        for code in (1, 2, 4):
            with self.subTest(code):
                result = self.call(env={**self.env, "FAKE_ENGINE_EXIT": str(code)})
                self.assertEqual(result.returncode, code)

    def test_stale_terms_json_does_not_outlive_a_failed_run(self):
        """上一次成功留下的 terms.json 不能在这次失败后还留着冒充产物。"""
        self.outdir.mkdir()
        write_json(self.outdir / "terms.json", {"n_glossary": 0, "n_kept": 0, "terms": []})
        result = self.call(env={**self.env, "FAKE_ENGINE_EXIT": "3"})
        self.assertEqual(result.returncode, 3)
        self.assertFalse((self.outdir / "terms.json").exists())

    def test_success_leaves_terms_json_next_to_the_ledger(self):
        """退出码 0 之后用同一份 glossary 求术语高亮，写进 outdir。"""
        result = self.call("--llm", "never")
        self.assertEqual(result.returncode, 0, result.stderr)
        doc = read_json(self.outdir / "terms.json")
        self.assertEqual([hit["term"] for hit in doc["terms"]], ["挂脚", "贴墙"])
        self.assertEqual([hit["cue"] for hit in doc["terms"]], [1, 1])

    def test_terms_carry_sections_when_the_lexicon_wrote_them_beside_the_glossary(self):
        """lexicon 在 glossary 旁边留了 sections.json：转写后出的 terms.json 的命中就带分节；
        没有这个文件时照旧不带 section 键。"""
        result = self.call("--llm", "never")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(all("section" not in hit for hit in read_json(self.outdir / "terms.json")["terms"]))
        write_json(self.glossary.parent / "sections.json", {"挂脚": "术语", "贴墙": "专名"})
        result = self.call("--llm", "never")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([(hit["term"], hit["section"]) for hit in read_json(self.outdir / "terms.json")["terms"]],
                         [("挂脚", "术语"), ("贴墙", "专名")])

    def test_missing_inputs_exit_1_before_the_engine_runs(self):
        """媒体、glossary、corrections、引擎入口任一缺失：退出码 1，引擎没被调用。"""
        missing = self.tmp / "missing.txt"
        for label, media, glossary, corrections in (
                ("media", missing, self.glossary, self.corrections),
                ("glossary", self.media, missing, self.corrections),
                ("corrections", self.media, self.glossary, missing)):
            with self.subTest(label):
                result = run_cli("run", str(media), "--outdir", str(self.outdir),
                                 "--glossary", str(glossary), "--corrections", str(corrections),
                                 "--python", sys.executable, "--engine-dir", str(self.engine.parents[1]),
                                 env=self.env)
                self.assertEqual(result.returncode, 1)
                self.assertIn(label, result.stderr)
                self.assertFalse((self.outdir / "engine_argv.json").exists())

        result = run_cli("run", str(self.media), "--outdir", str(self.outdir),
                         "--glossary", str(self.glossary), "--corrections", str(self.corrections),
                         "--python", sys.executable, "--engine-dir", str(self.tmp / "nowhere"),
                         env=self.env)
        self.assertEqual(result.returncode, 1)
        self.assertIn("run_pipeline.py", result.stderr)
        self.assertFalse((self.outdir / "engine_argv.json").exists())

    def test_engine_location_is_described_as_an_external_engine(self):
        result = run_cli("run", "--help", env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("外部转写引擎位置", result.stdout)
        self.assertNotIn("whisperx-subtitles 技能目录", result.stdout)

    def test_python_and_engine_dir_fall_back_to_env(self):
        """没给 --python / --engine-dir 时取 CLIMBING_PYTHON_WHISPERX / CLIMBING_WHISPERX_SUBTITLES_DIR。"""
        env = {**self.env, "CLIMBING_PYTHON_WHISPERX": sys.executable,
               "CLIMBING_WHISPERX_SUBTITLES_DIR": str(self.engine.parents[1])}
        result = run_cli("run", str(self.media), "--outdir", str(self.outdir),
                         "--glossary", str(self.glossary), "--corrections", str(self.corrections),
                         env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.outdir / "terms.json").is_file())

    def test_no_python_anywhere_is_an_input_failure(self):
        env = dict(self.env)
        env.pop("CLIMBING_PYTHON_WHISPERX", None)
        result = run_cli("run", str(self.media), "--outdir", str(self.outdir),
                         "--glossary", str(self.glossary), "--corrections", str(self.corrections),
                         "--engine-dir", str(self.engine.parents[1]), env=env)
        self.assertEqual(result.returncode, 1)
        self.assertIn("CLIMBING_PYTHON_WHISPERX", result.stderr)
        self.assertFalse((self.outdir / "engine_argv.json").exists())

    @unittest.skipUnless(shutil.which("ffmpeg"), "需要 ffmpeg")
    def test_speech_end_on_undecodable_media_exits_1_before_the_engine(self):
        """媒体解不出声音：退出码 1，说得到 ffmpeg，引擎没被调用。"""
        result = self.call("--speech-end", "2")
        self.assertEqual(result.returncode, 1)
        self.assertIn("ffmpeg", result.stderr)
        self.assertFalse((self.outdir / "engine_argv.json").exists())

    def test_rejected_speech_end_exits_1(self):
        for bad in ("0", "-3"):
            with self.subTest(bad):
                self.assertEqual(self.call("--speech-end", bad).returncode, 1)

    def test_engine_dir_defaults_to_the_sibling_skill(self):
        """引擎目录缺省是与本技能装在一起的 whisperx-subtitles。"""
        skill_dir = Path("/x/skills/climbing-transcribe")
        engine_dir = run.default_engine_dir(skill_dir)
        self.assertEqual(engine_dir.name, "whisperx-subtitles")
        self.assertEqual(engine_dir.parent, skill_dir.resolve().parent)


def wav_seconds(path) -> float:
    with wave.open(str(path)) as handle:
        return handle.getnframes() / handle.getframerate()


@unittest.skipUnless(shutil.which("ffmpeg"), "需要 ffmpeg")
class SpeechEnd(RunCli):
    """--speech-end：口播在某刻之后没有了（落地声、环境音），引擎只拿到截到那一刻的声音。"""

    def narration(self) -> Path:
        media = self.tmp / "narration.wav"
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                        "-i", "sine=frequency=440:duration=3", str(media)], check=True)
        return media

    def test_engine_gets_a_cut_that_stops_at_speech_end(self):
        """截出来的声音落在 outdir，起点不动（时间轴不变），终点就是给的时刻。"""
        media = self.narration()
        result = self.call("--speech-end", "2", media=media)
        self.assertEqual(result.returncode, 0, result.stderr)
        given = Path(self.engine_argv()[0])
        self.assertEqual((given.name, given.parent), ("narration_cut.wav", self.outdir))
        self.assertAlmostEqual(wav_seconds(given), 2.0, delta=0.05)

    def test_cut_is_reused_while_source_and_end_are_unchanged(self):
        """转写缓存按文件的时间与大小做键：源片与截点没变就不重截，缓存才不失效。"""
        media = self.narration()
        self.assertEqual(self.call("--speech-end", "2", media=media).returncode, 0)
        cut = self.outdir / "narration_cut.wav"
        first = cut.stat().st_mtime_ns
        self.assertEqual(self.call("--speech-end", "2", media=media).returncode, 0)
        self.assertEqual(cut.stat().st_mtime_ns, first)
        self.assertEqual(self.call("--speech-end", "1", media=media).returncode, 0)
        self.assertNotEqual(cut.stat().st_mtime_ns, first)
        self.assertAlmostEqual(wav_seconds(cut), 1.0, delta=0.05)


if __name__ == "__main__":
    unittest.main()
