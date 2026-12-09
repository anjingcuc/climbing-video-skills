# -*- coding: utf-8 -*-
"""Public-CLI tests for the crux reveal display whitelist."""
import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import cv2
import numpy as np

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
from test_generator import evidence, make_project  # noqa: E402


SKILL = TESTS.parent
SCRIPT = SKILL / "scripts" / "gen_explainer.py"


def write_json(path, document):
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")


def reveal_document(holds, hold_ids):
    by_id = {item["id"]: item for item in holds["holds"]}
    events = []
    for order, hold_id in enumerate(hold_ids, 1):
        item = by_id[hold_id]
        events.append({
            "order": order, "hold_id": hold_id, "t": 0.2 * order,
            "t_end": 0.2 * order + 0.1, "limbs": ["lf"], "n_frames": 3,
            "x": item["x"], "y": item["y"], "bbox": item["bbox"],
            "color_hex": item["color_hex"],
        })
    return {
        "schema": "climbing_reveal_v1",
        "selection": {"by": "all", "value": None},
        "clusters": [{"id": 3, "name": "测试色", "n_holds": len(hold_ids)}],
        "source": {"holds": "holds.json", "contacts": "contacts.jsonl"},
        "image_size": [holds["width"], holds["height"]],
        "params": {"min_frames": 1},
        "counts": {"candidates": len(hold_ids), "contacted": len(hold_ids),
                   "reveal": len(hold_ids)},
        "reveal_hold_ids": list(hold_ids),
        "events": events,
        "unconfirmed_hold_ids": [],
        "contacted_other_color": [],
    }


def cli(root, style="explainer", reveal=True, check_only=False, skip_ffmpeg=True,
        extra=()):
    out = root / "segments" / "drop_knee"
    argv = [
        sys.executable, str(SCRIPT),
        "--video", str(root / "video.mp4"),
        "--biomech", str(root / "biomech.json"),
        "--holds", str(root / "holds.json"),
        "--contacts", str(root / "contacts.jsonl"),
        "--cues", str(root / "narration_timed.json"),
        "--beats", str(root / "beats.json"),
        "--crux", str(root / "crux.json"),
        "--out-dir", str(out), "--style", style,
    ]
    if reveal:
        argv += ["--reveal", str(root / "reveal.json")]
    if check_only:
        argv += ["--check-only"]
    elif skip_ffmpeg:
        argv += ["--skip-ffmpeg"]
    argv += list(extra)
    return subprocess.run(argv, capture_output=True, text=True, check=False), out


class RevealCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        make_project(self.root)
        holds = json.loads((self.root / "holds.json").read_text(encoding="utf-8"))
        write_json(self.root / "reveal.json", reveal_document(holds, [7]))

    def tearDown(self):
        self.temp.cleanup()

    def test_check_only_missing_reveal_emits_structured_error_without_segment_dir(self):
        result, out = cli(self.root, reveal=False, check_only=True)

        self.assertEqual(result.returncode, 2, result.stderr)
        report = json.loads(result.stdout)
        self.assertFalse(report["ok"])
        self.assertEqual(report["rule"], "reveal_required")
        self.assertEqual(report["json_path"], "$.reveal")
        self.assertIsNone(report["hold_id"])
        self.assertTrue(report["doc_anchor"])
        self.assertFalse(out.exists())

    def test_check_only_does_not_claim_reveal_success_for_analysis_style(self):
        beats_path = self.root / "beats.json"
        beats = json.loads(beats_path.read_text(encoding="utf-8"))
        beats["style"] = "analysis"
        write_json(beats_path, beats)
        result, out = cli(self.root, style="analysis", reveal=False, check_only=True)

        self.assertEqual(result.returncode, 2, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["rule"], "check_only_style_unsupported")
        self.assertFalse(out.exists())

    def test_check_only_valid_reveal_succeeds_without_decoding_or_segment_files(self):
        result, out = cli(self.root, check_only=True)

        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["rule"], "reveal_gates_passed")
        self.assertEqual(report["reveal_hold_ids"], [7])
        self.assertFalse(out.exists())
        self.assertFalse((self.root / "segments").exists())

    def use_split_evidence_and_reveal(self):
        holds_path = self.root / "holds.json"
        holds = json.loads(holds_path.read_text(encoding="utf-8"))
        target = copy.deepcopy(holds["holds"][0])
        target.update({"id": 8, "x": 480, "y": 800, "bbox": [450, 770, 510, 830],
                       "contours": [[[450, 770], [510, 770], [510, 830], [450, 830]]]})
        off_route = copy.deepcopy(holds["holds"][0])
        off_route.update({"id": 9, "x": 700, "y": 780, "bbox": [670, 750, 730, 810],
                          "contours": [[[670, 750], [730, 750], [730, 810], [670, 810]]]})
        holds["holds"] += [target, off_route]
        write_json(holds_path, holds)
        write_json(self.root / "reveal.json", reveal_document(holds, [7, 8]))
        crux_path = self.root / "crux.json"
        crux = json.loads(crux_path.read_text(encoding="utf-8"))
        crux["evidence"]["route_hold_ids"] = [7, 9]
        write_json(crux_path, crux)
        rows = [json.loads(line) for line in (self.root / "contacts.jsonl").read_text(encoding="utf-8").splitlines()]
        rows[0]["anchors"] = [{"id": "inf_lf_1", "x": 520.0, "y": 1120.0,
                               "r": 20.0, "t0": 0.0, "t1": 10.0}]
        for row in rows[1:]:
            row["rh"] = evidence("on", 9)
        (self.root / "contacts.jsonl").write_text(
            "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")

    def read_data(self, out):
        text = (out / "data.js").read_text(encoding="utf-8")
        return json.loads(text[len("window.__EXPL = "):-1])

    def test_explainer_display_geometry_is_intersection_not_evidence_union(self):
        self.use_split_evidence_and_reveal()

        result, out = cli(self.root, extra=("--duration", "3.0"))

        self.assertEqual(result.returncode, 0, result.stderr)
        data = self.read_data(out)
        self.assertEqual([item["id"] for item in data["holds"]], [7])
        self.assertTrue(all(item["route"] for item in data["holds"]))
        self.assertEqual(data["anchors"], [])
        self.assertNotIn("·非橙", (out / "index.html").read_text(encoding="utf-8"))

    def test_explainer_static_hold_references_cannot_escape_reveal(self):
        self.use_split_evidence_and_reveal()
        beats_path = self.root / "beats.json"
        original = json.loads(beats_path.read_text(encoding="utf-8"))
        original["style"] = "explainer"
        motion = [{"beat": "step1", "kind": "motion", "motion": "hips"}]
        cases = [
            ("beat", [[9, "target"]], motion,
             "explainer_hold_outside_reveal", "$.beats.step1.holds[0][0]", 9),
            ("from", [[7, "support"]], [{"beat": "step1", "kind": "force", "from": "hold:9", "to": "hold:7"}],
             "explainer_arrow_endpoint_outside_reveal", "$.arrows[0].from", 9),
            ("to", [[7, "support"]], [{"beat": "step1", "kind": "force", "from": "hold:7", "to": "hold:9"}],
             "explainer_arrow_endpoint_outside_reveal", "$.arrows[0].to", 9),
            ("not_before", [[7, "support"]], [{"beat": "step1", "kind": "force", "from": "lf", "to": "hips",
             "not_before": {"limb": "lf", "hold": 9}}],
             "explainer_not_before_outside_reveal", "$.arrows[0].not_before.hold", 9),
        ]
        for name, beat_holds, arrows, rule, json_path, hold_id in cases:
            for check_only in (False, True):
                with self.subTest(case=name, check_only=check_only):
                    shutil.rmtree(self.root / "segments", ignore_errors=True)
                    beats = copy.deepcopy(original)
                    beats["beats"]["step1"]["holds"] = beat_holds
                    beats["arrows"] = arrows
                    write_json(beats_path, beats)
                    result, out = cli(self.root, style="explainer", check_only=check_only)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    report = json.loads(result.stdout if check_only else result.stderr)
                    self.assertEqual(report["rule"], rule)
                    self.assertEqual(report["json_path"], json_path)
                    self.assertEqual(report["hold_id"], hold_id)
                    self.assertTrue(report["doc_anchor"].endswith("#explainer默认"))
                    self.assertFalse(out.exists())
                    self.assertFalse((out / "meta.json").exists())

    def test_explainer_force_and_motion_on_reveal_pass_check_only(self):
        self.use_split_evidence_and_reveal()
        beats_path = self.root / "beats.json"
        original = json.loads(beats_path.read_text(encoding="utf-8"))
        original["style"] = "explainer"
        original["beats"]["step1"]["holds"] = [[8, "target"]]
        cases = [
            ("force", [{"beat": "step1", "kind": "force", "from": "hold:7", "to": "hold:8"}]),
            ("motion", [{"beat": "step1", "kind": "motion", "motion": "hips"}]),
        ]
        for name, arrows in cases:
            with self.subTest(kind=name):
                beats = copy.deepcopy(original)
                beats["arrows"] = arrows
                write_json(beats_path, beats)
                result, out = cli(self.root, style="explainer", check_only=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(json.loads(result.stdout)["ok"])
                self.assertFalse(out.exists())

    def prepare_boulder_r_only_target(self):
        self.use_split_evidence_and_reveal()
        beats_path = self.root / "beats.json"
        beats = json.loads(beats_path.read_text(encoding="utf-8"))
        beats["style"] = "boulder"
        beats["beats"]["step1"]["holds"] = [[8, "target"]]
        beats["arrows"] = [{"beat": "step1", "kind": "motion", "motion": "hips"}]
        write_json(beats_path, beats)

    def test_boulder_r_only_target_can_be_highlighted(self):
        self.prepare_boulder_r_only_target()

        result, out = cli(self.root, style="boulder")

        self.assertEqual(result.returncode, 0, result.stderr)
        data = self.read_data(out)
        highlighted = [item["id"] for group in data["boulder"]["highlights"]
                       for item in group["holds"]]
        self.assertEqual(highlighted, [8])
        self.assertEqual([item["id"] for item in data["holds"]], [7])

    def test_boulder_check_only_valid_gates_emit_only_json_and_no_segment(self):
        self.prepare_boulder_r_only_target()

        result, out = cli(self.root, style="boulder", check_only=True)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.splitlines()), 1, result.stdout)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["reveal_hold_ids"], [7, 8])
        self.assertFalse(out.exists())
        self.assertFalse((self.root / "segments").exists())

    def prepare_boulder_limb_force(self, contact_hold):
        self.use_split_evidence_and_reveal()
        rows = [json.loads(line) for line in (self.root / "contacts.jsonl").read_text(encoding="utf-8").splitlines()]
        for row in rows[1:]:
            row["lf"] = evidence("on", contact_hold)
        (self.root / "contacts.jsonl").write_text(
            "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
        beats_path = self.root / "beats.json"
        beats = json.loads(beats_path.read_text(encoding="utf-8"))
        beats["style"] = "boulder"
        beats["beats"]["step1"]["holds"] = [[7, "support"]]
        beats["arrows"] = [{"beat": "step1", "kind": "force", "from": "lf", "to": "hips"}]
        write_json(beats_path, beats)

    def test_boulder_dynamic_limb_force_rejects_actual_off_route_contact(self):
        self.prepare_boulder_limb_force(contact_hold=9)

        for check_only in (False, True):
            with self.subTest(check_only=check_only):
                shutil.rmtree(self.root / "segments", ignore_errors=True)
                result, out = cli(self.root, style="boulder", check_only=check_only)
                self.assertEqual(result.returncode, 2, result.stderr)
                report = json.loads(result.stdout if check_only else result.stderr)
                self.assertEqual(report["rule"], "boulder_force_contact_outside_reveal")
                self.assertEqual(report["json_path"], "$.arrows[0].from")
                self.assertEqual(report["hold_id"], 9)
                self.assertFalse((out / "meta.json").exists())
                if check_only:
                    self.assertFalse(out.exists())

    def test_boulder_dynamic_off_route_contact_without_geometry_keeps_reveal_error(self):
        self.prepare_boulder_limb_force(contact_hold=9)
        holds_path = self.root / "holds.json"
        holds = json.loads(holds_path.read_text(encoding="utf-8"))
        holds["holds"] = [item for item in holds["holds"] if item["id"] != 9]
        write_json(holds_path, holds)

        result, out = cli(self.root, style="boulder", check_only=True)

        self.assertEqual(result.returncode, 2, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["rule"], "boulder_force_contact_outside_reveal")
        self.assertEqual(report["json_path"], "$.arrows[0].from")
        self.assertEqual(report["hold_id"], 9)
        self.assertFalse(out.exists())

    def test_boulder_dynamic_limb_force_on_reveal_is_allowed(self):
        self.prepare_boulder_limb_force(contact_hold=7)

        result, out = cli(self.root, style="boulder", check_only=True)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["ok"])
        self.assertFalse(out.exists())

    def test_boulder_static_hold_references_cannot_escape_reveal(self):
        self.use_split_evidence_and_reveal()
        beats_path = self.root / "beats.json"
        original = json.loads(beats_path.read_text(encoding="utf-8"))
        original["style"] = "boulder"
        original["beats"]["step1"]["holds"] = [[7, "support"]]
        motion = [{"beat": "step1", "kind": "motion", "motion": "hips"}]
        cases = [
            ("beat", [[9, "target"]], motion,
             "boulder_hold_outside_reveal", "$.beats.step1.holds[0][0]", 9, False),
            ("from", [[7, "support"]], [{"beat": "step1", "kind": "force", "from": "hold:9", "to": "hold:7"}],
             "boulder_arrow_endpoint_outside_reveal", "$.arrows[0].from", 9, False),
            ("to", [[7, "support"]], [{"beat": "step1", "kind": "force", "from": "hold:7", "to": "hold:9"}],
             "boulder_arrow_endpoint_outside_reveal", "$.arrows[0].to", 9, False),
            ("not_before", [[7, "support"]], [{"beat": "step1", "kind": "force", "from": "lf", "to": "hips",
             "not_before": {"limb": "lf", "hold": 9}}],
             "boulder_not_before_outside_reveal", "$.arrows[0].not_before.hold", 9, False),
            ("inferred", [[7, "support"]], [{"beat": "step1", "kind": "force", "from": "inf_lf_1", "to": "hips"}],
             "boulder_inferred_force_forbidden", "$.arrows[0].from", "inf_lf_1", False),
            ("extra", [[10, "target"]], motion,
             "boulder_hold_outside_reveal", "$.beats.step1.holds[0][0]", 10, True),
        ]
        for name, beat_holds, arrows, rule, json_path, hold_id, use_extra in cases:
            for check_only in (False, True):
                with self.subTest(case=name, check_only=check_only):
                    shutil.rmtree(self.root / "segments", ignore_errors=True)
                    beats = copy.deepcopy(original)
                    beats["beats"]["step1"]["holds"] = beat_holds
                    beats["arrows"] = arrows
                    write_json(beats_path, beats)
                    extra = ()
                    if use_extra:
                        extra_path = self.root / "holds-extra.json"
                        write_json(extra_path, {"holds": [{"id": 10, "x": 800, "y": 900,
                            "bbox": [770, 870, 830, 930]}]})
                        extra = ("--holds-extra", str(extra_path))
                    result, out = cli(self.root, style="boulder", check_only=check_only, extra=extra)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    report = json.loads(result.stdout if check_only else result.stderr)
                    self.assertEqual(report["rule"], rule)
                    self.assertEqual(report["json_path"], json_path)
                    self.assertEqual(report["hold_id"], hold_id)
                    self.assertTrue(report["doc_anchor"].endswith("#boulder"))
                    self.assertFalse(out.exists())
                    self.assertFalse((out / "meta.json").exists())

    def test_crux_real_styles_keep_encoded_source_colour_across_multiple_frames(self):
        writer = cv2.VideoWriter(str(self.root / "video.mp4"),
                                 cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (1080, 1920))
        self.assertTrue(writer.isOpened())
        for index in range(90):
            frame = np.full((1920, 1080, 3), (30, 140, 240), dtype=np.uint8)
            cv2.rectangle(frame, (100, 100), (300, 300), (40, 220, 40), -1)
            writer.write(frame)
        writer.release()
        timed_path = self.root / "narration_timed.json"
        timed = json.loads(timed_path.read_text(encoding="utf-8"))
        timed["total"] = 1.3
        timed["cues"] = [
            dict(timed["cues"][0], start=0.0, end=0.3, dur=0.3),
            dict(timed["cues"][1], start=0.35, end=0.75, dur=0.4),
            dict(timed["cues"][2], start=0.8, end=1.3, dur=0.5),
        ]
        write_json(timed_path, timed)

        for style in ("explainer", "boulder"):
            with self.subTest(style=style):
                shutil.rmtree(self.root / "segments", ignore_errors=True)
                beats_path = self.root / "beats.json"
                beats = json.loads(beats_path.read_text(encoding="utf-8"))
                beats["style"] = style
                if style == "boulder":
                    beats["arrows"] = [{"beat": "step1", "kind": "motion", "motion": "hips"}]
                write_json(beats_path, beats)
                result, out = cli(self.root, style=style, skip_ffmpeg=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                capture = cv2.VideoCapture(str(out / "retimed.mp4"))
                frames = []
                while True:
                    ok, frame = capture.read()
                    if not ok:
                        break
                    frames.append(frame)
                capture.release()
                self.assertGreaterEqual(len(frames), 3)
                for index in (0, len(frames) // 2, len(frames) - 1):
                    h, w = frames[index].shape[:2]
                    roi = frames[index][h // 2 - 8:h // 2 + 8, w // 2 - 8:w // 2 + 8]
                    mean = roi.mean(axis=(0, 1))
                    self.assertGreater(float(mean.max() - mean.min()), 100.0)
                    self.assertGreater(float(mean[2] - mean[0]), 80.0)
                draft = json.loads((out / "meta.draft.json").read_text(encoding="utf-8"))
                self.assertEqual(draft["reveal_gate"]["source_colour"], "code_path_no_greyscale")
                self.assertEqual(draft["reveal_gate"]["encoded_pixel_audit"], "not_run")

    def test_invalid_reveal_inputs_fail_before_any_ready_meta(self):
        original = json.loads((self.root / "reveal.json").read_text(encoding="utf-8"))
        cases = []
        schema_bad = copy.deepcopy(original)
        schema_bad["not_in_the_contract"] = True
        cases.append(("schema", schema_bad, "reveal_schema"))
        empty = copy.deepcopy(original)
        empty["reveal_hold_ids"] = []
        empty["events"] = []
        empty["counts"]["reveal"] = 0
        cases.append(("empty", empty, "reveal_empty"))
        wrong_size = copy.deepcopy(original)
        wrong_size["image_size"] = [1078, 1920]
        cases.append(("dimensions", wrong_size, "reveal_dimensions"))
        unknown = copy.deepcopy(original)
        unknown["reveal_hold_ids"] = [99]
        unknown["counts"]["reveal"] = 1
        cases.append(("unknown", unknown, "reveal_unknown_hold_id"))

        for name, document, rule in cases:
            for check_only in (False, True):
                with self.subTest(case=name, check_only=check_only):
                    write_json(self.root / "reveal.json", document)
                    result, out = cli(self.root, check_only=check_only)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    if check_only:
                        report = json.loads(result.stdout)
                        self.assertEqual(report["rule"], rule)
                        self.assertTrue(report["json_path"].startswith("$"))
                        self.assertIn("hold_id", report)
                        self.assertTrue(report["doc_anchor"])
                    self.assertFalse(out.exists())
                    self.assertFalse((out / "meta.json").exists())


if __name__ == "__main__":
    unittest.main()
