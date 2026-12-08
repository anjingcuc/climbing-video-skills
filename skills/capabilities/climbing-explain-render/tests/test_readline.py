# -*- coding: utf-8 -*-
"""Public-CLI tests for the read-the-route segment renderer."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import cv2
import jsonschema
import numpy as np
from referencing import Registry, Resource


SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / "scripts" / "readline.py"


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def media_description(path):
    data = path.read_bytes()
    return {
        "path": str(path.resolve()),
        "sha256": hashlib.sha256(data).hexdigest(),
        "duration": 2.0,
        "width": 160,
        "height": 240,
        "fps": 5.0,
    }


def hold(hold_id, x, y):
    return {
        "id": hold_id,
        "cluster": 3,
        "kind": "White",
        "x": x,
        "y": y,
        "bbox": [x - 12.0, y - 12.0, x + 12.0, y + 12.0],
        "area": 576.0,
        "usable": True,
        "color_hex": "#e0e0e0",
        "contours": [],
        "outline_source": "bbox",
    }


class ReadlineCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.video = self.root / "source.mp4"
        writer = cv2.VideoWriter(
            str(self.video), cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (160, 240))
        self.assertTrue(writer.isOpened())
        for _ in range(10):
            frame = np.full((240, 160, 3), 40, dtype=np.uint8)
            cv2.rectangle(frame, (38, 68), (62, 92), (230, 230, 230), -1)
            cv2.rectangle(frame, (98, 148), (122, 172), (40, 220, 40), -1)
            writer.write(frame)
        writer.release()
        self.media_path = self.root / "media.json"
        self.holds_path = self.root / "holds.json"
        self.reveal_path = self.root / "reveal.json"
        write_json(self.media_path, media_description(self.video))
        write_json(self.holds_path, {
            "schema": "climbing_holds_v1",
            "source": {
                "image": "frame.png",
                "image_sha256": "0" * 64,
                "session": "grip_session",
                "size": {"full": [160, 240], "analysis": [160, 240]},
                "params": {"max_dim": 3200, "min_area": 20.0},
                "grip_params": {},
                "selected_cluster": 3,
                "n_excluded": 0,
            },
            "width": 160,
            "height": 240,
            "n_holds": 2,
            "clusters": [{
                "id": 3, "name": "白 white", "kind": "White",
                "rgb": [224, 224, 224], "color_hex": "#e0e0e0",
                "n_holds": 2, "area_frac": 100.0,
            }],
            "holds": [hold(1, 50, 80), hold(2, 110, 160)],
        })
        write_json(self.reveal_path, {
            "schema": "climbing_reveal_v1",
            "selection": {"by": "color", "value": "白"},
            "clusters": [{"id": 3, "name": "白 white", "n_holds": 2}],
            "source": {"holds": "holds.json", "contacts": "contacts.jsonl"},
            "image_size": [160, 240],
            "params": {"min_frames": 1},
            "counts": {"candidates": 2, "contacted": 1, "reveal": 1},
            "reveal_hold_ids": [1],
            "events": [{
                "order": 1, "hold_id": 1, "t": 0.2, "t_end": 0.4,
                "limbs": ["lh"], "n_frames": 1, "x": 50.0, "y": 80.0,
                "bbox": [38.0, 68.0, 62.0, 92.0], "color_hex": "#e0e0e0",
            }],
            "unconfirmed_hold_ids": [2],
            "contacted_other_color": [],
        })
        self.out = self.root / "segments" / "readline" / "final.mp4"

    def tearDown(self):
        self.temp.cleanup()

    def run_cli(self, *extra):
        argv = [
            sys.executable, str(SCRIPT),
            "--holds", str(self.holds_path),
            "--reveal", str(self.reveal_path),
            "--media", str(self.media_path),
            "--out", str(self.out),
            "--end", "2.0",
            *extra,
        ]
        return subprocess.run(argv, capture_output=True, text=True, check=False)

    def test_off_route_event_is_rejected_before_any_artifact_is_written(self):
        reveal = json.loads(self.reveal_path.read_text(encoding="utf-8"))
        event = dict(reveal["events"][0])
        event["hold_id"] = 2
        reveal["events"].append(event)
        write_json(self.reveal_path, reveal)

        result = self.run_cli()

        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("交集", result.stderr)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.out.with_suffix(".meta.json").exists())
        self.assertFalse(self.out.with_suffix(".audit.json").exists())

    def test_producer_schema_violation_is_rejected_without_artifacts(self):
        reveal = json.loads(self.reveal_path.read_text(encoding="utf-8"))
        reveal["not_in_the_contract"] = True
        write_json(self.reveal_path, reveal)

        result = self.run_cli("--width", "160")

        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("reveal", result.stderr)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.out.with_suffix(".meta.json").exists())
        self.assertFalse(self.out.with_suffix(".audit.json").exists())

    def test_render_keeps_only_the_route_in_colour_and_writes_measured_meta(self):
        result = self.run_cli("--width", "160")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.out.is_file())
        meta_path = self.out.with_suffix(".meta.json")
        audit_path = self.out.with_suffix(".audit.json")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        self.assertEqual(meta["schema"], "climbing_readline_meta_v1")
        self.assertEqual(meta["frames"], 10)
        self.assertEqual(meta["fps"], 5.0)
        self.assertEqual(meta["duration_s"], 2.0)
        self.assertEqual(meta["size"], [160, 240])
        self.assertEqual(meta["baseline_hold_ids"], [1])
        self.assertEqual(meta["reveal_hold_ids"], [1])
        self.assertEqual(meta["media"]["path"], str(self.out.resolve()))
        self.assertEqual(meta["media"]["sha256"], hashlib.sha256(self.out.read_bytes()).hexdigest())
        self.assertEqual(set(meta["media"]), {"path", "sha256", "duration", "width", "height", "fps"})
        self.assertTrue(audit["passed"])
        self.assertEqual(audit["off_route_hold_ids"], [2])

        capture = cv2.VideoCapture(str(self.out))
        ok, first = capture.read()
        capture.release()
        self.assertTrue(ok)
        # First frame, before the laser event: the confirmed route is already
        # original-colour; the untouched colour candidate is grey like the wall.
        self.assertGreater(int(first[70, 40].min()), 180)
        self.assertLess(int(first[160, 110].max()) - int(first[160, 110].min()), 12)

    def test_meta_reuses_the_producer_media_description(self):
        schema = json.loads((SKILL / "contracts" / "readline_meta.schema.json").read_text(encoding="utf-8"))
        expected = "../../climbing-media-prep/contracts/media_description.schema.json"
        self.assertEqual(schema["properties"]["source"], {"$ref": expected})
        self.assertEqual(schema["properties"]["media"], {"$ref": expected})
        self.assertNotIn("media", schema["$defs"])

    def test_inputs_and_render_outputs_validate_against_their_contracts(self):
        result = self.run_cli("--width", "160")
        self.assertEqual(result.returncode, 0, result.stderr)
        repo = SKILL.parents[2]

        def validate(document_path, schema_path):
            document = json.loads(document_path.read_text(encoding="utf-8"))
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            media_schema = json.loads((repo / "skills" / "capabilities" /
                "climbing-media-prep" / "contracts" / "media_description.schema.json")
                .read_text(encoding="utf-8"))
            registry = Registry().with_resource(
                media_schema["$id"], Resource.from_contents(media_schema))
            jsonschema.Draft202012Validator(schema, registry=registry).validate(document)

        validate(self.media_path, repo / "skills" / "capabilities" /
                 "climbing-media-prep" / "contracts" / "media_description.schema.json")
        validate(self.holds_path, repo / "skills" / "capabilities" /
                 "climbing-grip-contact" / "contracts" / "holds.schema.json")
        validate(self.reveal_path, repo / "skills" / "capabilities" /
                 "climbing-grip-contact" / "contracts" / "reveal.schema.json")
        validate(self.out.with_suffix(".meta.json"),
                 SKILL / "contracts" / "readline_meta.schema.json")
        validate(self.out.with_suffix(".audit.json"),
                 SKILL / "contracts" / "readline_audit.schema.json")


if __name__ == "__main__":
    unittest.main()
