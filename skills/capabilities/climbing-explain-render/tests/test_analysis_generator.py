import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import jsonschema

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import gen_explainer  # noqa: E402
import gen_overlay  # noqa: E402
from test_generator import make_project  # noqa: E402


def prepare_analysis(root):
    beats = make_project(root)
    biomech_path = root / "biomech.json"
    biomech = json.loads(biomech_path.read_text(encoding="utf-8"))
    biomech["events"] = [{
        "t0": 1.0, "t1": 1.5, "dur": 0.5, "moved": ["rh"],
        "dx": 0.3, "dy": -0.2, "disp": 0.5,
        "state_before": "three_point", "state_after": "three_point",
        "kind": "three_point_transfer",
    }]
    biomech_path.write_text(json.dumps(biomech), encoding="utf-8")
    beats.update({
        "style": "analysis",
        "tiles": "hidden",
        "arrows": [],
        "analysis": {
            "panels": {"contacts": True, "technique": True, "events": True},
            "debounce": {"on_s": 0.1, "off_s": 0.1},
            "arrow_track": [
                {"cue": "step1", "kind": "force", "from": "lf", "to": "com", "label": "左脚发力"}
            ],
        },
    })
    (root / "beats.json").write_text(json.dumps(beats, ensure_ascii=False), encoding="utf-8")
    techniques = {
        "schema": "climbing_techniques_v1",
        "source": {"biomech": "biomech.json", "main_track_id": 1},
        "fps": 30, "torso_px": 300.0, "from_t": 0.0,
        "phases": [{"name": "drop_knee", "t0": 1.0, "t1": 3.0, "side": "l", "conf": 0.9}],
        "events": [],
    }
    (root / "techniques.json").write_text(json.dumps(techniques), encoding="utf-8")
    timed = {
        "schema": "climbing_narration_timed_v1", "kind": "principle",
        "principle_id": "drop_knee", "citation": "《示例书》p.12", "speed": 1.15, "total": 2.0,
        "cues": [
            {"role": "hook", "text": "看这一步。", "wav": "wav/cue_hook.wav", "dur": 0.4, "start": 0.0, "end": 0.4},
            {"role": "step1", "text": "左脚踩住。", "wav": "wav/cue_step1.wav", "dur": 0.8, "start": 0.45, "end": 1.25},
            {"role": "principle", "text": "先接触再转移。", "wav": "wav/cue_principle.wav", "dur": 0.7, "start": 1.3, "end": 2.0},
        ],
    }
    (root / "narration_timed.json").write_text(json.dumps(timed, ensure_ascii=False), encoding="utf-8")
    out = root / "segments" / "drop_knee"
    argv = ["gen_overlay.py", "--video", str(root / "video.mp4"),
            "--biomech", str(root / "biomech.json"), "--holds", str(root / "holds.json"),
            "--contacts", str(root / "contacts.jsonl"), "--cues", str(root / "narration_timed.json"),
            "--beats", str(root / "beats.json"), "--crux", str(root / "crux.json"),
            "--tech", str(root / "techniques.json"), "--out-dir", str(out),
            "--skip-ffmpeg", "--duration", "3"]
    with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()):
        gen_overlay.main()
    return out


class AnalysisGeneratorTests(unittest.TestCase):
    def test_public_cli_prepares_contract_beats_panels_and_narration_arrow_track(self):
        with tempfile.TemporaryDirectory() as td:
            out = prepare_analysis(Path(td))
            beats = json.loads((out / "beats.json").read_text(encoding="utf-8"))
            jsonschema.Draft202012Validator(
                json.loads((SKILL / "contracts" / "beats.schema.json").read_text(encoding="utf-8"))
            ).validate(beats)
            track = beats["analysis"]["arrow_track"][0]
            self.assertEqual((track["t0"], track["t1"]), (0.45, 1.25))
            self.assertEqual(beats["arrows"][0]["beat"], "step1")
            self.assertTrue(beats["analysis"]["panels"]["com_trail"])
            self.assertFalse(beats["analysis"]["panels"]["captions"])  # avoid burned captions covering the climber
            data = json.loads((out / "data.js").read_text(encoding="utf-8")[len("window.__EXPL = "):-1])
            self.assertEqual(data["tokens"]["schema"], "climbing_design_tokens_v1")
            self.assertEqual(data["analysis"]["techniques"]["phases"][0]["name"], "drop_knee")
            events = data["analysis"]["events"]
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["kind"], "three_point_transfer")
            self.assertEqual(events[0]["moved"], ["rh"])
            self.assertEqual(events[0]["state_before"], "three_point")
            self.assertEqual(events[0]["state_after"], "three_point")
            self.assertEqual(events[0]["label"], "三点平衡转移")
            html = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn('id="analysis-panels"', html)
            self.assertIn('id="tech-now"', html)
            self.assertIn('id="event-card"', html)
            self.assertIn("D.tokens", html)

    def test_public_finalize_writes_analysis_branch_segment_contract(self):
        with tempfile.TemporaryDirectory() as td:
            out = prepare_analysis(Path(td))
            beats = json.loads((out / "beats.json").read_text(encoding="utf-8"))
            data = json.loads((out / "data.js").read_text(encoding="utf-8")[len("window.__EXPL = "):-1])

            def fake_hf(segment_dir, args):
                if args == ["render"]:
                    target = segment_dir / "renders" / "main.mp4"
                    target.parent.mkdir(exist_ok=True)
                    target.write_bytes(b"playable-analysis-mp4")

            gen_overlay.finalize_segment(
                SimpleNamespace(ffprobe="ffprobe"), out, beats, data,
                {"citation": "《示例书》p.12"}, [], hf_runner=fake_hf,
                media_prober=lambda _exe, _path: {"duration": 3.0, "width": 1080, "height": 1920, "fps": 30.0},
            )
            meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
            jsonschema.Draft202012Validator(
                json.loads((SKILL / "contracts" / "segment.schema.json").read_text(encoding="utf-8"))
            ).validate(meta)
            self.assertEqual(meta["branch"], "analysis")
            self.assertEqual(meta["style"], "analysis")


if __name__ == "__main__":
    unittest.main()
