import contextlib
import copy
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import jsonschema

SKILL = Path(__file__).resolve().parents[1]
CAPS = SKILL.parent
sys.path.insert(0, str(SKILL / "scripts"))
import gen_explainer as ge  # noqa: E402

LIMBS = ("lh", "rh", "lf", "rf")


def pose():
    points = {0: (560, 560), 5: (520, 640), 6: (640, 640), 7: (500, 720), 8: (660, 720),
              9: (480, 800), 10: (700, 780), 11: (560, 880), 12: (620, 880),
              13: (540, 1000), 14: (660, 1020), 15: (520, 1120), 16: (730, 1280)}
    return [[float(points.get(i, (560, 560))[0]), float(points.get(i, (560, 560))[1])] for i in range(17)]


def evidence(status="off", hold_id=None):
    return {"status": status, "reason": "grip" if status == "on" else "away",
            "hold_id": hold_id, "nearest_hold_id": hold_id, "edge_d": 0.0}


def make_project(root, style="explainer"):
    frames = []
    contact_lines = [json.dumps({"kind": "meta", "schema": "climbing_contacts_v1",
                                 "width": 1080, "height": 1920, "anchors": []})]
    for i in range(300):
        t = i / 30
        frames.append({"i": i, "t": t, "kpts": pose(), "com": [590.0, 900.0]})
        row = {"kind": "frame", "i": i, "t": t, "pose": True, "climbing": True}
        for limb in LIMBS:
            row[limb] = evidence()
        row["lf"] = evidence("on", 7)
        contact_lines.append(json.dumps(row))
    biomech = {"schema": "climbing_biomech_v1", "fps": 30, "n_frames": len(frames),
               "torso_px": 300.0, "frames": frames}
    holds = {"schema": "climbing_holds_v1", "width": 1080, "height": 1920,
             "holds": [{"id": 7, "x": 730, "y": 1330, "bbox": [700, 1300, 760, 1360],
                        "contours": [[[700, 1300], [760, 1300], [760, 1360], [700, 1360]]],
                        "usable": True, "color_hex": "#222222"}]}
    reveal = {"schema": "climbing_reveal_v1", "selection": {"by": "all", "value": None},
              "clusters": [{"id": 3, "name": "测试色", "n_holds": 1}],
              "source": {"holds": "holds.json", "contacts": "contacts.jsonl"},
              "image_size": [1080, 1920], "params": {"min_frames": 1},
              "counts": {"candidates": 1, "contacted": 1, "reveal": 1},
              "reveal_hold_ids": [7],
              "events": [{"order": 1, "hold_id": 7, "t": 0.2, "t_end": 0.3,
                          "limbs": ["lf"], "n_frames": 3, "x": 730, "y": 1330,
                          "bbox": [700, 1300, 760, 1360], "color_hex": "#222222"}],
              "unconfirmed_hold_ids": [], "contacted_other_color": []}
    timed = json.loads((CAPS / "climbing-narration" / "tests" / "fixtures" / "narration_timed.valid.json").read_text(encoding="utf-8"))
    beats = {"schema": "climbing_explain_beats_v1", "crux_id": "drop_knee", "style": style,
             "timing": "flow", "window": [1.0, 2.0], "window_limits": [0.8, 2.2],
             "tiles": "top-right",
             "beats": {"hook": {"label": "折膝为什么"},
                       "step1": {"moment": 1.4, "label": "左脚踩住", "focus": ["lf", "hips"],
                                 "holds": [[7, "support"]]},
                       "principle": {"label": "转髋贴墙"}},
             "arrows": [{"beat": "step1", "from": "lf", "to": "hips", "kind": "force"}]}
    for name, doc in (("biomech.json", biomech), ("holds.json", holds), ("reveal.json", reveal),
                      ("narration_timed.json", timed), ("beats.json", beats)):
        (root / name).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    (root / "contacts.jsonl").write_text("\n".join(contact_lines) + "\n", encoding="utf-8")
    (root / "narration_preview.wav").write_bytes(b"RIFF" + b"\0" * 32)
    (root / "video.mp4").write_bytes(b"")
    (root / "crux.json").write_text(json.dumps({"id": "drop_knee", "tech": "drop_knee",
                                                "t0": 1.0, "t1": 2.0,
                                                "evidence": {"route_hold_ids": [7]}}), encoding="utf-8")
    return beats


