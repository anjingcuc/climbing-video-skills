"""contacts: holds + biomechanics -> per-limb contact tri-state per frame.

The seam is `grip_contacts.main` (what `run.py contacts` calls). Every input is
hand-made (support.py): a 400x600 frame, torso 100 px, 10 fps, four holds:
A [100,100,120,120] id 1, B [200,300,220,320] id 2, a 2x2 sliver id 3 that is
too small to be a contact target, and a low hold [190,550,210,570] id 4.
Enter radii: 18 px for a hand, 27 px for a foot. The lowest hold ends at y = 570
(the mat starts there); a frame may also say the climber is not climbing.
Unknown is never off: a missing pose, a missing joint or a wall without usable
holds is reported as unknown, and nothing later may turn it into flight.
"""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from support import B_FPS, B_HEIGHT, B_TORSO, B_WIDTH, FIXTURES, HOLD_A, HOLD_B, HOLD_TINY, IDENTITY, SKILL, \
    biomech, holds_doc, motion_doc, shift_x, write_ledger, write_motion  # noqa: F401  (some names document the arithmetic)

try:
    import jsonschema
except ImportError:  # pragma: no cover - the base interpreter has it
    jsonschema = None

import grip_common  # noqa: E402  (support put scripts/ on sys.path)
import grip_contacts  # noqa: E402


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = grip_contacts.main([str(a) for a in argv])
    return code, out.getvalue() + err.getvalue()


def ev(status, reason, hold_id=None, nearest=None, edge=None):
    return {"status": status, "reason": reason, "hold_id": hold_id,
            "nearest_hold_id": nearest, "edge_d": edge}


UNKNOWN = ev("unknown", "keypoint")
FAR = (20, 20, 0.0)              # 113 px from hold A: off every hold


