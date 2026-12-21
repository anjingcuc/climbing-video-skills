# -*- coding: utf-8 -*-
"""Public-CLI tests for the read-line still products: route card and progress badges."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

import cv2
import jsonschema
import numpy as np
from referencing import Registry, Resource


SKILL = Path(__file__).resolve().parents[1]
REPO = SKILL.parents[2]
SCRIPT = SKILL / "scripts" / "readline_still.py"
CANVAS = (1080, 1920)
FRAME = (270, 480)  # a 9:16 empty-wall frame: one quarter of the canvas
WALL = 100  # the uniform grey wall value of the synthetic frame
RED, GREEN = (0, 0, 255), (0, 200, 0)  # BGR of the route and the off-route holds
# hold_id -> (bbox in frame px, first-contact t, t_end); hands and feet number alike.
ROUTE = {
    1: ([40.0, 10.0, 80.0, 50.0], 0.5, 1.0),       # top: the hold sits in the reserved band
    2: ([225.0, 200.0, 262.0, 236.0], 1.5, 2.0),   # right edge: its badge goes to the left
    3: ([60.0, 300.0, 110.0, 350.0], 2.5, 3.5),
}
OFF_ROUTE = [150.0, 420.0, 200.0, 470.0]           # another colour: stays grey
# Line numbers of the same holds along the route line (climbing-hold-map numbering):
# the contact order runs 1, 2, 3 while the line numbers them 2, 1, 3, so the two differ.
LINES = {1: 2, 2: 1, 3: 3}
# Badge geometry read from the spec (6 px right of the bbox, or 40 px left of it;
# top clamped to the reserved band; 34x22), worked out by hand for each hold.
BADGES = {
    1: (326, 110, 360, 132),
    2: (860, 800, 894, 822),
    3: (446, 1200, 480, 1222),
}
BBOX_CANVAS = {1: [160, 40, 320, 200], 2: [900, 800, 1048, 944], 3: [240, 1200, 440, 1400]}
FILL, BORDER, TEXT = (9, 30, 44), (220, 210, 112), (240, 248, 250)
OUTLINE_MIN = (225, 160)  # BGR b/r lower bounds of the light-cyan outline pixel


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def png_bytes(image):
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    return encoded.tobytes()


def read_png(path):
    return cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_UNCHANGED)


def count_colour(image, rect, colour):
    x0, y0, x1, y1 = rect
    patch = image[y0:y1 + 1, x0:x1 + 1]
    return int(np.all(patch == np.array(colour, dtype=patch.dtype), axis=-1).sum())


class ReadlineStillCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.frame_path = self.root / "空墙" / "frame.png"  # project paths are not always ASCII
        self.frame_path.parent.mkdir(parents=True)
        self.frame_path.write_bytes(png_bytes(self.make_frame(FRAME)))
        self.media_path = self.root / "media.json"
        self.holds_path = self.root / "holds.json"
        self.reveal_path = self.root / "reveal.json"
        self.out_dir = self.root / "hud" / "图卡"
        write_json(self.media_path, self.media_description())
        write_json(self.holds_path, self.holds_document())
        write_json(self.reveal_path, self.reveal_document())
        self.frame_sha256 = hashlib.sha256(self.frame_path.read_bytes()).hexdigest()

    def tearDown(self):
        self.temp.cleanup()

    # ---- synthetic inputs in the producer contract shapes -----------------

    def make_frame(self, size):
        width, height = size
        frame = np.full((height, width, 3), WALL, dtype=np.uint8)
        for bbox, _, _ in ROUTE.values():
            x0, y0, x1, y1 = [int(value) for value in bbox]
            cv2.rectangle(frame, (x0, y0), (x1 - 1, y1 - 1), RED, -1)
        x0, y0, x1, y1 = [int(value) for value in OFF_ROUTE]
        cv2.rectangle(frame, (x0, y0), (x1 - 1, y1 - 1), GREEN, -1)
        return frame

    def media_description(self):
        return {
            "path": str(self.root / "source.mp4"),
            "sha256": "a" * 64,
            "duration": 4.0,
            "width": FRAME[0],
            "height": FRAME[1],
            "fps": 5.0,
        }

    @staticmethod
    def hold(hold_id, cluster, color_hex, bbox):
        x0, y0, x1, y1 = bbox
        return {
            "id": hold_id, "cluster": cluster, "kind": "Colored",
            "x": (x0 + x1) / 2, "y": (y0 + y1) / 2, "bbox": list(bbox),
            "area": (x1 - x0) * (y1 - y0), "usable": True, "color_hex": color_hex,
            "contours": [], "outline_source": "bbox",
        }

    def holds_document(self):
        return {
            "schema": "climbing_holds_v1",
            "source": {
                "image": str(self.frame_path),
                "image_sha256": hashlib.sha256(self.frame_path.read_bytes()).hexdigest(),
                "session": "work/grip_session",
                "size": {"full": list(FRAME), "analysis": list(FRAME)},
                "params": {"max_dim": 3200, "min_area": 20.0},
                "grip_params": {}, "selected_cluster": 3, "n_excluded": 0,
            },
            "width": FRAME[0], "height": FRAME[1], "n_holds": 4,
            "clusters": [
                {"id": 3, "name": "红 red", "kind": "Colored", "rgb": [255, 0, 0],
                 "color_hex": "#ff0000", "n_holds": 3, "area_frac": 3.0},
                {"id": 7, "name": "绿 green", "kind": "Colored", "rgb": [0, 200, 0],
                 "color_hex": "#00c800", "n_holds": 1, "area_frac": 1.0},
            ],
            "holds": [self.hold(hold_id, 3, "#ff0000", bbox)
                      for hold_id, (bbox, _, _) in ROUTE.items()]
                     + [self.hold(4, 7, "#00c800", OFF_ROUTE)],
        }

    def reveal_document(self):
        document = {
            "schema": "climbing_reveal_v2",
            "selection": {"by": "color", "value": "红"},
            "clusters": [{"id": 3, "name": "红 red", "n_holds": 3}],
            "source": {"holds": "holds.json", "contacts": "contacts.jsonl", "phases": "phases.json"},
            "image_size": list(FRAME),
            "params": {"min_frames": 1},
            "counts": {"candidates": 3, "contacted": 4, "reveal": 3},
            "reveal_hold_ids": sorted(ROUTE),
            "events": [{
                "order": order, "hold_id": hold_id, "t": t, "t_end": t_end,
                "confirmed_t": t, "confirmation": {"method": "automatic", "limb": "lh"},
                "limbs": ["lh"], "n_frames": 1,
                "x": (ROUTE[hold_id][0][0] + ROUTE[hold_id][0][2]) / 2,
                "y": (ROUTE[hold_id][0][1] + ROUTE[hold_id][0][3]) / 2,
                "bbox": list(ROUTE[hold_id][0]), "color_hex": "#ff0000",
            } for order, (hold_id, (_, t, t_end)) in enumerate(ROUTE.items(), 1)],
            "unconfirmed_hold_ids": [],
            "contacted_other_color": [],
            "contact_review_candidates": [],
            "filter_audit": {
                "contacts_before": 3, "contacts_after": 3,
                "unique_hold_frames_before": 3, "unique_hold_frames_after": 3,
                "excluded_by_phase": [], "excluded_by_reason": [], "excluded_holds": [],
            },
        }
        document["media"] = self.media_description()
        document["identity"] = {
            "media_sha256": "a" * 64,
            "holds_sha256": hashlib.sha256(self.holds_path.read_bytes()).hexdigest(),
            "contacts_sha256": "c" * 64,
            "phases_sha256": "d" * 64,
        }
        reviewed = {"status": "approved", "reviewer": "agent:test",
                    "reviewed_at": "2026-12-20T00:00:00Z", "note": "reviewed interval"}
        document["phase_scope"] = {
            "interval_ids": ["climb"],
            "intervals": [{"id": "climb", "kind": "climbing", "t0": 0.0, "t1": 4.0,
                           "source": "reviewed-evidence-frames",
                           "evidence_frames": [{"i": 0, "t": 0.0, "path": "work/review/climb.png",
                                                "sha256": "b" * 64}],
                           "agent_review": reviewed}],
        }
        for event in document["events"]:
            event["phase_id"] = "climb"
            event.update(contact_source="contacts", hold_source="grip", geometry_type="bbox")
        return document

    def update_json(self, path, mutate):
        document = json.loads(path.read_text(encoding="utf-8"))
        mutate(document)
        write_json(path, document)
        return document

    # ---- the two commands under test --------------------------------------

    def run_cli(self, *extra, command="route-card"):
        argv = [
            sys.executable, str(SCRIPT), command,
            "--holds", str(self.holds_path),
            "--reveal", str(self.reveal_path),
            "--frame", str(self.frame_path),
            "--media", str(self.media_path),
            "--out-dir", str(self.out_dir),
            *extra,
        ]
        return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", check=False)

    def assert_rejected(self, result, *messages):
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        for message in messages:
            self.assertIn(message, result.stderr)
        self.assertEqual(result.stdout.strip(), "")
        self.assertFalse(self.out_dir.exists() and any(self.out_dir.iterdir()),
                         "失败的命令不得留下产物: %s" % list(self.out_dir.glob("*")))

    def validate(self, document, schema_name):
        schema = json.loads((SKILL / "contracts" / schema_name).read_text(encoding="utf-8"))
        media_schema = json.loads((REPO / "skills" / "capabilities" / "climbing-media-prep" /
                                   "contracts" / "media_description.schema.json").read_text(encoding="utf-8"))
        registry = Registry().with_resource(media_schema["$id"], Resource.from_contents(media_schema))
        jsonschema.Draft202012Validator(schema, registry=registry).validate(document)

    def validate_numbering(self, document):
        """Check a numbering document against the producer's contract, climbing-hold-map's."""
        schema = json.loads((REPO / "skills" / "capabilities" / "climbing-hold-map" /
                             "contracts" / "numbering.schema.json").read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(schema).validate(document)

    def test_route_card_paints_every_reveal_hold_and_badge_once(self):
        # 合集给自己的进度条与章节牌带留 110 px：显式传，不传就不留保留区
        result = self.run_cli("--reserved-top", "110")

        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads(result.stdout)
        self.assertEqual(manifest["schema"], "climbing_route_card_v1")
        self.validate(manifest, "route_card.schema.json")
        written = json.loads((self.out_dir / "route_card.json").read_text(encoding="utf-8"))
        self.assertEqual(written, manifest)
        self.assertEqual(manifest["card"]["width"], CANVAS[0])
        self.assertEqual(manifest["card"]["height"], CANVAS[1])
        self.assertEqual(Path(manifest["card"]["path"]),
                         self.out_dir / ("route_card_%s.png" % manifest["card"]["sha256"][:8]))
        self.assertEqual(manifest["card"]["sha256"],
                         hashlib.sha256(Path(manifest["card"]["path"]).read_bytes()).hexdigest())
        self.assertEqual(manifest["source_frame"], {
            "path": str(self.frame_path.resolve()), "sha256": self.frame_sha256,
            "width": FRAME[0], "height": FRAME[1]})
        self.assertEqual(manifest["media"], self.media_description())
        self.assertEqual(manifest["reserved_top"], 110)
        self.assertIsNone(manifest["numbering"], "不给 --numbering 就没有编号文件")
        self.assertEqual(manifest["events"], [{
            "order": order, "hold_id": hold_id, "phase_id": "climb",
            "contact_source": "contacts", "hold_source": "grip", "geometry_type": "bbox",
            "bbox": BBOX_CANVAS[hold_id], "badge": list(BADGES[hold_id]),
            "label": "%02d" % order, "line_no": None,
        } for order, hold_id in enumerate(ROUTE, 1)])
        self.assertEqual(manifest["holds_in_reserved"],
                         [{"hold_id": 1, "order": 1, "parts": ["bbox"]}])

        card = read_png(manifest["card"]["path"])
        self.assertEqual(card.shape, (CANVAS[1], CANVAS[0], 3))
        wall = card[600:780, 100:800].astype(int)
        self.assertLessEqual(int(wall.max(axis=2).max() - wall.min(axis=2).min()), 2, "墙面必须是中性灰")
        self.assertLessEqual(abs(float(wall.mean()) - 92), 1.0, "灰底必须来自读线 LUT：LUT(100)≈92")
        off_route = card[1780, 700].astype(int)
        self.assertLessEqual(int(off_route.max() - off_route.min()), 2, "旁线岩点保持灰度")
        restored = card[1300, 340].astype(int)
        self.assertGreater(int(restored[2]), 240, "线路岩点保持本色（红）")
        self.assertLess(int(restored[0]) + int(restored[1]), 24)
        for hold_id, rect in BADGES.items():
            self.assertGreaterEqual(count_colour(card, rect, FILL), 200, "序号牌 %d 的底色" % hold_id)
            self.assertGreaterEqual(count_colour(card, rect, BORDER), 20, "序号牌 %d 的边" % hold_id)
            self.assertGreaterEqual(count_colour(card, rect, TEXT), 1, "序号牌 %d 的数字" % hold_id)
        edge = card[1300, 238:244].astype(int)
        self.assertTrue(any(pixel[0] >= OUTLINE_MIN[0] and pixel[2] >= OUTLINE_MIN[1] for pixel in edge),
                        "线路岩点外接框左缘应有浅青轮廓")

    def test_unchanged_inputs_rewrite_the_same_content_hashed_files(self):
        first = json.loads(self.run_cli().stdout)
        second = json.loads(self.run_cli().stdout)

        self.assertEqual(first, second)
        self.assertEqual(len(list(self.out_dir.glob("route_card_*.png"))), 1)

    def test_without_a_reserved_band_the_badge_sits_beside_its_hold_and_nothing_is_reported(self):
        """不传 --reserved-top 就不留保留区（默认 0）：这个能力自己没有带要留，合集要给自己的进度条与章节牌带
        留位置时显式传 110。顶部那枚牌贴着岩点放（y 40），holds_in_reserved 为空，也不打警告。"""
        result = self.run_cli()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr.strip(), "")
        manifest = json.loads(result.stdout)
        self.assertEqual(manifest["reserved_top"], 0)
        self.assertEqual(manifest["events"][0]["badge"], [326, 40, 360, 62])
        self.assertEqual(manifest["holds_in_reserved"], [])
        card = read_png(manifest["card"]["path"])
        self.assertGreaterEqual(count_colour(card, (326, 40, 360, 62), FILL), 200)
        self.assertEqual(count_colour(card, (326, 110, 360, 132), FILL), 0, "没有保留区就不钳到 110 之下")

        badges = json.loads(self.run_cli(command="progress-badges").stdout)
        self.assertEqual(badges["reserved_top"], 0)
        self.assertEqual(badges["events"][0]["badge"], [326, 40, 360, 62])

    def test_reserved_top_option_moves_the_badge_clamp_and_the_band_report(self):
        manifest = json.loads(self.run_cli("--reserved-top", "130").stdout)

        self.assertEqual(manifest["reserved_top"], 130)
        self.assertEqual(manifest["events"][0]["badge"], [326, 130, 360, 152])
        self.assertEqual(manifest["holds_in_reserved"],
                         [{"hold_id": 1, "order": 1, "parts": ["bbox"]}])
        card = read_png(manifest["card"]["path"])
        self.assertGreaterEqual(count_colour(card, (326, 130, 360, 152), FILL), 200)
        self.assertEqual(count_colour(card, (326, 110, 360, 129), FILL), 0, "牌应整体下移到保留区之下")

        low = json.loads(self.run_cli("--reserved-top", "40").stdout)

        self.assertEqual(low["events"][0]["badge"], [326, 40, 360, 62])
        self.assertEqual(low["holds_in_reserved"], [])

    def test_frame_size_disagreeing_with_the_media_is_rejected(self):
        self.frame_path.write_bytes(png_bytes(self.make_frame((FRAME[0] - 2, FRAME[1]))))

        self.assert_rejected(self.run_cli(), "空墙帧尺寸 268x480", "270x480")

    def test_frame_that_is_not_the_holds_picture_is_rejected(self):
        other = np.full((FRAME[1], FRAME[0], 3), WALL + 1, dtype=np.uint8)
        self.frame_path.write_bytes(png_bytes(other))

        self.assert_rejected(self.run_cli(), "不是 holds.json 的分析帧", "sha256")

    def test_undecodable_frame_is_rejected(self):
        self.frame_path.write_bytes(b"not a png")

        self.assert_rejected(self.run_cli(), "空墙帧不是可解码的 PNG")

    def test_non_portrait_frame_is_rejected_instead_of_a_stretched_card(self):
        landscape = (320, 240)
        self.frame_path.write_bytes(png_bytes(np.full((240, 320, 3), WALL, dtype=np.uint8)))
        self.update_json(self.media_path, lambda d: d.update(width=320, height=240))

        def resample(document):
            document.update(width=320, height=240)
            document["source"]["size"]["full"] = [320, 240]
            document["source"]["image_sha256"] = hashlib.sha256(self.frame_path.read_bytes()).hexdigest()

        self.update_json(self.holds_path, resample)
        def resample_reveal(document):
            document["image_size"] = [320, 240]
            document["media"].update(width=320, height=240)
            document["identity"]["holds_sha256"] = hashlib.sha256(self.holds_path.read_bytes()).hexdigest()

        self.update_json(self.reveal_path, resample_reveal)

        self.assert_rejected(self.run_cli(), "空墙帧画幅 320x240", "1080x1920")

    def test_empty_reveal_is_rejected(self):
        def no_confirmed_hold(document):
            document.update(events=[], reveal_hold_ids=[])
            document["unconfirmed_hold_ids"] = sorted(ROUTE)

        self.update_json(self.reveal_path, no_confirmed_hold)
        self.assert_rejected(self.run_cli(), "交集为空")

        def listed_holds_without_events(document):
            document.update(events=[])

        write_json(self.reveal_path, self.reveal_document())
        self.update_json(self.reveal_path, listed_holds_without_events)
        self.assert_rejected(self.run_cli(), "没有 reveal 事件")

    def test_legacy_reveal_cannot_generate_a_new_route_card(self):
        document = self.reveal_document()
        document["schema"] = "climbing_reveal_v1"
        document["source"].pop("phases")
        for key in ("media", "identity", "phase_scope"):
            document.pop(key)
        for event in document["events"]:
            event.pop("phase_id")
        write_json(self.reveal_path, document)
        self.assert_rejected(self.run_cli(), "legacy climbing_reveal_v1", "climbing_reveal_v2")

    def test_missing_inputs_are_rejected_by_name(self):
        cases = (
            ("空墙帧不存在", self.frame_path),
            ("holds文件不存在", self.holds_path),
            ("reveal文件不存在", self.reveal_path),
            ("媒体描述文件不存在", self.media_path),
        )
        for message, path in cases:
            with self.subTest(message=message):
                saved = path.read_bytes()
                path.unlink()
                try:
                    result = self.run_cli()
                finally:
                    path.write_bytes(saved)
                self.assert_rejected(result, message, str(path))

    def test_media_or_reveal_size_disagreeing_with_the_others_is_rejected(self):
        self.update_json(self.media_path, lambda d: d.update(width=FRAME[0] + 1))
        self.assert_rejected(self.run_cli(), "岩点与源片的显示尺寸不一致")

        write_json(self.media_path, self.media_description())
        self.update_json(self.reveal_path, lambda d: d.update(image_size=[FRAME[0] - 1, FRAME[1]]))
        self.assert_rejected(self.run_cli(), "reveal 与源片的显示尺寸不一致")

    def test_reserved_top_without_room_for_a_badge_is_rejected(self):
        for value in ("=-1", "=1900"):
            with self.subTest(value=value):
                self.assert_rejected(self.run_cli("--reserved-top" + value), "--reserved-top")

    def test_producer_contract_violation_is_rejected(self):
        self.update_json(self.reveal_path, lambda d: d.update(not_in_the_contract=True))

        self.assert_rejected(self.run_cli(), "reveal 不符合")

    def test_progress_badges_draw_one_transparent_badge_per_reveal_event(self):
        card = read_png(Path(json.loads(self.run_cli("--reserved-top", "110").stdout)["card"]["path"]))
        result = self.run_cli("--reserved-top", "110", command="progress-badges")

        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads(result.stdout)
        self.assertEqual(manifest["schema"], "climbing_progress_badges_v1")
        self.validate(manifest, "progress_badges.schema.json")
        self.assertEqual(json.loads((self.out_dir / "progress_badges.json").read_text(encoding="utf-8")),
                         manifest)
        self.assertEqual(manifest["media"], self.media_description())
        self.assertEqual(manifest["reserved_top"], 110)
        self.assertIsNone(manifest["numbering"])
        # window i = [t_i, t_{i+1}); the last one runs to the media duration
        expected = [(1, 1, 0.5, 1.0, [0.5, 1.5], BADGES[1]),
                    (2, 2, 1.5, 2.0, [1.5, 2.5], BADGES[2]),
                    (3, 3, 2.5, 3.5, [2.5, 4.0], BADGES[3])]
        self.assertEqual(len(manifest["events"]), 3)
        for row, (order, hold_id, t, t_end, window, rect) in zip(manifest["events"], expected):
            self.assertEqual((row["order"], row["hold_id"], row["t"], row["t_end"], row["window"],
                              row["badge"], row["label"], row["line_no"]),
                             (order, hold_id, t, t_end, window, list(rect), "%02d" % order, None))
            image = row["image"]
            path = Path(image["path"])
            self.assertEqual(path, self.out_dir / ("badge_%02d_%s.png" % (order, image["sha256"][:8])))
            self.assertEqual(image["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertEqual((image["width"], image["height"]), CANVAS)
            overlay = read_png(path)
            self.assertEqual(overlay.shape, (CANVAS[1], CANVAS[0], 4))
            opaque = overlay[..., 3] > 0
            self.assertEqual(int(opaque.sum()), 35 * 23, "只有序号牌不透明")
            self.assertEqual(int(overlay[..., 3].max()), 255)
            x0, y0, x1, y1 = rect
            ys, xs = np.where(opaque)
            self.assertEqual((int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())), tuple(rect))
            self.assertGreaterEqual(count_colour(overlay, rect, FILL + (255,)), 200)
            self.assertGreaterEqual(count_colour(overlay, rect, TEXT + (255,)), 1)
            outside = overlay.copy()
            outside[y0:y1 + 1, x0:x1 + 1] = 0
            self.assertEqual(int(outside.max()), 0, "牌外必须全透明")
            np.testing.assert_array_equal(overlay[y0:y1 + 1, x0:x1 + 1, :3], card[y0:y1 + 1, x0:x1 + 1],
                                          "进度牌必须与图卡上的同一枚牌逐像素相同")
        self.assertEqual(len(list(self.out_dir.glob("badge_*.png"))), 3)

        again = json.loads(self.run_cli("--reserved-top", "110", command="progress-badges").stdout)

        self.assertEqual(again, manifest)

    # ---- --numbering: line numbers from the hold-map numbering -----------------

    def numbering_document(self, lines=None, mutate=None):
        """climbing_hold_numbering_v1 in the producer's shape: the three route holds
        numbered along the route line, contact order and contact facts copied from
        the reveal. ``lines`` maps hold_id to line_no (default LINES)."""
        lines = dict(LINES) if lines is None else lines
        entries = []
        for contact_order, (hold_id, (bbox, t, t_end)) in enumerate(ROUTE.items(), 1):
            entries.append({
                "hold_id": hold_id, "line_no": lines[hold_id], "alt": "", "label": str(lines[hold_id]),
                "s": (contact_order - 1) / 4.0, "lateral": 0.0, "kind": "both",
                "contact_order": contact_order, "t": t, "limbs": ["lh"],
                "x": (bbox[0] + bbox[2]) / 2, "y": (bbox[1] + bbox[3]) / 2,
            })
        entries.sort(key=lambda entry: (entry["line_no"], entry["alt"]))
        document = {
            "schema": "climbing_hold_numbering_v1",
            "source": {"holds": "holds.json", "hold_map": None, "reveal": "reveal.json"},
            "image_size": list(FRAME),
            "selection": {"by": "reveal", "clusters": [], "hold_ids": sorted(ROUTE)},
            "route_hold_ids": sorted(ROUTE),
            "params": {"start_hold_ids": [2], "tie": 0.05, "alt_px": 120.0, "hands_only": False},
            "axis": {"from": [135.0, 10.0], "to": [135.0, 470.0],
                     "points": [[135.0, 10.0], [135.0, 470.0]],
                     "length_px": 460.0, "principal": [0.0, 1.0]},
            "max_line_no": max(lines.values()), "entries": entries,
            "untouched_hold_ids": [], "warnings": [],
        }
        if mutate is not None:
            mutate(document)
        return document

    def write_numbering(self, name="numbering.json", **options):
        path = self.root / "hold-map" / name
        write_json(path, self.numbering_document(**options))
        return path

    _readline = None  # runpy namespace of scripts/readline.py, loaded on first use

    @classmethod
    def badge_tile(cls, label):
        """Reference pixels of one badge: readline.draw_badge on a rect-sized tile."""
        if cls._readline is None:
            sys.path.insert(0, str(SCRIPT.parent))
            cls._readline = runpy.run_path(str(SCRIPT.parent / "readline.py"))
        tile = np.zeros((23, 35, 3), dtype=np.uint8)
        cls._readline["draw_badge"](tile, (0, 0, 34, 22), label)
        return tile

    def test_numbering_defaults_to_contact_order_for_collection_products(self):
        numbering_path = self.write_numbering()

        result = self.run_cli("--reserved-top", "110", "--numbering", str(numbering_path))

        self.assertEqual(result.returncode, 0, result.stderr)
        card = json.loads(result.stdout)
        self.assertEqual([(row["order"], row["label"], row["line_no"]) for row in card["events"]],
                         [(1, "01", None), (2, "02", None), (3, "03", None)])
        self.assertEqual(card["numbering"]["label"], "contact")
        badges = json.loads(self.run_cli("--reserved-top", "110", "--numbering", str(numbering_path),
                                         command="progress-badges").stdout)
        self.assertEqual([(row["order"], row["label"], row["line_no"]) for row in badges["events"]],
                         [(1, "01", None), (2, "02", None), (3, "03", None)])

    def test_numbering_labels_the_badges_with_line_numbers(self):
        """显式 --label line：牌上写线路号而不是接触顺序，外接框与牌的位置不变；
        图卡与进度牌写同一个 label，进度牌仍按接触顺序出现。"""
        numbering_path = self.write_numbering()
        self.validate_numbering(json.loads(numbering_path.read_text(encoding="utf-8")))
        plain = json.loads(self.run_cli("--reserved-top", "110").stdout)
        self.out_dir = self.root / "hud" / "图卡-沿线编号"

        result = self.run_cli("--reserved-top", "110", "--numbering", str(numbering_path), "--label", "line")

        self.assertEqual(result.returncode, 0, result.stderr)
        numbered = json.loads(result.stdout)
        self.assertEqual(json.loads((self.out_dir / "route_card.json").read_text(encoding="utf-8")), numbered)
        self.validate(numbered, "route_card.schema.json")
        self.assertEqual([(row["hold_id"], row["label"], row["line_no"]) for row in numbered["events"]],
                         [(hold_id, str(LINES[hold_id]), LINES[hold_id]) for hold_id in ROUTE])
        self.assertEqual([(row["order"], row["hold_id"], row["bbox"], row["badge"]) for row in numbered["events"]],
                         [(row["order"], row["hold_id"], row["bbox"], row["badge"]) for row in plain["events"]],
                         "order、外接框与牌的位置不随编号改变")
        self.assertEqual(numbered["numbering"], {
            "path": str(numbering_path.resolve()),
            "sha256": hashlib.sha256(numbering_path.read_bytes()).hexdigest(), "label": "line"})
        self.assertIsNone(plain["numbering"])
        self.assertNotEqual(numbered["card"]["sha256"], plain["card"]["sha256"], "牌上的字变了，图卡字节必须变")
        card = read_png(numbered["card"]["path"])
        for hold_id, rect in BADGES.items():
            x0, y0, x1, y1 = rect
            np.testing.assert_array_equal(card[y0:y1 + 1, x0:x1 + 1], self.badge_tile(str(LINES[hold_id])),
                                          "岩点 %d 的牌应写它的线路号" % hold_id)

        badges = json.loads(self.run_cli("--reserved-top", "110", "--numbering", str(numbering_path), "--label", "line",
                                         command="progress-badges").stdout)
        self.validate(badges, "progress_badges.schema.json")
        self.assertEqual([(row["order"], row["hold_id"], row["label"], row["line_no"]) for row in badges["events"]],
                         [(order, hold_id, str(LINES[hold_id]), LINES[hold_id])
                          for order, hold_id in enumerate(ROUTE, 1)])
        self.assertEqual(badges["numbering"], numbered["numbering"])
        for row in badges["events"]:
            overlay = read_png(row["image"]["path"])
            self.assertEqual(overlay.shape, (CANVAS[1], CANVAS[0], 4), "图层尺寸不变")
            x0, y0, x1, y1 = row["badge"]
            np.testing.assert_array_equal(overlay[y0:y1 + 1, x0:x1 + 1, :3], card[y0:y1 + 1, x0:x1 + 1],
                                          "进度牌必须与图卡上的同一枚牌逐像素相同")

    def test_label_contact_keeps_the_contact_order_numbers(self):
        """--label contact：清单仍记编号文件，但牌上写接触顺序两位数，line_no 为 null，
        图卡与不给编号时逐字节相同。"""
        numbering_path = self.write_numbering()
        plain = json.loads(self.run_cli().stdout)

        contact = json.loads(self.run_cli("--numbering", str(numbering_path), "--label", "contact").stdout)

        self.validate(contact, "route_card.schema.json")
        self.assertEqual([(row["label"], row["line_no"]) for row in contact["events"]],
                         [("01", None), ("02", None), ("03", None)])
        self.assertEqual(contact["numbering"], {
            "path": str(numbering_path.resolve()),
            "sha256": hashlib.sha256(numbering_path.read_bytes()).hexdigest(), "label": "contact"})
        self.assertEqual(contact["card"]["sha256"], plain["card"]["sha256"], "contact 写法与不给编号的牌逐字节相同")

        badges = json.loads(self.run_cli("--numbering", str(numbering_path), "--label", "contact",
                                         command="progress-badges").stdout)

        self.validate(badges, "progress_badges.schema.json")
        self.assertEqual([(row["label"], row["line_no"]) for row in badges["events"]],
                         [("01", None), ("02", None), ("03", None)])
        self.assertEqual(badges["numbering"]["label"], "contact")

    def test_label_without_a_numbering_changes_nothing(self):
        """--label 只在给了 --numbering 时有意义：单给 --label contact 与不给完全一样。"""
        plain = json.loads(self.run_cli().stdout)

        self.assertEqual(json.loads(self.run_cli("--label", "contact").stdout), plain)
        self.assertEqual(json.loads(self.run_cli("--label", "line").stdout), plain)
        self.assertIsNone(plain["numbering"])

    def test_numbering_that_misses_a_reveal_hold_is_rejected(self):
        """编号文件少一个 reveal 岩点：退出 2，错误点出缺的 hold id，不留产物。"""
        def drop_hold_2(document):
            document["entries"] = [entry for entry in document["entries"] if entry["hold_id"] != 2]
            document["route_hold_ids"] = [1, 3]
        numbering_path = self.write_numbering(mutate=drop_hold_2)
        self.validate_numbering(json.loads(numbering_path.read_text(encoding="utf-8")))  # 本身是合格的编号

        self.assert_rejected(self.run_cli("--numbering", str(numbering_path)),
                             "沿线编号里没有这些 reveal 岩点: [2]")
        self.assert_rejected(self.run_cli("--numbering", str(numbering_path), command="progress-badges"),
                             "沿线编号里没有这些 reveal 岩点: [2]")

    def test_numbering_gates_reject_bad_documents_without_output(self):
        """编号文件不存在、不符合契约、画幅与媒体不一致，或 --label 不是两种写法之一。"""
        self.assert_rejected(self.run_cli("--numbering", str(self.root / "nope.json")),
                             "沿线编号文件不存在", "nope.json")
        bad_shape = self.root / "hold-map" / "bad.json"
        write_json(bad_shape, {"schema": "climbing_hold_numbering_v1"})
        self.assert_rejected(self.run_cli("--numbering", str(bad_shape)),
                             "沿线编号 不符合", "numbering.schema")
        other_size = self.write_numbering(
            "other-size.json", mutate=lambda document: document.update(image_size=[FRAME[0] + 1, FRAME[1]]))
        self.assert_rejected(self.run_cli("--numbering", str(other_size)),
                             "沿线编号 image_size %dx%d" % (FRAME[0] + 1, FRAME[1]),
                             "%dx%d" % FRAME)
        self.assert_rejected(self.run_cli("--label", "bogus"), "--label")

    def test_progress_badges_share_the_route_card_gates(self):
        self.frame_path.write_bytes(png_bytes(self.make_frame((FRAME[0] - 2, FRAME[1]))))
        self.assert_rejected(self.run_cli(command="progress-badges"), "空墙帧尺寸 268x480")

        self.frame_path.write_bytes(png_bytes(self.make_frame(FRAME)))
        self.update_json(self.reveal_path, lambda d: d.update(events=[], reveal_hold_ids=[]))
        self.assert_rejected(self.run_cli(command="progress-badges"), "交集为空")

    def test_card_and_badges_mirror_one_reveal_identity_and_event_sequence(self):
        card = json.loads(self.run_cli("--reserved-top", "110").stdout)
        badges = json.loads(self.run_cli("--reserved-top", "110", command="progress-badges").stdout)
        reveal = json.loads(self.reveal_path.read_text(encoding="utf-8"))

        expected_reveal = {"path": str(self.reveal_path.resolve()),
                           "sha256": hashlib.sha256(self.reveal_path.read_bytes()).hexdigest()}
        expected_holds = {"path": str(self.holds_path.resolve()),
                          "sha256": hashlib.sha256(self.holds_path.read_bytes()).hexdigest()}
        self.assertEqual(card["reveal"], expected_reveal)
        self.assertEqual(badges["reveal"], expected_reveal)
        self.assertEqual(card["holds"], expected_holds)
        self.assertEqual(badges["holds"], expected_holds)
        self.assertEqual(card["source_frame"], badges["source_frame"])
        self.assertEqual(card["media"], badges["media"])
        fields = lambda event: {key: event[key] for key in ("order", "hold_id", "phase_id", "contact_source",
                                                             "hold_source", "geometry_type")}
        self.assertEqual([fields(event) for event in card["events"]],
                         [fields(event) for event in reveal["events"]])
        self.assertEqual([fields(event) for event in badges["events"]],
                         [fields(event) for event in reveal["events"]])

    def test_supplement_source_and_geometry_are_mirrored_by_both_products(self):
        self.update_json(self.holds_path, lambda document: document["holds"][0].update(
            outline_source="pixels", contours=[[[40.0, 10.0], [80.0, 10.0], [80.0, 50.0], [40.0, 50.0]]]))

        def supplement(document):
            document["events"][0].update(contact_source="agent_review", hold_source="grip_edit_add",
                                         geometry_type="pixels", supplement_candidate_id="climb:lh:0-3:missing_hold")
            document["identity"]["holds_sha256"] = hashlib.sha256(self.holds_path.read_bytes()).hexdigest()
        self.update_json(self.reveal_path, supplement)

        card = json.loads(self.run_cli().stdout)
        badges = json.loads(self.run_cli(command="progress-badges").stdout)

        for event in (card["events"][0], badges["events"][0]):
            self.assertEqual({key: event[key] for key in ("contact_source", "hold_source", "geometry_type")},
                             {"contact_source": "agent_review", "hold_source": "grip_edit_add",
                              "geometry_type": "pixels"})

    def test_confirmed_region_draws_only_a_dashed_region_in_both_products(self):
        def region(document):
            document["holds"][2].update(outline_source="region", contours=[])

        self.update_json(self.holds_path, region)
        self.update_json(self.reveal_path, lambda document: (
            document["events"][2].update(geometry_type="region"),
            document["identity"].update(
                holds_sha256=hashlib.sha256(self.holds_path.read_bytes()).hexdigest())))

        card = json.loads(self.run_cli().stdout)
        badges = json.loads(self.run_cli(command="progress-badges").stdout)

        self.assertEqual(card["events"][2]["geometry_type"], "region")
        self.assertEqual(badges["events"][2]["geometry_type"], "region")
        image = read_png(card["card"]["path"])
        inside = image[1220:1380, 260:420].astype(int)
        self.assertLessEqual(int(inside.max(axis=2).max() - inside.min(axis=2).min()), 2,
                             "只有确认区域时不得把区域内部整框恢复成本色")
        top = image[1200, 240:440].astype(int)
        cyan = (top[:, 0] >= OUTLINE_MIN[0]) & (top[:, 2] >= OUTLINE_MIN[1])
        self.assertTrue(cyan.any(), "确认区域应有虚线区域圈")
        self.assertLess(int(cyan.sum()), 160, "区域圈必须是虚线，不是实线或整框填色")

    def test_confirmed_center_draws_one_fixed_circle_and_records_its_radius_and_source(self):
        def center(document):
            document["holds"][2].update(outline_source="center", contours=[],
                                        center_radius=12.0, center_radius_source="agent_review")

        self.update_json(self.holds_path, center)

        def reviewed(document):
            document["events"][2].update(geometry_type="center", center_radius=12.0,
                                         center_radius_source="agent_review")
            document["identity"]["holds_sha256"] = hashlib.sha256(self.holds_path.read_bytes()).hexdigest()

        self.update_json(self.reveal_path, reviewed)

        card_result = self.run_cli()
        self.assertEqual(card_result.returncode, 0, card_result.stderr)
        badges_result = self.run_cli(command="progress-badges")
        self.assertEqual(badges_result.returncode, 0, badges_result.stderr)
        card = json.loads(card_result.stdout)
        badges = json.loads(badges_result.stdout)

        for event in (card["events"][2], badges["events"][2]):
            self.assertEqual(event["geometry_type"], "center")
            self.assertEqual(event["center"], [340, 1300])
            self.assertEqual(event["center_radius"], 48.0)
            self.assertEqual(event["center_radius_source"], "agent_review")
        image = read_png(card["card"]["path"])
        patch = image[1200:1400, 240:440].astype(int)
        red = (patch[:, :, 2] > 200) & (patch[:, :, 0] < 80) & (patch[:, :, 1] < 80)
        self.assertFalse(red.any(), "只有确认中心时不得把 bbox 整框恢复成本色")
        ring = image[1300, 386:391].astype(int)
        self.assertTrue(any(pixel[0] >= OUTLINE_MIN[0] and pixel[2] >= OUTLINE_MIN[1] for pixel in ring),
                        "确认中心应画固定半径点圈")
        self.assertLessEqual(int(image[1300, 340].max() - image[1300, 340].min()), 2,
                             "点圈不填充中心")

    def test_mixed_geometry_events_keep_reveal_order_phase_source_and_type_in_both_manifests(self):
        def geometries(document):
            document["holds"][0].update(
                outline_source="pixels", contours=[[[40.0, 10.0], [80.0, 10.0], [80.0, 50.0], [40.0, 50.0]]])
            document["holds"][1]["outline_source"] = "region"
            document["holds"][2].update(outline_source="center", center_radius=12.0,
                                        center_radius_source="agent_review")

        self.update_json(self.holds_path, geometries)

        def reviewed(document):
            document["events"][0].update(contact_source="agent_review", hold_source="grip_edit_add",
                                         geometry_type="pixels", supplement_candidate_id="climb:lh:0-3:missing_hold")
            document["events"][1].update(contact_source="agent_review", geometry_type="region",
                                         supplement_candidate_id="climb:rh:4-7:missing_hold")
            document["events"][2].update(geometry_type="center", center_radius=12.0,
                                         center_radius_source="agent_review")
            document["identity"]["holds_sha256"] = hashlib.sha256(self.holds_path.read_bytes()).hexdigest()

        self.update_json(self.reveal_path, reviewed)
        card = json.loads(self.run_cli().stdout)
        badges = json.loads(self.run_cli(command="progress-badges").stdout)
        reveal = json.loads(self.reveal_path.read_text(encoding="utf-8"))
        fields = lambda event: {key: event[key] for key in (
            "order", "hold_id", "phase_id", "contact_source", "hold_source", "geometry_type")}

        self.assertEqual([fields(event) for event in card["events"]],
                         [fields(event) for event in reveal["events"]])
        self.assertEqual([fields(event) for event in badges["events"]],
                         [fields(event) for event in reveal["events"]])
        self.assertEqual([event["geometry_type"] for event in card["events"]], ["pixels", "region", "center"])
        image = read_png(card["card"]["path"])
        self.assertGreater(int(image[120, 240, 2]), 240, "pixels 档整点保色")
        region_inside = image[820:920, 920:1030].astype(int)
        self.assertLessEqual(int(region_inside.max(axis=2).max() - region_inside.min(axis=2).min()), 2,
                             "region 档不整框保色")

    def test_center_event_cannot_drift_away_from_the_confirmed_hold_center(self):
        self.update_json(self.holds_path, lambda document: document["holds"][2].update(
            outline_source="center", center_radius=12.0, center_radius_source="agent_review"))

        def drift(document):
            document["events"][2].update(geometry_type="center", center_radius=12.0,
                                         center_radius_source="agent_review")
            document["events"][2]["x"] += 8.0
            document["identity"]["holds_sha256"] = hashlib.sha256(self.holds_path.read_bytes()).hexdigest()

        self.update_json(self.reveal_path, drift)
        self.assert_rejected(self.run_cli(), "不得用腕踝位置替代确认中心")
        self.assert_rejected(self.run_cli(command="progress-badges"), "不得用腕踝位置替代确认中心")

    def test_unknown_or_incomplete_center_geometry_is_rejected(self):
        for case in ("missing_center", "missing_radius", "unknown_geometry"):
            with self.subTest(case=case):
                write_json(self.holds_path, self.holds_document())
                write_json(self.reveal_path, self.reveal_document())
                if case == "missing_center":
                    self.update_json(self.holds_path, lambda document: document["holds"][2].update(
                        outline_source="center", center_radius=12.0, center_radius_source="agent_review"))
                    self.update_json(self.holds_path, lambda document: document["holds"][2].pop("x"))
                    self.update_json(self.reveal_path, lambda document: document["events"][2].update(
                        geometry_type="center", center_radius=12.0, center_radius_source="agent_review"))
                    message = "holds 不符合"
                elif case == "missing_radius":
                    self.update_json(self.reveal_path,
                                     lambda document: document["events"][0].update(geometry_type="center"))
                    message = "reveal 不符合"
                else:
                    self.update_json(self.reveal_path,
                                     lambda document: document["events"][0].update(geometry_type="polygon"))
                    message = "reveal 不符合"
                self.assert_rejected(self.run_cli(), message)
                self.assert_rejected(self.run_cli(command="progress-badges"), message)

    def test_still_contract_fixtures(self):
        fixtures = SKILL / "tests" / "fixtures"
        for name in ("route_card", "progress_badges"):
            with self.subTest(name=name):
                schema_name = name + ".schema.json"
                self.validate(json.loads((fixtures / (name + ".valid.json")).read_text(encoding="utf-8")),
                              schema_name)
                with self.assertRaises(jsonschema.ValidationError):
                    self.validate(json.loads((fixtures / (name + ".invalid.json")).read_text(encoding="utf-8")),
                                  schema_name)


if __name__ == "__main__":
    unittest.main()
