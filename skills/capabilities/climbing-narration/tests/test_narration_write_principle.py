"""write_principle.py 的接缝：原理草稿经校验落盘为 principle.json 与 script.json，只通过命令行与产物观察。

草稿里的引文取自 narration_fixtures 里合成的页文本；缓存由 setUp 里的 extract 建好。
"""
from __future__ import annotations

import json
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from narration_fixtures import WorkspaceCase  # noqa: E402
from test_narration_schema import PRINCIPLE, SCRIPT, errors_for  # noqa: E402

ROLES = ("hook", "step1", "step2", "zoom", "step3", "principle")


def sample_principle() -> dict:
    """一份合规的草稿：三条引用分别落在三页合成文本上。"""
    return {
        "schema": "climbing_principle_v1",
        "id": "drop_knee",
        "name_zh": "折膝",
        "name_en": "Drop knee",
        "hook": "为什么折膝能让身体贴住岩壁？",
        "principle_short": "髋转向岩壁，重心压回支撑面",
        "principle": "折膝是把扭转做到极端：髋再往岩壁转过去，身体不必靠手臂硬拉就能贴近岩壁。",
        "steps": [
            {"t": "转髋", "d": "髋转向岩壁，增加伸手距离", "focus": ["hips"], "zoom": 1.8},
            {"t": "折膝", "d": "膝盖越过脚点的高度向内下压", "focus": ["lf", "hips"], "focus_at": "peak"},
            {"t": "省力", "d": "高脚点上用折膝更省力", "focus": "com"},
        ],
        "basis": "book",
        "citations": [
            {"book": "climbing-bible", "page": 2, "quote": "Turn the hips into the wall to reach further."},
            {"book": "climbing-bible", "page": 4, "quote": "loads the hip in internal rotation"},
            {"book": "climbing-bible-practical-exercises", "page": 1,
             "quote": "twisting and drop knees on a slab"},
        ],
        "coach": {
            "cue": "膝盖去找脚点，不是去找墙",
            "common_error": "只转肩膀不转髋，重心还挂在门外",
            "drill": "同一条线爬两遍，一遍正对、一遍折膝",
        },
    }


