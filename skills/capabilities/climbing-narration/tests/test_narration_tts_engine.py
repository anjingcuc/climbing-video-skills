"""tts_engine.py 的接缝：它是 tts.py 在 IndexTTS2 venv 里起的合成端。

这里只测不碰模型的那一部分——参数与计划不合规就退出、解释器装不下引擎时说清楚该怎么办。
真合成要 GPU 与 9 GB 权重，留给冒烟。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from audio_fixtures import AudioCase, silent_wav, write_json


class EngineWorkerTest(AudioCase):
    def setUp(self) -> None:
        super().setUp()
        self.repo = self.tmp / "index-tts"
        self.ref = silent_wav(self.tmp / "ref.wav", 10.0, rate=22050)
        self.plan = self.tmp / "plan.json"
        self.report = self.tmp / "report.json"
        self.take = self.tmp / "takes" / "cue_hook.raw.wav"

    def plan_for(self, **item) -> Path:
        return write_json(self.plan, [dict({"role": "hook", "text": "为什么折膝更省力？", "out": str(self.take)}, **item)])

    def run_worker(self, *args: str) -> tuple[int, str, str]:
        return self.run_cli("tts_engine.py", *args)

    def good_arguments(self) -> list[str]:
        return ["--repo", str(self.repo), "--ref", str(self.ref), "--plan", str(self.plan), "--report", str(self.report)]

    def test_bad_arguments_are_refused_before_the_engine_is_imported(self) -> None:
        self.plan_for()
        code, out, err = self.run_worker(*self.good_arguments())
        self.assertEqual(code, 2)
        self.assertIn("checkpoints", err)

        (self.repo / "checkpoints").mkdir(parents=True)
        self.ref.unlink()
        code, out, err = self.run_worker(*self.good_arguments())
        self.assertEqual(code, 2)
        self.assertIn("参考音", err)
        silent_wav(self.ref, 10.0, rate=22050)

        for broken in ({"text": "  "}, {"text": "两\n行"}, {"role": "../hook"}, {"role": "Hook"}, {"out": ""}):
            with self.subTest(plan=broken):
                self.plan_for(**broken)
                code, out, err = self.run_worker(*self.good_arguments())
                self.assertEqual(code, 2, err)
        write_json(self.plan, {"role": "hook", "text": "不是数组"})
        code, out, err = self.run_worker(*self.good_arguments())
        self.assertEqual(code, 2)
        self.assertFalse(self.report.exists())
        self.assertFalse(self.take.exists())

    def test_an_interpreter_without_the_engine_is_told_to_use_the_venv(self) -> None:
        """base Python 装不下 IndexTTS2：不写任何录音，退出码 3，并指回 tts.py 的 --python。"""
        (self.repo / "checkpoints").mkdir(parents=True)
        self.plan_for()
        code, out, err = self.run_worker(*self.good_arguments())
        self.assertEqual(code, 3)
        self.assertIn("--python", err)
        self.assertFalse(self.report.exists())
        self.assertFalse(self.take.exists())


if __name__ == "__main__":
    unittest.main()
