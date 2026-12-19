"""lexicon.py：攀岩词典 DICT.md + 项目 fixes.json → glossary.txt + corrections.json。

用法：python -B -m unittest discover -s skills/capabilities/climbing-transcribe/tests
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from support import load_script, read_json, run_cli, write, write_json

lexicon = load_script("lexicon")

DICT = """# 攀岩术语与专有名词

## 线路 / 人名
Tiffany · 霜老师

## 口播高频术语
三点平衡 · 贴墙 · 挂脚

## 纠错映射（whisper 错听 => 规范词）
点墙 => 蹬墙
推宽 => 推髋
"""


class LexiconTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def dict_file(self, text: str = DICT) -> Path:
        return write(self.tmp / "DICT.md", text)


class GlossaryFromDict(LexiconTest):
    def test_hot_terms_come_before_route_names(self):
        """两节热词都进 glossary：口播高频术语在前、线路/人名在后。"""
        built = lexicon.build(self.dict_file(), [])
        self.assertEqual(built["glossary"], ["三点平衡", "贴墙", "挂脚", "Tiffany", "霜老师"])

    def test_annotations_single_chars_and_bare_numbers_are_dropped(self):
        """括注只给人看；单字与纯数字不是热词。"""
        text = DICT.replace(
            "Tiffany · 霜老师",
            "Tiffany 蓝 5.10b（mellow 十一月新线）· 2026 · 黑色 5.10a · V2")
        built = lexicon.build(self.dict_file(text), [])
        self.assertEqual(built["glossary"],
                         ["三点平衡", "贴墙", "挂脚", "Tiffany", "5.10b", "黑色", "5.10a", "V2"])


class SectionsFromDict(LexiconTest):
    def test_each_glossary_word_remembers_its_dictionary_section(self):
        """glossary 里每个词记着它来自哪一节：口播高频术语是「术语」、线路 / 人名是「专名」、
        项目 fixes.json 的热词是「项目」（词典管不到它属于哪一节）。项目里重复写了词典的词，
        仍按词典的节算：词的身份来自词典，不因项目又抄了一遍而变。"""
        fixes = write_json(self.tmp / "fixes.json", {"glossary": ["黑 V3", "贴墙"]})
        built = lexicon.build(self.dict_file(), [fixes])
        self.assertEqual(built["glossary"], ["V3", "贴墙", "三点平衡", "挂脚", "Tiffany", "霜老师"])
        self.assertEqual(built["sections"], {
            "V3": "项目", "贴墙": "术语", "三点平衡": "术语", "挂脚": "术语",
            "Tiffany": "专名", "霜老师": "专名"})

    def test_a_word_listed_in_both_dictionary_sections_is_a_term(self):
        """同一个词两节都写了：按口播高频术语算（它在 glossary 里也排在前）。"""
        text = DICT.replace("Tiffany · 霜老师", "Tiffany · 霜老师 · 挂脚")
        built = lexicon.build(self.dict_file(text), [])
        self.assertEqual(built["sections"]["挂脚"], "术语")


class CorrectionsFromDict(LexiconTest):
    def test_correction_lines_become_mapping_in_file_order(self):
        """「错 => 对」逐行进 corrections，顺序照文件（引擎按顺序套用规则）。"""
        built = lexicon.build(self.dict_file(), [])
        self.assertEqual(built["corrections"], {"点墙": "蹬墙", "推宽": "推髋"})
        self.assertEqual(list(built["corrections"]), ["点墙", "推宽"])

    def test_line_without_arrow_is_reported_with_its_line_number(self):
        """纠错映射节里混进散文行：报行号，不静默跳过。"""
        text = DICT.replace("推宽 => 推髋", "推宽写成推髋")
        with self.assertRaisesRegex(lexicon.LexiconError, "第 11 行.*推宽写成推髋"):
            lexicon.build(self.dict_file(text), [])

    def test_same_mishearing_with_two_targets_is_rejected(self):
        """同一个错听写成两个规范词就是两份真相：拒绝，并指出行号。"""
        text = DICT + "点墙 => 点墙\n"
        with self.assertRaisesRegex(lexicon.LexiconError, "点墙"):
            lexicon.build(self.dict_file(text), [])

    def test_identity_mapping_in_dict_is_rejected(self):
        """「a => a」不是纠错；要识别它该放进热词节。"""
        text = DICT.replace("推宽 => 推髋", "贴墙 => 贴墙")
        with self.assertRaisesRegex(lexicon.LexiconError, "热词"):
            lexicon.build(self.dict_file(text), [])


class FixesFile(LexiconTest):
    def test_bare_mapping_adds_corrections_and_overrides_the_dict(self):
        """fixes.json 直接写 {错: 对}；与词典同键时以项目为准。"""
        fixes = write_json(self.tmp / "fixes.json", {"实地": "10d", "推宽": "推髋宽"})
        built = lexicon.build(self.dict_file(), [fixes])
        self.assertEqual(built["corrections"],
                         {"点墙": "蹬墙", "推宽": "推髋宽", "实地": "10d"})

    def test_envelope_glossary_terms_lead_and_are_not_duplicated(self):
        """信封写法的 glossary 是项目热词：排在词典热词之前；与词典重复的词只留靠前的那次。"""
        fixes = write_json(self.tmp / "fixes.json",
                           {"glossary": ["黑 V3", "贴墙"], "corrections": {"实地": "10d"}})
        built = lexicon.build(self.dict_file(), [fixes])
        self.assertEqual(built["glossary"],
                         ["V3", "贴墙", "三点平衡", "挂脚", "Tiffany", "霜老师"])
        self.assertEqual(built["corrections"],
                         {"点墙": "蹬墙", "推宽": "推髋", "实地": "10d"})

    def test_identity_in_fixes_switches_off_a_global_rule(self):
        """项目里写「错: 错」等于关掉词典的那条通用纠错。"""
        fixes = write_json(self.tmp / "fixes.json", {"推宽": "推宽"})
        built = lexicon.build(self.dict_file(), [fixes])
        self.assertEqual(built["corrections"], {"点墙": "蹬墙", "推宽": "推宽"})

    def test_bad_fixes_files_are_rejected_with_the_file_name(self):
        """读不出、不是对象、混进不认识的键、值不是字符串：都报文件名。"""
        cases = {
            "not json": "实地=10d",
            "not an object": ["实地", "10d"],
            "stray envelope key": {"glossary": [], "fixes": {"实地": "10d"}},
            "value not a string": {"实地": 10},
            "glossary not a list": {"glossary": "实地", "corrections": {}},
        }
        for label, content in cases.items():
            with self.subTest(label):
                text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
                path = write(self.tmp / "fixes.json", text)
                with self.assertRaisesRegex(lexicon.LexiconError, "fixes.json"):
                    lexicon.build(self.dict_file(), [path])
        with self.assertRaisesRegex(lexicon.LexiconError, "missing.json"):
            lexicon.build(self.dict_file(), [self.tmp / "missing.json"])

    def test_dict_without_known_sections_or_unreadable_is_rejected(self):
        """传错文件（没有可识别的节）或读不出来：报文件名。"""
        other = write(self.tmp / "NOTES.md", "# 笔记\n## 待办\n买镁粉\n")
        with self.assertRaisesRegex(lexicon.LexiconError, "NOTES.md.*节"):
            lexicon.build(other, [])
        with self.assertRaisesRegex(lexicon.LexiconError, "missing.md"):
            lexicon.build(self.tmp / "missing.md", [])

    def test_deprecated_and_unknown_sections_are_skipped(self):
        """initial-prompt 节已废弃、别的节不认识：都不进产物，也不报错。"""
        text = DICT + ("## 转录 initial-prompt\n这是一系列攀岩教学视频的口播\n"
                       "## 备注\n视频专属词留在项目 fixes.json\n")
        built = lexicon.build(self.dict_file(text), [])
        self.assertEqual(built["glossary"], ["三点平衡", "贴墙", "挂脚", "Tiffany", "霜老师"])
        self.assertEqual(built["corrections"], {"点墙": "蹬墙", "推宽": "推髋"})

    def test_mishearing_inside_a_hot_word_is_flagged(self):
        """错听「点墙」是热词「点墙平衡」的一部分：说到那个词就会被改写，必须提示。"""
        text = DICT.replace("挂脚", "挂脚 · 点墙平衡")
        built = lexicon.build(self.dict_file(text), [])
        self.assertTrue(any("点墙平衡" in note and "点墙 => 蹬墙" in note for note in built["notices"]),
                        built["notices"])

    def test_mishearing_that_is_itself_a_hot_word_is_flagged(self):
        """错听恰好是一个热词：同样提示。"""
        text = DICT.replace("挂脚", "挂脚 · 推宽")
        built = lexicon.build(self.dict_file(text), [])
        self.assertTrue(any("推宽 => 推髋" in note for note in built["notices"]), built["notices"])


class LexiconCli(LexiconTest):
    def out(self, name):
        return self.tmp / name / "lexicon"

    def test_cli_writes_terms_on_one_line_and_flat_corrections(self):
        """glossary.txt 是一行、顿号分隔（引擎把文件开头原样当 whisper 的提示词，
        一行一个词的清单会让 whisper 输出乱码——冒烟实测）；corrections.json 是扁平映射。"""
        fixes = write_json(self.tmp / "fixes.json", {"实地": "10d"})
        result = run_cli("lexicon", "--dict", str(self.dict_file()), "--fixes", str(fixes),
                         "--outdir", str(self.out("subs")))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.out("subs") / "glossary.txt").read_bytes(),
                         "三点平衡、贴墙、挂脚、Tiffany、霜老师\n".encode("utf-8"))
        self.assertEqual(read_json(self.out("subs") / "corrections.json"),
                         {"点墙": "蹬墙", "推宽": "推髋", "实地": "10d"})

    def test_cli_writes_sections_json_next_to_the_glossary(self):
        """sections.json 与 glossary.txt 并排：{词: 分节} 的扁平对象，词序与 glossary.txt 一致。
        引擎不读它；highlight.py 按它给术语高亮的命中标分节。"""
        result = run_cli("lexicon", "--dict", str(self.dict_file()),
                         "--outdir", str(self.out("subs")))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(read_json(self.out("subs") / "sections.json"),
                         {"三点平衡": "术语", "贴墙": "术语", "挂脚": "术语",
                          "Tiffany": "专名", "霜老师": "专名"})
        self.assertEqual(list(read_json(self.out("subs") / "sections.json")),
                         (self.out("subs") / "glossary.txt").read_text(
                             encoding="utf-8").strip().split("、"))

    def test_cli_exit_1_names_the_offending_line(self):
        """词典格式错：退出码 1，stderr 指到行。"""
        bad = write(self.tmp / "bad.md", "# 词典\n\n## 纠错映射\n推宽写成推髋\n")
        result = run_cli("lexicon", "--dict", str(bad), "--outdir", str(self.out("subs")))
        self.assertEqual(result.returncode, 1)
        self.assertIn("第 4 行", result.stderr)

    def test_cli_warns_about_deprecated_section(self):
        """还留着 initial-prompt 节：不报错，但提示它已废弃、不会被用到。"""
        dict_file = self.dict_file(DICT + "## 转录 initial-prompt\n这是一系列攀岩教学视频\n")
        result = run_cli("lexicon", "--dict", str(dict_file), "--outdir", str(self.out("subs")))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("initial-prompt", result.stderr)

    def test_cli_dict_falls_back_to_workspace_env(self):
        """--dict 省略时取 CLIMBING_WORKSPACE 下的 DICT.md；两处都没有就退出码 1 并说明。"""
        workspace = self.tmp / "ws"
        write(workspace / "DICT.md", DICT)
        env = {**os.environ, "CLIMBING_WORKSPACE": str(workspace)}
        result = run_cli("lexicon", "--outdir", str(self.out("subs")), env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.out("subs") / "glossary.txt").is_file())
        env.pop("CLIMBING_WORKSPACE")
        result = run_cli("lexicon", "--outdir", str(self.out("other")), env=env)
        self.assertEqual(result.returncode, 1)
        self.assertIn("CLIMBING_WORKSPACE", result.stderr)
        self.assertFalse(self.out("other").exists())


class PromptWindow(LexiconTest):
    def test_only_whole_terms_inside_first_300_chars_reach_the_prompt(self):
        """引擎只拿 glossary 前 300 字当 initial_prompt：数得清有几个完整的词进了窗口。"""
        terms = [f"词{index:02d}" for index in range(101)]        # 每词连顿号 4 字
        self.assertEqual(lexicon.terms_in_prompt(terms, limit=300), (75, 101))
        self.assertEqual(lexicon.terms_in_prompt(terms, limit=301), (75, 101))

    def test_term_ending_exactly_at_the_limit_counts_as_inside(self):
        """两个字的词连顿号占 3 字：第 100 个词正好收在第 299 字，算进了窗口。"""
        self.assertEqual(lexicon.terms_in_prompt(["重心"] * 200, limit=299), (100, 200))
        self.assertEqual(lexicon.terms_in_prompt(["重心"] * 200, limit=298), (99, 200))


if __name__ == "__main__":
    unittest.main()
