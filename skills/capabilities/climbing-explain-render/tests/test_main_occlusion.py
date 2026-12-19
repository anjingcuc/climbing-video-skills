# -*- coding: utf-8 -*-
"""Public main Guard CLI on tiny encoded media and independent pixel evidence."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import cv2
import jsonschema
import numpy as np
from PIL import Image


SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / "scripts" / "climber_occlusion.py"


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def descriptor(path):
    with Image.open(path) as image:
        width, height = image.size
    return {"path": str(path.resolve()), "sha256": sha256(path),
            "width": width, "height": height}


def decoded_frame_count(path):
    """Count frames by decoding them, independent of any container frame-count metadata."""
    capture = cv2.VideoCapture(str(path))
    count = 0
    while capture.read()[0]:
        count += 1
    capture.release()
    return count


def write_short_audio_source(path, frames, fps, audio_seconds, size=(64, 96)):
    """Tiny libx264/AAC source whose audio track ends before the last video frame."""
    width, height = size
    subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i",
        f"color=c=0x32281E:s={width}x{height}:r={fps},"
        f"drawbox=x={width // 2 - 6}:y={height // 2 - 25}:w=12:h=50:color=0xDCDCDC:t=fill",
        "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=mono,atrim=0:{audio_seconds}",
        "-map", "0:v:0", "-map", "1:a:0", "-frames:v", str(frames),
        "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k",
        "-movflags", "+faststart", str(path),
    ], check=True)


FAKE_YOLO = r'''
import cv2
import numpy as np
import os

if os.environ.get("FAKE_WRAP_CV2_IMREAD"):
    original_imread = cv2.imread
    def imread_with_singleton_channel(path, *args, **kwargs):
        image = original_imread(path, *args, **kwargs)
        if image is not None and image.ndim == 2:
            return image[:, :, None]
        return image
    cv2.imread = imread_with_singleton_channel

class Tensor:
    def __init__(self, value):
        self.value = np.asarray(value)
    def cpu(self):
        return self
    def numpy(self):
        return self.value
    def __len__(self):
        return len(self.value)
    def __getitem__(self, item):
        return Tensor(self.value[item])

class YOLO:
    def __init__(self, weights):
        self.weights = weights
    def predict(self, frame, **kwargs):
        import os
        from types import SimpleNamespace
        if os.environ.get("FAKE_PREDICT_LOG"):
            with open(os.environ["FAKE_PREDICT_LOG"], "a", encoding="utf-8") as handle:
                handle.write("predict\n")
        if os.environ.get("FAKE_NO_PERSON"):
            return [SimpleNamespace(masks=None, boxes=SimpleNamespace(xyxy=Tensor([]), conf=Tensor([])))]
        mask = (frame.min(axis=2) > 150).astype(np.float32)
        ys, xs = np.nonzero(mask)
        if not len(xs):
            return [SimpleNamespace(masks=None, boxes=SimpleNamespace(xyxy=Tensor([]), conf=Tensor([])))]
        box = [[float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1)]]
        result = SimpleNamespace(
            masks=SimpleNamespace(data=Tensor(mask[None, :, :])),
            boxes=SimpleNamespace(xyxy=Tensor(box), conf=Tensor([1.0])),
        )
        return [result]
'''


class MainOcclusionCliTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.video = self.root / "source.mp4"
        width, height = 90, 160
        background = np.full((height, width, 3), (30, 40, 50), dtype=np.uint8)
        writer = cv2.VideoWriter(
            str(self.video), cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (width, height))
        self.assertTrue(writer.isOpened())
        for _ in range(6):
            frame = background.copy()
            cv2.rectangle(frame, (30, 50), (42, 100), (220, 220, 220), -1)
            writer.write(frame)
        writer.release()
        self.wall_frame = self.root / "clean.png"
        cv2.imwrite(str(self.wall_frame), background)
        self.weights = self.root / "weights.pt"
        self.weights.write_bytes(b"external-test-weights")
        self.fake_modules = self.root / "fake_modules"
        self.fake_modules.mkdir()
        (self.fake_modules / "ultralytics.py").write_text(FAKE_YOLO, encoding="utf-8")

        wall = Image.new("RGBA", (1080, 1920), (255, 0, 0, 255))
        hud = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
        for x in range(120):
            for y in range(120):
                hud.putpixel((x, y), (0, 255, 0, 255))
        legacy = Image.alpha_composite(wall, hud)
        self.paths = {}
        for name, image in (("wall", wall), ("hud", hud), ("legacy", legacy)):
            path = self.root / (name + ".png")
            image.save(path)
            self.paths[name] = path
        self.overlay_plan = self.root / "overlay_plan.json"
        self.overlay_plan.write_text(json.dumps({
            "schema": "climbing_boulder_overlay_plan_v1", "route_id": "tiny", "src": "source",
            "clips": [{
                "id": "tiny_000", "src": "source", "t0": 0.0, "t1": 1.2,
                "image": descriptor(self.paths["legacy"]),
                "wall_image": descriptor(self.paths["wall"]),
                "hud_image": descriptor(self.paths["hud"]),
                "annotation_ids": ["wall", "hud"], "arrows": [],
            }],
            "warnings": [],
        }), encoding="utf-8")
        self.output = self.root / "guarded"

    def tearDown(self):
        self.temp.cleanup()

    def run_main(self, extra_env=None, plan=None, video=None, extra_args=()):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(self.fake_modules) + os.pathsep + env.get("PYTHONPATH", "")
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        if extra_env:
            env.update(extra_env)
        return subprocess.run([
            sys.executable, str(SCRIPT), "main",
            "--video", str(video or self.video), "--overlay-plan", str(plan or self.overlay_plan),
            "--wall-frame", str(self.wall_frame), "--seg-weights", str(self.weights),
            "--seg-device", "cpu", "--output", str(self.output), *extra_args,
        ], capture_output=True, text=True, env=env, check=False)

    def test_main_without_annotations_only_segments_audit_samples(self):
        plan = self.root / "empty_plan.json"
        plan.write_text(json.dumps({"schema": "climbing_boulder_overlay_plan_v1",
                                    "route_id": "tiny", "src": "source", "clips": [], "warnings": []}),
                        encoding="utf-8")
        calls = self.root / "predict.log"
        result = self.run_main({"FAKE_PREDICT_LOG": str(calls)}, plan=plan)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        audit = json.loads((self.output / "occlusion_audit.json").read_text(encoding="utf-8"))
        self.assertEqual(audit["runtime"]["inactive_passthrough_frames"], 3)
        self.assertEqual(len(calls.read_text(encoding="utf-8").splitlines()), 3)
        self.assertEqual(audit["decode"]["frames"], 6)

    def test_main_bakes_only_wall_behind_climber_and_writes_measured_identity(self):
        result = self.run_main()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        video = self.output / "main.mp4"
        media_path = self.output / "media.json"
        plan_path = self.output / "overlay_plan.json"
        audit_path = self.output / "occlusion_audit.json"
        for path in (video, media_path, plan_path, audit_path):
            self.assertTrue(path.is_file(), path)
        media = json.loads(media_path.read_text(encoding="utf-8"))
        self.assertEqual(set(media), {"path", "sha256", "duration", "width", "height", "fps"})
        self.assertEqual(media["path"], str(video.resolve()))
        self.assertEqual(media["sha256"], sha256(video))
        self.assertEqual((media["width"], media["height"], media["fps"]), (90, 160, 5.0))
        self.assertAlmostEqual(media["duration"], 1.2, places=2)

        output_plan = json.loads(plan_path.read_text(encoding="utf-8"))
        clip = output_plan["clips"][0]
        self.assertEqual(clip["image"], clip["hud_image"])
        schema = json.loads((SKILL / "contracts" / "overlay_plan.schema.json").read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(schema).validate(output_plan)

        capture = cv2.VideoCapture(str(video))
        ok, encoded = capture.read()
        capture.release()
        self.assertTrue(ok)
        person = encoded[75, 36].astype(int)
        wall = encoded[80, 10].astype(int)
        hud_region = encoded[5, 5].astype(int)
        self.assertTrue(all(person > 130), person)
        self.assertGreater(int(wall[2]), 130, wall)
        self.assertLess(int(wall[1]), 100, wall)
        self.assertGreater(int(hud_region[2]), int(hud_region[1]) + 60, hud_region)

        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        audit_schema = json.loads((SKILL / "contracts" / "occlusion_audit.schema.json")
                                  .read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(audit_schema).validate(audit)
        self.assertTrue(audit["passed"])
        self.assertEqual(audit["video_sha256"], media["sha256"])
        self.assertEqual(audit["source_sha256"], sha256(self.video))
        self.assertEqual(audit["derived_from"], {
            "path": str(self.video.resolve()), "sha256": sha256(self.video),
        })
        self.assertEqual(audit["derivative"], {
            "path": str(video.resolve()), "sha256": media["sha256"],
        })
        self.assertEqual(audit["construction"]["frames"], 6)
        self.assertEqual(audit["encoded"]["decoded_frames"], 6)
        self.assertGreaterEqual(len(audit["samples"]), 2)
        threshold = audit["encoded"]["pixel_difference_threshold"]
        for sample in audit["samples"]:
            self.assertTrue(Path(sample["constructed_path"]).is_file())
            self.assertTrue(Path(sample["encoded_path"]).is_file())
            constructed = cv2.imread(sample["constructed_path"])
            source = cv2.imread(sample["source_path"])
            encoded_sample = cv2.imread(sample["encoded_path"])
            climber = cv2.imread(sample["climber_mask_path"], cv2.IMREAD_GRAYSCALE) > 127
            wall_mask = cv2.imread(sample["wall_mask_path"], cv2.IMREAD_GRAYSCALE) > 12
            difference = np.max(np.abs(
                encoded_sample.astype(np.int16) - source.astype(np.int16)), axis=2)
            expected = int(np.count_nonzero(climber & wall_mask & (difference > threshold)))
            self.assertEqual(sample["wall_overlay_on_climber_px"], expected)
        self.assertLessEqual(audit["encoded"]["max_wall_overlay_on_climber_px"], 4)

    def test_main_input_and_ffmpeg_errors_return_two_without_traceback_or_temp_files(self):
        bad_json = self.root / "bad.json"
        bad_json.write_text("{not-json", encoding="utf-8")
        missing_field = self.root / "missing-field.json"
        plan = json.loads(self.overlay_plan.read_text(encoding="utf-8"))
        del plan["clips"][0]["t0"]
        missing_field.write_text(json.dumps(plan), encoding="utf-8")
        for case, path, extra in (
            ("bad_json", bad_json, ()),
            ("missing_field", missing_field, ()),
            ("missing_ffmpeg", self.overlay_plan, ("--ffmpeg", "climbing-test-no-such-ffmpeg")),
        ):
            with self.subTest(case=case):
                result = self.run_main(plan=path, extra_args=extra)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(list(self.root.glob(".main-occlusion-*")), [])

    def test_main_supports_ultralytics_singleton_channel_grayscale_reads(self):
        result = self.run_main(extra_env={"FAKE_WRAP_CV2_IMREAD": "1"})

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        audit = json.loads((self.output / "occlusion_audit.json").read_text(encoding="utf-8"))
        self.assertTrue(audit["passed"])
        self.assertEqual(audit["encoded"]["decoded_frames"], 6)

    def test_main_encoding_pixel_gate_measures_nonzero_differences(self):
        result = self.run_main(extra_args=("--pixel-threshold", "0"))

        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertFalse((self.output / "main.mp4").exists())
        self.assertFalse((self.output / "media.json").exists())
        self.assertFalse((self.output / "overlay_plan.json").exists())
        audit = json.loads((self.output / "occlusion_audit.json").read_text(encoding="utf-8"))
        self.assertFalse(audit["passed"])
        self.assertEqual(audit["construction"]["max_wall_overlay_on_climber_px"], 0)
        self.assertGreater(audit["encoded"]["max_wall_overlay_on_climber_px"], 0)
        sample = next(sample for sample in audit["samples"]
                      if sample["wall_overlay_on_climber_px"] > 0)
        source = cv2.imread(sample["source_path"])
        encoded = cv2.imread(sample["encoded_path"])
        climber = cv2.imread(sample["climber_mask_path"], cv2.IMREAD_GRAYSCALE) > 127
        wall = cv2.imread(sample["wall_mask_path"], cv2.IMREAD_GRAYSCALE) > 12
        difference = np.max(np.abs(encoded.astype(np.int16) - source.astype(np.int16)), axis=2)
        expected = int(np.count_nonzero(
            climber & wall & (difference > audit["encoded"]["pixel_difference_threshold"])))
        self.assertEqual(sample["wall_overlay_on_climber_px"], expected)

    def test_main_rejects_hud_overlap_and_keeps_hud_out_of_derived_video(self):
        plan = json.loads(self.overlay_plan.read_text(encoding="utf-8"))
        hud_path = self.root / "hud_on_person.png"
        Image.new("RGBA", (1080, 1920), (0, 255, 0, 255)).save(hud_path)
        plan["clips"][0]["hud_image"] = descriptor(hud_path)
        overlapping_plan = self.root / "overlapping_plan.json"
        overlapping_plan.write_text(json.dumps(plan), encoding="utf-8")

        result = self.run_main(plan=overlapping_plan)

        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertFalse((self.output / "main.mp4").exists())
        self.assertFalse((self.output / "media.json").exists())
        audit = json.loads((self.output / "occlusion_audit.json").read_text(encoding="utf-8"))
        window = audit["construction"]["hud_windows"][0]
        self.assertGreater(window["max_hud_on_climber_px"], 0)
        self.assertGreater(window["frames_with_overlap"], 0)
        self.assertIsNotNone(window["max_frame"])


    def test_main_empty_overlay_plan_has_legal_empty_hud_audit(self):
        plan = json.loads(self.overlay_plan.read_text(encoding="utf-8"))
        plan["clips"] = []
        empty_plan = self.root / "empty_plan.json"
        empty_plan.write_text(json.dumps(plan), encoding="utf-8")

        result = self.run_main(plan=empty_plan)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        audit = json.loads((self.output / "occlusion_audit.json").read_text(encoding="utf-8"))
        self.assertTrue(audit["passed"])
        self.assertEqual(audit["construction"]["hud_status"], "measured")
        self.assertEqual(audit["construction"]["hud_windows"], [])
        audit_schema = json.loads((SKILL / "contracts" / "occlusion_audit.schema.json")
                                  .read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(audit_schema).validate(audit)

    def test_main_rejects_legacy_single_image_instead_of_baking_hud(self):
        plan = json.loads(self.overlay_plan.read_text(encoding="utf-8"))
        for clip in plan["clips"]:
            del clip["wall_image"]
            del clip["hud_image"]
        legacy_plan = self.root / "legacy_plan.json"
        legacy_plan.write_text(json.dumps(plan), encoding="utf-8")

        result = self.run_main(plan=legacy_plan)

        self.assertEqual(result.returncode, 2)
        self.assertIn("wall_image", result.stderr)
        self.assertFalse((self.output / "main.mp4").exists())
        self.assertFalse((self.output / "media.json").exists())

    def test_main_keeps_every_source_frame_when_audio_is_shorter_than_video(self):
        source = self.root / "short_audio.mp4"
        write_short_audio_source(source, frames=30, fps="30000/1001", audio_seconds=0.9)
        plan = json.loads(self.overlay_plan.read_text(encoding="utf-8"))
        plan["clips"][0]["t1"] = 1.0
        short_audio_plan = self.root / "short_audio_plan.json"
        short_audio_plan.write_text(json.dumps(plan), encoding="utf-8")
        source_frames = decoded_frame_count(source)

        result = self.run_main(video=source, plan=short_audio_plan)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        audit = json.loads((self.output / "occlusion_audit.json").read_text(encoding="utf-8"))
        self.assertEqual(source_frames, 30)
        self.assertEqual(audit["decode"]["expected_frames"], source_frames)
        self.assertEqual(audit["decode"]["frames"], source_frames)
        self.assertTrue(audit["decode"]["complete"])
        self.assertTrue(audit["passed"])
        self.assertEqual(decoded_frame_count(self.output / "main.mp4"), source_frames)
        self.assertIn(source_frames - 1, [sample["frame"] for sample in audit["samples"]])
        media = json.loads((self.output / "media.json").read_text(encoding="utf-8"))
        self.assertAlmostEqual(media["duration"], 30 * 1001 / 30000, places=2)


class CruxOcclusionCliTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.segment = self.root / "segment"
        self.segment.mkdir()
        clean = np.full((1920, 1080, 3), (30, 40, 50), dtype=np.uint8)
        for name in ("retimed", "final"):
            writer = cv2.VideoWriter(
                str(self.segment / (name + ".mp4")), cv2.VideoWriter_fourcc(*"mp4v"),
                5.0, (1080, 1920))
            self.assertTrue(writer.isOpened())
            for _ in range(3):
                frame = clean.copy() if name == "retimed" else np.full_like(clean, (0, 0, 255))
                if name == "retimed":
                    cv2.rectangle(frame, (400, 600), (500, 1000), (220, 220, 220), -1)
                writer.write(frame)
            writer.release()
        self.wall = self.root / "clean.png"
        cv2.imwrite(str(self.wall), clean)
        (self.segment / "index.html").write_text(
            '<div id="film" style="left: 0px; top: 0px; width: 1080px; height: 1920px"></div>',
            encoding="utf-8")
        (self.segment / "meta.draft.json").write_text(json.dumps({
            "crop_source_px": [0, 0, 1080, 1920],
        }), encoding="utf-8")
        (self.segment / "meta.json").write_text(json.dumps({
            "video": {"path": "final.mp4"},
        }), encoding="utf-8")
        self.weights = self.root / "weights.pt"
        self.weights.write_bytes(b"external-test-weights")
        self.fake_modules = self.root / "fake_modules"
        self.fake_modules.mkdir()
        (self.fake_modules / "ultralytics.py").write_text(FAKE_YOLO, encoding="utf-8")
        self.write_boulder_data()

    def write_boulder_data(self, **updates):
        boulder = {
            "cam_dx": None, "cards": [],
            "layout": {"margin_x": 48, "card_y": 44, "card_h": 120,
                       "row_y": 230, "row_h": 48, "speed_pill_w": 360},
            "principle": None, "speed_pill": False,
            "contacts": [{"t0": 0.0, "t1": 0.6, "n": 3}], "arrows": [],
        }
        boulder.update(updates)
        (self.segment / "data.js").write_text(
            "window.__EXPL = " + json.dumps({"top_offset": 0, "boulder": boulder}) + ";",
            encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def run_crux(self, extra_env=None):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(self.fake_modules) + os.pathsep + env.get("PYTHONPATH", "")
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        if extra_env:
            env.update(extra_env)
        return subprocess.run([
            sys.executable, str(SCRIPT), "crux", "--segment", str(self.segment),
            "--wall-frame", str(self.wall), "--seg-weights", str(self.weights),
            "--seg-device", "cpu",
        ], capture_output=True, text=True, env=env, check=False)

    def test_crux_writes_constructed_and_encoded_pixel_evidence(self):
        result = self.run_crux()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        audit = json.loads((self.segment / "occlusion_audit.json").read_text(encoding="utf-8"))
        audit_schema = json.loads((SKILL / "contracts" / "occlusion_audit.schema.json")
                                  .read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(audit_schema).validate(audit)
        self.assertEqual(audit["construction"]["frames"], 3)
        self.assertEqual(audit["encoded"]["decoded_frames"], 3)
        self.assertTrue(audit["decode"]["complete"])
        self.assertEqual(audit["video_sha256"], sha256(self.segment / "final.mp4"))
        self.assertGreaterEqual(len(audit["samples"]), 2)
        for sample in audit["samples"]:
            source = cv2.imread(sample["source_path"])
            encoded = cv2.imread(sample["encoded_path"])
            climber = cv2.imread(sample["climber_mask_path"], cv2.IMREAD_GRAYSCALE) > 127
            wall = cv2.imread(sample["wall_mask_path"], cv2.IMREAD_GRAYSCALE) > 12
            difference = np.max(np.abs(encoded.astype(np.int16) - source.astype(np.int16)), axis=2)
            expected = int(np.count_nonzero(
                climber & wall & (difference > audit["encoded"]["pixel_difference_threshold"])))
            self.assertEqual(sample["wall_overlay_on_climber_px"], expected)
        capture = cv2.VideoCapture(str(self.segment / "final.mp4"))
        ok, frame = capture.read()
        capture.release()
        self.assertTrue(ok)
        self.assertTrue(all(frame[800, 450].astype(int) > 130))

    def test_crux_ready_guard_is_reused_without_another_segmentation(self):
        fixture = json.loads((SKILL / "tests" / "fixtures" / "segment.valid.json")
                             .read_text(encoding="utf-8"))
        fixture["crux_id"] = self.segment.name
        fixture["n_frames"] = 3
        fixture["video"] = {"path": "final.mp4", "sha256": sha256(self.segment / "final.mp4"),
                            "duration": 0.6, "width": 1080, "height": 1920, "fps": 5.0}
        (self.segment / "meta.json").write_text(json.dumps(fixture), encoding="utf-8")
        calls = self.root / "predict.log"
        env = {"FAKE_PREDICT_LOG": str(calls), "PYTHONDONTWRITEBYTECODE": "1"}

        first = self.run_crux(env)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        count = len(calls.read_text(encoding="utf-8").splitlines())
        second = self.run_crux(env)

        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertTrue(json.loads(second.stdout)["reused"])
        self.assertEqual(len(calls.read_text(encoding="utf-8").splitlines()), count)
        audit = json.loads((self.segment / "occlusion_audit.json").read_text(encoding="utf-8"))
        self.assertEqual(audit["runtime"]["requested_device"], "cpu")

        isolated = subprocess.run([
            sys.executable, "-S", str(SCRIPT), "crux", "--segment", str(self.segment),
            "--wall-frame", str(self.wall), "--seg-weights", str(self.weights),
            "--seg-device", "cpu",
        ], capture_output=True, text=True, env=env, check=False)
        self.assertEqual(isolated.returncode, 0, isolated.stdout + isolated.stderr)
        self.assertTrue(json.loads(isolated.stdout)["reused"])

    def test_crux_rejects_missing_boulder_hud_data_instead_of_empty_success(self):
        (self.segment / "data.js").write_text(
            "window.__EXPL = " + json.dumps({"top_offset": 0}) + ";", encoding="utf-8")
        final_before = (self.segment / "final.mp4").read_bytes()

        result = self.run_crux()

        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertEqual((self.segment / "final.mp4").read_bytes(), final_before)
        audit = json.loads((self.segment / "occlusion_audit.json").read_text(encoding="utf-8"))
        self.assertFalse(audit["passed"])
        self.assertEqual(audit["construction"]["hud_status"], "unknown")
        self.assertTrue(audit["construction"]["hud_missing_reason"])
        self.assertEqual(audit["construction"]["hud_windows"], [])

    def test_crux_audits_cards_pills_principle_and_every_arrow_label_position(self):
        arrow = {
            "id": 0, "beat": "step1", "kind": "force", "label": "发力",
            "label_w": 200, "label_h": 54, "home": [450, 700], "moves": [],
            "t0": 0.0, "t1": 0.6, "f0": 0, "light": 0.0, "vis": [0, 2],
            "s": [[[300, 700], [350, 700]], [[300, 700], [350, 700]],
                  [[300, 700], [350, 700]]],
        }
        cases = {
            "card:hook": {
                "cards": [{"role": "hook", "t0": 0.0, "t1": 0.2, "w": 200}],
                "layout": {"margin_x": 400, "card_y": 600, "card_h": 120,
                           "row_y": 230, "row_h": 48, "speed_pill_w": 360},
            },
            "support": {
                "layout": {"margin_x": 400, "card_y": 44, "card_h": 120,
                           "row_y": 600, "row_h": 48, "speed_pill_w": 360},
            },
            "speed": {
                "speed_pill": True,
                "layout": {"margin_x": 400, "card_y": 44, "card_h": 120,
                           "row_y": 600, "row_h": 48, "speed_pill_w": 360},
            },
            "principle": {
                "principle": {"x": 400, "y": 600, "w": 200, "h": 500, "t0": 0.0},
            },
            "arrow_label:0": {"arrows": [arrow]},
            "arrow_label:0:move": {
                "arrows": [dict(arrow, home=[100, 100], moves=[[1, 2, 450, 700]])],
            },
        }
        for prefix, updates in cases.items():
            with self.subTest(prefix=prefix):
                self.write_boulder_data(**updates)
                result = self.run_crux()
                self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
                audit = json.loads((self.segment / "occlusion_audit.json").read_text(encoding="utf-8"))
                window = next((item for item in audit["construction"]["hud_windows"]
                               if item["clip_id"].startswith(prefix)), None)
                self.assertIsNotNone(window, audit["construction"]["hud_windows"])
                self.assertGreater(window["max_hud_on_climber_px"], 0)
                self.assertGreater(window["frames_with_overlap"], 0)

    def test_crux_rejects_overlap_only_reached_by_card_or_principle_animation(self):
        cases = {
            "card:hook": {
                "cards": [{"role": "hook", "t0": 0.0, "t1": 0.2, "w": 200}],
                "layout": {"margin_x": 400, "card_y": 490, "card_h": 100,
                           "row_y": 230, "row_h": 48, "speed_pill_w": 360},
            },
            "principle": {
                "principle": {"x": 400, "y": 490, "w": 200, "h": 100, "t0": 0.0},
            },
        }
        for clip_id, updates in cases.items():
            with self.subTest(clip_id=clip_id):
                self.write_boulder_data(**updates)

                result = self.run_crux()

                self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
                audit = json.loads((self.segment / "occlusion_audit.json").read_text(encoding="utf-8"))
                window = next(item for item in audit["construction"]["hud_windows"]
                              if item["clip_id"] == clip_id)
                self.assertLessEqual(490 + 100, 600)
                self.assertGreater(window["rect"][3], 600)
                self.assertGreater(window["max_hud_on_climber_px"], 0)
                self.assertGreater(window["frames_with_overlap"], 0)

    def test_crux_failed_hud_audit_preserves_final_and_meta_and_returns_nonzero(self):
        final_before = (self.segment / "final.mp4").read_bytes()
        meta_before = (self.segment / "meta.json").read_bytes()
        self.write_boulder_data(
            principle={"x": 400, "y": 600, "w": 200, "h": 500, "t0": 0.0})

        result = self.run_crux()

        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertEqual((self.segment / "final.mp4").read_bytes(), final_before)
        self.assertEqual((self.segment / "meta.json").read_bytes(), meta_before)
        audit = json.loads((self.segment / "occlusion_audit.json").read_text(encoding="utf-8"))
        self.assertFalse(audit["passed"])
        window = next(item for item in audit["construction"]["hud_windows"]
                      if item["clip_id"] == "principle")
        self.assertGreater(window["max_hud_on_climber_px"], 0)
        self.assertGreater(window["frames_with_overlap"], 0)
        self.assertIsNotNone(window["max_frame"])


if __name__ == "__main__":
    unittest.main()
