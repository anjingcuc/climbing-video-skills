import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))

from analysis_style import derive_transfer_events  # noqa: E402


class TransferDebounceTests(unittest.TestCase):
    def test_overlapping_limb_events_stay_independent_and_short_blips_are_filtered(self):
        fps = 30
        frames = []
        for i in range(fps * 4):
            t = i / fps
            support = {"lh": True, "rh": True, "lf": True, "rf": True}
            if 0.6 <= t < 1.9:
                support["rh"] = False
            if 0.9 <= t < 1.8:
                support["lf"] = False
            if 2.5 <= t < 2.5 + 2 / fps:  # two-frame detection flicker
                support["rh"] = False
            frames.append({"t": t, "support": support, "com": [30.0 * t, 800.0]})

        events = derive_transfer_events(frames, fps, min_disp=0.05, on_s=0.1, off_s=0.1)

        self.assertEqual([event["limb"] for event in events], ["rh", "lf"])
        self.assertEqual(events[0]["label"], "重心转移")
        self.assertEqual(events[1]["label"], "三点平衡转移")
        self.assertEqual(events[1]["s0"], "3pt")
        self.assertEqual(events[1]["s1"], "3pt")
        self.assertLess(events[0]["t0"], events[1]["t0"])
        self.assertLess(events[1]["t1"], events[0]["t1"])  # real overlap, still two events
        self.assertTrue(all(event["dur"] < 1.5 for event in events))


if __name__ == "__main__":
    unittest.main()
