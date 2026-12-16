import copy
import json
import unittest
from pathlib import Path

import jsonschema

SKILL = Path(__file__).resolve().parents[1]
CAPS = SKILL.parent
FIXTURES = SKILL / "tests" / "fixtures"


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def validate_json(instance, schema_path):
    jsonschema.Draft202012Validator(load_json(schema_path)).validate(instance)


class DesignTokenTests(unittest.TestCase):
    def test_tokens_are_machine_readable_and_default_tiles_clear_source_bar(self):
        tokens = load_json(SKILL / "assets" / "tokens.json")
        self.assertEqual(tokens["schema"], "climbing_design_tokens_v1")
        self.assertEqual(tokens["tiles"], "top-right")
        self.assertEqual(tokens["typography"]["primary"], 30)
        self.assertEqual(tokens["typography"]["secondary"], 24)
        tiles = tokens["layout"]["tiles"]["top_right"]
        bar = tokens["layout"]["principle_bar"]
        overlap_w = min(tiles["right"], bar["right"]) - max(tiles["left"], bar["left"])
        overlap_h = min(tiles["bottom"], bar["bottom"]) - max(tiles["top"], bar["top"])
        self.assertTrue(overlap_w <= 0 or overlap_h <= 0)

    def test_boulder_template_has_no_second_palette_or_arrow_width(self):
        template = (SKILL / "assets" / "explainer_boulder_template.html").read_text(encoding="utf-8")
        self.assertNotRegex(template, r"#[0-9a-fA-F]{6}\b")
        self.assertNotIn("--aw: 13px", template)
        self.assertIn("T.palette", template)
        self.assertIn("{{BOULDER_ARROW_LINE}}", template)

    def test_reference_and_templates_consume_the_same_token_file(self):
        reference = (SKILL / "references" / "design-tokens.md").read_text(encoding="utf-8")
        self.assertIn("assets/tokens.json", reference)
        self.assertIn('"tiles": "top-right"', reference)
        for name in ("explainer_template.html", "explainer_boulder_template.html"):
            template = (SKILL / "assets" / name).read_text(encoding="utf-8")
            self.assertIn("D.tokens", template)
            self.assertNotIn('beats.get("tiles", "bottom-left")', template)


class SegmentContractTests(unittest.TestCase):
    def test_valid_beats_and_segment_fixtures_pass(self):
        beats = load_json(FIXTURES / "beats.valid.json")
        segment = load_json(FIXTURES / "segment.valid.json")
        validate_json(beats, SKILL / "contracts" / "beats.schema.json")
        validate_json(segment, SKILL / "contracts" / "segment.schema.json")

    def test_invalid_beats_and_segment_fixtures_fail(self):
        for name, schema in (("beats.invalid.json", "beats.schema.json"),
                             ("segment.invalid.json", "segment.schema.json")):
            with self.subTest(name=name), self.assertRaises(jsonschema.ValidationError):
                validate_json(load_json(FIXTURES / name), SKILL / "contracts" / schema)

    def test_segment_rejects_non_monotonic_claim_and_foreign_branch(self):
        segment = load_json(FIXTURES / "segment.valid.json")
        for update in ({"source_time_monotonic": False}, {"branch": "three_d"}):
            bad = copy.deepcopy(segment)
            bad.update(update)
            with self.subTest(update=update), self.assertRaises(jsonschema.ValidationError):
                validate_json(bad, SKILL / "contracts" / "segment.schema.json")


class AnalysisContractTests(unittest.TestCase):
    def test_analysis_beats_and_segment_fixtures_pass(self):
        validate_json(load_json(FIXTURES / "beats.analysis.valid.json"),
                      SKILL / "contracts" / "beats.schema.json")
        validate_json(load_json(FIXTURES / "segment.analysis.valid.json"),
                      SKILL / "contracts" / "segment.schema.json")

    def test_analysis_beats_rejects_non_boolean_panel_config(self):
        with self.assertRaises(jsonschema.ValidationError):
            validate_json(load_json(FIXTURES / "beats.analysis.invalid.json"),
                          SKILL / "contracts" / "beats.schema.json")

    def test_real_branch_rejects_analysis_style(self):
        segment = load_json(FIXTURES / "segment.valid.json")
        segment["style"] = "analysis"
        with self.assertRaises(jsonschema.ValidationError):
            validate_json(segment, SKILL / "contracts" / "segment.schema.json")


