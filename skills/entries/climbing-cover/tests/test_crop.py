"""取源接缝：python scripts/crop.py 把一帧或一张照片预裁成 3:4 源图——进程边界。

接缝说明见 test_contracts.py 的模块注释。不调 libtv：输入是测试现画的图。

为什么要预裁：攀岩者在一帧 9:16 里只占几个百分点，整帧喂给图生图会被迫裁切、把人推到边缘；
源图必须先裁成 3:4。stdout 的 crop 框原样进封面清单的 source.crop。

规格：
  裁剪框永远是 3:4，整数像素，且不越出输入图（贴边时夹回画幅）；
  --center 是关注点在输入图里的位置（0–1），裁剪框尽量以它为中心；
  --height 是裁剪框的高：0–1 按输入图高的比例，>1 是像素；不给时取输入图里能放下的最大 3:4 框；
  --width 给了就在裁剪后缩放到这个宽（等比），不给就保留裁剪出来的像素。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / "scripts" / "crop.py"
PASS, INPUT_ERROR = 0, 2
RED, BLUE = (220, 30, 30), (30, 30, 220)


def run(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, encoding="utf-8", env=env)


class CropCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.out = self.root / "source.png"

    def portrait_frame(self, size=(1080, 1920)) -> Path:
        """竖屏帧：左半红、右半蓝，方便核对裁到了哪一块。"""
        from PIL import Image, ImageDraw

        path = self.root / "frame.png"
        image = Image.new("RGB", size, RED)
        ImageDraw.Draw(image).rectangle([size[0] // 2, 0, size[0], size[1]], fill=BLUE)
        image.save(path)
        return path

    def crop_ok(self, source: Path, *args: str) -> dict:
        done = run(str(source), "--out", str(self.out), *args)
        self.assertEqual(done.returncode, PASS, done.stdout + done.stderr)
        return json.loads(done.stdout)

    def color_at(self, x: int, y: int) -> tuple:
        from PIL import Image

        with Image.open(self.out) as image:
            return image.convert("RGB").getpixel((x, y))

    def test_portrait_frame_gives_the_largest_three_by_four_box(self) -> None:
        frame = self.portrait_frame()
        result = self.crop_ok(frame)
        self.assertEqual((result["crop"], result["width"], result["height"]), ({"x": 0, "y": 240, "w": 1080, "h": 1440}, 1080, 1440))
        self.assertEqual((result["source_width"], result["source_height"]), (1080, 1920))
        self.assertEqual(self.color_at(5, 5), RED)
        self.assertEqual(self.color_at(1075, 1435), BLUE)

    def test_center_decides_what_stays_in_frame(self) -> None:
        frame = self.portrait_frame()
        result = self.crop_ok(frame, "--center", "0.25,0.9", "--height", "0.5")
        # 高 960 → 宽 720；中心 x=270 → 左边越界，夹回 0；中心 y=1728 → 下边越界，夹到贴底 960
        self.assertEqual(result["crop"], {"x": 0, "y": 960, "w": 720, "h": 960})
        self.assertEqual((result["width"], result["height"]), (720, 960))
        self.assertEqual(self.color_at(535, 950), RED)   # 输入图左半（x<540）
        self.assertEqual(self.color_at(545, 950), BLUE)  # 输入图右半：裁框从 x=0 起，540 处红蓝分界原样保留

    def test_height_in_pixels_and_output_width(self) -> None:
        frame = self.portrait_frame()
        result = self.crop_ok(frame, "--center", "0.75,0.5", "--height", "800", "--width", "300")
        # 中心 x=810 → 左边 510，但 510+600 超出 1080，夹到 480；中心 y=960 → 上边 560
        self.assertEqual(result["crop"], {"x": 480, "y": 560, "w": 600, "h": 800})
        self.assertEqual((result["width"], result["height"]), (300, 400))
        self.assertEqual(self.color_at(295, 395), BLUE)

    def test_landscape_photo_gives_the_largest_three_by_four_box(self) -> None:
        frame = self.portrait_frame(size=(1920, 1080))
        result = self.crop_ok(frame, "--center", "1,0")
        # 横幅里最大的 3:4 框受高度限制：高 1080 → 宽 810；贴右、贴顶
        self.assertEqual(result["crop"], {"x": 1110, "y": 0, "w": 810, "h": 1080})
        self.assertEqual((result["width"], result["height"]), (810, 1080))
        self.assertEqual(self.color_at(5, 5), BLUE)

    def test_an_oversized_height_is_clamped_to_what_fits(self) -> None:
        frame = self.portrait_frame()
        result = self.crop_ok(frame, "--height", "5000")
        self.assertEqual(result["crop"], {"x": 0, "y": 240, "w": 1080, "h": 1440})

    def test_bad_center_and_height_are_input_errors(self) -> None:
        frame = self.portrait_frame()
        for args in (("--center", "1.5,0.5"), ("--center", "0.5"), ("--height", "0"), ("--height", "-4"), ("--width", "0")):
            done = run(str(frame), "--out", str(self.out), *args)
            self.assertEqual(done.returncode, INPUT_ERROR, args)
            self.assertFalse(self.out.exists(), args)

    def test_unreadable_input_is_an_input_error(self) -> None:
        done = run(str(self.root / "nope.png"), "--out", str(self.out))
        self.assertEqual(done.returncode, INPUT_ERROR)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
