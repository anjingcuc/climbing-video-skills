# -*- coding: utf-8 -*-
"""口播对齐 CLI 的行为契约：只从新词级账本与接触契约取时间。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / "scripts" / "align_narration.py"


class AlignNarrationCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.transcript = self.root / "transcript.json"
        self.transcript.write_text(json.dumps({"words": [
            {"gid": 0, "text": "然后", "start": 5.0, "end": 5.3},
            {"gid": 1, "text": "起步", "start": 5.3, "end": 5.8},
            {"gid": 2, "text": "的点", "start": 5.8, "end": 6.0},
            {"gid": 3, "text": "左脚", "start": 10.0, "end": 10.2},
            {"gid": 4, "text": "提高", "start": 10.2, "end": 10.6},
            {"gid": 5, "text": "一点", "start": 10.6, "end": 10.8},
            {"gid": 6, "text": "下一", "start": 12.0, "end": 12.2},
        ]}, ensure_ascii=False), encoding="utf-8")
        self.contacts = self.root / "contacts.jsonl"
        self.contacts.write_text('{"kind":"meta","fps":30}\n', encoding="utf-8")
        self.annotations = self.root / "annotations.json"
        self.output = self.root / "aligned.json"

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, annotations=None):
        if annotations is not None:
            self.annotations.write_text(json.dumps(annotations, ensure_ascii=False), encoding="utf-8")
        return subprocess.run([
            sys.executable, str(SCRIPT), str(self.annotations),
            "--transcript", str(self.transcript), "--contacts", str(self.contacts),
            "--output", str(self.output),
        ], capture_output=True, text=True)

    def write_contacts(self, on_frames, limb="lh", hold=17, n_frames=1500):
        with self.contacts.open("w", encoding="utf-8") as handle:
            handle.write('{"kind":"meta","fps":30}\n')
            for i in range(n_frames):
                on = i in on_frames
                evidence = {"status": "on" if on else "off", "hold_id": hold if on else None}
                row = {"kind": "frame", "i": i, "t": i / 30.0, limb: evidence}
                handle.write(json.dumps(row) + "\n")

    def test_short_cue_starts_on_words_and_stops_before_next_sentence(self):
        result = self.run_cli({"arrows": [{
            "id": "raise", "cue": ["左脚", "提高"],
            "force": {"from_hold": 57, "to_hold": 63},
        }]})
        self.assertEqual(result.returncode, 0, result.stderr)
        arrow = json.loads(self.output.read_text(encoding="utf-8"))["arrows"][0]
        self.assertEqual(arrow["t0"], 10.0)
        self.assertAlmostEqual(arrow["t1"] - arrow["t0"], 1.2, places=6)
        self.assertLessEqual(arrow["t1"], 11.95)
        self.assertEqual(arrow["_anchor"]["kind"], "cue")

    def test_contact_anchor_uses_stable_onset_and_ignores_one_frame_graze(self):
        self.write_contacts(set(range(300, 401)) | {150, 151})
        result = self.run_cli({"arrows": [{
            "id": "top", "contact": {"limb": "lh", "hold": 17, "hold_time": 3.0},
            "motion": "hips",
        }]})
        self.assertEqual(result.returncode, 0, result.stderr)
        arrow = json.loads(self.output.read_text(encoding="utf-8"))["arrows"][0]
        self.assertEqual(arrow["_anchor"]["kind"], "contact")
        self.assertAlmostEqual(arrow["t0"], 10.0)
        self.assertAlmostEqual(arrow["t1"], 13.0)

    def test_cue_waits_for_named_limb_before_arrow_is_shown(self):
        self.write_contacts(set(range(360, 460)), limb="rh", hold=26)
        result = self.run_cli({"arrows": [{
            "id": "cross", "cue": ["左脚", "提高"],
            "not_before": {"limb": "rh", "hold": 26},
            "force": {"from_hold": 11, "to_hold": 26},
        }]})
        self.assertEqual(result.returncode, 0, result.stderr)
        arrow = json.loads(self.output.read_text(encoding="utf-8"))["arrows"][0]
        self.assertAlmostEqual(arrow["t0"], 12.0)
        self.assertAlmostEqual(arrow["t1"] - arrow["t0"], 1.2, places=6)
        self.assertIn("waits", " ".join(arrow["_anchor"]["detail"]))

    def test_flow_groups_resolve_and_hand_over_without_overlap(self):
        result = self.run_cli({"flow": {"flow": [
            {"id": "first", "cue": ["起步"], "cue_end": ["左脚", "提高"]},
            {"id": "second", "cue": ["左脚", "提高"]},
        ]}})
        self.assertEqual(result.returncode, 0, result.stderr)
        bands = json.loads(self.output.read_text(encoding="utf-8"))["flow"]["flow"]
        self.assertLessEqual(bands[0]["t1"], bands[1]["t0"])
        self.assertEqual(bands[0]["_anchor"]["cut_at"], "second")

    def test_missing_anchor_fails_without_writing_output(self):
        result = self.run_cli({"arrows": [{
            "id": "bad", "cue": ["没有说过"], "motion": "hips",
        }]})
        self.assertEqual(result.returncode, 2)
        self.assertIn("不在词级账本", result.stderr)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