class WritePrincipleTest(WorkspaceCase):
    def setUp(self) -> None:
        super().setUp()
        code, out, err = self.run_cli("book_pages.py", "extract", "--catalog", str(self.ws.catalog),
                                      "--books-dir", str(self.ws.books_dir))
        self.assertEqual(code, 0, out + err)
        self.narration = self.ws.root / "project" / "narration"
        self.draft_file = self.ws.root / "draft.json"

    def write(self, draft, *extra: str):
        self.draft_file.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
        return self.run_cli("write_principle.py", str(self.draft_file), "--out-dir", str(self.narration),
                            "--catalog", str(self.ws.catalog), "--books-dir", str(self.ws.books_dir), *extra)

    def principle(self) -> dict:
        return json.loads((self.narration / "principle.json").read_text(encoding="utf-8"))

    def script(self) -> dict:
        return json.loads((self.narration / "script.json").read_text(encoding="utf-8"))

    def test_a_traceable_draft_lands_as_principle_and_script(self) -> None:
        draft = sample_principle()
        code, out, err = self.write(draft)
        self.assertEqual(code, 0, out + err)
        principle, script = self.principle(), self.script()
        # 草稿原样落盘，只多出一条按引用生成的来源串
        self.assertEqual({key: principle[key] for key in draft}, draft)
        self.assertEqual(principle["citation"], "《攀岩圣经》p.2、p.4；《攀岩圣经·实用练习》p.1")
        self.assertEqual(errors_for(PRINCIPLE, principle), [])
        self.assertEqual(errors_for(SCRIPT, script), [])
        self.assertEqual([cue["role"] for cue in script["cues"]], list(ROLES))
        self.assertEqual([cue["text"] for cue in script["cues"]], [
            draft["hook"], draft["steps"][0]["d"], draft["steps"][1]["d"], draft["coach"]["cue"],
            draft["steps"][2]["d"], draft["principle"]])
        self.assertEqual(script["cues"][1], {"role": "step1", "text": draft["steps"][0]["d"],
                                              "focus": ["hips"], "zoom": 1.8})
        self.assertEqual(script["cues"][2], {"role": "step2", "text": draft["steps"][1]["d"],
                                              "focus": ["lf", "hips"], "focus_at": "peak"})
        self.assertEqual(script["cues"][3], {"role": "zoom", "text": draft["coach"]["cue"]})
        self.assertEqual((script["principle_id"], script["citation"]), ("drop_knee", principle["citation"]))

    def test_quote_matching_ignores_case_spacing_and_hyphen_style(self) -> None:
        draft = sample_principle()
        draft["citations"][1]["quote"] = "The  DROP-KNEE position loads the HIP"
        code, out, err = self.write(draft)
        self.assertEqual(code, 0, out + err)

    def test_a_quote_across_two_pages_needs_page_to(self) -> None:
        draft = sample_principle()
        draft["citations"] = [{"book": "climbing-bible", "page": 2, "page_to": 3,
                               "quote": "A drop knee is an extreme twist. Pushing the knee down"}]
        code, out, err = self.write(draft)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.principle()["citation"], "《攀岩圣经》p.2–3")
        del draft["citations"][0]["page_to"]
        code, out, err = self.write(draft)
        self.assertEqual(code, 2, out + err)
        self.assertIn("citations[0]", err)

    def test_a_quote_that_is_not_on_the_cited_page_is_refused(self) -> None:
        """编出来的引文、挪了页码的引文，都落不了盘。"""
        for citation in ({"book": "climbing-bible", "page": 5, "quote": "Turn the hips into the wall"},
                         {"book": "climbing-bible", "page": 2, "quote": "The climber jumps for the next hold."},
                         {"book": "climbing-bible", "page": 2, "quote": "Turn the hips into the wall to reach further and further"}):
            with self.subTest(citation=citation):
                draft = sample_principle()
                draft["citations"] = [citation]
                code, out, err = self.write(draft)
                self.assertEqual(code, 2, out + err)
                self.assertIn("citations[0]", err)
                self.assertIn("book_pages.py page", err)
        self.assertFalse(self.narration.exists())

    def test_citations_must_point_at_a_licensed_cached_book_and_a_real_page(self) -> None:
        for citation, code, hint in (
                ({"book": "climbing-bible", "page": 99, "quote": "Turn the hips"}, 2, "共 6 页"),
                ({"book": "climbing-bible", "page": 4, "page_to": 2, "quote": "loads the hip"}, 2, "page_to"),
                ({"book": "nobody", "page": 1, "quote": "x"}, 2, "书源清单里没有「nobody」"),
                ({"book": "training-for-bouldering-102", "page": 1, "quote": "Drop knee advice"}, 2, "book_catalog.json")):
            with self.subTest(citation=citation):
                draft = sample_principle()
                draft["citations"] = [citation]
                code_out, out, err = self.write(draft)
                self.assertEqual(code_out, code, out + err)
                self.assertIn(hint, err)
        (self.ws.cache_dir / "climbing-bible-practical-exercises.pages.jsonl").unlink()
        code, out, err = self.write(sample_principle())
        self.assertEqual(code, 3, out + err)
        self.assertIn("book_pages.py extract", err)

    def test_citation_is_derived_not_hand_written(self) -> None:
        draft = sample_principle()
        draft["citation"] = "《攀岩圣经》p.2"
        code, out, err = self.write(draft)
        self.assertEqual(code, 2, out + err)
        self.assertIn("citation", err)
        draft["citation"] = "《攀岩圣经》p.2、p.4；《攀岩圣经·实用练习》p.1"
        code, out, err = self.write(draft)
        self.assertEqual(code, 0, out + err)
        # 没有中文名的书用原名
        draft["citations"] = [{"book": "mountain-craft-1920", "page": 2, "quote": "beneath the level of the foot"}]
        code, out, err = self.write(draft)
        self.assertEqual(code, 2, out + err)      # 手写的 citation 与新的引用对不上
        del draft["citation"]
        code, out, err = self.write(draft)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.principle()["citation"], "《Mountain Craft》p.2")

    def test_the_zoom_cue_exists_exactly_when_the_coach_cue_does(self) -> None:
        draft = sample_principle()
        draft.pop("coach")
        code, out, err = self.write(draft)
        self.assertEqual(code, 0, out + err)
        self.assertEqual([cue["role"] for cue in self.script()["cues"]],
                         ["hook", "step1", "step2", "step3", "principle"])
        draft = sample_principle()
        draft["coach"] = {"common_error": "只转肩膀不转髋"}
        code, out, err = self.write(draft)
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("zoom", [cue["role"] for cue in self.script()["cues"]])

    def test_fewer_steps_leave_no_placeholders(self) -> None:
        draft = sample_principle()
        draft["steps"] = draft["steps"][:1]
        draft["coach"] = {"cue": "膝盖去找脚点"}
        code, out, err = self.write(draft)
        self.assertEqual(code, 0, out + err)
        self.assertEqual([cue["role"] for cue in self.script()["cues"]], ["hook", "step1", "zoom", "principle"])

    def test_all_optional_cues_can_be_omitted_together(self) -> None:
        draft = sample_principle()
        draft["steps"] = draft["steps"][:1]
        draft.pop("coach")
        code, out, err = self.write(draft)
        self.assertEqual(code, 0, out + err)
        self.assertEqual([cue["role"] for cue in self.script()["cues"]],
                         ["hook", "step1", "principle"])
        self.assertEqual(len(self.script()["cues"]), 3)

    def test_general_biomechanics_fallback_needs_no_cache_and_no_page(self) -> None:
        """兜底稿没有引用可核：缓存删了也照样落盘，citation 固定写通用生物力学。"""
        shutil.rmtree(self.ws.cache_dir)
        draft = sample_principle()
        draft.update(basis="general_biomechanics", citations=[])
        code, out, err = self.write(draft)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.principle()["citation"], "通用生物力学")
        self.assertEqual(self.principle()["citations"], [])
        self.assertEqual(errors_for(PRINCIPLE, self.principle()), [])
        self.assertEqual(self.script()["citation"], "通用生物力学")

    def test_a_draft_that_breaks_the_contract_is_refused_with_the_field_named(self) -> None:
        for change, hint in (
                ({"steps": sample_principle()["steps"] * 2}, "steps"),
                ({"hook": "  "}, "hook"),
                ({"dur": 2.0}, "dur"),
                ({"basis": "general_biomechanics"}, "citations")):
            with self.subTest(change=change):
                draft = sample_principle()
                draft.update(change)
                code, out, err = self.write(draft)
                self.assertEqual(code, 2, out + err)
                self.assertIn(hint, err)
                self.assertFalse(self.narration.exists())
        draft = sample_principle()
        draft["steps"][0]["zoom"] = 3
        code, out, err = self.write(draft)
        self.assertEqual(code, 2, out + err)
        self.assertIn("steps/0/zoom", err)
        code, out, err = self.write([{"role": "hook", "text": "不是对象"}])
        self.assertEqual(code, 2, out + err)

    def test_a_missing_or_unreadable_draft_is_a_usage_error(self) -> None:
        code, out, err = self.run_cli("write_principle.py", str(self.ws.root / "nope.json"),
                                      "--out-dir", str(self.narration), "--catalog", str(self.ws.catalog))
        self.assertEqual(code, 2, out + err)
        self.draft_file.write_text("{not json", encoding="utf-8")
        code, out, err = self.run_cli("write_principle.py", str(self.draft_file), "--out-dir", str(self.narration),
                                      "--catalog", str(self.ws.catalog))
        self.assertEqual(code, 2, out + err)


if __name__ == "__main__":
    unittest.main()
