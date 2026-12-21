"""Contract fixtures for the grip-contact products: a good sample passes its
schema, a bad one is rejected, and the schema keeps the promises the prose makes.

    python -B -m unittest discover -s skills/capabilities/climbing-grip-contact/tests
"""
from __future__ import annotations

import copy
import json
import unittest

from support import FIXTURES, SKILL  # noqa: F401  (path setup)

try:
    import jsonschema
except ImportError:  # pragma: no cover - the base interpreter has it
    jsonschema = None

import grip_common  # noqa: E402
import grip_validate  # noqa: E402


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def fixture_lines(name):
    text = (FIXTURES / name).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def schema(name):
    return json.loads((SKILL / "contracts" / name).read_text(encoding="utf-8"))


@unittest.skipUnless(jsonschema, "needs jsonschema (base interpreter)")
class HoldsContract(unittest.TestCase):
    def errors(self, doc):
        return [e.message for e in jsonschema.Draft202012Validator(schema("holds.schema.json")).iter_errors(doc)]

    def test_good_sample_passes(self):
        self.assertEqual(self.errors(fixture("holds.valid.json")), [])

    def test_bad_sample_is_rejected(self):
        self.assertTrue(self.errors(fixture("holds.invalid.json")))

    def test_outline_source_matches_the_outlines(self):
        doc = fixture("holds.valid.json")
        doc["holds"][0]["contours"] = []                       # "pixels" promises at least one polygon
        self.assertTrue(self.errors(doc))
        doc = fixture("holds.valid.json")
        doc["holds"][1]["contours"] = doc["holds"][0]["contours"]   # "bbox" promises none
        self.assertTrue(self.errors(doc))

    def test_unknown_fields_and_open_polygons_are_rejected(self):
        doc = fixture("holds.valid.json")
        doc["holds"][0]["route"] = True
        self.assertTrue(self.errors(doc))
        doc = fixture("holds.valid.json")
        doc["holds"][0]["contours"] = [[[1.0, 2.0], [3.0, 4.0]]]   # two points are not an outline
        self.assertTrue(self.errors(doc))
        doc = fixture("holds.valid.json")
        doc["source"]["params"]["max_dim"] = 1600                 # still a valid number: the gate, not the schema, catches it
        self.assertEqual(self.errors(doc), [])

    def test_id_and_area_are_what_they_say(self):
        doc = fixture("holds.valid.json")
        doc["holds"][0]["id"] = "2"
        self.assertTrue(self.errors(doc))
        doc = fixture("holds.valid.json")
        doc["holds"][0]["area"] = 0
        self.assertTrue(self.errors(doc))


