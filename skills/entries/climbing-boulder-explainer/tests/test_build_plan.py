# -*- coding: utf-8 -*-
"""章节计划 CLI：身份记录、标注窗口与 ready 难点精讲段的拼装。"""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import jsonschema
from referencing import Registry, Resource
from PIL import Image

SKILL = Path(__file__).resolve().parents[1]
REPO = SKILL.parents[2]
SCRIPT = SKILL / "scripts" / "build_plan.py"


class BuildPlanCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Path(self.tmp.name)
        (self.project / "draft").mkdir()
        (self.project / "subs").mkdir()
        (self.project / "assets").mkdir()
        self.media = self.project / "assets" / "source.mp4"
        self.media_description = {"path": str(self.media), "sha256": "0" * 64,
                                  "duration": 90.0, "width": 2160, "height": 3840, "fps": 30.0}
        (self.project / "assets" / "identity.json").write_text(json.dumps([{
            "local_copy": str(self.media), "match": True, "media": self.media_description,
        }]), encoding="utf-8")
        (self.project / "subs" / "cues.json").write_text("[]", encoding="utf-8")
        (self.project / "subs" / "transcript.json").write_text('{"words":[]}', encoding="utf-8")
        self.overlay = self.project / "draft" / "overlay_plan.json"
        image_path = self.project / "draft" / "overlay.png"
        Image.new("RGBA", (1080, 1920), (0, 0, 0, 0)).save(image_path)
        self.overlay.write_text(json.dumps({
            "schema": "climbing_boulder_overlay_plan_v1", "route_id": "black-v3", "src": "v01",
            "clips": [{"id": "boulder_000", "src": "v01", "t0": 10.0, "t1": 11.2,
                       "image": {"path": str(image_path),
                                 "sha256": hashlib.sha256(image_path.read_bytes()).hexdigest(),
                                 "width": 1080, "height": 1920},
                       "annotation_ids": ["raise"], "arrows": []}],
            "warnings": [],
        }), encoding="utf-8")
        self.input = self.project / "draft" / "boulder.json"
        self.output = self.project / "draft" / "plan.json"

    def tearDown(self):
        self.tmp.cleanup()

    def add_explain(self):
        segment = self.project / "segments" / "crux_raise"
        segment.mkdir(parents=True, exist_ok=True)
        (segment / "cues.json").write_text("[]", encoding="utf-8")
        (segment / "final.mp4").write_bytes(b"guarded-crux")
        digest = hashlib.sha256((segment / "final.mp4").read_bytes()).hexdigest()
        (segment / "meta.json").write_text(json.dumps({
            "schema": "climbing_explain_segment_v1", "crux_id": "crux_raise",
            "branch": "real", "style": "boulder", "timing": "flow",
            "video": {"path": "final.mp4", "sha256": digest, "duration": 3.0,
                      "width": 1080, "height": 1920, "fps": 30.0},
            "beats": "beats.json", "tokens": {"schema": "climbing_design_tokens_v1", "tiles": "top-right"},
            "hyperframes": {"version": "0.8.6"}, "source_time_monotonic": True,
            "screen_reserved": [{"id": "chapter_hud", "rect": [0, 0, 1080, 96]}],
            "n_frames": 90, "segments": [{"beat": "step1", "mode": "play", "out_t0": 0,
                                           "out_t1": 3, "src_t0": 40, "src_t1": 41.5, "speed": 0.5}],
            "citation": "通用生物力学",
        }), encoding="utf-8")
        fixture = REPO / "skills" / "capabilities" / "climbing-explain-render" / "tests" / "fixtures" / "occlusion_audit.valid.json"
        audit = json.loads(fixture.read_text(encoding="utf-8"))
        audit.update({"segment": "crux_raise", "video_sha256": digest})
        (segment / "occlusion_audit.json").write_text(json.dumps(audit), encoding="utf-8")
        return {"id": "crux_raise", "after": "theme", "directory": "segments/crux_raise",
                "captions": "segments/crux_raise/cues.json", "role": "explain"}

    def run_cli(self, document):
        self.input.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        return subprocess.run([sys.executable, str(SCRIPT), str(self.input),
                               "--project", str(self.project), "--output", str(self.output)],
                              capture_output=True, text=True)

    def document(self):
        return {
            "schema": "climbing_boulder_draft_v1", "route_id": "black-v3",
            "sources": [{"id": "v01", "media": str(self.media), "subs": "subs"}],
            "chapters": [
                {"id": "theme", "title": "线路特点",
                 "cuts": [{"source": "v01", "in": 5.0, "out": 28.0, "role": "main"}]},
                {"id": "start", "title": "起步", "short": "挂脚要高",
                 "cuts": [{"source": "v01", "in": 28.0, "out": 46.85, "role": "main"}]},
            ],
            "overlay_plan": "draft/overlay_plan.json",
            "explains": [self.add_explain()],
        }

    def test_assembles_atomic_annotation_chapter_and_ready_explain_source(self):
        result = self.run_cli(self.document())
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        schema = json.loads((REPO / "skills" / "capabilities" / "climbing-jianying-draft" /
                             "contracts" / "chapter_plan_v1.schema.json").read_text(encoding="utf-8"))
        media_schema = json.loads((REPO / "skills" / "capabilities" / "climbing-media-prep" /
            "contracts" / "media_description.schema.json").read_text(encoding="utf-8"))
        registry = Registry().with_resource(
            media_schema["$id"], Resource.from_contents(media_schema))
        jsonschema.Draft202012Validator(schema, registry=registry).validate(plan)
        self.assertEqual([s["id"] for s in plan["sources"]], ["v01", "crux_raise"])
        self.assertEqual(plan["sources"][0]["media"], self.media_description)
        overlay_segments = [s for s in plan["segments"] if s["src"] == "v01" and s["in"] < 12]
        self.assertEqual([(s["in"], s["out"]) for s in overlay_segments],
                         [(5.0, 10.0), (10.0, 11.2), (11.2, 28.0)])
        explain_index = next(i for i, s in enumerate(plan["segments"]) if s["src"] == "crux_raise")
        self.assertEqual(plan["segments"][explain_index - 1]["out"], 28.0)
        self.assertEqual(plan["segments"][explain_index + 1]["in"], 28.0)
        overlay = plan["overlays"][0]
        self.assertEqual(overlay["name"], "boulder-annotations")
        self.assertEqual(len(overlay["clips"]), 1)
        chapter_id = overlay["clips"][0]["chapter"]
        chapter = next(c for c in plan["chapters"] if c["id"] == chapter_id)
        segment = next(s for s in plan["segments"] if s["id"] == chapter["segment_ids"][0])
        self.assertEqual((segment["in"], segment["out"]), (10.0, 11.2))
        self.assertEqual(plan["breaths"], {"v01": str(self.project / "subs" / "transcript.json")})
        self.assertEqual(len(plan["captions"]), 2)

    def test_ready_explain_requires_complete_matching_occlusion_audit(self):
        for case in ("missing", "failed", "incomplete", "wrong_video_sha", "empty_measured_hud"):
            with self.subTest(case=case):
                document = self.document()
                segment = self.project / "segments" / "crux_raise"
                final_before = (segment / "final.mp4").read_bytes()
                audit_path = segment / "occlusion_audit.json"
                audit = json.loads(audit_path.read_text(encoding="utf-8"))
                if case == "missing":
                    audit_path.unlink()
                else:
                    if case == "failed":
                        audit["passed"] = False
                    elif case == "incomplete":
                        del audit["samples"]
                    elif case == "empty_measured_hud":
                        audit["construction"]["hud_status"] = "measured"
                        audit["construction"]["hud_missing_reason"] = None
                        audit["construction"]["hud_windows"] = []
                    else:
                        audit["video_sha256"] = "f" * 64
                    audit_path.write_text(json.dumps(audit), encoding="utf-8")
                self.output.unlink(missing_ok=True)

                result = self.run_cli(document)

                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertFalse(self.output.exists())
                self.assertEqual((segment / "final.mp4").read_bytes(), final_before)

    def test_missing_explain_video_returns_two_but_hash_conflict_returns_one(self):
        document = self.document()
        segment = self.project / "segments" / "crux_raise"
        (segment / "final.mp4").unlink()

        missing = self.run_cli(document)

        self.assertEqual(missing.returncode, 2, missing.stdout + missing.stderr)
        self.assertNotIn("Traceback", missing.stderr)
        self.assertFalse(self.output.exists())

        document = self.document()
        meta_path = segment / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["video"]["sha256"] = "f" * 64
        meta_path.write_text(json.dumps(meta), encoding="utf-8")

        conflict = self.run_cli(document)

        self.assertEqual(conflict.returncode, 1, conflict.stdout + conflict.stderr)
        self.assertNotIn("Traceback", conflict.stderr)
        self.assertFalse(self.output.exists())

    def test_layered_overlay_exposes_only_hud_to_editable_track(self):
        overlay = json.loads(self.overlay.read_text(encoding="utf-8"))
        clip = overlay["clips"][0]
        for layer in ("wall", "hud"):
            path = self.project / "draft" / (layer + ".png")
            Image.new("RGBA", (1080, 1920), (255, 0, 0, 255) if layer == "wall" else (0, 0, 0, 0)).save(path)
            clip[layer + "_image"] = {
                "path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "width": 1080, "height": 1920,
            }
        self.overlay.write_text(json.dumps(overlay), encoding="utf-8")

        result = self.run_cli(self.document())

        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(plan["overlays"][0]["clips"][0]["image"], clip["hud_image"])

    def test_layered_overlay_without_legacy_image_exposes_only_hud(self):
        overlay = json.loads(self.overlay.read_text(encoding="utf-8"))
        clip = overlay["clips"][0]
        for layer in ("wall", "hud"):
            path = self.project / "draft" / ("no_legacy_" + layer + ".png")
            Image.new("RGBA", (1080, 1920), (255, 0, 0, 255) if layer == "wall" else (0, 0, 0, 0)).save(path)
            clip[layer + "_image"] = {
                "path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "width": 1080, "height": 1920,
            }
        del clip["image"]
        self.overlay.write_text(json.dumps(overlay), encoding="utf-8")

        result = self.run_cli(self.document())

        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(plan["overlays"][0]["clips"][0]["image"], clip["hud_image"])

    def test_overlay_contract_and_assembly_reject_incomplete_layered_images(self):
        producer = REPO / "skills" / "capabilities" / "climbing-explain-render"
        schema = json.loads((producer / "contracts" / "overlay_plan.schema.json")
                            .read_text(encoding="utf-8"))
        fixtures = producer / "tests" / "fixtures"
        valid = json.loads((fixtures / "overlay_plan.valid.json").read_text(encoding="utf-8"))
        invalid = json.loads((fixtures / "overlay_plan.invalid.json").read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(schema).validate(valid)
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.Draft202012Validator(schema).validate(invalid)

        original_overlay = self.overlay.read_text(encoding="utf-8")
        for present_layer in ("wall_image", "hud_image"):
            with self.subTest(present_layer=present_layer):
                overlay = json.loads(original_overlay)
                clip = overlay["clips"][0]
                clip[present_layer] = dict(clip["image"])
                self.overlay.write_text(json.dumps(overlay), encoding="utf-8")
                self.output.unlink(missing_ok=True)

                result = self.run_cli(self.document())

                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertFalse(self.output.exists())

    def make_derived_source(self):
        derived = self.project / "derived" / "main.mp4"
        derived.parent.mkdir(parents=True, exist_ok=True)
        derived.write_bytes(b"guarded-main")
        digest = hashlib.sha256(derived.read_bytes()).hexdigest()
        descriptor = {"path": str(derived.resolve()), "sha256": digest,
                      "duration": 90.0, "width": 1080, "height": 1920, "fps": 30.0}
        (derived.parent / "media.json").write_text(json.dumps(descriptor), encoding="utf-8")
        fixture = REPO / "skills" / "capabilities" / "climbing-explain-render" / "tests" / "fixtures" / "occlusion_audit.valid.json"
        audit = json.loads(fixture.read_text(encoding="utf-8"))
        for key in ("segment", "camera_mode", "rendered_sha256"):
            del audit[key]
        audit.update({
            "mode": "main", "video_sha256": digest,
            "derived_from": {"path": str(self.media), "sha256": "0" * 64},
            "derivative": {"path": str(derived.resolve()), "sha256": digest},
            "wall_frame_sha256": "4" * 64, "seg_weights_sha256": "5" * 64,
        })
        (derived.parent / "occlusion_audit.json").write_text(json.dumps(audit), encoding="utf-8")
        document = self.document()
        document["sources"][0]["media"] = "derived/media.json"
        return document, derived, descriptor, audit

    def test_source_can_use_guard_derived_media_description(self):
        document, _derived, descriptor, _audit = self.make_derived_source()

        result = self.run_cli(document)

        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(plan["sources"][0]["media"], descriptor)

    def test_guard_derived_media_requires_complete_producer_audit_contract(self):
        document, derived, _descriptor, audit = self.make_derived_source()
        incomplete = dict(audit)
        del incomplete["encoded"]
        (derived.parent / "occlusion_audit.json").write_text(json.dumps(incomplete), encoding="utf-8")

        result = self.run_cli(document)

        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("occlusion_audit", result.stdout + result.stderr)
        self.assertFalse(self.output.exists())

    def test_guard_derived_media_description_is_detected_by_contract_not_suffix(self):
        document, derived, descriptor, _audit = self.make_derived_source()
        descriptor_path = derived.parent / "media.descriptor"
        descriptor_path.write_text(json.dumps(descriptor), encoding="utf-8")
        document["sources"][0]["media"] = "derived/media.descriptor"

        result = self.run_cli(document)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(plan["sources"][0]["media"], descriptor)

    def test_guard_derived_read_failures_return_two(self):
        for case in ("missing_descriptor", "malformed_descriptor", "missing_audit", "malformed_audit"):
            with self.subTest(case=case):
                document, derived, _descriptor, _audit = self.make_derived_source()
                descriptor_path = derived.parent / "media.json"
                audit_path = derived.parent / "occlusion_audit.json"
                if case == "missing_descriptor":
                    descriptor_path.unlink()
                elif case == "malformed_descriptor":
                    descriptor_path.write_text("{not-json", encoding="utf-8")
                elif case == "missing_audit":
                    audit_path.unlink()
                else:
                    audit_path.write_text("{not-json", encoding="utf-8")
                self.output.unlink(missing_ok=True)

                result = self.run_cli(document)

                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertFalse(self.output.exists())

    def test_guard_derived_media_rejects_missing_failed_or_self_written_audit(self):
        document, derived, _descriptor, audit = self.make_derived_source()
        audit_path = derived.parent / "occlusion_audit.json"
        cases = ("missing", "failed", "decode_incomplete", "self_written_sha")
        for case in cases:
            with self.subTest(case=case):
                self.output.unlink(missing_ok=True)
                candidate = dict(audit, decode=dict(audit["decode"]))
                if case == "missing":
                    audit_path.unlink()
                elif case == "failed":
                    candidate["passed"] = False
                    audit_path.write_text(json.dumps(candidate), encoding="utf-8")
                elif case == "decode_incomplete":
                    candidate["decode"]["complete"] = False
                    audit_path.write_text(json.dumps(candidate), encoding="utf-8")
                else:
                    candidate["video_sha256"] = "f" * 64
                    audit_path.write_text(json.dumps(candidate), encoding="utf-8")

                result = self.run_cli(document)

                self.assertNotEqual(result.returncode, 0, case)
                self.assertFalse(self.output.exists(), case)
                if case == "missing":
                    audit_path.write_text(json.dumps(audit), encoding="utf-8")

    def test_installed_copy_resolves_producer_schema_from_sibling_skill(self):
        document, _derived, descriptor, _audit = self.make_derived_source()
        self.input.write_text(json.dumps(document), encoding="utf-8")
        installed = self.project / "installed"
        installed_skill = installed / "climbing-boulder-explainer"
        shutil.copytree(SKILL, installed_skill, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        for producer, contract in (
            ("climbing-media-prep", "media_description.schema.json"),
            ("climbing-explain-render", "occlusion_audit.schema.json"),
            ("climbing-explain-render", "segment.schema.json"),
            ("climbing-explain-render", "overlay_plan.schema.json"),
        ):
            producer_contract = installed / producer / "contracts" / contract
            producer_contract.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / "skills" / "capabilities" / producer /
                            "contracts" / contract, producer_contract)

        result = subprocess.run([
            sys.executable, str(installed_skill / "scripts" / "build_plan.py"), str(self.input),
            "--project", str(self.project), "--output", str(self.output),
        ], capture_output=True, text=True)

        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(plan["sources"][0]["media"], descriptor)

    def test_installed_copy_returns_two_for_derived_audit_read_failure(self):
        document, derived, _descriptor, _audit = self.make_derived_source()
        self.input.write_text(json.dumps(document), encoding="utf-8")
        installed = self.project / "installed-failure"
        installed_skill = installed / "climbing-boulder-explainer"
        shutil.copytree(SKILL, installed_skill, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        for producer, contract in (
            ("climbing-media-prep", "media_description.schema.json"),
            ("climbing-explain-render", "occlusion_audit.schema.json"),
            ("climbing-explain-render", "segment.schema.json"),
            ("climbing-explain-render", "overlay_plan.schema.json"),
        ):
            target = installed / producer / "contracts" / contract
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / "skills" / "capabilities" / producer /
                            "contracts" / contract, target)
        (derived.parent / "occlusion_audit.json").write_text("{not-json", encoding="utf-8")

        result = subprocess.run([
            sys.executable, str(installed_skill / "scripts" / "build_plan.py"), str(self.input),
            "--project", str(self.project), "--output", str(self.output),
        ], capture_output=True, text=True)

        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(self.output.exists())

    def test_null_tail_is_preserved_and_hook_does_not_repeat_annotations(self):
        document = self.document()
        document.pop("explains")
        document["chapters"] = [
            {"id": "hook", "title": "一甩",
             "cuts": [{"source": "v01", "in": 55.0, "out": 58.6, "role": "hook"}]},
            {"id": "theme", "title": "线路特点",
             "cuts": [{"source": "v01", "in": 5.0, "out": None, "role": "main"}]},
        ]
        result = self.run_cli(document)
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.output.read_text(encoding="utf-8"))
        main = [s for s in plan["segments"] if s["role"] == "main"]
        self.assertEqual(main[-1]["out"], None)
        self.assertEqual(main[-1]["in"], 11.2)
        overlay_chapters = {c["chapter"] for o in plan["overlays"] for c in o["clips"]}
        self.assertEqual(len(overlay_chapters), 1)
        chapter = next(c for c in plan["chapters"] if c["id"] in overlay_chapters)
        self.assertNotEqual(chapter["id"], "hook")

    def test_subframe_annotation_window_is_rejected_before_writing_plan(self):
        overlay = json.loads(self.overlay.read_text(encoding="utf-8"))
        overlay["clips"][0]["t1"] = 10.2
        self.overlay.write_text(json.dumps(overlay), encoding="utf-8")
        result = self.run_cli(self.document())
        self.assertEqual(result.returncode, 1)
        self.assertIn("0.4", result.stderr)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
