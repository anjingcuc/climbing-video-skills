import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))


class FlowTests(unittest.TestCase):
    def setUp(self):
        import gen_explainer as ge
        self.ge = ge
        self.cues = [
            {"role": "hook", "start": 0.3, "end": 2.3},
            {"role": "step1", "start": 2.75, "end": 4.75},
            {"role": "principle", "start": 5.2, "end": 7.2},
        ]

    def beats(self, moments):
        roles = ("hook", "step1", "principle")
        return {"beats": {role: ({"moment": moment} if moment is not None else {})
                          for role, moment in zip(roles, moments)}}

    def solve(self, moments, window=(10.0, 10.6), limits=(10.0, 10.6)):
        beats = self.beats(moments)
        specs, last = self.ge.flow_specs(self.cues, beats)
        return self.ge.flow_solve(specs, last, self.cues, window, limits)

    def test_forward_pass_has_exact_frames_and_anchor_lands_in_cue(self):
        pieces, report = self.solve([10.2, 10.4, None])
        segments = self.ge.flow_render_segments(pieces, tail=1.0)
        rows = self.ge.seg_frame_table(segments)
        sources = [source for _, source in rows]
        self.assertEqual(sources, sorted(sources))
        self.assertEqual(len(rows), round((self.cues[-1]["end"] + 1.0) * self.ge.FPS))
        for anchor in report["anchors"]:
            cue = next(c for c in self.cues if c["role"] == anchor["role"])
            self.assertLessEqual(cue["start"], anchor["out"])
            self.assertLessEqual(anchor["out"], cue["end"])

    def test_rewind_is_rejected(self):
        with self.assertRaisesRegex(SystemExit, "never|rewind|increase|回放"):
            self.solve([10.4, 10.2, None])

    def test_short_footage_freezes_only_on_narrated_moments(self):
        pieces, report = self.solve([10.2, 10.4, None])
        by_role = {a["role"]: a["src"] for a in report["anchors"]}
        holds = [p for p in pieces if p["hold"] > 0 and p["beat"] in by_role]
        self.assertTrue(holds)
        for piece in holds:
            self.assertAlmostEqual(piece["s1"], by_role[piece["beat"]], places=4)
        rows = self.ge.seg_frame_table(self.ge.flow_render_segments(pieces, tail=0.0))
        self.assertEqual([s for _, s in rows], sorted(s for _, s in rows))

    def test_static_camera_contains_body_and_relevant_holds(self):
        frames = []
        for i in range(30):
            kpts = [None] * 17
            for j, point in {5: (500 + i, 300), 6: (600 + i, 300), 11: (520 + i, 500),
                             12: (580 + i, 500), 15: (520 + i, 700), 16: (580 + i, 700)}.items():
                kpts[j] = [float(point[0]), float(point[1])]
            kpts[0] = [5000.0, 5000.0]
            frames.append({"kpts": kpts})
        rows = [(0, i / 30) for i in range(30)]
        (cx, cy, wh), scene = self.ge.static_camera(frames, rows, [700, 150, 900, 250], 100, 2160, 3840)
        ww = wh * 9 / 16
        self.assertGreaterEqual(scene[0], 500)
        self.assertLessEqual(cx - ww / 2, scene[0])
        self.assertGreaterEqual(cx + ww / 2, scene[2])
        self.assertGreaterEqual(cx - ww / 2, 0)
        self.assertLessEqual(cx + ww / 2, 2160)


if __name__ == "__main__":
    unittest.main()