@unittest.skipUnless(jsonschema, "needs jsonschema (base interpreter)")
class ContactsContract(unittest.TestCase):
    def setUp(self):
        self.lines = fixture_lines("contacts.valid.jsonl")
        self.validator = jsonschema.Draft202012Validator(schema("contacts.schema.json"))

    def errors(self, line):
        return [e.message for e in self.validator.iter_errors(line)]

    def changed(self, index, mutate):
        lines = copy.deepcopy(self.lines)
        mutate(lines[index])
        return self.errors(lines[index])

    def test_good_sample_passes_line_by_line(self):
        self.assertEqual([self.errors(line) for line in self.lines], [[], [], [], []])

    def test_bad_sample_is_rejected(self):
        lines = fixture_lines("contacts.invalid.jsonl")
        self.assertEqual(self.errors(lines[0]), [])                      # the meta line itself is fine
        self.assertTrue(self.errors(lines[1]))

    def test_unknown_is_never_off_and_on_needs_a_hold(self):
        self.assertTrue(self.changed(2, lambda f: f["rh"].update(status="off", reason="no_pose")))   # frame 1: no pose is not flight
        self.assertTrue(self.changed(2, lambda f: f["lh"].update(hold_id=None)))                    # on, on nothing
        self.assertTrue(self.changed(2, lambda f: f["lf"].update(reason="grip")))                   # ground under a grip label
        self.assertEqual(self.changed(3, lambda f: f["lf"].update(hold_id="inf_rf_9")), [])      # frame 2: the schema cannot see which limb; the gate can
        meta, *frames = copy.deepcopy(self.lines)
        frames[2]["lf"]["hold_id"] = "inf_rf_9"
        meta["anchors"].append({"id": "inf_rf_9", "limb": "rf", "t0": 0.0, "t1": 0.5, "x": 1.0, "y": 1.0,
                                "r": 1.0, "bbox": [0.0, 0.0, 2.0, 2.0], "n_frames": 1})
        self.assertTrue(any("belongs to rf" in err for err in grip_validate.validate_contacts(meta, frames)))
        self.assertEqual(self.changed(3, lambda f: f["rh"].update(reason="pass_through")), [])      # an honest relabel

    def test_without_a_pose_nothing_is_claimed(self):
        self.assertTrue(self.changed(1, lambda f: f["lf"].update(status="on", reason="ground", hold_id="ground")))
        self.assertTrue(self.changed(1, lambda f: f.update(climbing=True)))
        self.assertTrue(self.changed(1, lambda f: f["lh"].update(reason="keypoint")))              # one reason for the whole frame

    def test_every_threshold_is_recorded(self):
        self.assertTrue(self.changed(0, lambda m: m["params"].pop("dwell_range")))
        self.assertTrue(self.changed(0, lambda m: m["stats"]["limbs"].pop("rf")))
        self.assertTrue(self.changed(0, lambda m: m.update(reviewed=[])))                          # no field nobody defined

    def test_review_and_human_reasons_keep_the_tri_state_invariants(self):
        self.assertEqual(self.changed(2, lambda f: f["lh"].update(reason="human_label")), [])
        self.assertEqual(self.changed(2, lambda f: f["lh"].update(reason="bridge")), [])
        self.assertEqual(self.changed(3, lambda f: f["lh"].update(reason="human_label")), [])
        self.assertEqual(self.changed(3, lambda f: f["rf"].update(reason="human_label")), [])
        for reason in ("contour_gap", "ambiguous_motion"):
            self.assertEqual(self.changed(3, lambda f: f["lf"].update(
                status="unknown", reason=reason, hold_id=None, nearest_hold_id=None, edge_d=None)), [])

    def test_motion_fields_round_trip(self):
        """meta.source.motion and meta.params.motion are optional, may say null, and are checked when present."""
        self.assertEqual(self.changed(0, lambda m: m["source"].pop("motion")), [])          # left out: still a product
        self.assertEqual(self.changed(0, lambda m: m["params"].pop("motion")), [])
        self.assertEqual(self.changed(0, lambda m: m["source"].update(motion=None)), [])     # null says it outright
        self.assertEqual(self.changed(0, lambda m: m["params"].update(motion=None)), [])
        self.assertTrue(self.changed(0, lambda m: m["source"].update(motion="")))            # an empty path
        self.assertTrue(self.changed(0, lambda m: m["params"]["motion"].update(camera="pan")))
        self.assertTrue(self.changed(0, lambda m: m["params"]["motion"].update(n_frames=0)))
        self.assertTrue(self.changed(0, lambda m: m["params"]["motion"].pop("max_shift_px")))
        self.assertTrue(self.changed(0, lambda m: m["params"]["motion"].update(zoom_range=[1.0, 1.0])))   # nobody defined it

    def test_good_sample_passes_the_gate(self):
        meta, *frames = self.lines
        self.assertEqual(grip_validate.validate_contacts(meta, frames), [])
        frames[2]["lh"] = {"status": "on", "reason": "ground", "hold_id": "ground",
                           "nearest_hold_id": 96, "edge_d": 10.0}                                   # a hand has no ground: the gate's job
        self.assertTrue(any("lh has no ground" in err for err in grip_validate.validate_contacts(meta, frames)))


