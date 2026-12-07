"""gen_cards.py：合集的章节卡——进度条各层与章节牌的全画布透明 PNG、片头标题卡。

只测公开接口（命令行）与它的产物（PNG 文件）：不装草稿、不调 GPU。
章节卡要按章节计划里各章的计划时长分宽，所以先用手边的清单出一份不带卡的 plan。
"""
import re
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from support import (FIXTURES, bar_mid_row, bright_pixels, make_project, opaque_span,
                     read_json, run_cli, single_route_list, write_json)

class GenCardsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = make_project(Path(tmp.name))
        built = run_cli("build_plan", self.project["list_path"])
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        self.out = self.project["assets_dir"]

    def rebuild(self, collection):
        """换一份清单：重写 collection.json，重出不带卡的 plan。"""
        write_json(self.project["list_path"], collection)
        built = run_cli("build_plan", self.project["list_path"])
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)

    def render(self, *extra):
        return run_cli("gen_cards", "--list", self.project["list_path"],
                       "--plan", self.project["plan_path"], "--out", self.out, *extra)

    def pngs(self, prefix):
        return sorted(self.out.glob("%s*.png" % prefix))

    def card(self, prefix):
        """按角色取那一张卡（断言只有一张），打开后返回。"""
        paths = self.pngs(prefix)
        self.assertEqual(len(paths), 1, "期望 %s* 恰好一张，实际 %s" % (prefix, paths))
        return Image.open(paths[0])

    def test_cards_are_full_canvas(self):
        """章节卡都是全画布 1080×1920：叠加图层是透明 RGBA，片头标题卡是不透明 RGB。

        两条线路该有 7 张：底图 1、已播层 1（第一章没有已播的段）、填充条 2、章节牌 2、标题卡 1。
        """
        result = self.render()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # 文件名 = 角色_线路_内容哈希；去掉哈希就是角色
        self.assertEqual(
            sorted(path.stem.rsplit("_", 1)[0] for path in self.out.glob("*.png")),
            ["bar_base", "bar_chip_black-v3", "bar_chip_white-510c",
             "bar_cum_white-510c", "bar_fill_black-v3",
             "bar_fill_white-510c", "title_card"])
        for path in self.out.glob("bar_*.png"):
            with self.subTest(card=path.name), Image.open(path) as image:
                self.assertEqual((image.width, image.height), (1080, 1920))
                self.assertEqual(image.mode, "RGBA")
                # 透明底：靠恒等变换落位，画布四角不能被填上任何颜色
                self.assertEqual(
                    [image.getpixel(point)[3] for point in
                     ((0, 0), (1079, 0), (0, 1919), (1079, 1919))],
                    [0, 0, 0, 0])
        with self.card("title_card") as card:
            self.assertEqual((card.width, card.height), (1080, 1920))
            self.assertEqual(card.mode, "RGB")

    def test_two_equal_routes_split_the_bar_in_half(self):
        """进度条左右各留 48 px，按各章的计划时长等比分宽：两条等长的线路各占一半。"""
        collection = read_json(FIXTURES / "collection_list.valid.json")
        # 第二章取 41.3 s（3.0–44.3），与第一章两段之和（22.83 + 18.47）等长
        collection["routes"][1]["cuts"] = [
            {"source": "difficulty", "in": 3.0, "out": 44.3}]
        self.rebuild(collection)
        result = self.render()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        with self.card("bar_fill_black-v3") as first:
            left, right = opaque_span(first)
            self.assertEqual((left, right), (48, 538))
        with self.card("bar_fill_white-510c") as second:
            self.assertEqual(opaque_span(second)[0], 540)       # 画布正中

    def test_one_route_fills_the_whole_bar(self):
        """只有一条线路：填充条铺满 48 到 1032（末尾留 1.5 px 的段间隙），没有已播层。"""
        self.rebuild(single_route_list())
        result = self.render()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            sorted(path.stem.rsplit("_", 1)[0] for path in self.out.glob("*.png")),
            ["bar_base", "bar_chip_black-v3", "bar_fill_black-v3"])
        with self.card("bar_fill_black-v3") as fill:
            self.assertIn(opaque_span(fill)[1], (1030, 1031))

    def test_the_same_segment_at_three_stages(self):
        """底图是未播（线路颜色、半透明 92），已播层与填充条是已播（242）；颜色取清单的 color。"""
        result = self.render()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        y = bar_mid_row()
        black, white = (0x1F, 0x1F, 0x1F), (0xF4, 0xF4, 0xF4)     # #1F1F1F、#F4F4F4
        with self.card("bar_base") as base:
            self.assertEqual(base.getpixel((100, y)), black + (92,))
            self.assertEqual(base.getpixel((700, y)), white + (92,))
        with self.card("bar_fill_black-v3") as first:
            self.assertEqual(first.getpixel((100, y)), black + (242,))
            self.assertEqual(first.getpixel((700, y))[3], 0)      # 填充条只画自己这一段
        with self.card("bar_cum_white-510c") as played:
            self.assertEqual(played.getpixel((100, y)), black + (242,))
            self.assertEqual(played.getpixel((700, y))[3], 0)     # 第二章的已播层只画第一章
        with self.card("bar_fill_white-510c") as second:
            self.assertEqual(second.getpixel((700, y)), white + (242,))
            self.assertEqual(second.getpixel((100, y))[3], 0)

    def test_text_comes_from_the_list(self):
        """章节牌写线路的短标与序号、底图写系列名、标题卡写主副标题：该有字的地方有亮像素。"""
        result = self.render()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # 章节牌在进度条下方（y 59–115）：左侧是线路颜色的圆点，右边是短标「黑 V3」与序号「01/2」
        with self.card("bar_chip_black-v3") as chip:
            self.assertEqual(chip.getpixel((74, 87)), (0x1F, 0x1F, 0x1F, 255))
            self.assertGreater(bright_pixels(chip, (90, 59, 600, 115)), 0)
        # 底图的系列名在进度条下方靠右
        with self.card("bar_base") as base:
            self.assertGreater(bright_pixels(base, (540, 61, 1032, 110)), 0)

    def test_chip_keeps_the_counter_clear_of_the_label(self):
        """章节牌里短标与序号不叠字：序号在短标右边，至少隔开 8 px 的空档。

        短标是实心白字（alpha 255）；序号是半透明白字，落在胶囊底上 alpha 不超过 158。
        """
        result = self.render()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with self.card("bar_chip_black-v3") as chip:
            chip = chip.copy()
        label_columns, counter_columns = [], []
        for x in range(90, 700):
            for y in range(59, 116):
                red, green, blue, alpha = chip.getpixel((x, y))
                if min(red, green, blue) >= 250 and alpha == 255:
                    label_columns.append(x)
                elif min(red, green, blue) >= 150 and 120 <= alpha <= 158:
                    counter_columns.append(x)
        self.assertTrue(label_columns and counter_columns, "没找到短标或序号的字")
        self.assertGreaterEqual(min(counter_columns) - max(label_columns), 8)
        # 标题卡：主标题区（430 px 起）与副标题区（706 px 起）都比底色亮
        with self.card("title_card") as card:
            self.assertGreater(bright_pixels(card, (100, 430, 980, 700)), 0)
            self.assertGreater(bright_pixels(card, (100, 706, 980, 790)), 0)

    def test_cards_are_named_by_their_content(self):
        """文件名带内容哈希：剪映按路径缓存素材，改了文案的卡换一个文件名，没变的保持原名。

        旧版的卡不删：早先装出去的草稿还引用着它。
        """
        card_name = re.compile(
            r"(bar_base|bar_(cum|fill|chip)_[A-Za-z0-9_.-]+|title_card)_[0-9a-f]{8}\.png")
        self.render()
        before = {path.name for path in self.out.glob("*.png")}
        self.assertEqual(len(before), 7)
        self.assertTrue(all(card_name.fullmatch(name) for name in before), before)
        self.render()                                   # 内容没变：重出还是这 7 个文件
        self.assertEqual({path.name for path in self.out.glob("*.png")}, before)

        collection = read_json(self.project["list_path"])
        collection["routes"][1]["short"] = "白色 5.10c"  # 只动了第二章的章节牌
        write_json(self.project["list_path"], collection)
        self.render()
        added = {path.name for path in self.out.glob("*.png")} - before
        self.assertEqual(len(added), 1, added)
        self.assertTrue(next(iter(added)).startswith("bar_chip_white-510c_"), added)

    def test_plan_from_another_list_is_refused(self):
        """分宽靠 plan 的章节：清单改了却没重出 plan，就停（退出码 1）并指回 build_plan.py。"""
        collection = read_json(self.project["list_path"])
        collection["routes"].append({
            "id": "pink-slab", "title": "粉 V2", "color": "#F0A0C0",
            "cuts": [{"source": "boulder", "in": 60.0, "out": 70.0}]})
        write_json(self.project["list_path"], collection)
        result = self.render()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("pink-slab", result.stdout)
        self.assertIn("build_plan", result.stdout)

    def test_missing_font_exits_2(self):
        """字体先看 --font，再看环境变量，再找系统字体；指的文件不存在就说清是哪一处。"""
        missing = self.out / "nope.ttf"
        result = self.render("--font", missing)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("--font 指的字体文件不存在", result.stdout)
        result = run_cli("gen_cards", "--list", self.project["list_path"],
                         "--plan", self.project["plan_path"], "--out", self.out,
                         env={"CLIMBING_CARD_FONT": str(missing)})
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("环境变量 CLIMBING_CARD_FONT 指的字体文件不存在", result.stdout)


if __name__ == "__main__":
    unittest.main()