class OcclusionAuditContractTests(unittest.TestCase):
    def test_valid_and_invalid_occlusion_audit_fixtures(self):
        schema = SKILL / "contracts" / "occlusion_audit.schema.json"
        validate_json(load_json(FIXTURES / "occlusion_audit.valid.json"), schema)
        with self.assertRaises(jsonschema.ValidationError):
            validate_json(load_json(FIXTURES / "occlusion_audit.invalid.json"), schema)

    def test_occlusion_audit_requires_complete_evidence_structure(self):
        schema = SKILL / "contracts" / "occlusion_audit.schema.json"
        valid = load_json(FIXTURES / "occlusion_audit.valid.json")
        mutations = (
            ("passed", "yes"),
            ("video_sha256", "not-a-sha256"),
            ("decode", {"complete": "yes"}),
            ("construction", {"hud_windows": []}),
            ("encoded", {"decoded_frames": 3}),
            ("samples", []),
        )
        for key, value in mutations:
            with self.subTest(key=key), self.assertRaises(jsonschema.ValidationError):
                invalid = copy.deepcopy(valid)
                invalid[key] = value
                validate_json(invalid, schema)

    def test_crux_measured_hud_cannot_be_empty_but_failed_or_main_empty_hud_can(self):
        schema = SKILL / "contracts" / "occlusion_audit.schema.json"
        valid = load_json(FIXTURES / "occlusion_audit.valid.json")
        forged = copy.deepcopy(valid)
        forged["construction"]["hud_windows"] = []
        with self.assertRaises(jsonschema.ValidationError):
            validate_json(forged, schema)

        failed = copy.deepcopy(valid)
        failed["passed"] = False
        failed["construction"].update({
            "hud_status": "unknown", "hud_missing_reason": "data.js 缺少 boulder HUD 数据",
            "hud_windows": [],
        })
        validate_json(failed, schema)

        main = copy.deepcopy(valid)
        for key in ("segment", "camera_mode", "rendered_sha256"):
            del main[key]
        main.update({
            "mode": "main",
            "derived_from": {"path": "source.mp4", "sha256": "1" * 64},
            "derivative": {"path": "main.mp4", "sha256": "3" * 64},
            "wall_frame_sha256": "4" * 64,
            "seg_weights_sha256": "5" * 64,
        })
        main["construction"]["hud_windows"] = []
        validate_json(main, schema)


class UpstreamFixtureTests(unittest.TestCase):
    def test_pose_contract_fixtures(self):
        schema = CAPS / "climbing-pose-tracking" / "contracts" / "biomech.schema.json"
        validate_json(load_json(CAPS / "climbing-pose-tracking" / "tests" / "fixtures" / "biomech.good.json"), schema)
        with self.assertRaises(jsonschema.ValidationError):
            validate_json(load_json(CAPS / "climbing-pose-tracking" / "tests" / "fixtures" / "biomech.bad.json"), schema)

    def test_contact_contract_fixtures(self):
        schema = CAPS / "climbing-grip-contact" / "contracts" / "contacts.schema.json"
        validator = jsonschema.Draft202012Validator(load_json(schema))
        for name, valid in (("contacts.valid.jsonl", True), ("contacts.invalid.jsonl", False)):
            rows = [json.loads(line) for line in (CAPS / "climbing-grip-contact" / "tests" / "fixtures" / name).read_text(encoding="utf-8").splitlines() if line.strip()]
            errors = [error for row in rows for error in validator.iter_errors(row)]
            self.assertEqual(not errors, valid, name)

    def test_narration_contract_fixtures(self):
        schema = CAPS / "climbing-narration" / "contracts" / "narration_timed.schema.json"
        validate_json(load_json(CAPS / "climbing-narration" / "tests" / "fixtures" / "narration_timed.valid.json"), schema)
        with self.assertRaises(jsonschema.ValidationError):
            validate_json(load_json(CAPS / "climbing-narration" / "tests" / "fixtures" / "narration_timed.invalid.json"), schema)


if __name__ == "__main__":
    unittest.main()