@unittest.skipUnless(jsonschema, "needs jsonschema (base interpreter)")
class LabelsContract(unittest.TestCase):
    def setUp(self):
        self.validator = jsonschema.Draft202012Validator(schema("labels.schema.json"))

    def errors(self, doc):
        return [e.message for e in self.validator.iter_errors(doc)]

    def test_good_sample_passes(self):
        self.assertEqual(self.errors(fixture("labels.valid.json")), [])

    def test_on_without_a_hold_is_rejected(self):
        self.assertTrue(self.errors(fixture("labels.invalid.json")))


@unittest.skipUnless(jsonschema, "needs jsonschema (base interpreter)")
class RevealContract(unittest.TestCase):
    def setUp(self):
        self.validator = jsonschema.Draft202012Validator(schema("reveal.schema.json"))

    def errors(self, doc):
        return [e.message for e in self.validator.iter_errors(doc)]

    def changed(self, mutate):
        doc = fixture("reveal.valid.json")
        mutate(doc)
        return self.errors(doc)

    def test_good_sample_passes(self):
        self.assertEqual(self.errors(fixture("reveal.valid.json")), [])
        self.assertEqual(grip_validate.validate_reveal(fixture("reveal.valid.json")), [])

    def test_bad_sample_is_rejected(self):
        messages = " ".join(self.errors(fixture("reveal.invalid.json")))
        self.assertIn("'黑' is not of type 'null'", messages)               # by all carries no colour word
        self.assertEqual(messages.count("has non-unique elements"), 2)      # a repeated id, a limb listed twice

    def test_the_selection_record_tells_how_the_line_was_chosen(self):
        self.assertTrue(self.changed(lambda d: d["selection"].update(by="cluster", value=2)))          # cluster ids come as a list
        self.assertTrue(self.changed(lambda d: d["selection"].update(by="session", value=[2])))
        self.assertTrue(self.changed(lambda d: d["selection"].update(by="all", value="黑")))
        self.assertEqual(self.changed(lambda d: d["selection"].update(by="cluster", value=[2, 7])), [])
        self.assertTrue(self.changed(lambda d: d["clusters"].clear()))                                     # no candidates is not a reveal
        self.assertTrue(self.changed(lambda d: d["events"][0]["limbs"].clear()))

    def test_events_out_of_time_order_are_the_gates_to_catch(self):
        doc = fixture("reveal.valid.json")
        doc["events"].reverse()                                           # still one event per hold; the times now run backwards
        self.assertEqual(self.errors(doc), [])
        self.assertTrue(any("order of first contact" in err or "has order" in err
                            for err in grip_validate.validate_reveal(doc)))


    def test_the_window_is_optional_and_well_formed(self):
        self.assertEqual(fixture("reveal.valid.json")["params"], {"min_frames": 4, "window": None})   # whole clip: null
        self.assertEqual(self.changed(lambda d: d["params"].update(window=[3.0, 10.0])), [])
        self.assertEqual(self.changed(lambda d: d["params"].pop("window")), [])                       # a producer may leave it out
        for bad in ("3-10", [3.0], [3.0, 10.0, 12.0], [-1.0, 10.0], [3.0, "10"], 3.0):
            self.assertTrue(self.changed(lambda d: d["params"].update(window=bad)), bad)
        doc = fixture("reveal.valid.json")
        doc["params"]["window"] = [10.0, 3.0]                                           # the schema cannot order the bounds; the gate can
        self.assertEqual(self.errors(doc), [])
        self.assertEqual(grip_validate.validate_reveal(doc),
                         ["reveal: window [10.0, 3.0] must be [t0, t1] with t0 < t1"])


@unittest.skipUnless(jsonschema, "needs jsonschema (base interpreter)")
class PhasesContract(unittest.TestCase):
    def errors(self, doc):
        validator = jsonschema.Draft202012Validator(schema("phases.schema.json"))
        return [error.message for error in validator.iter_errors(doc)]

    def test_reviewed_phase_product_fixtures(self):
        self.assertEqual(self.errors(fixture("phases.valid.json")), [])
        self.assertTrue(self.errors(fixture("phases.invalid.json")))

    def test_reference_pass_fixtures_require_a_complete_approved_review(self):
        self.assertEqual(self.errors(fixture("phases_reference.valid.json")), [])
        self.assertTrue(self.errors(fixture("phases_reference.invalid.json")))