class Contacts(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def write(self, name, doc):
        (self.tmp / name).write_text(json.dumps(doc), encoding="utf-8")
        return self.tmp / name

    def compute(self, spec, holds=None, *flags):
        """(meta, frames) of the written product for a hand-made clip."""
        out = self.tmp / "contacts.jsonl"
        bio = biomech(spec)
        ledger = write_ledger(self.tmp, bio)
        code, text = run([self.write("holds.json", holds or holds_doc()),
                          self.write("biomech.json", bio), "-o", out, "--ledger", ledger, *flags])
        self.assertEqual(code, 0, text)
        lines = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
        return lines[0], lines[1:]

    def test_a_still_limb_on_a_hold_is_on_and_a_far_one_is_off(self):
        _, f = self.compute([
            None,                                                             # no pose
            {"lh": (110, 110, 0.0), "rh": (300, 110, 0.0), "lf": (210, 310, 0.1), "rf": None},
        ])
        self.assertEqual(f[0]["pose"], False)
        self.assertEqual(f[0]["lh"], ev("unknown", "no_pose"))
        self.assertEqual(f[0]["rf"]["reason"], "no_pose")
        self.assertEqual(f[1]["lh"], ev("on", "grip", 1, 1, 0.0))
        self.assertEqual(f[1]["lf"], ev("on", "grip", 2, 2, 0.0))
        self.assertEqual(f[1]["rh"], ev("off", "away", None, 1, 180.0))      # 180 px right of A
        self.assertEqual(f[1]["rf"], UNKNOWN)                                # joint not localised

    def test_contact_reaches_to_the_enter_radius_of_the_limb(self):
        _, f = self.compute([
            {"lh": (138, 110, 0.0)},      # 18 px outside A: a hand's radius
            {"lh": (138.5, 110, 0.0)},    # just beyond it
            {"lf": (247, 310, 0.0)},      # 27 px outside B: a foot's radius
            {"lf": (248, 310, 0.0)},
            {"lh": (110, 100.5, 0.0)},    # anywhere inside the box counts as 0
        ])
        self.assertEqual([x["lh"]["status"] for x in f[:2]], ["on", "off"])
        self.assertEqual(f[0]["lh"]["edge_d"], 18.0)
        self.assertEqual(f[1]["lh"], ev("off", "away", None, 1, 18.5))
        self.assertEqual([x["lf"]["status"] for x in f[2:4]], ["on", "off"])
        self.assertEqual((f[4]["lh"]["status"], f[4]["lh"]["edge_d"], f[4]["lh"]["hold_id"]), ("on", 0.0, 1))

    def test_a_tiny_detection_is_never_a_contact_target(self):
        _, f = self.compute([{"rh": (301, 101, 0.0)}])                       # right on the 2x2 sliver
        self.assertEqual(f[0]["rh"], ev("off", "away", None, 1, 181.0))

    def test_a_limb_moving_too_fast_is_passing_through_not_holding(self):
        _, f = self.compute([
            {"lh": (110, 110, 2.5)},
            {"lh": (110, 110, 2.5, True)},                                   # a latched-stationary tip outranks speed
            {"lf": (210, 310, 3.0)},
        ])
        self.assertEqual(f[0]["lh"], ev("off", "pass_through", None, 1, 0.0))
        self.assertEqual(f[1]["lh"]["status"], "on")
        self.assertEqual(f[2]["lf"]["reason"], "pass_through")

    def test_a_latched_tip_hanging_under_a_hold_is_on_it(self):
        """A hand hangs from a hold with its palm on it and its wrist 0.2-0.28
        torso lengths below the box; only a tip that stayed put may reach that far.
        Beyond the latched reach the tip stays off (a gap is bridged only within
        the moving radius, so no off frame beyond it can become a contact)."""
        _, f = self.compute([
            {"lh": (110, 145, 0.0, True)},       # 25 px (0.25 torso) below A, latched: on
            {"lh": (110, 145, 0.0)},             # the same spot, not latched: out of reach of a moving tip
            {"lh": (110, 155, 0.0, True)},       # 35 px (0.35 torso): beyond even a latched tip
            {"lf": (210, 349, 0.0, True)},       # a foot: 29 px is beyond its 27 px reach, but latched
            {"lf": (210, 353, 0.0, True)},       # 43 px (0.43 torso): beyond latched reach, stays off
        ])
        self.assertEqual(f[0]["lh"], ev("on", "grip", 1, 1, 25.0))
        self.assertEqual(f[1]["lh"], ev("off", "away", None, 1, 25.0))
        self.assertEqual(f[2]["lh"], ev("off", "away", None, 1, 35.0))
        self.assertEqual(f[3]["lf"], ev("on", "grip", 2, 2, 29.0))
        self.assertEqual(f[4]["lf"], ev("off", "away", None, 2, 33.0))

    def test_a_foot_sweeping_over_a_hold_is_off_a_hand_briefly_touching_is_on(self):
        sweep = [{"lf": (210, 310, s), "lh": (110, 110, s)} for s in (1.2, 1.3, 1.2)] + \
                [{"lf": FAR, "lh": FAR}]
        _, f = self.compute(sweep)
        self.assertEqual([x["lf"]["status"] for x in f], ["off", "off", "off", "off"])
        self.assertEqual({x["lf"]["reason"] for x in f[:3]}, {"pass_through"})
        self.assertEqual({x["lf"]["hold_id"] for x in f[:3]}, {None})        # a sweep names no hold
        self.assertEqual([x["lh"]["status"] for x in f], ["on", "on", "on", "off"])   # feet only

    def test_a_longer_fast_touch_is_kept(self):
        _, f = self.compute([{"lf": (210, 310, 1.2)}] * 4 + [{"lf": FAR}])
        self.assertEqual([x["lf"]["status"] for x in f], ["on", "on", "on", "on", "off"])

    def test_regaining_the_same_hold_fast_is_not_a_pass_through(self):
        clip = [{"lf": (210, 310, 0.0)}] * 3 + [{"lf": (210, 310, 1.4)}] * 2 + [{"lf": (210, 310, 0.0)}] * 3
        _, f = self.compute(clip)
        self.assertEqual({x["lf"]["status"] for x in f}, {"on"})

    def test_short_gaps_inside_a_contact_are_bridged(self):
        clip = [{"lh": (110, 110, 0.0)}] * 3 + [{"lh": (150, 110, 0.0)}] * 2 + [{"lh": (110, 110, 0.0)}] * 3
        _, f = self.compute(clip)
        self.assertEqual([x["lh"]["status"] for x in f], ["on"] * 8)
        self.assertEqual({x["lh"]["hold_id"] for x in f}, {1})
        self.assertEqual([x["lh"]["reason"] for x in f],
                         ["grip", "grip", "grip", "bridge", "bridge", "grip", "grip", "grip"])
        self.assertEqual(f[3]["lh"]["edge_d"], 30.0)                         # the honest distance, bridged anyway
        clip = [{"lh": (110, 110, 0.0)}] * 3 + [{"lh": (150, 110, 0.0)}] * 3 + [{"lh": (110, 110, 0.0)}] * 3
        _, f = self.compute(clip)
        self.assertEqual([x["lh"]["status"] for x in f], ["on", "on", "on", "off", "off", "off", "on", "on", "on"])

    def test_unknown_frames_are_never_bridged_into_contact(self):
        _, f = self.compute([{"lh": (110, 110, 0.0)}] * 2 + [{"rh": FAR}] * 2 + [{"lh": (110, 110, 0.0)}] * 2)
        self.assertEqual([x["lh"]["status"] for x in f], ["on", "on", "unknown", "unknown", "on", "on"])

    def test_a_foot_below_every_hold_is_on_the_ground(self):
        """The mat is wherever the lowest hold ends, not at a fixed share of the frame."""
        meta, f = self.compute([
            {"lf": (260, 580, 0.0), "rf": (60, 580, 0.0), "lh": (20, 580, 0.0)},
            {"lf": (200, 500, 0.0)},                                          # above the low hold, out of its reach
            {"lf": (235, 560, 0.0)},                                          # on the mat but within reach of the low hold: the hold wins
            {"lf": (235, 575, 0.0)},                                          # below the low hold, still within reach of it
        ])
        self.assertEqual(f[0]["lf"], ev("on", "ground", "ground", 4, 51.0))
        self.assertEqual(f[0]["rf"]["hold_id"], "ground")
        self.assertEqual(f[0]["lh"], ev("off", "away", None, 4, 170.3))      # a hand has no ground
        self.assertEqual(f[1]["lf"]["reason"], "away")
        self.assertEqual(f[2]["lf"], ev("on", "grip", 4, 4, 25.0))
        self.assertEqual(f[3]["lf"], ev("on", "grip", 4, 4, 25.5))           # 25 px right, 5 px below the box: still in reach
        self.assertEqual(meta["stats"]["ground_frames"], {"lf": 1, "rf": 1})

    def test_while_the_climber_is_on_the_mat_a_foot_off_every_hold_is_on_the_ground(self):
        """Before and after the climb (the pose skill's climbing flag is false) a
        foot that is not on a hold stands, kneels or sits on the mat - never an
        inferred foothold, wherever in the frame the mat is."""
        parked = [({"lf": (50, 200, 0.3), "rh": (50, 200, 0.3)}, False)] * 8
        meta, f = self.compute(parked)
        self.assertEqual({x["lf"]["reason"] for x in f}, {"ground"})
        self.assertEqual({x["rh"]["status"] for x in f}, {"off"})            # hands are never on the ground
        self.assertEqual(meta["anchors"], [])
        meta, f = self.compute([({"lf": (110, 110, 0.0)}, False)])             # a hold still wins over the mat
        self.assertEqual((f[0]["lf"]["reason"], f[0]["lf"]["hold_id"]), ("grip", 1))

    def test_a_planted_foot_off_every_hold_becomes_an_inferred_anchor(self):
        still = [{"lf": (50 + (1 if k % 2 else -1), 200, 0.3)} for k in range(1, 11)]
        meta, f = self.compute([{"lf": (50, 260, 2.0)}, *still])
        self.assertEqual(f[0]["lf"]["status"], "off")                       # arriving is not yet planted
        self.assertEqual({x["lf"]["hold_id"] for x in f[1:]}, {"inf_lf_1"})
        self.assertEqual({x["lf"]["reason"] for x in f[1:]}, {"dwell"})
        self.assertEqual(meta["anchors"], [{"id": "inf_lf_1", "limb": "lf", "t0": 0.1, "t1": 1.0,
                                            "x": 50.0, "y": 200.0, "r": 12.0, "bbox": [38.0, 188.0, 62.0, 212.0],
                                            "n_frames": 10}])
        self.assertEqual(meta["stats"]["dwell_frames"], {"lf": 10, "rf": 0})

    def test_a_drifting_foot_and_a_stationary_hand_get_no_anchor(self):
        _, f = self.compute([{"lf": (50 + 4 * k, 200, 0.3), "rh": (50, 200, 0.1)} for k in range(10)])
        self.assertEqual({x["lf"]["status"] for x in f}, {"off"})
        self.assertEqual({x["rh"]["status"] for x in f}, {"off"})

    def test_two_dwells_of_one_foot_merge_when_close_in_time_and_place(self):
        near = [{"lf": (50, 200, 0.3)}] * 10 + [{"lf": (50, 300, 0.3)}] * 2 + [{"lf": (50, 202, 0.3)}] * 10
        meta, f = self.compute(near)
        self.assertEqual({x["lf"]["hold_id"] for x in f[:10] + f[12:]}, {"inf_lf_0"})
        self.assertEqual([x["lf"]["status"] for x in f[10:12]], ["off", "off"])
        self.assertEqual([(a["t0"], a["t1"], a["n_frames"]) for a in meta["anchors"]], [(0.0, 2.1, 20)])
        far = [{"lf": (50, 200, 0.3)}] * 10 + [{"lf": (50, 300, 0.3)}] * 2 + [{"lf": (50, 400, 0.3)}] * 10
        meta, f = self.compute(far)
        self.assertEqual({x["lf"]["hold_id"] for x in f[12:]}, {"inf_lf_12"})
        self.assertEqual([a["id"] for a in meta["anchors"]], ["inf_lf_0", "inf_lf_12"])

    def test_without_usable_holds_nothing_is_known_while_climbing_but_the_mat_is_still_the_mat(self):
        _, f = self.compute([{"lh": (301, 101, 0.0), "lf": (200, 560, 0.0), "rf": (100, 300, 0.0)}],
                            holds_doc([(HOLD_TINY[0], HOLD_TINY[1], False)]))
        self.assertEqual((f[0]["lh"]["status"], f[0]["lh"]["reason"]), ("unknown", "no_holds"))
        self.assertEqual((f[0]["rf"]["status"], f[0]["rf"]["reason"]), ("unknown", "no_holds"))
        self.assertEqual((f[0]["lf"]["status"], f[0]["lf"]["reason"]), ("unknown", "no_holds"))
        _, f = self.compute([({"lf": (200, 560, 0.0)}, False)], holds_doc([(HOLD_TINY[0], HOLD_TINY[1], False)]))
        self.assertEqual((f[0]["lf"]["status"], f[0]["lf"]["reason"]), ("on", "ground"))

    def test_meta_and_stats_describe_the_clip(self):
        meta, f = self.compute([None, {"lh": (110, 110, 0.0), "lf": (200, 560, 0.0)}, {"rh": FAR}])
        self.assertEqual(meta["kind"], "meta")
        self.assertEqual((meta["width"], meta["height"], meta["fps"], meta["n_frames"], meta["torso_px"]),
                         (400, 600, 10.0, 3, 100.0))
        self.assertEqual(meta["params"]["enter_hand"] * meta["torso_px"], 18.0)
        self.assertEqual(meta["params"]["enter_still"], 0.3)
        self.assertEqual(meta["params"]["dwell_window_s"], 0.5)
        self.assertEqual(meta["stats"]["pose_frames"], 2)
        self.assertEqual(meta["stats"]["limbs"], {"lh": {"on": 1, "off": 0, "unknown": 2},
                                                 "rh": {"on": 0, "off": 1, "unknown": 2},
                                                 "lf": {"on": 1, "off": 0, "unknown": 2},
                                                 "rf": {"on": 0, "off": 0, "unknown": 3}})
        self.assertEqual([x["t"] for x in f], [0.0, 0.1, 0.2])
        self.assertEqual(f[1]["climbing"], True)

    def test_a_pose_ledger_of_another_frame_size_is_an_input_error(self):
        ledger = self.tmp / "pose.jsonl"
        ledger.write_text(json.dumps({"kind": "meta", "width": 1080, "height": 1920, "fps": 10.0,
                                      "n_frames": 1}) + "\n", encoding="utf-8")
        code, text = run([self.write("holds.json", holds_doc()), self.write("biomech.json", biomech([{"lh": FAR}])),
                          "-o", self.tmp / "c.jsonl", "--ledger", ledger])
        self.assertEqual(code, 2)
        self.assertIn("1080x1920", text)
        self.assertIn("400x600", text)
        self.assertFalse((self.tmp / "c.jsonl").exists())

    def test_written_product_passes_the_contract_line_by_line(self):
        if jsonschema is None:
            self.skipTest("needs jsonschema (base interpreter)")
        clip = [None, {"lh": (110, 110, 0.0), "lf": (200, 560, 0.0)}] + [{"lf": (50, 200, 0.3)}] * 8
        meta, f = self.compute(clip)
        schema = json.loads((SKILL / "contracts" / "contacts.schema.json").read_text(encoding="utf-8"))
        validator = jsonschema.Draft202012Validator(schema)
        for line in [meta, *f]:
            self.assertEqual([e.message for e in validator.iter_errors(line)], [])
        text = (self.tmp / "contacts.jsonl").read_text(encoding="utf-8")
        self.assertEqual(text.count("\n"), 11)                              # meta + 10 frames, one line each, LF

    def test_the_real_pose_fixture_is_read_as_it_is(self):
        """The pose-tracking contract fixture (1080x1920, 70 frames): its limbs land where they are."""
        source = SKILL.parent / "climbing-pose-tracking" / "tests" / "fixtures" / "biomech.good.json"
        out = self.tmp / "contacts.jsonl"
        bio = json.loads(source.read_text(encoding="utf-8"))
        ledger = write_ledger(self.tmp, bio, 1080, 1920)
        code, text = run([self.write("holds.json", holds_doc([(9, [490, 910, 515, 930])], 1080, 1920)),
                          source, "-o", out, "--ledger", ledger])
        self.assertEqual(code, 0, text)
        lines = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
        self.assertEqual((lines[0]["n_frames"], len(lines) - 1, lines[0]["width"], lines[0]["height"]),
                         (70, 70, 1080, 1920))
        on_nine = [x["i"] for x in lines[1:] if x["lf"]["status"] == "on" and x["lf"]["hold_id"] == 9]
        # The summary's smoothing brings the ankle onto (501.6, 920) three frames before the pose
        # changes (frame 27, tip down to 1.59 torso/s); before that it is a fast pass-through.
        self.assertEqual(on_nine, list(range(27, 70)))
        self.assertEqual([x["lf"]["reason"] for x in lines[1:][24:27]], ["pass_through"] * 3)

    def test_written_product_passes_the_check_gate(self):
        bio = biomech([{"lh": (110, 110, 0.0)}])
        ledger = write_ledger(self.tmp, bio)
        code, text = run([self.write("holds.json", holds_doc()),
                          self.write("biomech.json", bio), "--ledger", ledger,
                          "-o", self.tmp / "contacts.jsonl"])
        self.assertEqual(code, 0, text)
        import grip_validate
        meta, *frames = grip_common.read_jsonl(self.tmp / "contacts.jsonl")
        self.assertEqual(grip_validate.validate_contacts(meta, frames), [])


class Motion(unittest.TestCase):
    """--motion: climbing-hold-map's camera motion moves every tip onto the holds
    frame before it is measured.

    The hand sits 30 px left of A in every frame of the ledger; the tripod was
    nudged 20 px right around frame 15 (30 frames at 10 fps, sampled at 0, 15
    and 29). In the nudged frames the hand is really 10 px left of A's box -
    inside a hand's 18 px reach - so without the motion it reads off throughout,
    with it on while the drift carries it there.
    """
    N = 30
    SPEC = [{"lh": (70, 110, 0.0)}] * N
    DRIFT = [(0, IDENTITY), (15, shift_x(20)), (29, IDENTITY)]

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.out = self.tmp / "contacts.jsonl"

    def write_inputs(self, frames=N):
        spec = (self.SPEC * (frames // self.N + 1))[:frames]
        bio = biomech(spec)
        (self.tmp / "holds.json").write_text(json.dumps(holds_doc()), encoding="utf-8")
        (self.tmp / "biomech.json").write_text(json.dumps(bio), encoding="utf-8")
        return bio

    def run_contacts(self, bio, *flags):
        """(code, text, meta, frames) of the contacts product written for the inputs."""
        if self.out.exists():
            self.out.unlink()
        code, text = run([self.tmp / "holds.json", self.tmp / "biomech.json", "-o", self.out,
                          "--ledger", write_ledger(self.tmp, bio), *flags])
        lines = [json.loads(line) for line in self.out.read_text(encoding="utf-8").splitlines()] if code == 0 else []
        return code, text, (lines[0] if lines else None), (lines[1:] if lines else None)

    def compute(self, samples=None, n_frames=N, frames=N, motion=True, **doc_kwargs):
        """The product of the clip and its motion file: `frames` ledger frames,
        `n_frames` the frame count the motion file declares."""
        bio = self.write_inputs(frames)
        flags = ["--motion", write_motion(self.tmp, motion_doc(samples or self.DRIFT, n_frames, **doc_kwargs))] if motion else []
        return self.run_contacts(bio, *flags)

    def test_tips_are_moved_onto_the_holds_frame_before_measurement(self):
        code, text, meta, f = self.compute()
        self.assertEqual(code, 0, text)
        self.assertEqual(f[0]["lh"], ev("off", "away", None, 1, 30.0))        # reference framing: 30 px left of A
        self.assertEqual(f[15]["lh"], ev("on", "grip", 1, 1, 10.0))           # full drift: 10 px left of A, in reach
        self.assertEqual(f[8]["lh"]["edge_d"], 19.3)                          # 8/15 of the drift, interpolated: x' = 80.67
        self.assertEqual([x["i"] for x in f if x["lh"]["status"] == "on"], list(range(9, 21)))   # on while the drift is >= 12 px
        self.assertEqual(f[29]["lh"]["status"], "off")                         # back to the reference framing
        self.assertEqual(meta["source"]["motion"], str(self.tmp / "motion.jsonl"))
        self.assertEqual(meta["params"]["motion"], {"camera": "micro_shift", "max_shift_px": 20.0, "n_frames": 3})
        self.assertIn("camera micro_shift (20.0 px) compensated on 3 sampled frames", text)
        code, text, meta, f = self.compute(motion=False)                      # the default: nothing moves, nothing is recorded
        self.assertEqual(code, 0, text)
        self.assertEqual({x["lh"]["status"] for x in f}, {"off"})
        self.assertNotIn("motion", meta["source"])
        self.assertNotIn("motion", meta["params"])
        self.assertNotIn("motion", text)

    def test_beyond_the_sampled_frames_the_first_and_last_transform_hold(self):
        code, text, _, f = self.compute(samples=[(5, shift_x(20)), (20, IDENTITY)], n_frames=24, frames=24)
        self.assertEqual(code, 0, text)
        self.assertEqual(f[0]["lh"], ev("on", "grip", 1, 1, 10.0))            # before the first sample: the drift, clamped
        self.assertEqual(f[12]["lh"], ev("off", "away", None, 1, 19.3))      # 7/15 of the way back: x' = 80.67
        self.assertEqual(f[23]["lh"], ev("off", "away", None, 1, 30.0))      # after the last sample: the reference framing

    def test_a_sampled_frame_without_a_transform_is_interpolated_across(self):
        code, text, meta, f = self.compute(samples=[(0, IDENTITY), (15, None), (20, shift_x(20)), (29, IDENTITY)])
        self.assertEqual(code, 0, text)
        self.assertEqual(f[10]["lh"], ev("off", "away", None, 1, 20.0))      # halfway 0 -> 20: x' = 80 (had 15 counted: on)
        self.assertEqual(f[15]["lh"], ev("on", "grip", 1, 1, 15.0))          # the failed sample takes the blend of its neighbours
        self.assertEqual(f[20]["lh"], ev("on", "grip", 1, 1, 10.0))
        self.assertEqual(meta["params"]["motion"]["n_frames"], 3)            # only the usable samples are counted

    def test_a_motion_file_of_another_frame_count_warns_but_still_compensates(self):
        code, text, _, f = self.compute(samples=[(0, IDENTITY), (15, shift_x(20))], n_frames=60)   # the ledger has 30
        self.assertEqual(code, 0, text)
        self.assertIn("warning: the camera motion covers 60 frames, the pose ledger 30", text)
        self.assertEqual(f[15]["lh"]["status"], "on")

    def test_a_motion_file_that_is_not_the_same_picture_is_an_input_error(self):
        cases = [  # (how the records are broken, what the message must say)
            # records: [meta, frame 0, frame 15, frame 29]
            (lambda r: r[0].update(schema="climbing_camera_motion_v2"), "is not a climbing_camera_motion_v1 product"),
            (lambda r: r.__setitem__(slice(0, 2), [r[1], r[0]]), "first record must be the meta record, not kind 'frame'"),
            (lambda r: r.__setitem__(slice(2, 4), [r[3], r[2]]), "must ascend by i, frame 15 follows 29"),
            (lambda r: r[3].update(i=15), "frame 15 follows 15"),
            (lambda r: r[3].update(i=30), "frame 30 is outside 0..29"),
            (lambda r: r[0].update(width=1920, height=1080), "1920x1080 but the holds frame is 400x600"),
            (lambda r: r[0].update(n_frames="30"), "meta n_frames must be a positive integer"),
            (lambda r: r[0]["camera"].pop("kind"), "meta camera must name its kind"),
            (lambda r: r[1].update(ok="yes"), "has ok 'yes', not a boolean"),
            (lambda r: r[2].update(M=[[1, 0], [0, 1]]), "M is not a 2x3 matrix"),
            (lambda r: r[2].update(kind="dense"), "line 3 is not a frame record (kind 'dense')"),
            (lambda r: [f.update(ok=False, M=None) for f in r[1:]], "no sampled frame carries a usable transform"),
            (lambda r: r.clear(), "the motion file is empty"),
        ]
        bio = self.write_inputs()
        for mutate, snippet in cases:
            records = motion_doc(self.DRIFT, self.N)
            mutate(records)
            code, text, _, _ = self.run_contacts(bio, "--motion", write_motion(self.tmp, records))
            self.assertEqual(code, 2, (snippet, text))
            self.assertIn(snippet, text)
            self.assertFalse(self.out.exists(), snippet)

    def test_the_motion_product_passes_the_contract_and_the_gate(self):
        if jsonschema is None:
            self.skipTest("needs jsonschema (base interpreter)")
        code, text, meta, f = self.compute()
        schema = json.loads((SKILL / "contracts" / "contacts.schema.json").read_text(encoding="utf-8"))
        validator = jsonschema.Draft202012Validator(schema)
        for line in [meta, *f]:
            self.assertEqual([e.message for e in validator.iter_errors(line)], [])
        import grip_validate
        self.assertEqual(grip_validate.validate_contacts(meta, f, json.loads((self.tmp / "holds.json").read_text(encoding="utf-8"))), [])


if __name__ == "__main__":
    unittest.main()