def run_generator(root, style="explainer", duration=None, hud_top=None):
    out = root / "segments" / "drop_knee"
    argv = ["gen_explainer.py", "--video", str(root / "video.mp4"),
            "--biomech", str(root / "biomech.json"), "--holds", str(root / "holds.json"),
            "--reveal", str(root / "reveal.json"),
            "--contacts", str(root / "contacts.jsonl"), "--cues", str(root / "narration_timed.json"),
            "--beats", str(root / "beats.json"), "--crux", str(root / "crux.json"),
            "--out-dir", str(out), "--style", style, "--skip-ffmpeg"]
    if duration is not None:
        argv += ["--duration", str(duration)]
    if hud_top is not None:
        argv += ["--hud-top", str(hud_top)]
    with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()):
        ge.main()
    return out


class RealInputTests(unittest.TestCase):
    def test_new_contract_inputs_become_overlay_frames_without_confusing_unknown_and_off(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            make_project(root)
            analysis, route, anchors = ge.load_real_inputs(root / "biomech.json", root / "holds.json", root / "contacts.jsonl")
            self.assertEqual(analysis["stats"]["fps"], 30)
            self.assertEqual(route["image_size"], [1080, 1920])
            self.assertEqual(analysis["frames"][0]["contact_evidence"]["lh"]["status"], "off")
            self.assertEqual(analysis["frames"][0]["contact_evidence"]["lf"]["hold_id"], 7)
            self.assertEqual(route["holds"][0]["contour"][0], [700, 1300])
            self.assertEqual(anchors, [])


class GeneratorTests(unittest.TestCase):
    def test_three_second_prepare_writes_contract_beats_tokens_and_monotonic_frames(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            make_project(root)
            out = run_generator(root, duration=3.0)
            data = json.loads((out / "data.js").read_text(encoding="utf-8")[len("window.__EXPL = "):-1])
            self.assertEqual(data["n"], 90)
            self.assertEqual(data["tokens"]["tiles"], "top-right")
            self.assertEqual([f["t"] for f in data["frames"]], sorted(f["t"] for f in data["frames"]))
            self.assertNotIn("boulder", data)
            self.assertIn('id="g-skel"', (out / "index.html").read_text(encoding="utf-8"))
            beats = json.loads((out / "beats.json").read_text(encoding="utf-8"))
            schema = json.loads((SKILL / "contracts" / "beats.schema.json").read_text(encoding="utf-8"))
            jsonschema.Draft202012Validator(schema).validate(beats)
            self.assertTrue((out / "meta.draft.json").is_file())
            self.assertFalse((out / "meta.json").exists())

    def test_boulder_style_reuses_flow_and_precomputes_highlights_and_force_arrow(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            make_project(root, style="boulder")
            out = run_generator(root, style="boulder")
            data = json.loads((out / "data.js").read_text(encoding="utf-8")[len("window.__EXPL = "):-1])
            self.assertEqual(data["boulder"]["style"], "boulder")
            self.assertEqual(data["boulder"]["highlights"][0]["holds"][0]["id"], 7)
            self.assertEqual(data["boulder"]["arrows"][0]["hold"], 7)
            self.assertNotIn('id="g-skel"', (out / "index.html").read_text(encoding="utf-8"))
            self.assertTrue(json.loads((out / "boulder_audit.json").read_text(encoding="utf-8"))["ok"])

    def test_finalize_copies_render_and_writes_valid_segment_meta(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            make_project(root)
            out = run_generator(root, duration=3.0)
            data = json.loads((out / "data.js").read_text(encoding="utf-8")[len("window.__EXPL = "):-1])
            beats = json.loads((out / "beats.json").read_text(encoding="utf-8"))
            calls = []

            def fake_hf(segment_dir, args):
                calls.append(args)
                if args == ["render"]:
                    target = segment_dir / "renders" / "main.mp4"
                    target.parent.mkdir(exist_ok=True)
                    target.write_bytes(b"playable-mp4-fixture")

            def fake_probe(_executable, path):
                self.assertEqual(path.name, "final.mp4")
                return {"duration": 3.0, "width": 1080, "height": 1920, "fps": 30.0}

            ge.finalize_segment(SimpleNamespace(ffprobe="ffprobe"), out, beats, data,
                                {"citation": "《示例书》p.12"}, [],
                                hf_runner=fake_hf, media_prober=fake_probe)
            self.assertEqual(calls, [["check"], ["render"]])
            self.assertEqual((out / "final.mp4").read_bytes(), b"playable-mp4-fixture")
            meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
            schema = json.loads((SKILL / "contracts" / "segment.schema.json").read_text(encoding="utf-8"))
            jsonschema.Draft202012Validator(schema).validate(meta)
            self.assertEqual(meta["video"]["duration"], 3.0)
            self.assertEqual(meta["hyperframes"]["version"], "0.10.45")
            self.assertTrue(meta["source_time_monotonic"])

    def test_short_cue_step_cards_never_occlude_the_next_card(self):
        cue_meta = [
            {"role": "hook", "text": "开场", "label": "开场", "start": 0.0, "end": 0.4},
            {"role": "step1", "text": "动作", "label": "动作", "start": 0.45, "end": 1.25},
            {"role": "principle", "text": "原理", "label": "原理", "start": 1.3, "end": 2.0},
        ]
        args = SimpleNamespace(series="测试", crux_label="短句")
        html = ge.skeleton_html(args, {"tech": "weight_transfer"}, 1080, 1920,
                                [0, 0, 1080, 1920], 3.0, cue_meta, cue_meta)
        entrances = {int(i): float(t) for i, t in re.findall(r'tl\.to\("#stepin(\d+)", \{opacity:1[^}]+\}, ([0-9.-]+)\)', html)}
        exits = {int(i): float(t) for i, t in re.findall(r'tl\.set\("#stepin(\d+)", \{opacity:0\}, ([0-9.-]+)\)', html)}
        self.assertEqual(len(entrances), 3)
        self.assertEqual(len(exits), 3)
        for i in range(2):
            self.assertLessEqual(exits[i], entrances[i + 1], (exits, entrances))

    def test_boulder_short_cue_cards_use_the_same_occlusion_guard(self):
        import boulder_style
        cards = [{"role": role, "t0": start, "t1": end, "title": [role], "sub": [], "w": 300, "label": role}
                 for role, start, end in (("hook", 0.0, 0.4), ("step1", 0.45, 1.25), ("principle", 1.3, 2.0))]
        _clips, tweens = boulder_style.card_html(cards)
        entrances = {int(i): float(t) for i, t in re.findall(r'fromTo\("#cardin(\d+)"[^\n]+, ([0-9.-]+)\);', tweens)}
        exits = {int(i): float(t) for i, t in re.findall(r'tl\.set\("#cardin(\d+)", \{opacity:0\}, ([0-9.-]+)\)', tweens)}
        for i in range(2):
            self.assertLessEqual(exits[i], entrances[i + 1], (exits, entrances))

    def test_boulder_ready_meta_records_the_chapter_screen_reservation(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            make_project(root, style="boulder")
            out = run_generator(root, style="boulder", hud_top=96)
            data = json.loads((out / "data.js").read_text(encoding="utf-8")[len("window.__EXPL = "):-1])
            beats = json.loads((out / "beats.json").read_text(encoding="utf-8"))

            def fake_hf(segment_dir, args):
                if args == ["render"]:
                    target = segment_dir / "renders" / "main.mp4"
                    target.parent.mkdir(exist_ok=True)
                    target.write_bytes(b"playable-mp4-fixture")

            def fake_probe(_executable, path):
                return {"duration": data["dur"], "width": 1080, "height": 1920, "fps": 30.0}

            ge.finalize_segment(SimpleNamespace(ffprobe="ffprobe"), out, beats, data,
                                {"citation": "《示例书》p.12"}, [],
                                hf_runner=fake_hf, media_prober=fake_probe)
            meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["screen_reserved"],
                             [{"id": "chapter_hud", "rect": [0, 0, 1080, 96]}])
            self.assertGreaterEqual(data["top_offset"] + data["boulder"]["layout"]["card_y"] - 8, 96)

    def test_retimed_reuses_the_same_source_flow_crop_and_generator(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            video = root / "source.mp4"
            video.write_bytes(b"source")
            out = root / "retimed.mp4"
            segs = [{"beat": "hook", "mode": "play", "out_t0": 0.0, "out_t1": 1.0,
                     "src_t0": 2.0, "src_t1": 3.0, "speed": 0.5, "frames": 30, "seek": 2.0}]
            with mock.patch.object(ge, "run", side_effect=lambda cmd: out.write_bytes(b"retimed")) as runner:
                self.assertFalse(ge.render_retimed(video, segs, [0, 0, 1080, 1920], out))
                self.assertTrue(ge.render_retimed(video, segs, [0, 0, 1080, 1920], out))
                self.assertEqual(runner.call_count, 1)
                out.write_bytes(b"corrupt")
                self.assertFalse(ge.render_retimed(video, segs, [0, 0, 1080, 1920], out))
                self.assertEqual(runner.call_count, 2)

    def test_general_biomechanics_citation_is_allowed_without_fake_page(self):
        import boulder_style
        self.assertTrue(boulder_style.has_page_number("通用生物力学"))
        self.assertFalse(boulder_style.has_page_number("只有书名"))


if __name__ == "__main__":
    unittest.main()