@unittest.skipUnless(jsonschema, "needs jsonschema (base interpreter)")
class PhaseEvidenceContract(unittest.TestCase):
    def test_phase_evidence_fixtures(self):
        validator = jsonschema.Draft202012Validator(schema("phase_evidence.schema.json"))
        self.assertEqual(list(validator.iter_errors(fixture("phase_evidence.valid.json"))), [])
        self.assertTrue(list(validator.iter_errors(fixture("phase_evidence.invalid.json"))))


@unittest.skipUnless(jsonschema, "needs jsonschema (base interpreter)")
class RevealV2Contract(unittest.TestCase):
    def errors(self, doc):
        validator = jsonschema.Draft202012Validator(schema("reveal.schema.json"))
        return [error.message for error in validator.iter_errors(doc)]

    def test_v2_fixture_mirrors_its_reviewed_phase_and_s03_first_contact(self):
        doc = fixture("reveal_v2.valid.json")
        self.assertEqual(self.errors(doc), [])
        self.assertEqual(doc["events"][0]["t"], 6.133)
        self.assertEqual(grip_validate.validate_reveal(doc, phases_doc=fixture("phases.valid.json")), [])

    def test_v2_without_identity_and_phase_scope_is_rejected(self):
        self.assertTrue(self.errors(fixture("reveal_v2.invalid.json")))

    def test_v2_reference_snapshot_mirrors_the_selected_phase(self):
        phases = fixture("phases_reference.valid.json")
        doc = fixture("reveal_v2.valid.json")
        doc["phase_scope"] = {"interval_ids": ["climb_002"], "intervals": [phases["intervals"][1]]}
        for event in doc["events"]:
            event["phase_id"] = "climb_002"
        doc["reference"] = phases["reference"]
        self.assertEqual(self.errors(doc), [])
        self.assertEqual(grip_validate.validate_reveal(doc, phases_doc=phases), [])
        doc["reference"] = dict(doc["reference"], interval_id="climb_001")
        self.assertTrue(any("reference snapshot" in error
                            for error in grip_validate.validate_reveal(doc, phases_doc=phases)))

    def test_v2_requires_confirmation_candidate_and_filter_audits(self):
        for field in ("confirmed_t", "confirmation"):
            doc = fixture("reveal_v2.valid.json")
            doc["events"][0].pop(field)
            self.assertTrue(self.errors(doc), field)
        doc = fixture("reveal_v2.valid.json")
        doc.pop("contact_review_candidates")
        self.assertTrue(self.errors(doc))
        doc = fixture("reveal_v2.valid.json")
        doc.pop("filter_audit")
        self.assertTrue(self.errors(doc))


@unittest.skipUnless(jsonschema, "needs jsonschema (base interpreter)")
class ContactReviewsContract(unittest.TestCase):
    def errors(self, doc):
        validator = jsonschema.Draft202012Validator(schema("contact-reviews.schema.json"))
        return [error.message for error in validator.iter_errors(doc)]

    def test_agent_review_fixtures_are_not_human_truth(self):
        self.assertEqual(self.errors(fixture("contact_reviews.valid.json")), [])
        self.assertTrue(self.errors(fixture("contact_reviews.invalid.json")))


@unittest.skipUnless(jsonschema, "needs jsonschema (base interpreter)")
class SupplementContracts(unittest.TestCase):
    def test_candidate_review_and_apply_fixtures(self):
        for name in ("supplement-candidates", "supplement-reviews", "supplement-apply"):
            with self.subTest(name=name):
                validator = jsonschema.Draft202012Validator(schema(name + ".schema.json"))
                fixture_stem = name.replace("-", "_")
                self.assertEqual(list(validator.iter_errors(fixture(fixture_stem + ".valid.json"))), [])
                self.assertTrue(list(validator.iter_errors(fixture(fixture_stem + ".invalid.json"))))


if __name__ == "__main__":
    unittest.main()
