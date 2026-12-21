"""review packet and apply: what a vision agent sees, what its decision may do."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import support
import test_map

sys.path.insert(0, str(support.SCRIPTS))
import hold_common as common  # noqa: E402
import hold_review as review_mod  # noqa: E402
import hold_validate  # noqa: E402


class PacketTest(unittest.TestCase):
    def test_review_writes_a_self_contained_packet(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            map_doc, _ = test_map.build(tmp)
            task = review_mod.review(tmp / "hold_map.json", tmp / "review")
            out = tmp / "review"
            for name in ("overview.png", "clusters.png", "review_task.json", "REVIEW_PROMPT.md", "review_task.sha256"):
                self.assertTrue((out / name).is_file(), name)
            self.assertEqual(len(list(out.glob("tile_*.png"))), len(task["tiles"]))
            self.assertEqual(task["tiles"][0]["id"], "r0c0")
            self.assertIn("climbing_hold_review_v1", (out / "REVIEW_PROMPT.md").read_text(encoding="utf-8"))
            self.assertEqual(json.loads((out / "review_task.sha256").read_text())["sha256"], common.sha256_file(out / "review_task.json"))
            self.assertEqual(hold_validate.check_task(task), [])
            self.assertEqual(hold_validate.main(["task", str(out / "review_task.json")]), 0)
            self.assertTrue(task["review_id"].startswith("rv-"))
            self.assertIn("seen_once", {t["kind"] for t in task["triggers"]})


class ApplyTest(unittest.TestCase):
    def packet(self, tmp):
        map_doc, holds_doc = test_map.build(tmp)
        task = review_mod.review(tmp / "hold_map.json", tmp / "review")
        return map_doc, task

    def decision(self, task, **decisions):
        empty = {"erase": [], "remove": [], "restore": [], "add": [], "reassign": [], "merge_clusters": []}
        empty.update(decisions)
        return {"schema": common.REVIEW_DECISION_SCHEMA, "review_id": task["review_id"],
                "packet_sha256": common.sha256_file(Path(task["_dir"]) / "review_task.json"),
                "by": {"kind": "agent", "agent": "kimi-coding/k3"}, "no_change": not any(empty.values()),
                "decisions": empty, "triggers_addressed": ["seen_once"], "notes": "test decision"}

    def test_apply_changes_states_clusters_and_adds_a_hold(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            map_doc, task = self.packet(tmp)
            task["_dir"] = tmp / "review"
            grip = next((tmp / "fake").glob("fake_grip.cmd"))
            by_id = {h["id"]: h for h in map_doc["holds"]}
            far = next(h for h in map_doc["holds"] if abs(h["x"] - 210) < 5)       # FAR, low on the wall (shifted +10 px by its frame)
            d_hold = next(h for h in map_doc["holds"] if abs(h["y"] - 80) < 5)      # D, top right
            a_hold = next(h for h in map_doc["holds"] if abs(h["x"] - 60) < 5 and abs(h["y"] - 100) < 5)
            decision = self.decision(task,
                                     erase=[{"hold_id": far["id"], "reason": "a bolt, not a hold"}],
                                     reassign=[{"hold_id": d_hold["id"], "cluster": 0, "reason": "it is red"}],
                                     merge_clusters=[[0, 1]],
                                     add=[{"tile": "r0c0", "bbox": [0.025, 0.5, 0.075, 0.55], "cluster": None, "reason": "a hold at x=10..30, y=300..330"}])
            path = tmp / "review" / "review_decision.json"
            common.write_json(path, decision, indent=1)
            self.assertEqual(hold_validate.main(["decision", str(path), "--task", str(tmp / "review" / "review_task.json")]), 0)
            updated, _, notes = review_mod.apply(tmp / "hold_map.json", tmp / "holds.json", path, str(grip))
            self.assertEqual(notes, [])
            rows = {h["id"]: h for h in updated["holds"]}
            self.assertEqual(rows[far["id"]]["state"], "erased")
            self.assertEqual(rows[d_hold["id"]]["cluster"], 0)
            self.assertEqual([c["id"] for c in updated["clusters"]], [0, 2])
            self.assertEqual(updated["clusters"][0]["merged_from"], [1])
            self.assertIn("深红", updated["clusters"][0]["name"])          # names joined with " / "
            self.assertIn("红 red", updated["clusters"][0]["name"])
            added = [h for h in updated["holds"] if h["observations"] and h["observations"][0]["source"] == "grip_add"]
            self.assertEqual(len(added), 1)
            self.assertTrue(10 <= added[0]["x"] <= 30 and 300 <= added[0]["y"] <= 330)
            self.assertEqual(added[0]["history"][0]["by"], "agent")
            self.assertEqual(updated["history"][-1]["action"], "review")
            self.assertEqual(hold_validate.check_map(updated), [])
            holds_doc = common.read_json(tmp / "holds.json")
            self.assertEqual(hold_validate.check_holds(holds_doc), [])
            self.assertNotIn(far["id"], {h["id"] for h in holds_doc["holds"]})
            self.assertIn(added[0]["id"], {h["id"] for h in holds_doc["holds"]})
            # applying the same review again is refused, and so is a decision for another packet
            self.assertEqual(review_mod.main(["apply", "--hold-map", str(tmp / "hold_map.json"), "--holds", str(tmp / "holds.json"),
                                              "--decision", str(path), "--grip-cli", str(grip)]), 2)
            bad = dict(decision, packet_sha256="0" * 64)
            common.write_json(tmp / "review" / "bad.json", bad, indent=1)
            self.assertEqual(review_mod.main(["apply", "--hold-map", str(tmp / "hold_map.json"), "--holds", str(tmp / "holds.json"),
                                              "--decision", str(tmp / "review" / "bad.json"), "--grip-cli", str(grip)]), 2)

    def test_an_add_on_an_existing_hold_is_skipped_and_a_no_change_review_is_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            map_doc, task = self.packet(tmp)
            task["_dir"] = tmp / "review"
            grip = next((tmp / "fake").glob("fake_grip.cmd"))
            a_hold = next(h for h in map_doc["holds"] if abs(h["x"] - 60) < 5 and abs(h["y"] - 100) < 5)
            tile = next(t for t in task["tiles"] if a_hold["id"] in t["hold_ids"])
            tx0, ty0, tx1, ty1 = tile["bbox"]
            box = a_hold["bbox"]
            norm = [(box[0] - tx0) / (tx1 - tx0), (box[1] - ty0) / (ty1 - ty0), (box[2] - tx0) / (tx1 - tx0), (box[3] - ty0) / (ty1 - ty0)]
            decision = self.decision(task, add=[{"tile": tile["id"], "bbox": norm, "cluster": None, "reason": "already listed"}])
            path = tmp / "review" / "review_decision.json"
            common.write_json(path, decision, indent=1)
            updated, _, notes = review_mod.apply(tmp / "hold_map.json", tmp / "holds.json", path, str(grip))
            self.assertEqual(len(updated["holds"]), len(map_doc["holds"]))
            self.assertTrue(notes and "overlaps hold" in notes[0])
            nothing = self.decision(task)
            common.write_json(tmp / "review" / "nothing.json", nothing, indent=1)
            review_mod.review(tmp / "hold_map.json", tmp / "review2")
            nothing["review_id"] = common.read_json(tmp / "review2" / "review_task.json")["review_id"]
            nothing["packet_sha256"] = common.sha256_file(tmp / "review2" / "review_task.json")
            common.write_json(tmp / "review2" / "review_decision.json", nothing, indent=1)
            updated, _, notes = review_mod.apply(tmp / "hold_map.json", tmp / "holds.json", tmp / "review2" / "review_decision.json", str(grip))
            self.assertEqual(notes, [])
            self.assertEqual(updated["history"][-1]["action"], "review")


if __name__ == "__main__":
    unittest.main()
