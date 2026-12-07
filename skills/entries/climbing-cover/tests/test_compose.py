"""排版接缝：python scripts/compose.py 在夹具图上出图——进程边界，只看退出码、成图像素与排版报告。

接缝说明见 test_contracts.py 的模块注释。不调 libtv：底图是一张纯色夹具图。

规格来源是 references/design-system.md 的简洁风（simple-v1）：
  画面 3:4；文字（含描边与投影）不出安全边距——左右各 5% 画面宽、上下各 3% 画面高；
  焦点词是唯一超大的字，宽度约为画面宽的 86%；引导语明显小于焦点词；
  标题块顶部位置由 --title-y 给出（0.06 是默认：放在画面上方的留白处）。

像素上的「墨」怎么认：夹具底图是纯蓝 (0,0,255)，与任何一档字色都差得很远；
阈值取 130，正好把焦点词背后那层柔和底衬（白、半透明）排除在外，只算文字、描边与投影。
排版报告（<成图名>.layout.json）里的 bbox 必须和像素对得上，测试才拿它当位置用。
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
SCRIPT = SKILL / "scripts" / "compose.py"
FIXTURES = Path(__file__).parent / "fixtures"

PASS, INPUT_ERROR, LAYOUT_FAILED, NO_DEPENDENCY = 0, 2, 3, 4
WIDTH = 300
HEIGHT = 400
PLATE = (0, 0, 255)
INK_THRESHOLD = 130
MARGIN_X, MARGIN_Y = 0.05, 0.03
BLEED = 0.05 * WIDTH  # 投影比文字宽出去的那一圈的上限


def run(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, encoding="utf-8", env=env)


def system_font_dir() -> Path | None:
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
    return Path(windir) / "Fonts" if windir else None


def font_candidates(kind: str) -> list[Path]:
    """kind=cjk：可能带中文字形的字体；kind=latin：肯定没有中文字形的字体。"""
    fonts = system_font_dir()
    windows_cjk = [fonts / name for name in ("NotoSansSC-VF.ttf", "msyhbd.ttc", "msyh.ttc", "simhei.ttf")] if fonts else []
    windows_latin = [fonts / "arial.ttf"] if fonts else []
    unix_cjk = [
        Path("/System/Library/Fonts/PingFang.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
    ]
    unix_latin = [Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf")]
    names = {"cjk": windows_cjk + unix_cjk, "latin": windows_latin + unix_latin}[kind]
    return [path for path in names if path.is_file()]


def first_font(kind: str) -> Path | None:
    candidates = font_candidates(kind)
    return candidates[0] if candidates else None


def cjk_font_or_skip(case: unittest.TestCase) -> Path:
    font = first_font("cjk")
    if font is None:
        case.skipTest("这台机器的系统字体目录里没有中文字体，排版测试无法进行")
    return font


def make_plate(root: Path, size=(WIDTH, HEIGHT), color=PLATE) -> Path:
    from PIL import Image

    path = root / "plate.png"
    Image.new("RGB", size, color).save(path)
    return path


def load_pixels(path: Path):
    from PIL import Image

    with Image.open(path) as image:
        return image.size, image.convert("RGB").load()


def ink_box(path: Path, box=None):
    """成图里与底图色差 ≥ 阈值的像素的外接框 (x0, y0, x1, y1)（含端点）；没有墨返回 None。"""
    _, pixels = load_pixels(path)
    x0, y0, x1, y1 = box or (0, 0, WIDTH - 1, HEIGHT - 1)
    xs, ys = [], []
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            red, green, blue = pixels[x, y]
            if max(abs(red - PLATE[0]), abs(green - PLATE[1]), abs(blue - PLATE[2])) >= INK_THRESHOLD:
                xs.append(x)
                ys.append(y)
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def ink_count(path: Path, box) -> int:
    _, pixels = load_pixels(path)
    x0, y0, x1, y1 = box
    return sum(
        1
        for y in range(max(0, y0), min(HEIGHT, y1 + 1))
        for x in range(max(0, x0), min(WIDTH, x1 + 1))
        if max(abs(pixels[x, y][0] - PLATE[0]), abs(pixels[x, y][1] - PLATE[1]), abs(pixels[x, y][2] - PLATE[2])) >= INK_THRESHOLD
    )


def inside(box, margin_x=MARGIN_X, margin_y=MARGIN_Y) -> bool:
    x0, y0, x1, y1 = box
    return x0 >= margin_x * WIDTH - 1 and x1 <= (1 - margin_x) * WIDTH and y0 >= margin_y * HEIGHT - 1 and y1 <= (1 - margin_y) * HEIGHT


class ComposeCase(unittest.TestCase):
    def setUp(self) -> None:
        self.font = cjk_font_or_skip(self)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.plate = make_plate(self.root)
        self.out = self.root / "cover.png"
        self.report = self.root / "cover.layout.json"

    def compose(self, *args: str, out: Path | None = None, width: int = WIDTH) -> subprocess.CompletedProcess:
        target = out or self.out
        return run("--plate", str(self.plate), "--out", str(target), "--font", str(self.font), "--width", str(width), *args)

    def compose_ok(self, *args: str, out: Path | None = None, width: int = WIDTH) -> dict:
        target = out or self.out
        done = self.compose(*args, out=target, width=width)
        self.assertEqual(done.returncode, PASS, done.stdout + done.stderr)
        return json.loads(target.with_suffix(".layout.json").read_text(encoding="utf-8"))

    def run_of(self, report: dict, role: str) -> dict:
        return next(run for run in report["runs"] if run["role"] == role)

    def assert_report_matches_pixels(self, image: Path, report: dict) -> None:
        """报告里每段文字的框内确实有墨；全部的墨都落在这些框外扩一圈的范围内。"""
        boxes = [tuple(run["bbox"]) for run in report["runs"]]
        for box in boxes:
            self.assertGreater(ink_count(image, box), 0, box)
        x0 = min(box[0] for box in boxes) - BLEED
        y0 = min(box[1] for box in boxes) - BLEED
        x1 = max(box[2] for box in boxes) + BLEED
        y1 = max(box[3] for box in boxes) + BLEED
        self.assertEqual(ink_box(image, (0, 0, WIDTH - 1, int(y0))), None, "文字上方不该有墨")
        self.assertEqual(ink_box(image, (0, int(y1) + 1, WIDTH - 1, HEIGHT - 1)), None, "文字下方不该有墨")
        self.assertEqual(ink_box(image, (0, int(y0), max(0, int(x0)), int(y1))), None, "文字左边不该有墨")
        self.assertEqual(ink_box(image, (min(WIDTH - 1, int(x1)), int(y0), WIDTH - 1, int(y1))), None, "文字右边不该有墨")


class OutputTest(ComposeCase):
    def test_output_is_three_by_four_at_the_requested_width(self) -> None:
        done = self.compose("--focus", "力量流动", "--width", str(WIDTH))
        self.assertEqual(done.returncode, PASS, done.stdout + done.stderr)
        self.assertEqual(load_pixels(self.out)[0], (WIDTH, HEIGHT))
        self.assertEqual(json.loads(done.stdout)["report"], str(self.report))
        report = json.loads(self.report.read_text(encoding="utf-8"))
        self.assertEqual((report["layout"], report["canvas"]), ("simple-v1", {"width": WIDTH, "height": HEIGHT}))
        summary = json.loads(done.stdout)
        self.assertEqual((summary["ok"], summary["cover"]["width"], summary["cover"]["height"]), (True, WIDTH, HEIGHT))

    def test_default_width_is_the_4k_three_by_four_size(self) -> None:
        self.compose_ok("--focus", "力量流动", width=2448)
        self.assertEqual(load_pixels(self.out)[0], (2448, 3264))

    def test_rejects_a_plate_that_is_not_three_by_four(self) -> None:
        tall = make_plate(self.root, size=(WIDTH, HEIGHT * 2))
        done = self.compose("--focus", "力量流动")
        done = run("--plate", str(tall), "--out", str(self.out), "--font", str(self.font), "--focus", "力量流动")
        self.assertEqual(done.returncode, INPUT_ERROR)
        self.assertIn("crop.py", done.stderr)
        self.assertFalse(self.out.exists())


class PlacementTest(ComposeCase):
    def test_every_line_of_text_stays_inside_the_safe_margins(self) -> None:
        report = self.compose_ok(
            "--focus", "连续动态衔接力量", "--lead", "找对抗先稳右脚再出左手",
            "--subtitle", "mellow十一月AB区黑色V3新线", "--series", "用身体阅读攀岩圣经",
        )
        self.assertEqual([run["role"] for run in report["runs"]], ["lead", "focus", "subtitle", "series"])
        self.assertTrue(inside(ink_box(self.out)), ink_box(self.out))
        self.assert_report_matches_pixels(self.out, report)

    def test_title_block_sits_at_title_y(self) -> None:
        for title_y, lower, upper in ((0.06, 0.03 * HEIGHT, 0.15 * HEIGHT), (0.55, 0.5 * HEIGHT, 0.62 * HEIGHT)):
            out = self.root / f"cover-{title_y}.png"
            report = self.compose_ok("--focus", "力量流动", "--lead", "流畅衔接动作", "--title-y", str(title_y), out=out)
            top = min(run["bbox"][1] for run in (report["runs"][0], report["runs"][1]))
            self.assertTrue(lower <= top <= upper, (title_y, top))
            self.assertTrue(inside(ink_box(out)), (title_y, ink_box(out)))
            self.assert_report_matches_pixels(out, report)

    def test_focus_word_is_the_only_oversized_line(self) -> None:
        report = self.compose_ok("--focus", "力量流动", "--lead", "流畅衔接动作", "--subtitle", "mellow十一月AB区黑色V3")
        lead, focus, subtitle = (self.run_of(report, role) for role in ("lead", "focus", "subtitle"))
        focus_width = focus["bbox"][2] - focus["bbox"][0]
        self.assertGreaterEqual(focus_width, 0.80 * WIDTH)  # 规格：约占画面宽 86%
        self.assertLessEqual(focus_width, 0.90 * WIDTH)     # 且留在 90% 的安全宽度内
        self.assertGreater(focus["bbox"][3] - focus["bbox"][1], 1.8 * (lead["bbox"][3] - lead["bbox"][1]))
        self.assertGreater(lead["bbox"][3] - lead["bbox"][1], 1.3 * (subtitle["bbox"][3] - subtitle["bbox"][1]))  # 副标题是三行里最小的
        self.assertLess(lead["bbox"][3], focus["bbox"][1])  # 引导语在焦点词上方
        self.assertLess(focus["bbox"][3], subtitle["bbox"][1])  # 副标题在底部
        self.assertGreater(subtitle["bbox"][1], 0.8 * HEIGHT)

    def test_short_focus_word_has_a_size_cap(self) -> None:
        report = self.compose_ok("--focus", "推髋")
        width = self.run_of(report, "focus")["bbox"][2] - self.run_of(report, "focus")["bbox"][0]
        self.assertLess(width, 0.75 * WIDTH)
        self.assertGreater(self.run_of(report, "focus")["size"], self.run_of(self.compose_ok("--focus", "力量流动"), "focus")["size"])


class VerbatimTest(ComposeCase):
    def test_text_is_written_verbatim_with_its_punctuation(self) -> None:
        text = {"lead": "够不着？换Beta", "focus": "动起来！", "subtitle": "mellow 十一月 AB区 黑色V3", "series": "用身体阅读攀岩圣经"}
        report = self.compose_ok("--focus", text["focus"], "--lead", text["lead"], "--subtitle", text["subtitle"], "--series", text["series"])
        for run in report["runs"]:
            self.assertEqual(run["text"], text[run["role"]], run["role"])
        self.assert_report_matches_pixels(self.out, report)

    def test_the_exclamation_mark_really_reaches_the_pixels(self) -> None:
        """同一字号下多一个「！」，引导语的墨就宽出一个感叹号的位置。"""
        plain = self.root / "plain.png"
        marked = self.root / "marked.png"
        base = ("--focus", "推髋", "--lead")
        report_plain = self.compose_ok(*base, "换Beta", out=plain)
        report_marked = self.compose_ok(*base, "换Beta！", out=marked)
        lead_size = self.run_of(report_plain, "lead")["size"]
        self.assertEqual(self.run_of(report_marked, "lead")["size"], lead_size)
        wide = ink_box(marked, self.run_of(report_marked, "lead")["bbox"])
        narrow = ink_box(plain, self.run_of(report_plain, "lead")["bbox"])
        self.assertGreaterEqual((wide[2] - wide[0]) - (narrow[2] - narrow[0]), 0.3 * lead_size)  # 至少多出 0.3 个字宽

    def test_multi_line_text_is_an_input_error(self) -> None:
        for role in ("--focus", "--lead", "--subtitle", "--series"):
            done = self.compose("--focus", "力量流动", role, "两行\n文字")
            self.assertEqual(done.returncode, INPUT_ERROR, role)
            self.assertFalse(self.out.exists())


class ColorAndFontTest(ComposeCase):
    def test_route_color_names_and_hex_both_work(self) -> None:
        for accent, expected in (("绿", "#7CE24F"), ("#7CE24F", "#7CE24F"), ("黑色", "#111111")):
            report = self.compose_ok("--focus", "力量流动", "--accent", accent)
            self.assertEqual(self.run_of(report, "focus")["fill"], expected, accent)

    def test_light_route_colors_switch_the_focus_word_to_dark_ink(self) -> None:
        for accent in ("白", "灰", "FFFFFF"):
            report = self.compose_ok("--focus", "力量流动", "--accent", accent)
            fill = self.run_of(report, "focus")["fill"]
            red, green, blue = (int(fill[index:index + 2], 16) for index in (1, 3, 5))
            self.assertLess((red + green + blue) / 3, 96, (accent, fill))  # 深色：白字细描边压得住

    def test_unknown_route_color_is_an_input_error(self) -> None:
        done = self.compose("--focus", "力量流动", "--accent", "荧光")
        self.assertEqual(done.returncode, INPUT_ERROR)
        self.assertIn("--accent", done.stderr)

    def test_missing_glyph_is_an_error_not_a_tofu_box(self) -> None:
        latin = first_font("latin")
        if latin is None:
            self.skipTest("这台机器上找不到纯拉丁字体")
        done = run("--plate", str(self.plate), "--out", str(self.out), "--font", str(latin), "--focus", "力量流动")
        self.assertEqual(done.returncode, LAYOUT_FAILED, done.stdout + done.stderr)
        self.assertIn("力", done.stderr)
        self.assertIn("--font", done.stderr)
        self.assertFalse(self.out.exists())

    def test_missing_font_file_is_an_error(self) -> None:
        done = self.compose("--focus", "力量流动", "--font", str(self.root / "nofont.ttf"))
        self.assertEqual(done.returncode, LAYOUT_FAILED)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
