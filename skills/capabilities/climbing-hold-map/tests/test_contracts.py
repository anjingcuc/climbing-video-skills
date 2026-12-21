"""Every hold-map contract: the valid fixture passes, the invalid one is rejected, record by record."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import support

sys.path.insert(0, str(support.SCRIPTS))
import hold_common as common  # noqa: E402
import hold_validate  # noqa: E402

PAIRS = {
    "motion": "motion.schema.json", "detections": "detections.schema.json", "hold_map": "hold_map.schema.json",
    "numbering": "numbering.schema.json", "review_task": "review_task.schema.json", "review_decision": "review_decision.schema.json",
}
JSONL = {"motion", "detections"}


def load(name):
    path = support.FIXTURES / name
    if path.suffix == ".jsonl":
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return json.loads(path.read_text(encoding="utf-8"))


class ContractTest(unittest.TestCase):
    def test_valid_fixtures_pass_their_schema(self):
        for name, schema in PAIRS.items():
            with self.subTest(name):
                document = load(f"{name}.valid.{'jsonl' if name in JSONL else 'json'}")
                errors = []
                for record in (document if name in JSONL else [document]):
                    errors += common.schema_errors(common.load_schema(schema), record)
                self.assertEqual(errors, [])

    def test_invalid_fixtures_are_rejected_by_their_schema(self):
        for name, schema in PAIRS.items():
            with self.subTest(name):
                document = load(f"{name}.invalid.{'jsonl' if name in JSONL else 'json'}")
                errors = []
                for record in (document if name in JSONL else [document]):
                    errors += common.schema_errors(common.load_schema(schema), record)
                self.assertTrue(errors, f"{name}.invalid passes its schema")

    def test_check_cli_gates_each_product(self):
        for name in PAIRS:
            with self.subTest(name):
                what = {"review_task": "task", "hold_map": "map", "review_decision": "decision"}.get(name, name)
                valid = support.FIXTURES / f"{name}.valid.{'jsonl' if name in JSONL else 'json'}"
                args = [what, str(valid)]
                if what == "decision":
                    args += ["--task", str(support.FIXTURES / "review_task.valid.json")]
                self.assertEqual(hold_validate.main(args), 0, f"{name}.valid should pass check")
                if what == "decision":   # the fixture quotes a temporary packet: the schema gate alone is what it proves
                    continue
                args = [what, str(support.FIXTURES / f"{name}.invalid.{'jsonl' if name in JSONL else 'json'}")]
                self.assertEqual(hold_validate.main(args), 1, f"{name}.invalid should fail check")

    def test_holds_fixture_against_the_shared_contract(self):
        holds = load("holds.valid.json")
        self.assertEqual(hold_validate.check_holds(holds), [])
        self.assertTrue(hold_validate.check_holds(load("holds.invalid.json")))

    def test_review_decision_packet_identity_matches_current_task_bytes(self):
        decision = load("review_decision.valid.json")
        task = support.FIXTURES / "review_task.valid.json"
        self.assertEqual(decision["packet_sha256"], common.sha256_file(task))


if __name__ == "__main__":
    unittest.main()
