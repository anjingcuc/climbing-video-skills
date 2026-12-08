import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))

from analysis_style import display_transfer_event, schedule_event_captions  # noqa: E402


class ProducerEventPresentationTests(unittest.TestCase):
    def test_producer_verdict_is_preserved_and_only_display_timing_is_debounced(self):
        producer = {
            "t0": 1.0, "t1": 1.5, "dur": 0.5, "moved": ["rh", "lf"],
            "dx": 0.3, "dy": -0.2, "disp": 0.5,
            "state_before": "three_point", "state_after": "three_point",
            "kind": "three_point_transfer",
        }
        presented = display_transfer_event(producer)
        self.assertEqual(presented["kind"], "three_point_transfer")
        self.assertEqual(presented["moved"], ["rh", "lf"])
        self.assertEqual(presented["label"], "三点平衡转移")
        self.assertEqual(presented["limb"], "")

        scheduled = schedule_event_captions(
            [presented], [(0, 1.0), (1, 1.5)], fps=30, duration=4.0,
            debounce={"on_s": 0.2, "off_s": 0.3},
        )
        self.assertEqual(scheduled[0]["out_t0"], 0.0)
        self.assertEqual(scheduled[0]["out_t1"], 0.8)
        self.assertEqual(scheduled[0]["state_before"], "three_point")
        self.assertEqual(scheduled[0]["state_after"], "three_point")


if __name__ == "__main__":
    unittest.main()
