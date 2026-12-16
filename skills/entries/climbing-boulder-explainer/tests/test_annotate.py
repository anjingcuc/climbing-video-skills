# -*- coding: utf-8 -*-
"""叠加图层计划 CLI：把已对齐标注变成可审计的 PNG 与源片时间窗。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import jsonschema
from PIL import Image

SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / "scripts" / "annotate.py"
TOKENS = SKILL.parents[1] / "capabilities" / "climbing-explain-render" / "assets" / "tokens.json"


class AnnotateCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.annotations = self.root / "aligned.json"
        self.output = self.root / "overlay_plan.json"
        self.holds = self.root / "holds.json"
        self.holds.write_text(json.dumps({
            "schema": "climbing_holds_v1", "width": 2160, "height": 3840,
            "holds": [
                {"id": 57, "x": 1000, "y": 2000, "bbox": [900, 1900, 1100, 2100],
                 "contours": [[[900, 1900], [1100, 1900], [1100, 2100], [900, 2100]]]},
                {"id": 63, "x": 1400, "y": 1600, "bbox": [1300, 1500, 1500, 1700],
                 "contours": [[[1300, 1500], [1500, 1500], [1500, 1700], [1300, 1700]]]},
            ],
        }), encoding="utf-8")
        self.biomech = self.root / "biomech.json"
        frames = []
        for i in range(450):
            frames.append({"i": i, "t": i / 30.0,
                           "com": [1000.0 + i, 2000.0],
                           "kpts": [[1000.0, 2000.0]] * 17,
                           "limbs": {limb: {"xy": [1000.0, 2000.0]}
                                     for limb in ("lh", "rh", "lf", "rf")}})
        self.biomech.write_text(json.dumps({"fps": 30, "frames": frames}), encoding="utf-8")
        self.contacts = self.root / "contacts.jsonl"
        with self.contacts.open("w", encoding="utf-8") as handle:
            handle.write('{"kind":"meta","fps":30}\n')
            for i in range(450):
                row = {"kind": "frame", "i": i, "t": i / 30.0}
                for limb in ("lh", "rh", "lf", "rf"):
                    row[limb] = {"status": "on", "hold_id": 57}
                handle.write(json.dumps(row) + "\n")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, annotations, tokens=TOKENS, extra_args=(), assets_name="assets", output_name="overlay_plan.json"):
        self.annotations.write_text(json.dumps(annotations, ensure_ascii=False), encoding="utf-8")
        self.output = self.root / output_name
        return subprocess.run([
            sys.executable, str(SCRIPT), str(self.annotations),
            "--holds", str(self.holds), "--biomech", str(self.biomech),
            "--contacts", str(self.contacts), "--output", str(self.output),
            "--assets-dir", str(self.root / assets_name), "--tokens", str(tokens),
            *extra_args,
        ], capture_output=True, text=True)

    def test_composites_atomic_windows_and_records_outline_arrow_geometry(self):
        result = self.run_cli({
            "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
            "prompts": [{"id": "raise", "t0": 9.0, "t1": 12.0,
                         "label": "左脚提高", "sub": "脚高了才够得着"}],
            "highlights": [{"id": "target", "t0": 9.5, "t1": 11.0,
                            "holds": [[57, "origin"], [63, "target"]]}],
            "arrows": [{"id": "raise_foot", "t0": 10.0, "t1": 11.2,
                        "label": "左脚提高", "force": {"from_hold": 57, "to_hold": 63}}],
            "flow": {"principle": [{"id": "book", "t0": 10.5, "t1": 12.5,
                                    "text": "重心先到位", "citation": "《攀岩圣经》p.56"}]},
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        schema = json.loads((SKILL / "contracts" / "overlay_plan.schema.json").read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(schema).validate(plan)
        self.assertGreaterEqual(len(plan["clips"]), 4)
        clip = next(c for c in plan["clips"] if c["t0"] == 10.5)
        self.assertIn("raise_foot", clip["annotation_ids"])
        self.assertIn("book", clip["annotation_ids"])
        arrow = next(a for a in clip["arrows"] if a["id"] == "raise_foot")
        self.assertEqual(arrow["p0"], [550.0, 950.0])
        with Image.open(clip["image"]["path"]) as image:
            self.assertEqual(image.size, (1080, 1920))
            self.assertIsNotNone(image.getbbox())

    def test_writes_wall_and_hud_layers_and_legacy_composite(self):
        result = self.run_cli({
            "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
            "prompts": [{"id": "raise", "t0": 10.0, "t1": 11.2,
                         "label": "左脚提高", "sub": "脚高了才够得着"}],
            "highlights": [{"id": "target", "t0": 10.0, "t1": 11.2,
                            "holds": [[57, "origin"]]}],
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        schema = json.loads((SKILL / "contracts" / "overlay_plan.schema.json").read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(schema).validate(plan)
        clip = plan["clips"][0]
        with Image.open(clip["wall_image"]["path"]).convert("RGBA") as wall, \
                Image.open(clip["hud_image"]["path"]).convert("RGBA") as hud, \
                Image.open(clip["image"]["path"]).convert("RGBA") as legacy:
            self.assertIsNotNone(wall.getbbox())
            self.assertIsNotNone(hud.getbbox())
            self.assertEqual(legacy, Image.alpha_composite(wall, hud))
            self.assertEqual(wall.getpixel((680, 60))[3], 0)
            self.assertGreater(hud.getpixel((680, 60))[3], 0)

    def test_arrow_labels_live_only_in_editable_hud_layer(self):
        document = {
            "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
            "arrows": [{"id": "raise_foot", "t0": 10.0, "t1": 11.2,
                        "label": "左脚提高", "force": {"from_hold": 57, "to_hold": 63}}],
        }
        labelled = self.run_cli(document, assets_name="assets_labelled", output_name="labelled.json")
        self.assertEqual(labelled.returncode, 0, labelled.stderr)
        labelled_plan = json.loads(self.output.read_text(encoding="utf-8"))
        wall_labelled = Path(labelled_plan["clips"][0]["wall_image"]["path"]).read_bytes()
        hud_labelled = Path(labelled_plan["clips"][0]["hud_image"]["path"]).read_bytes()
        document["arrows"][0].pop("label")
        plain = self.run_cli(document, assets_name="assets_plain", output_name="plain.json")
        self.assertEqual(plain.returncode, 0, plain.stderr)
        plain_plan = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(Path(plain_plan["clips"][0]["wall_image"]["path"]).read_bytes(), wall_labelled)
        self.assertNotEqual(Path(plain_plan["clips"][0]["hud_image"]["path"]).read_bytes(), hud_labelled)

    def test_external_tokens_drive_annotation_palette_and_arrow_width(self):
        custom = json.loads(TOKENS.read_text(encoding="utf-8"))
        custom["palette"]["force"] = "#010203"
        custom["typography"]["boulder_arrow_line"] = 19
        custom_path = self.root / "tokens.json"
        custom_path.write_text(json.dumps(custom), encoding="utf-8")
        result = self.run_cli({
            "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
            "arrows": [{"id": "token_arrow", "t0": 10.0, "t1": 11.2,
                        "force": {"from_hold": 57, "to_hold": 63}}],
        }, tokens=custom_path)
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        found = False
        for clip in plan["clips"]:
            with Image.open(clip["image"]["path"]) as image:
                found = found or any(pixel[:3] == (1, 2, 3) for pixel in image.getdata())
        self.assertTrue(found, "PNG 应使用外部 tokens 的 force=#010203")
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("AMBER = (255, 211, 92)", source)
        self.assertNotIn("def draw_arrow(draw, p0, p1, color, width=13)", source)
        self.assertIn("boulder_arrow_line", source)

    def test_motion_arrow_uses_real_displacement_from_window_start(self):
        doc = json.loads(self.biomech.read_text(encoding="utf-8"))
        for frame in doc["frames"]:
            frame["kpts"][11] = frame["kpts"][12] = [1000.0 + 10 * frame["i"], 2000.0]
        self.biomech.write_text(json.dumps(doc), encoding="utf-8")
        result = self.run_cli({
            "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
            "arrows": [{"id": "swing", "t0": 10.0, "t1": 11.2,
                        "motion": "hips", "label": "一甩"}],
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        arrow = plan["clips"][0]["arrows"][0]
        self.assertEqual(arrow["kind"], "motion")
        self.assertEqual(arrow["p0"], [2000.0, 1000.0])
        self.assertGreater(arrow["p1"][0], arrow["p0"][0] + 40)

    def test_facing_arrow_names_the_hand_proven_by_contact(self):
        rows = self.contacts.read_text(encoding="utf-8").splitlines()
        with self.contacts.open("w", encoding="utf-8") as handle:
            handle.write(rows[0] + "\n")
            for i in range(450):
                row = {"kind": "frame", "i": i, "t": i / 30.0,
                       "rh": {"status": "on", "hold_id": 57},
                       "lh": {"status": "off", "hold_id": None},
                       "lf": {"status": "on", "hold_id": 63},
                       "rf": {"status": "on", "hold_id": 63}}
                handle.write(json.dumps(row) + "\n")
        result = self.run_cli({
            "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
            "flow": {"facing": [{"id": "side", "t0": 10.0, "t1": 11.2,
                                 "hold": 57, "angle": 0, "mode": "pull", "limb": "rh",
                                 "evidence_frame": 300, "label": "侧拉"}]},
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        arrow = plan["clips"][0]["arrows"][0]
        self.assertEqual(arrow["kind"], "facing")
        self.assertEqual(arrow["p0"], [550.0, 1000.0])
        self.assertEqual(arrow["p1"], [720.0, 1000.0])
        self.assertEqual(arrow["mode"], "pull")
        self.assertEqual(arrow["limb"], "rh")
        self.assertEqual(arrow["evidence_frame"], 300)
        self.assertIn("右手", arrow["label"])
        self.assertTrue(all(c["t1"] - c["t0"] >= 0.4 - 1e-9 for c in plan["clips"]))

    def test_facing_hides_when_manual_opening_evidence_is_incomplete(self):
        complete = {"id": "side", "t0": 10.0, "t1": 11.2,
                    "hold": 57, "angle": 0, "mode": "pull", "limb": "rh",
                    "evidence_frame": 300, "label": "侧拉"}
        for missing in ("angle", "mode", "limb", "evidence_frame"):
            with self.subTest(missing=missing):
                spec = dict(complete)
                del spec[missing]
                result = self.run_cli({
                    "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
                    "flow": {"facing": [spec]},
                })
                self.assertEqual(result.returncode, 0, result.stderr)
                plan = json.loads(self.output.read_text(encoding="utf-8"))
                self.assertEqual(plan["clips"], [])
                self.assertTrue(any("side" in warning for warning in plan["warnings"]))

    def test_facing_hides_when_evidence_frame_does_not_prove_declared_contact(self):
        rows = [json.loads(line) for line in self.contacts.read_text(encoding="utf-8").splitlines()]
        rows[301]["rh"] = {"status": "off", "hold_id": None}
        self.contacts.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
        result = self.run_cli({
            "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
            "flow": {"facing": [{"id": "side", "t0": 10.0, "t1": 11.2,
                                 "hold": 57, "angle": 0, "mode": "pull", "limb": "rh",
                                 "evidence_frame": 300}]},
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(plan["clips"], [])
        self.assertTrue(any("side" in warning for warning in plan["warnings"]))

    def test_facing_waits_for_stable_contact_instead_of_single_frame_touch(self):
        rows = [json.loads(line) for line in self.contacts.read_text(encoding="utf-8").splitlines()]
        for row in rows[1:]:
            row["rh"] = {"status": "on" if row.get("i") in (300, 306) else "off",
                         "hold_id": 57 if row.get("i") in (300, 306) else None}
        self.contacts.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
        result = self.run_cli({
            "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
            "flow": {"facing": [{"id": "side", "t0": 10.0, "t1": 11.2,
                                 "hold": 57, "angle": 0, "mode": "pull", "limb": "rh",
                                 "evidence_frame": 300}]},
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(plan["clips"], [])
        self.assertTrue(any("side" in warning for warning in plan["warnings"]))

    def test_facing_shifts_to_clear_wall_side_without_changing_direction(self):
        document = json.loads(self.biomech.read_text(encoding="utf-8"))
        for frame in document["frames"]:
            frame["kpts"] = [[1200.0 if index % 2 == 0 else 1400.0, 2000.0]
                             for index in range(17)]
        self.biomech.write_text(json.dumps(document), encoding="utf-8")
        result = self.run_cli({
            "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
            "flow": {"facing": [{"id": "side", "t0": 10.0, "t1": 11.2,
                                 "hold": 57, "angle": 0, "mode": "pull", "limb": "rh",
                                 "evidence_frame": 300}]},
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        arrow = plan["clips"][0]["arrows"][0]
        self.assertEqual(arrow["p0"], [550.0, 1024.0])
        self.assertEqual(arrow["p1"], [720.0, 1024.0])
        self.assertEqual(arrow["p1"][0] - arrow["p0"][0], 170.0)
        self.assertEqual(arrow["p1"][1] - arrow["p0"][1], 0.0)

    def test_opposed_facing_also_shifts_to_zero_occlusion_wall_side(self):
        document = json.loads(self.biomech.read_text(encoding="utf-8"))
        for frame in document["frames"]:
            frame["kpts"] = [[1200.0 if index % 2 == 0 else 1400.0, 2000.0]
                             for index in range(17)]
            frame["limbs"]["lf"]["xy"] = [1400.0, 2000.0]
        self.biomech.write_text(json.dumps(document), encoding="utf-8")
        result = self.run_cli({
            "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
            "flow": {"facing": [{"id": "opposed", "t0": 10.0, "t1": 11.2,
                                 "hold": 57, "angle": 0, "mode": "opposed", "limb": "rh",
                                 "against": "lf", "evidence_frame": 300}]},
        })

        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        arrow = plan["clips"][0]["arrows"][0]
        self.assertEqual(arrow["mode"], "opposed")
        self.assertEqual(arrow["p0"], [550.0, 1024.0])
        self.assertEqual(arrow["p1"], [700.0, 1024.0])

    def test_facing_hides_with_warning_when_no_zero_occlusion_candidate_exists(self):
        document = json.loads(self.biomech.read_text(encoding="utf-8"))
        for frame in document["frames"]:
            frame["kpts"] = [None] * 17
            for index, point in ((5, [1000.0, 1800.0]), (6, [1400.0, 2200.0]),
                                 (11, [1000.0, 1800.0]), (12, [1400.0, 2200.0])):
                frame["kpts"][index] = point
        self.biomech.write_text(json.dumps(document), encoding="utf-8")
        result = self.run_cli({
            "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
            "flow": {"facing": [{"id": "blocked", "t0": 10.0, "t1": 11.2,
                                 "hold": 57, "angle": 0, "mode": "pull", "limb": "rh",
                                 "evidence_frame": 300}]},
        })

        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(plan["clips"], [])
        self.assertTrue(any("blocked" in warning and "净空" in warning
                            for warning in plan["warnings"]), plan["warnings"])

    def test_short_facing_cannot_bypass_zero_occlusion_requirement(self):
        document = json.loads(self.biomech.read_text(encoding="utf-8"))
        for frame in document["frames"]:
            frame["kpts"] = [[1100.0, 2000.0]] * 17
        self.biomech.write_text(json.dumps(document), encoding="utf-8")
        result = self.run_cli({
            "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
            "flow": {"facing": [{"id": "short", "t0": 10.0, "t1": 11.2,
                                 "hold": 57, "angle": 0, "mode": "pull", "limb": "rh",
                                 "length": 4, "evidence_frame": 300}]},
        })

        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(plan["clips"], [])
        self.assertTrue(any("short" in warning and "净空" in warning
                            for warning in plan["warnings"]), plan["warnings"])

    def test_tension_rejects_unknown_instead_of_treating_it_as_contact(self):
        rows = self.contacts.read_text(encoding="utf-8").splitlines()
        with self.contacts.open("w", encoding="utf-8") as handle:
            handle.write(rows[0] + "\n")
            for i in range(450):
                row = {"kind": "frame", "i": i, "t": i / 30.0,
                       "lh": {"status": "on", "hold_id": 57},
                       "rh": {"status": "unknown", "hold_id": None}}
                handle.write(json.dumps(row) + "\n")
        result = self.run_cli({
            "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
            "flow": {"tension": [{"id": "bad", "t0": 10.0, "t1": 11.2,
                                  "limbs": ["lh", "rh"], "label": "张力"}]},
        })
        self.assertEqual(result.returncode, 2)
        self.assertIn("两端没有同时接触", result.stderr)
        self.assertFalse(self.output.exists())

    def test_support_pill_counts_only_on_not_off_or_unknown(self):
        rows = self.contacts.read_text(encoding="utf-8").splitlines()
        with self.contacts.open("w", encoding="utf-8") as handle:
            handle.write(rows[0] + "\n")
            for i in range(450):
                row = {"kind": "frame", "i": i, "t": i / 30.0,
                       "lh": {"status": "on", "hold_id": 57},
                       "rh": {"status": "off", "hold_id": None},
                       "lf": {"status": "on", "hold_id": 63},
                       "rf": {"status": "unknown", "hold_id": None}}
                handle.write(json.dumps(row) + "\n")
        result = self.run_cli({
            "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
            "flow": {"contact": [{"t0": 10.0, "t1": 10.5}]},
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(plan["clips"][0]["support_points"], 2)

    def test_flow_band_is_always_accompanied_by_a_legend(self):
        result = self.run_cli({
            "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
            "flow": {"flow": [{"id": "first", "t0": 10.0, "t1": 11.2}]},
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertTrue(plan["clips"][0]["legend"])
        self.assertIn("first", plan["clips"][0]["annotation_ids"])

    def test_hud_offset_moves_cards_without_moving_wall_annotations(self):
        document = {
            "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
            "prompts": [{"id": "raise", "t0": 10.0, "t1": 11.2,
                         "label": "提高", "sub": "脚高了才够得着"}],
            "arrows": [{"id": "raise_foot", "t0": 10.0, "t1": 11.2,
                        "label": "左脚提高", "force": {"from_hold": 57, "to_hold": 63}}],
        }
        baseline = self.run_cli(document, output_name="baseline.json")
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        shifted = self.run_cli(document, extra_args=("--hud-offset-y", "96"),
                               assets_name="assets_shifted", output_name="shifted.json")
        self.assertEqual(shifted.returncode, 0, shifted.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        clip = next(c for c in plan["clips"] if "raise" in c["annotation_ids"])
        arrow = next(a for a in clip["arrows"] if a["id"] == "raise_foot")
        self.assertEqual(arrow["p0"], [550.0, 950.0])
        with Image.open(clip["image"]["path"]).convert("RGBA") as image:
            self.assertEqual(image.getpixel((680, 60))[3], 0)
            self.assertGreater(image.getpixel((680, 156))[3], 0)

    def test_unknown_annotation_field_is_rejected_without_output(self):
        result = self.run_cli({
            "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
            "bogus": True,
        })
        self.assertEqual(result.returncode, 2)
        self.assertIn("bogus", result.stderr)
        self.assertFalse(self.output.exists())

    def test_same_legacy_id_in_different_groups_is_disambiguated(self):
        result = self.run_cli({
            "schema": "climbing_boulder_annotations_v1", "route_id": "black-v3", "src": "v01",
            "prompts": [{"id": "same", "t0": 10.0, "t1": 11.2, "label": "提高"}],
            "highlights": [{"id": "same", "t0": 10.0, "t1": 11.2, "holds": [[57, "origin"]]}],
            "arrows": [{"id": "same", "t0": 10.0, "t1": 11.2,
                        "force": {"from_hold": 57, "to_hold": 63}}],
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        ids = plan["clips"][0]["annotation_ids"]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 3)


if __name__ == "__main__":
    unittest.main()
