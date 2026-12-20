"""map: fusion of GRIP keyframes, dense matching, clusters, triggers and the two products."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import support
from support import AW, AH, IDENTITY, RED, DARK_RED, BLACK

sys.path.insert(0, str(support.SCRIPTS))
import hold_common as common  # noqa: E402
import hold_dense  # noqa: E402
import hold_map as core  # noqa: E402
import hold_validate  # noqa: E402

# raster rectangles of the synthetic holds: A and B on the reference, C seen on another frame only
A = [(20, 40, 40, 60)]      # 40x40 display px at (40, 80)
B = [(120, 150, 150, 180)]
C = [(60, 200, 80, 220)]
D = [(160, 30, 180, 50)]
FAR = [(100, 260, 110, 270)]  # a small hold low on the wall


def states(folder):
    """Sessions for the three keyframes: the reference, one shifted 20 px right, one shifted 10 px down."""
    ref_holds = [support.grip_hold(0, A, 0, ab=RED["ab"], hue=RED["hue"]),
                 support.grip_hold(1, B, 2, kind="Black"),
                 support.grip_hold(2, C, 1, ab=DARK_RED["ab"], hue=DARK_RED["hue"])]
    ref = support.grip_state("f000000.png", ref_holds, support.with_cluster_lists(ref_holds, [dict(RED), dict(DARK_RED), dict(BLACK)]))
    # on frame 15 the wall sits 20 px (10 raster px) left: A appears at x-10; D is new here
    shifted_a = [(10, 40, 30, 60)]
    k1_holds = [support.grip_hold(0, shifted_a, 0, ab=RED["ab"], hue=RED["hue"]),
                support.grip_hold(1, D, 2, kind="Black")]
    k1 = support.grip_state("f000015.png", k1_holds, support.with_cluster_lists(k1_holds, [dict(RED), dict(DARK_RED), dict(BLACK)]))
    # on frame 30 the wall sits 10 px (5 raster px) lower: B appears at y+5
    shifted_b = [(120, 155, 150, 185)]
    k2_holds = [support.grip_hold(0, shifted_b, 2, kind="Black"),
                support.grip_hold(1, FAR, 0, ab=RED["ab"], hue=RED["hue"])]
    k2 = support.grip_state("f000030.png", k2_holds, support.with_cluster_lists(k2_holds, [dict(RED), dict(DARK_RED), dict(BLACK)]))
    return {"f000000.png": ref, "f000015.png": k1, "f000030.png": k2, "_default": ref}


def motion(folder, with_dense=False):
    frames_dir = Path(folder) / "frames"
    for i in range(0, 210, 15):
        support.write_png(frames_dir / f"f{i:06d}.png", seed=i)
    records = [support.motion_record(0, "reference", IDENTITY, [], frames_dir / "f000000.png"),
               support.motion_record(15, "keyframe", [[1.0, 0.0, 20.0], [0.0, 1.0, 0.0]], [], frames_dir / "f000015.png"),
               support.motion_record(30, "keyframe", [[1.0, 0.0, 0.0], [0.0, 1.0, 10.0]], [], frames_dir / "f000030.png")]
    if with_dense:
        records += [support.motion_record(i, "dense", IDENTITY, [], frames_dir / f"f{i:06d}.png") for i in range(45, 210, 15)]
    support.write_motion(Path(folder) / "motion.jsonl", support.motion_meta(records[0], records), records)
    return records


def build(tmp, with_dense=False, extra_detections=None, **kwargs):
    tmp = Path(tmp)
    grip = support.make_fake_grip(tmp / "fake", states(tmp))
    motion(tmp, with_dense)
    detections = None
    if with_dense:
        frames = []
        for i in range(0, 210, 15):  # 14 dense frames, 11 of them registered
            people = [[100, 380, 200, 460]] if i < 60 else []
            frames.append(support.detection_record(i, [[42, 82, 78, 118], [242, 302, 298, 358]], people))
        if extra_detections:
            frames += extra_detections
        detections = tmp / "detections.jsonl"
        support.write_detections(detections, support.detection_meta(210), frames)
    return hold_dense.build(tmp / "motion.jsonl", tmp / "work", tmp / "holds.json", tmp / "hold_map.json",
                            detections, str(grip), **kwargs)


class FusionTest(unittest.TestCase):
    def observations(self, m=IDENTITY, image="f000000.png"):
        st = states(".")[image]
        return core.observations_from_session({"i": 0, "t": 0.0}, support.grip_summary(st), st, m)

    def test_observations_are_in_display_pixels_and_reference_frame(self):
        obs = self.observations()
        first = next(o for o in obs if o["grip_id"] == 0)
        self.assertAlmostEqual(first["bbox"][0], 40.0, delta=1.0)
        self.assertAlmostEqual(first["bbox"][2], 80.0, delta=1.0)
        self.assertEqual(first["area"], 40 * 40)   # 20x20 raster px at x2 = 40x40 display px²
        shifted = next(o for o in core.observations_from_session({"i": 15, "t": 0.5}, {}, states(".")["f000015.png"], [[1.0, 0.0, 20.0], [0.0, 1.0, 0.0]]) if o["grip_id"] == 0)
        self.assertAlmostEqual(shifted["bbox"][0], 40.0, delta=1.0)   # 20 px on the raster = 40 display px... shifted back by M

    def test_same_hold_by_iou_or_by_centre(self):
        self.assertTrue(core.same_hold([0, 0, 10, 10], [1, 1, 11, 11]))
        self.assertFalse(core.same_hold([0, 0, 10, 10], [30, 30, 40, 40]))
        self.assertTrue(core.same_hold([0, 0, 10, 10], [6, 6, 16, 16]))   # centre 7 px off, same size
        self.assertFalse(core.same_hold([0, 0, 10, 10], [6, 6, 36, 36]))  # 9x the area

    def test_fusion_folds_a_shifted_frame_and_keeps_the_largest_mask(self):
        ref = self.observations()
        k1 = core.observations_from_session({"i": 15, "t": 0.5}, {}, states(".")["f000015.png"], [[1.0, 0.0, 20.0], [0.0, 1.0, 0.0]])
        fused = core.fuse_observations(ref + k1)
        by_center = {round(f["center"][0] / 10) * 10: f for f in fused}
        self.assertEqual(len(fused), 4)  # A (twice), B, C, D
        a = next(f for f in fused if len(f["observations"]) == 2)
        self.assertEqual({o["frame_i"] for o in a["observations"]}, {0, 15})
        self.assertEqual(a["area"], 40 * 40)
        self.assertTrue(a["contours"])

    def test_ids_are_banded_top_to_bottom_and_stable_across_a_rerun(self):
        ref = self.observations()
        fused = core.fuse_observations(ref)
        sized = core.assign_ids(fused, [], support.FW, support.FH)
        order = [(f["id"], round(f["center"][1])) for f in sized]
        self.assertEqual(order, sorted(order, key=lambda t: (t[1], t[0])))   # top first
        existing = [{"id": f["id"], "bbox": f["bbox"], "state": f["state"], "history": [], "observations": []} for f in sized]
        again = core.assign_ids(core.fuse_observations(ref), existing, support.FW, support.FH)
        self.assertEqual([f["id"] for f in again], [f["id"] for f in sized])


class DenseTest(unittest.TestCase):
    def test_match_dense_counts_seen_and_visible_and_returns_unmatched(self):
        ref = core.observations_from_session({"i": 0, "t": 0.0}, {}, states(".")["f000000.png"], IDENTITY)
        fused = core.fuse_observations(ref)
        dense = [support.motion_record(i, "dense", IDENTITY, [], ok=True) for i in (45, 60)]
        dets = [support.detection_record(45, [[42, 82, 78, 118]], people=[[100, 380, 200, 460]]),
                support.detection_record(60, [[42, 82, 78, 118], [300, 300, 320, 320]], people=[])]
        unmatched, n = hold_dense.match_dense(fused, dense, dets, support.FW, support.FH)
        self.assertEqual(n, 2)
        a = next(f for f in fused if abs(f["center"][0] - 60) < 5)
        self.assertEqual(a["seen"], 2)
        self.assertEqual(a["visible"], 2)
        c = next(f for f in fused if abs(f["center"][0] - 140) < 5)   # C sits inside the person box on frame 45
        self.assertEqual(c["visible"], 1)
        self.assertEqual(len(unmatched), 1)

    def test_cluster_boxes_needs_count_and_time_span(self):
        rows = [[10, 10, 20, 20, 0.0], [11, 11, 21, 21, 0.5], [12, 10, 22, 20, 1.0], [100, 100, 110, 110, 0.0], [101, 100, 111, 110, 0.3]]
        kept = hold_dense.cluster_boxes(rows, eps=15.0, min_count=3)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["n"], 3)
        self.assertEqual((kept[0]["first_t"], kept[0]["last_t"]), (0.0, 1.0))

    def test_an_orphan_on_an_unoccluded_keyframe_is_cut_out(self):
        frames = [support.motion_record(0, "reference", IDENTITY, [[280, 280, 360, 360]]),   # covered on the reference
                  support.motion_record(15, "keyframe", IDENTITY, [[280, 280, 360, 360]])]
        self.assertIsNone(hold_dense.unoccluded_frame([300, 300, 340, 340], frames, support.FW, support.FH)[0])
        frames[1]["person_boxes"] = []   # the climber moved away on the keyframe
        frame, local = hold_dense.unoccluded_frame([300, 300, 340, 340], frames, support.FW, support.FH)
        self.assertEqual(frame["i"], 15)
        self.assertAlmostEqual(local[0], 300.0)


class ClusterAndTriggerTest(unittest.TestCase):
    def test_holds_join_the_nearest_cluster_within_tolerance_else_found_one(self):
        clusters = hold_dense.base_clusters({"clusters": [{"id": 0, "name": "红 red", "hue": 25.0, "ab": RED["ab"], "rgb": RED["rgb"]}]},
                                            {"clusters": [{"kind": "Colored", "hue": 25.0, "ab": RED["ab"], "rgb": RED["rgb"]}]})
        near = core.new_fused({"frame_i": 15, "frame_t": 0.5, "grip_id": 0, "area": 10.0, "bbox": [0, 0, 1, 1], "center": [0, 0],
                               "contours": [], "ab": DARK_RED["ab"], "hue": 20.0, "kind": "Colored", "excluded": False, "source": "grip",
                               "cluster": dict(DARK_RED)})
        black = core.new_fused(dict(near["observations"][0], kind="Black", cluster=dict(BLACK)))
        far = core.new_fused(dict(near["observations"][0], cluster=dict(RED, id=5, name="蓝 blue", ab=[-20.0, -10.0])))
        fused = [near, black, far]
        out = hold_dense.build_clusters(fused, clusters, 0)
        self.assertEqual(near["cluster"], 0)                 # dE 4.5: joins red
        self.assertEqual(black["cluster"], 1)                 # no black cluster in the base: founds one
        self.assertEqual(far["cluster"], 2)                   # too far from red: founds another
        self.assertEqual([c["id"] for c in out], [0, 1, 2])
        self.assertEqual(out[2]["name"], "蓝 blue")

    def test_split_suspects_are_close_colours_or_the_same_name(self):
        clusters = hold_dense.base_clusters({"clusters": [{"id": 0, "name": "红 red ①", "hue": 25.0, "ab": RED["ab"], "rgb": RED["rgb"]},
                                                          {"id": 1, "name": "红 red ②", "hue": 20.0, "ab": [70.0, 40.0], "rgb": RED["rgb"]}]},
                                            {"clusters": [{"kind": "Colored"}, {"kind": "Colored"}]})
        clusters[0]["n_holds"] = clusters[1]["n_holds"] = 1
        triggers = hold_dense.find_triggers([], clusters, {"gaps": []}, [], False)
        self.assertEqual([t["kind"] for t in triggers], ["low_density", "cluster_split_suspect"])
        self.assertEqual(triggers[1]["cluster_ids"], [0, 1])


class BuildTest(unittest.TestCase):
    def test_build_without_dense_detections(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            map_doc, holds_doc = build(tmp)
            self.assertEqual(map_doc["schema"], common.HOLD_MAP_SCHEMA)
            self.assertEqual(holds_doc["schema"], common.HOLDS_SCHEMA)
            self.assertEqual(len(map_doc["holds"]), 5)  # A, B, C, D, FAR
            self.assertEqual(len(holds_doc["holds"]), 5)
            self.assertEqual(holds_doc["source"]["size"]["analysis"], [AW, AH])
            self.assertEqual(map_doc["camera"]["kind"], "static")
            self.assertEqual(hold_validate.check_map(map_doc), [])
            self.assertEqual(hold_validate.check_holds(holds_doc), [])
            # the black hold B seen on frame 30 (shifted) fused with the reference's B
            b = next(h for h in map_doc["holds"] if h["kind"] == "Black" and 230 < h["bbox"][0] < 250)
            self.assertEqual(len(b["observations"]), 2)
            self.assertIn("seen_once", {t["kind"] for t in map_doc["triggers"]})
            self.assertIn("cluster_split_suspect", {t["kind"] for t in map_doc["triggers"]})
            # a rerun keeps the ids, and a review change survives it
            first = {h["id"]: h["bbox"] for h in map_doc["holds"]}
            map_doc["holds"][0]["state"] = "removed"
            common.write_json(Path(tmp) / "hold_map.json", map_doc)
            again, _ = build(tmp)
            self.assertEqual({h["id"]: h["bbox"] for h in again["holds"]}, first)
            self.assertEqual(again["holds"][0]["state"], "removed")

    def test_build_with_dense_detections_resolves_an_orphan_and_demotes_a_ghost(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            # a ghost: a hold only on the reference frame, never detected, visible throughout (C)
            # an orphan: detected on every dense frame at (300, 300), unknown to GRIP
            extra = [support.detection_record(i, [[300, 300, 340, 340]]) for i in range(0, 210, 15)]
            map_doc, holds_doc = build(tmp, with_dense=True, extra_detections=extra)
            ghost = next(h for h in map_doc["holds"] if abs(h["x"] - 140) < 5 and abs(h["y"] - 420) < 5)
            self.assertEqual(ghost["state"], "removed")                 # C: one observation, visible, never seen
            self.assertTrue(any(o["source"] == "grip_add" for h in map_doc["holds"] for o in h["observations"]))
            self.assertTrue(any(o["resolved"] for o in map_doc["orphans"]))
            self.assertNotIn("dense_hold", {t["kind"] for t in map_doc["triggers"]})
            self.assertEqual(hold_validate.check_map(map_doc), [])
            self.assertEqual(hold_validate.check_holds(holds_doc), [])

    def test_an_orphan_grip_cuts_no_mask_for_becomes_a_dense_hold(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            # the detector keeps seeing a box where GRIP only cut a fragment (C): the fragment is
            # promoted to the detector's box, with the colour read off the reference frame
            extra = [support.detection_record(i, [[130, 405, 150, 425]]) for i in range(0, 210, 15)]   # inside C: IoU 0.25
            map_doc, holds_doc = build(tmp, with_dense=True, extra_detections=extra)
            promoted = next(h for h in map_doc["holds"] if abs(h["x"] - 140) < 5 and abs(h["y"] - 415) < 5)
            self.assertEqual(promoted["state"], "kept")
            self.assertEqual(promoted["observations"][0]["source"], "dense")
            self.assertIsNone(promoted["observations"][0]["grip_id"])
            self.assertEqual(promoted["outline_source"], "bbox")
            self.assertIn("restore", {h["action"] for h in promoted["history"]})
            self.assertIn("dense_hold", {t["kind"] for t in map_doc["triggers"]})
            self.assertTrue(all(o["resolved"] for o in map_doc["orphans"]))
            self.assertEqual(hold_validate.check_map(map_doc), [])
            self.assertEqual(hold_validate.check_holds(holds_doc), [])


if __name__ == "__main__":
    unittest.main()
