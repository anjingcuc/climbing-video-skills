"""number: IFSC line numbering and contact order."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import support

sys.path.insert(0, str(support.SCRIPTS))
import hold_common as common  # noqa: E402
import hold_number as number  # noqa: E402
import hold_validate  # noqa: E402

W, H = 400, 800


def holds_doc(holds, clusters, width=W, height=H):
    colour = {c[0]: support_hex(c[2]) for c in clusters}
    return {"schema": common.HOLDS_SCHEMA, "width": width, "height": height, "n_holds": len(holds),
            "source": {"image": "ref.png", "image_sha256": "0" * 64, "session": "work", "size": {"full": [width, height], "analysis": [200, 400]},
                       "params": {"max_dim": 3200, "min_area": 10.0}, "grip_params": {}, "selected_cluster": None, "n_excluded": 0},
            "clusters": [{"id": c[0], "name": c[1], "kind": "Colored", "rgb": list(c[2]), "color_hex": colour[c[0]],
                          "n_holds": sum(1 for h in holds if h[1] == c[0]), "area_frac": 50.0} for c in clusters],
            "holds": [{"id": h[0], "cluster": h[1], "kind": "Colored", "x": h[2], "y": h[3], "bbox": [h[2] - 10, h[3] - 10, h[2] + 10, h[3] + 10],
                       "area": 400.0, "usable": True, "color_hex": colour[h[1]], "contours": [], "outline_source": "bbox"} for h in holds]}


def support_hex(rgb):
    return "#%02x%02x%02x" % tuple(rgb)


RED, BLUE = (0, "红 red", [220, 80, 70]), (1, "蓝 blue", [70, 110, 220])
# a boulder going up with a traverse: start pair at the bottom, an alternative pair mid-way, top at y=100
HOLDS = [(1, 0, 200, 700), (2, 0, 240, 700), (3, 0, 230, 600), (4, 0, 300, 520), (5, 0, 300, 380),
         (6, 0, 260, 380), (7, 0, 180, 250), (8, 1, 100, 300), (9, 0, 190, 100), (10, 0, 60, 380)]


def reveal(events, window=None):
    return {"schema": common.REVEAL_SCHEMA, "image_size": [W, H], "reveal_hold_ids": sorted(e[0] for e in events),
            "params": {"min_frames": 4, "window": window},
            "events": [{"order": i + 1, "hold_id": e[0], "t": e[1], "t_end": e[1] + 0.5, "limbs": e[2], "n_frames": 10,
                        "x": 0, "y": 0, "bbox": [0, 0, 1, 1], "color_hex": "#000000"} for i, e in enumerate(events)]}


CONTACT = [(2, 0.5, ["lh", "rf"]), (1, 0.6, ["rh"]), (3, 2.0, ["lf"]), (4, 3.0, ["lh"]), (5, 4.0, ["rh"]), (9, 5.0, ["lh"])]


class LineNumberingTest(unittest.TestCase):
    def test_straight_line_numbers_follow_height_and_alternatives_share_a_number(self):
        doc = holds_doc(HOLDS, [RED, BLUE])
        route, selection, _ = number.select_route(doc, cluster="0")
        contacts = number.contact_index(reveal(CONTACT))
        starts = number.start_holds(route, {h[0]: (h[2], h[3]) for h in HOLDS}, contacts, None)
        self.assertEqual(starts, [1, 2])
        out = number.compute(doc, route, selection, [], contacts, starts, 0.06, False, {"holds": "h", "hold_map": None, "reveal": "r"})
        by_id = {e["hold_id"]: e for e in out["entries"]}
        self.assertEqual((by_id[1]["line_no"], by_id[1]["alt"], by_id[2]["alt"]), (1, "a", "b"))   # start pair: left is a
        self.assertEqual((by_id[5]["line_no"], by_id[6]["line_no"]), (by_id[5]["line_no"], by_id[5]["line_no"]))
        self.assertNotEqual(by_id[5]["alt"], by_id[6]["alt"])
        self.assertEqual(by_id[9]["line_no"], out["max_line_no"])
        self.assertLess(by_id[3]["line_no"], by_id[4]["line_no"])
        self.assertEqual(by_id[3]["kind"], "foot")
        self.assertEqual(by_id[2]["kind"], "both")
        self.assertEqual(by_id[7]["kind"], "unknown")
        self.assertEqual([e["line_no"] for e in out["entries"]], sorted(e["line_no"] for e in out["entries"]))
        self.assertEqual(hold_validate.check_numbering(out, doc), [])
        self.assertEqual(out["untouched_hold_ids"], [6, 7, 10])

    def test_same_distance_but_far_apart_is_not_an_alternative(self):
        doc = holds_doc(HOLDS, [RED, BLUE])
        route, selection, _ = number.select_route(doc, cluster="0")
        contacts = number.contact_index(reveal(CONTACT))
        out = number.compute(doc, route, selection, [], contacts, [1, 2], 0.06, False, {"holds": "h", "hold_map": None, "reveal": "r"})
        by_id = {e["hold_id"]: e for e in out["entries"]}
        self.assertNotEqual(by_id[10]["line_no"], by_id[5]["line_no"])   # 240 px away: another number, not an alternative
        self.assertEqual(out["params"]["alt_px"], number.DEFAULT_ALT_PX)
        # the rule itself: same arc length, far apart on the wall -> two numbers unless alt_px says otherwise
        points = {1: (100.0, 100.0), 2: (500.0, 100.0)}
        self.assertEqual(number.line_groups([1, 2], {1: 0.5, 2: 0.5}, [], 0.06, points), [[1], [2]])
        self.assertEqual(number.line_groups([1, 2], {1: 0.5, 2: 0.5}, [], 0.06, points, alt_px=1000.0), [[1, 2]])
        self.assertEqual(number.line_groups([1, 2], {1: 0.5, 2: 0.5}, [1, 2], 0.06, points), [[1, 2]])   # start holds stay together

    def test_contact_order_is_kept_and_hands_only_drops_foot_only_holds(self):
        doc = holds_doc(HOLDS, [RED, BLUE])
        contacts = number.contact_index(reveal(CONTACT))
        route, selection, _ = number.select_route(doc, cluster="0")
        out = number.compute(doc, route, selection, [], contacts, [1, 2], 0.06, True, {"holds": "h", "hold_map": None, "reveal": "r"})
        by_id = {e["hold_id"]: e for e in out["entries"]}
        self.assertNotIn(3, by_id)                                     # foot only
        self.assertEqual(by_id[2]["contact_order"], 1)
        self.assertEqual(by_id[1]["contact_order"], 2)
        self.assertEqual(by_id[1]["line_no"], 1)                      # forced into the first group
        self.assertEqual(by_id[7]["contact_order"], None)

    def test_selection_by_reveal_by_ids_and_by_colour(self):
        doc = holds_doc(HOLDS, [RED, BLUE])
        route, sel, _ = number.select_route(doc, reveal(CONTACT))
        self.assertEqual((sel["by"], route), ("reveal", [1, 2, 3, 4, 5, 9]))
        route, sel, _ = number.select_route(doc, None, hold_ids="9,8")
        self.assertEqual((sel["by"], route), ("hold_ids", [8, 9]))
        route, sel, used = number.select_route(doc, None, color="blue")
        self.assertEqual((route, used), ([8], [1]))
        with self.assertRaises(common.InputError):
            number.select_route(doc, None, color="green")
        with self.assertRaises(common.InputError):
            number.select_route(doc, None, hold_ids="99")
        with self.assertRaises(common.InputError):
            number.select_route(doc)

    def test_cli_writes_a_valid_product_and_refuses_bad_input(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            doc = holds_doc(HOLDS, [RED, BLUE])
            common.write_json(tmp / "holds.json", doc)
            common.write_json(tmp / "reveal.json", reveal(CONTACT))
            out = tmp / "numbering.json"
            self.assertEqual(number.main([str(tmp / "holds.json"), "-o", str(out), "--reveal", str(tmp / "reveal.json")]), 0)
            self.assertEqual(hold_validate.main(["numbering", str(out), "--holds", str(tmp / "holds.json")]), 0)
            self.assertEqual(number.main([str(tmp / "holds.json"), "-o", str(out), "--tie", "0"]), 2)
            self.assertEqual(number.main([str(tmp / "holds.json"), "-o", str(out), "--start", "99"]), 2)
            self.assertEqual(number.main([str(tmp / "holds.json"), "-o", str(out), "--color", "green"]), 2)
            bad = dict(reveal(CONTACT), image_size=[1, 1])
            common.write_json(tmp / "bad.json", bad)
            self.assertEqual(number.main([str(tmp / "holds.json"), "-o", str(out), "--reveal", str(tmp / "bad.json")]), 2)


if __name__ == "__main__":
    unittest.main()
