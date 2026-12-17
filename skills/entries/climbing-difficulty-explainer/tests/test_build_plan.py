# -*- coding: utf-8 -*-
"""Public-CLI tests for difficulty-direction → chapter_plan_v1 assembly."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import jsonschema
from PIL import Image
from referencing import Registry, Resource


SKILL = Path(__file__).resolve().parents[1]
REPO = SKILL.parents[2]
SCRIPT = SKILL / "scripts" / "build_plan.py"


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def media(path, duration):
    return {
        "path": str(path.resolve()), "sha256": sha(path), "duration": duration,
        "width": 1080, "height": 1920, "fps": 30.0,
    }


class BuildPlanCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.project = Path(self.temp.name)
        for relative, data in (
            ("assets/source.mp4", b"source"),
            ("segments/readline/final.mp4", b"readline"),
            ("segments/crux_weight/final.mp4", b"crux"),
        ):
            path = self.project / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        source_path = self.project / "assets" / "source.mp4"
        source_media = media(source_path, 223.29)
        write_json(self.project / "assets" / "identity.json", [{
            "source": "original.mp4", "local_copy": str(source_path.resolve()),
            "bytes": 6, "source_sha256": source_media["sha256"],
            "local_sha256": source_media["sha256"], "match": True,
            "copy_tool": "reused", "verified_at": "2026-12-08T00:00:00+08:00",
            "source_mtime": "2026-12-08T00:00:00+08:00", "media": source_media,
        }])
        write_json(self.project / "work" / "readline.media.json",
                   media(self.project / "segments" / "readline" / "final.mp4", 18.0))
        crux_path = self.project / "segments" / "crux_weight" / "final.mp4"
        crux_media = media(crux_path, 22.467)
        write_json(self.project / "work" / "crux.media.json", crux_media)
        segment_fixture = REPO / "skills" / "capabilities" / "climbing-explain-render" / "tests" / "fixtures" / "segment.valid.json"
        segment_meta = json.loads(segment_fixture.read_text(encoding="utf-8"))
        segment_meta["crux_id"] = "crux_weight"
        segment_meta["video"] = dict(crux_media, path="final.mp4")
        write_json(crux_path.parent / "meta.json", segment_meta)
        audit_fixture = REPO / "skills" / "capabilities" / "climbing-explain-render" / "tests" / "fixtures" / "occlusion_audit.valid.json"
        crux_audit = json.loads(audit_fixture.read_text(encoding="utf-8"))
        crux_audit.update({"segment": "crux_weight", "video_sha256": crux_media["sha256"]})
        write_json(crux_path.parent / "occlusion_audit.json", crux_audit)
        write_json(self.project / "subs" / "cues.json", [])
        write_json(self.project / "subs" / "transcript.json", {"words": []})
        write_json(self.project / "work" / "readline.cues.json", [])
        write_json(self.project / "work" / "crux.cues.json", [])
        readline_path = self.project / "segments" / "readline" / "final.mp4"
        readline_media = media(readline_path, 18.0)
        readline_meta = {
            "schema": "climbing_readline_meta_v1", "source": source_media,
            "media": readline_media, "start": 0.0, "end": 18.0,
            "frames": 540, "fps": 30.0, "duration_s": 18.0, "size": [1080, 1920],
            "reveal_hold_ids": [1], "baseline_hold_ids": [1], "mode": "laser",
            "events": [{"hold_id": 1, "contact_order": 1, "display_t": 0.2,
                        "x": 100.0, "y": 100.0, "source": "manual_laser",
                        "evidence": {"frame": 6}}],
            "missing_events": [], "fallback_reason": None,
            "baseline_policy": "reveal 岩点保色，编号来自接触顺序。",
        }
        write_json(readline_path.with_suffix(".meta.json"), readline_meta)
        sample_frames = [{"frame": 0, "t": 0.0, "after_event": False},
                         {"frame": 6, "t": 0.2, "after_event": True}]
        readline_audit = {
            "schema": "climbing_readline_audit_v1", "status": "ok", "passed": True,
            "mode": "laser", "missing_events": [], "fallback_reason": None,
            "reveal_count": 1, "render_event_count": 1, "off_route_hold_ids": [],
            "checks": [
                {"gate": "baseline_equals_reveal_set", "status": "pass"},
                {"gate": "events_within_reveal_set", "status": "pass"},
                {"gate": "encoded_frames_and_fps_measured", "status": "pass",
                 "frames": 540, "fps": 30.0},
                {"gate": "off_route_kept_grey", "status": "pass", "hold_ids": [],
                 "sample_frames": sample_frames, "method": "encoded-hsv", "results": []},
                {"gate": "reveal_kept_source_colour", "status": "pass", "hold_ids": [1],
                 "sample_frames": sample_frames, "method": "encoded-rgb",
                 "results": [{"frame": 6, "hold_id": 1, "median_abs_channel_error": 0.0}]},
            ],
        }
        write_json(readline_path.with_suffix(".audit.json"), readline_audit)
        self.direction_path = self.project / "draft" / "difficulty.json"
        self.direction = {
            "schema": "climbing_difficulty_direction_v1",
            "route_id": "white-test",
            "series": "白色测试线 · 难度讲解",
            "source": {
                "id": "source", "media": "assets/source.mp4",
                "captions": "subs/cues.json", "breaths": "subs/transcript.json",
            },
            "readline": {
                "media": "work/readline.media.json", "captions": "work/readline.cues.json",
                "in": 0.0, "out": 18.0, "title": "激光读线", "short": "读线",
            },
            "explains": [{
                "id": "crux_weight", "media": "work/crux.media.json",
                "captions": "work/crux.cues.json",
            }],
            "chapters": [
                {"id": "climb", "title": "真实攀爬", "short": "边爬边讲", "segments": [{
                    "id": "main_pre", "src": "source", "in": 43.1, "out": 82.0,
                    "role": "main",
                }]},
                {"id": "crux", "title": "难点精讲 · 转重心", "short": "转重心", "segments": [
                    {"id": "crux_explain", "src": "crux_weight", "in": 0.0,
                     "out": None, "role": "explain"},
                    {"id": "crux_replay", "src": "source", "in": 80.5, "out": 86.0,
                     "role": "replay"},
                ]},
            ],
        }
        write_json(self.direction_path, self.direction)
        self.plan_path = self.project / "draft" / "plan.json"
        self.assets_dir = self.project / "draft" / "assets"

    def tearDown(self):
        self.temp.cleanup()

    def run_cli(self, direction=None):
        argv = [sys.executable, str(SCRIPT), str(direction or self.direction_path),
                "--project", str(self.project)]
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(argv, capture_output=True, text=True, env=env, check=False)

    def set_readline_mode(self, mode):
        final = self.project / "segments" / "readline" / "final.mp4"
        meta_path = final.with_suffix(".meta.json")
        audit_path = final.with_suffix(".audit.json")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        meta["mode"] = mode
        audit["mode"] = mode
        fallback = "no_usable_laser_events" if mode == "numbered" else None
        meta["fallback_reason"] = fallback
        audit["fallback_reason"] = fallback
        if mode == "numbered":
            meta["events"][0]["source"] = "contact_order"
        else:
            meta["events"][0]["source"] = "manual_laser"
        write_json(meta_path, meta)
        write_json(audit_path, audit)

    def test_readline_is_a_required_default_opening_chapter(self):
        del self.direction["readline"]
        write_json(self.direction_path, self.direction)

        result = self.run_cli()

        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("readline", result.stdout + result.stderr)
        self.assertFalse(self.plan_path.exists())
        self.assertFalse(self.assets_dir.exists())

    def test_builds_readline_first_plan_and_blueprint_overlays(self):
        result = self.run_cli()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = json.loads(self.plan_path.read_text(encoding="utf-8"))
        repo = SKILL.parents[2]
        plan_schema = json.loads((repo / "skills" / "capabilities" /
            "climbing-jianying-draft" / "contracts" / "chapter_plan_v1.schema.json")
            .read_text(encoding="utf-8"))
        media_schema = json.loads((repo / "skills" / "capabilities" /
            "climbing-media-prep" / "contracts" / "media_description.schema.json")
            .read_text(encoding="utf-8"))
        registry = Registry().with_resource(
            media_schema["$id"], Resource.from_contents(media_schema))
        jsonschema.Draft202012Validator(plan_schema, registry=registry).validate(plan)
        self.assertEqual(plan["schema"], "climbing_chapter_plan_v1")
        self.assertEqual([segment["id"] for segment in plan["segments"]], [
            "readline", "main_pre", "crux_explain", "crux_replay"])
        self.assertEqual(plan["chapters"][0]["id"], "readline")
        self.assertEqual(plan["chapters"][0]["segment_ids"], ["readline"])
        self.assertEqual([segment_id for chapter in plan["chapters"]
                          for segment_id in chapter["segment_ids"]],
                         [segment["id"] for segment in plan["segments"]])
        sources = {source["id"]: source for source in plan["sources"]}
        self.assertEqual(sources["source"]["kind"], "source")
        self.assertEqual(sources["readline"]["kind"], "explain")
        self.assertEqual(sources["crux_weight"]["kind"], "explain")
        identity = json.loads((self.project / "assets" / "identity.json").read_text(encoding="utf-8"))
        self.assertEqual(sources["source"]["media"], identity[0]["media"])
        self.assertEqual(sources["readline"]["media"]["duration"], 18.0)
        self.assertEqual(sources["crux_weight"]["media"]["duration"], 22.467)
        self.assertEqual(plan["segments"][0]["role"], "laser_readline")
        self.assertEqual(plan["chapters"][0]["title"], "激光读线")
        self.assertEqual({caption["src"] for caption in plan["captions"]},
                         {"source", "readline", "crux_weight"})
        self.assertEqual(set(plan["breaths"]), {"source"})

        self.assertEqual([overlay["name"] for overlay in plan["overlays"]],
                         ["hud-base", "hud-cum", "hud-fill", "hud-chip"])
        base, cumulative, fills, chips = plan["overlays"]
        self.assertEqual(base["clips"][0]["span"], "all")
        self.assertEqual(len(cumulative["clips"]), 2)
        self.assertEqual(len(fills["clips"]), 3)
        self.assertEqual(len(chips["clips"]), 3)
        durations = [18.0, 82.0 - 43.1, 22.467 + 86.0 - 80.5]
        total = sum(durations)
        expected_lefts = [48.0]
        for duration in durations[:-1]:
            expected_lefts.append(expected_lefts[-1] + 984.0 * duration / total)
        for clip, expected in zip(fills["clips"], expected_lefts):
            self.assertAlmostEqual(clip["sweep_left"], expected, places=9)
        for overlay in plan["overlays"]:
            for clip in overlay["clips"]:
                descriptor = clip["image"]
                path = Path(descriptor["path"])
                self.assertTrue(path.is_file(), path)
                self.assertEqual(descriptor["sha256"], sha(path))
                self.assertIn(descriptor["sha256"][:8], path.name)
                with Image.open(path) as image:
                    self.assertEqual(image.mode, "RGBA")
                    self.assertEqual(image.size, (1080, 1920))
                    self.assertEqual(image.getpixel((540, 1000)), (0, 0, 0, 0))

    def test_crux_explains_require_ready_matching_occlusion_audit(self):
        segment = self.project / "segments" / "crux_weight"
        audit_path = segment / "occlusion_audit.json"
        valid = json.loads(audit_path.read_text(encoding="utf-8"))
        final_before = (segment / "final.mp4").read_bytes()
        for case in ("missing", "failed", "incomplete", "wrong_video_sha"):
            with self.subTest(case=case):
                self.plan_path.unlink(missing_ok=True)
                candidate = json.loads(json.dumps(valid))
                if case == "missing":
                    audit_path.unlink()
                else:
                    if case == "failed":
                        candidate["passed"] = False
                    elif case == "incomplete":
                        del candidate["decode"]
                    else:
                        candidate["video_sha256"] = "f" * 64
                    write_json(audit_path, candidate)

                result = self.run_cli()

                if case == "failed":
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertIn("Guard 防遮挡实测审计未通过", result.stdout + result.stderr)
                else:
                    self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertFalse(self.plan_path.exists())
                self.assertEqual((segment / "final.mp4").read_bytes(), final_before)
                if case == "missing":
                    write_json(audit_path, valid)

    def test_omitted_direction_mode_uses_numbered_final_meta(self):
        self.set_readline_mode("numbered")
        del self.direction["readline"]["title"]
        write_json(self.direction_path, self.direction)

        result = self.run_cli()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = json.loads(self.plan_path.read_text(encoding="utf-8"))
        self.assertEqual(plan["segments"][0]["role"], "numbered_readline")
        self.assertEqual(plan["chapters"][0]["title"], "编号读线")
        self.assertEqual(plan["chapters"][0]["short"], "读线")

    def test_readline_rejects_direction_mode_and_canonical_title_conflicts(self):
        self.set_readline_mode("numbered")
        for case in ("mode", "title"):
            with self.subTest(case=case):
                self.plan_path.unlink(missing_ok=True)
                self.direction["readline"].pop("mode", None)
                if case == "mode":
                    self.direction["readline"]["mode"] = "laser"
                    self.direction["readline"].pop("title", None)
                else:
                    self.direction["readline"]["title"] = "激光读线"
                write_json(self.direction_path, self.direction)

                result = self.run_cli()

                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertFalse(self.plan_path.exists())

    def test_readline_requires_final_meta_and_independent_matching_audit(self):
        final = self.project / "segments" / "readline" / "final.mp4"
        meta_path = final.with_suffix(".meta.json")
        audit_path = final.with_suffix(".audit.json")
        valid_meta = json.loads(meta_path.read_text(encoding="utf-8"))
        valid_audit = json.loads(audit_path.read_text(encoding="utf-8"))
        for case in ("missing_meta", "missing_audit", "audit_mode", "audit_failed"):
            with self.subTest(case=case):
                self.plan_path.unlink(missing_ok=True)
                self.set_readline_mode("laser")
                audit = json.loads(audit_path.read_text(encoding="utf-8"))
                if case == "missing_meta":
                    meta_path.unlink()
                elif case == "missing_audit":
                    audit_path.unlink()
                else:
                    if case == "audit_mode":
                        audit["mode"] = "numbered"
                    else:
                        audit["passed"] = False
                    write_json(audit_path, audit)

                result = self.run_cli()
                write_json(meta_path, valid_meta)
                write_json(audit_path, valid_audit)

                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertFalse(self.plan_path.exists())

    def test_boulder_overlay_splits_main_segments_without_splitting_chapters(self):
        image_path = self.project / "draft" / "assets" / "annotation.png"
        image_path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (1080, 1920), (0, 0, 0, 0)).save(image_path)
        descriptor = {"path": str(image_path.resolve()), "sha256": sha(image_path),
                      "width": 1080, "height": 1920}
        clips = [
            {"id": "note_01", "src": "source", "t0": 50.0, "t1": 55.0,
             "image": descriptor, "annotation_ids": ["a01"], "arrows": []},
            {"id": "note_02", "src": "source", "t0": 55.0, "t1": 60.0,
             "image": descriptor, "annotation_ids": ["a02"], "arrows": []},
        ]
        write_json(self.project / "draft" / "overlay_plan.json", {
            "schema": "climbing_boulder_overlay_plan_v1", "route_id": "white-test",
            "src": "source", "clips": clips, "warnings": [],
        })
        self.direction["overlay_plan"] = "draft/overlay_plan.json"
        write_json(self.direction_path, self.direction)

        result = self.run_cli()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = json.loads(self.plan_path.read_text(encoding="utf-8"))
        self.assertEqual([segment["id"] for segment in plan["segments"]], [
            "readline", "main_pre_01", "main_pre_02", "main_pre_03",
            "main_pre_04", "crux_explain", "crux_replay"])
        self.assertEqual(plan["chapters"][1]["segment_ids"], [
            "main_pre_01", "main_pre_02", "main_pre_03", "main_pre_04"])
        self.assertEqual(len(plan["chapters"]), 3)
        annotations = plan["overlays"][0]
        self.assertEqual(annotations["name"], "boulder-annotations")
        self.assertEqual([clip["segment"] for clip in annotations["clips"]],
                         ["main_pre_02", "main_pre_03"])
        self.assertEqual([overlay["name"] for overlay in plan["overlays"]], [
            "boulder-annotations", "hud-base", "hud-cum", "hud-fill", "hud-chip"])
        self.assertEqual(len(plan["overlays"][3]["clips"]), 3)

    def make_derived_source(self):
        derived = self.project / "derived" / "main.mp4"
        derived.parent.mkdir(parents=True)
        derived.write_bytes(b"guarded-main")
        derived_media = media(derived, 223.29)
        write_json(self.project / "derived" / "media.json", derived_media)
        fixture = REPO / "skills" / "capabilities" / "climbing-explain-render" / "tests" / "fixtures" / "occlusion_audit.valid.json"
        audit = json.loads(fixture.read_text(encoding="utf-8"))
        for key in ("segment", "camera_mode", "rendered_sha256"):
            del audit[key]
        audit.update({
            "mode": "main", "video_sha256": derived_media["sha256"],
            "derived_from": {"path": str(self.project / "assets" / "source.mp4"),
                             "sha256": sha(self.project / "assets" / "source.mp4")},
            "derivative": {"path": str(derived.resolve()), "sha256": derived_media["sha256"]},
            "wall_frame_sha256": "4" * 64, "seg_weights_sha256": "5" * 64,
        })
        write_json(self.project / "derived" / "occlusion_audit.json", audit)
        self.direction["source"]["media"] = "derived/media.json"
        write_json(self.direction_path, self.direction)
        return derived, derived_media, audit

    def test_source_can_use_guard_derived_media_description(self):
        _derived, derived_media, _audit = self.make_derived_source()

        result = self.run_cli()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = json.loads(self.plan_path.read_text(encoding="utf-8"))
        source = next(source for source in plan["sources"] if source["id"] == "source")
        self.assertEqual(source["media"], derived_media)

    def test_guard_derived_media_requires_complete_producer_audit_contract(self):
        derived, _derived_media, audit = self.make_derived_source()
        incomplete = dict(audit)
        del incomplete["construction"]
        write_json(derived.parent / "occlusion_audit.json", incomplete)

        result = self.run_cli()

        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("occlusion_audit", result.stdout + result.stderr)
        self.assertFalse(self.plan_path.exists())
        self.assertFalse(self.assets_dir.exists())

    def test_guard_derived_media_description_is_detected_by_contract_not_suffix(self):
        derived, derived_media, _audit = self.make_derived_source()
        descriptor_path = derived.parent / "media.descriptor"
        write_json(descriptor_path, derived_media)
        self.direction["source"]["media"] = "derived/media.descriptor"
        write_json(self.direction_path, self.direction)

        result = self.run_cli()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = json.loads(self.plan_path.read_text(encoding="utf-8"))
        source = next(source for source in plan["sources"] if source["id"] == "source")
        self.assertEqual(source["media"], derived_media)

    def test_guard_derived_media_rejects_missing_failed_or_self_written_audit(self):
        derived, _derived_media, audit = self.make_derived_source()
        audit_path = derived.parent / "occlusion_audit.json"
        for case in ("missing", "failed", "decode_incomplete", "self_written_sha"):
            with self.subTest(case=case):
                self.plan_path.unlink(missing_ok=True)
                candidate = dict(audit, decode=dict(audit["decode"]))
                if case == "missing":
                    audit_path.unlink()
                else:
                    if case == "failed":
                        candidate["passed"] = False
                    elif case == "decode_incomplete":
                        candidate["decode"]["complete"] = False
                    else:
                        candidate["video_sha256"] = "f" * 64
                    write_json(audit_path, candidate)

                result = self.run_cli()

                self.assertNotEqual(result.returncode, 0, case)
                self.assertFalse(self.plan_path.exists(), case)
                if case == "missing":
                    write_json(audit_path, audit)

    def test_layered_boulder_overlay_exposes_only_hud(self):
        clips = [{"id": "note_01", "src": "source", "t0": 50.0, "t1": 55.0,
                  "annotation_ids": ["a01"], "arrows": []}]
        for layer in ("image", "wall_image", "hud_image"):
            image_path = self.project / "draft" / "assets" / (layer + ".png")
            image_path.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGBA", (1080, 1920), (0, 0, 0, 0)).save(image_path)
            clips[0][layer] = {"path": str(image_path.resolve()), "sha256": sha(image_path),
                               "width": 1080, "height": 1920}
        write_json(self.project / "draft" / "overlay_plan.json", {
            "schema": "climbing_boulder_overlay_plan_v1", "route_id": "white-test",
            "src": "source", "clips": clips, "warnings": [],
        })
        self.direction["overlay_plan"] = "draft/overlay_plan.json"
        write_json(self.direction_path, self.direction)

        result = self.run_cli()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = json.loads(self.plan_path.read_text(encoding="utf-8"))
        self.assertEqual(plan["overlays"][0]["clips"][0]["image"], clips[0]["hud_image"])

    def test_layered_boulder_overlay_without_legacy_image_exposes_only_hud(self):
        clip = {"id": "note_01", "src": "source", "t0": 50.0, "t1": 55.0,
                "annotation_ids": ["a01"], "arrows": []}
        for layer in ("wall_image", "hud_image"):
            image_path = self.project / "draft" / "assets" / ("no_legacy_" + layer + ".png")
            image_path.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGBA", (1080, 1920), (0, 0, 0, 0)).save(image_path)
            clip[layer] = {"path": str(image_path.resolve()), "sha256": sha(image_path),
                           "width": 1080, "height": 1920}
        write_json(self.project / "draft" / "overlay_plan.json", {
            "schema": "climbing_boulder_overlay_plan_v1", "route_id": "white-test",
            "src": "source", "clips": [clip], "warnings": [],
        })
        self.direction["overlay_plan"] = "draft/overlay_plan.json"
        write_json(self.direction_path, self.direction)

        result = self.run_cli()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = json.loads(self.plan_path.read_text(encoding="utf-8"))
        self.assertEqual(plan["overlays"][0]["clips"][0]["image"], clip["hud_image"])

    def test_source_tail_overlay_precision_does_not_create_out_of_bounds_tail(self):
        identity_path = self.project / "assets" / "identity.json"
        identity = json.loads(identity_path.read_text(encoding="utf-8"))
        identity[0]["media"]["duration"] = 0.766667
        write_json(identity_path, identity)
        clip = {"id": "note_tail", "src": "source", "t0": 0.0,
                "t1": 0.7666666666666667, "annotation_ids": ["tail"], "arrows": []}
        for layer in ("wall_image", "hud_image"):
            image_path = self.project / "draft" / "assets" / ("tail_" + layer + ".png")
            image_path.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGBA", (1080, 1920), (0, 0, 0, 0)).save(image_path)
            clip[layer] = {"path": str(image_path.resolve()), "sha256": sha(image_path),
                           "width": 1080, "height": 1920}
        write_json(self.project / "draft" / "overlay_plan.json", {
            "schema": "climbing_boulder_overlay_plan_v1", "route_id": "white-test",
            "src": "source", "clips": [clip], "warnings": [],
        })
        self.direction["overlay_plan"] = "draft/overlay_plan.json"
        self.direction.pop("explains")
        self.direction["chapters"] = [{
            "id": "main_sample", "title": "主片", "segments": [{
                "id": "main_sample_segment", "src": "source", "in": 0.0,
                "out": None, "role": "main",
            }],
        }]
        write_json(self.direction_path, self.direction)

        result = self.run_cli()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = json.loads(self.plan_path.read_text(encoding="utf-8"))
        main = [segment for segment in plan["segments"] if segment["role"] == "main"]
        self.assertEqual(len(main), 1)
        self.assertEqual(main[0]["id"], "main_sample_segment")
        self.assertEqual(main[0]["in"], 0.0)
        self.assertIsNone(main[0]["out"])
        self.assertEqual(plan["overlays"][0]["clips"][0]["image"], clip["hud_image"])

    def test_boulder_hud_must_clear_the_declared_chapter_band(self):
        meta_path = self.project / "segments" / "crux_weight" / "meta.json"
        audit_path = self.project / "segments" / "crux_weight" / "occlusion_audit.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["style"] = "boulder"
        write_json(meta_path, meta)
        missing = self.run_cli()
        self.assertEqual(missing.returncode, 2)
        self.assertIn("screen_reserved", missing.stdout + missing.stderr)

        meta["screen_reserved"] = [{"id": "chapter_hud", "rect": [0, 0, 1080, 96]}]
        write_json(meta_path, meta)
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        audit["construction"]["hud_windows"].append({
            "clip_id": "card:step1", "t0": 0.0, "t1": 0.4,
            "rect": [48.0, 40.0, 505.0, 238.0], "frames_with_overlap": 0,
            "total_hud_on_climber_px": 0, "max_hud_on_climber_px": 0, "max_frame": None,
        })
        write_json(audit_path, audit)
        collision = self.run_cli()
        self.assertEqual(collision.returncode, 2)
        self.assertIn("card:step1", collision.stdout + collision.stderr)

        audit["construction"]["hud_windows"][-1]["rect"] = [48.0, 136.0, 505.0, 334.0]
        write_json(audit_path, audit)
        passed = self.run_cli()
        self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)
        plan = json.loads(self.plan_path.read_text(encoding="utf-8"))
        self.assertEqual(plan["notes"]["screen_layout"][0]["chapter_band"], [0, 0, 1080, 96])

    def test_project_status_is_compact_and_points_to_the_next_stage(self):
        self.assertEqual(self.run_cli().returncode, 0)
        result = subprocess.run([
            sys.executable, str(SCRIPT.parent / "project_status.py"), str(self.project),
        ], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        status = json.loads(result.stdout)
        self.assertEqual(status["next"], "transcribe")
        self.assertEqual(status["stages"][0]["status"], "ready")
        self.assertEqual(status["stages"][-1]["install"], "pending")
        self.assertLess(len(result.stdout), 3000)

    def test_short_overlay_gaps_are_compacted_and_recorded(self):
        image_path = self.project / "draft" / "assets" / "annotation.png"
        image_path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (1080, 1920), (0, 0, 0, 0)).save(image_path)
        descriptor = {"path": str(image_path.resolve()), "sha256": sha(image_path),
                      "width": 1080, "height": 1920}
        clips = [
            {"id": "note_01", "src": "source", "t0": 50.0, "t1": 55.0,
             "image": descriptor, "annotation_ids": ["a01"], "arrows": []},
            {"id": "note_02", "src": "source", "t0": 55.2, "t1": 60.0,
             "image": descriptor, "annotation_ids": ["a02"], "arrows": []},
        ]
        write_json(self.project / "draft" / "overlay_plan.json", {
            "schema": "climbing_boulder_overlay_plan_v1", "route_id": "white-test",
            "src": "source", "clips": clips, "warnings": [],
        })
        self.direction["overlay_plan"] = "draft/overlay_plan.json"
        write_json(self.direction_path, self.direction)

        result = self.run_cli()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = json.loads(self.plan_path.read_text(encoding="utf-8"))
        main = [segment for segment in plan["segments"] if segment["role"] == "main"]
        self.assertTrue(all(segment["out"] - segment["in"] >= 0.4 for segment in main))
        self.assertEqual(plan["notes"]["compacted_overlay_boundaries"],
                         [{"segment": "main_pre", "t": 55.2}])
        self.assertEqual(len(plan["overlays"][0]["clips"]), 2)


if __name__ == "__main__":
    unittest.main()
