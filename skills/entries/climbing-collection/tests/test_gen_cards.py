"""gen_cards.py：合集的章节卡——进度条各层与章节牌的全画布透明 PNG、片头标题卡。

只测公开接口（命令行）与它的产物（PNG 文件）：不装草稿、不调 GPU。
章节卡要按章节计划里各章的计划时长分宽，所以先用手边的清单出一份不带卡的 plan。
"""
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from support import FIXTURES, make_project, read_json, run_cli, write_json


class GenCardsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = make_project(Path(tmp.name))
        built = run_cli("build_plan", self.project["list_path"])
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        self.out = self.project["assets_dir"]

    def render(self, *extra):
        return run_cli("gen_cards", "--list", self.project["list_path"],
                       "--plan", self.project["plan_path"], "--out", self.out, *extra)

    def pngs(self, prefix):
        return sorted(self.out.glob("%s*.png" % prefix))

    def test_cards_are_full_canvas(self):
        """章节卡都是全画布 1080×1920：叠加图层是透明 RGBA，片头标题卡是不透明 RGB。

        两条线路该有 7 张：底图 1、已播层 1（第一章没有已播的段）、填充条 2、章节牌 2、标题卡 1。
        """
        result = self.render()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            sorted(path.name for path in self.out.glob("*.png")),
            ["bar_base.png", "bar_chip_black-v3.png", "bar_chip_white-510c.png",
             "bar_cum_white-510c.png", "bar_fill_black-v3.png",
             "bar_fill_white-510c.png", "title_card.png"])
        for path in self.out.glob("bar_*.png"):
            with self.subTest(card=path.name), Image.open(path) as image:
                self.assertEqual((image.width, image.height), (1080, 1920))
                self.assertEqual(image.mode, "RGBA")
                # 透明底：靠恒等变换落位，画布四角不能被填上任何颜色
                self.assertEqual(
                    [image.getpixel(point)[3] for point in
                     ((0, 0), (1079, 0), (0, 1919), (1079, 1919))],
                    [0, 0, 0, 0])
        with Image.open(self.out / "title_card.png") as card:
            self.assertEqual((card.width, card.height), (1080, 1920))
            self.assertEqual(card.mode, "RGB")


if __name__ == "__main__":
    unittest.main()
