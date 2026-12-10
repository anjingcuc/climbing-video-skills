# -*- coding: utf-8 -*-
"""Regression tests for the neutral grey readline base."""
import importlib.util
from pathlib import Path
import unittest

import cv2
import numpy as np


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "readline.py"
SPEC = importlib.util.spec_from_file_location("readline_grey_test", SCRIPT)
READLINE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(READLINE)


class NeutralGreyTests(unittest.TestCase):
    def test_grey_base_has_no_colour_tint_before_video_compression(self):
        source = np.zeros((3, 4, 3), dtype=np.uint8)
        source[:] = (20, 120, 230)
        lut = np.arange(256, dtype=np.uint8)

        grey = READLINE.grey_base(source, lut)

        expected = cv2.cvtColor(source, cv2.COLOR_BGR2GRAY)
        np.testing.assert_array_equal(grey[..., 0], expected)
        np.testing.assert_array_equal(grey[..., 1], expected)
        np.testing.assert_array_equal(grey[..., 2], expected)
        np.testing.assert_array_equal(grey[..., 0], grey[..., 1])
        np.testing.assert_array_equal(grey[..., 1], grey[..., 2])

    def test_grey_lut_lifts_black_to_keep_dark_chroma_noise_below_gate(self):
        lut = READLINE.grey_lut()

        self.assertEqual(lut.dtype, np.uint8)
        self.assertEqual(lut.shape, (256,))
        self.assertGreaterEqual(int(lut[0]), 20)
        self.assertLessEqual(int(lut[-1]), 235)
        self.assertTrue(np.all(np.diff(lut.astype(int)) >= 0))


if __name__ == "__main__":
    unittest.main()
