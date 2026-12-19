"""派生主片作为合集的源：sources[].media 指向主片 Guard 的媒体描述（按内容识别的 JSON 文档）时，核对媒体描述、
遮挡审计与最终文件 SHA-256，计划里原样内嵌这份媒体描述；钩子从同一媒体截取、同画幅、不带 HUD。

只测公开接口（命令行）：Guard 的产物目录（main.mp4、media.json、occlusion_audit.json）由 support.py 按生产者
契约的形状现写，不调真实 Guard。
"""
import tempfile
import unittest
from pathlib import Path

from support import (FIXTURES, make_project, norm, read_json, run_cli, schema,
                     single_route_list, validate, write_derived, write_json, AUDIT_FIXTURE)


class DerivedFilmTests(unittest.TestCase):
    """抱石那条线路的源换成 Guard 的派生主片：<root>/derived/main/。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = make_project(Path(tmp.name))
        self.root = self.project["project"]
        self.derived = write_derived(self.root)

    def derived_list(self, **route):
        """最小清单，源换成派生主片的媒体描述（项目内相对路径）。"""
        collection = single_route_list()
        collection["sources"][0]["media"] = "derived/main/media.json"
        collection["routes"][0].update(route)
        return collection

    def build(self, collection, *extra):
        write_json(self.project["list_path"], collection)
        return run_cli("build_plan", self.project["list_path"], *extra)

    def test_a_source_may_be_a_guard_descriptor_and_the_plan_embeds_it_verbatim(self):
        """身份记录里没有这份媒体也收：派生主片有自己的身份链。计划里的源就是媒体描述本身，一字不改。"""
        result = self.build(self.derived_list())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = read_json(self.project["plan_path"])
        validate(plan, schema("climbing-jianying-draft", "chapter_plan_v1.schema.json"))
        self.assertEqual(plan["sources"], [{"id": "boulder", "kind": "source",
                                            "media": self.derived["descriptor"]}])
        self.assertEqual(plan["segments"], [{"id": "black-v3_c01", "src": "boulder", "in": 5.55,
                                             "out": 28.38, "role": "main"}])
        # 字幕与词级账本仍来自清单指的字幕目录
        self.assertEqual(norm(plan["captions"][0]["file"]),
                         norm(self.root / "subs" / "boulder" / "cues.json"))

    def test_the_descriptor_is_recognised_by_its_content_not_its_extension(self):
        """Guard 的描述文件叫什么无所谓：内容是 JSON 文档就按媒体描述核对，不看后缀。"""
        collection = self.derived_list()
        collection["sources"][0]["media"] = "derived/main/media.descriptor"
        (self.derived["dir"] / "media.descriptor").write_bytes(self.derived["descriptor_path"].read_bytes())
        result = self.build(collection)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(read_json(self.project["plan_path"])["sources"][0]["media"], self.derived["descriptor"])

    def test_a_derived_source_keeps_the_fit_passthrough(self):
        """派生主片与本地副本一样可以声明 fit：原样进计划的源条目。"""
        fit = {"mode": "fill", "anchor": [1080, 1920]}
        collection = self.derived_list()
        collection["sources"][0]["fit"] = fit
        result = self.build(collection)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        source = read_json(self.project["plan_path"])["sources"][0]
        self.assertEqual((source["fit"], source["media"]), (fit, self.derived["descriptor"]))

    def test_a_hook_cuts_from_the_derived_film_like_from_a_local_copy(self):
        """钩子从同一条线路的同一份派生主片截取：同画幅、不带 HUD（没有叠加片段绑在钩子上）。"""
        collection = self.derived_list()
        collection["opening"] = {"hooks": [{"source": "boulder", "in": 20.0, "out": 23.0}]}
        result = self.build(collection)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        plan = read_json(self.project["plan_path"])
        self.assertEqual([(s["id"], s["src"], s["in"], s["out"], s["role"]) for s in plan["segments"]],
                         [("hook_01", "boulder", 20.0, 23.0, "hook"),
                          ("black-v3_c01", "boulder", 5.55, 28.38, "main")])
        self.assertNotIn("overlays", plan)
        self.assertEqual(plan["sources"], [{"id": "boulder", "kind": "source",
                                            "media": self.derived["descriptor"]}])


class DerivedFilmRejectionTests(DerivedFilmTests):
    """派生主片读不了退出码 2；哈希、模式与语义对不上退出码 1（清单不合规）；都不写 plan。"""

    def assert_stops(self, code, *fragments):
        result = self.build(self.derived_list())
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        for fragment in fragments:
            self.assertIn(fragment, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(self.project["plan_path"].exists())
        if code == 1:
            self.assertIn("合集清单不合规，未写计划", result.stdout)
        else:
            self.assertNotIn("合集清单不合规", result.stdout)
        return result

    def test_read_failures_exit_2(self):
        """描述缺失、描述坏掉、所指的派生主片不在、审计缺失或坏掉：都是上游产物读不了。"""
        cases = ("missing_descriptor", "malformed_descriptor", "missing_film",
                 "missing_audit", "malformed_audit", "audit_not_object")
        for case in cases:
            with self.subTest(case=case):
                if case == "missing_descriptor":
                    self.derived["descriptor_path"].unlink()
                elif case == "malformed_descriptor":
                    self.derived["descriptor_path"].write_text("{not-json", encoding="utf-8")
                elif case == "missing_film":
                    self.derived["media_path"].unlink()
                elif case == "missing_audit":
                    self.derived["audit_path"].unlink()
                elif case == "malformed_audit":
                    self.derived["audit_path"].write_text("{not-json", encoding="utf-8")
                else:
                    write_json(self.derived["audit_path"], ["not", "an object"])
                self.assert_stops(2, "sources[0] (boulder)")
                self.derived = write_derived(self.root)          # 夹具复原，下一个用例从头来

    def test_a_sha_that_does_not_match_the_film_exits_1(self):
        """媒体描述里的 sha256 与实际字节不符（派生主片重出过、描述没跟上）：清单不合规。"""
        descriptor = dict(self.derived["descriptor"], sha256="f" * 64)
        write_json(self.derived["descriptor_path"], descriptor)
        self.assert_stops(1, "sources[0] (boulder): 派生主片", "sha256 与媒体描述 media.json 不一致",
                          "描述 %s" % ("f" * 64))

    def test_the_audit_must_be_a_passed_main_audit_of_these_bytes(self):
        """mode、passed、decode.complete、video_sha256 逐项核对，哪项不对都点名。契约自己拦得住的
        （passed 为 true 却解码不完整）在查形状时就拦下，同样退出码 1。"""
        audit = self.derived["audit"]
        cases = (
            # 一份合规的难点段审计（explain-render 的 crux 夹具）：形状合法，但不是主片模式的
            ("crux_audit", lambda: read_json(AUDIT_FIXTURE), "mode 是 crux，不是 main"),
            ("not_passed", lambda: dict(audit, passed=False), "实测审计未通过"),
            ("decode_incomplete", lambda: dict(audit, passed=False,
                                               decode=dict(audit["decode"], complete=False)),
             "没有完整解码记录"),
            ("other_film", lambda: dict(audit, video_sha256="f" * 64),
             "video_sha256 与派生主片实际字节不一致"),
        )
        for case, rewritten, fragment in cases:
            with self.subTest(case=case):
                write_json(self.derived["audit_path"], rewritten())
                self.assert_stops(1, "sources[0] (boulder)", fragment)

        write_json(self.derived["audit_path"], dict(audit, decode=dict(audit["decode"], complete=False)))
        self.assert_stops(1, "遮挡审计 occlusion_audit.json 不符合 climbing_occlusion_audit_v1",
                          "$.decode.complete")

    def test_descriptor_and_audit_must_match_their_producer_contracts(self):
        """描述按 climbing-media-prep 的契约、审计按 climbing-explain-render 的契约查形状；自写的审计不收。"""
        descriptor = dict(self.derived["descriptor"])
        del descriptor["fps"]
        write_json(self.derived["descriptor_path"], descriptor)
        self.assert_stops(1, "派生媒体描述 media.json 不符合 media_description.schema.json",
                          "schema: $：'fps' is a required property")

        write_json(self.derived["descriptor_path"], self.derived["descriptor"])
        audit = dict(self.derived["audit"])
        del audit["encoded"]
        write_json(self.derived["audit_path"], audit)
        self.assert_stops(1, "遮挡审计 occlusion_audit.json 不符合 climbing_occlusion_audit_v1",
                          "schema: $：'encoded' is a required property")

    def test_every_bad_derived_source_is_listed_at_once(self):
        """两份派生主片都对不上：一次列全。"""
        white = write_derived(self.root, name="white")
        for found in (self.derived, white):
            write_json(found["descriptor_path"], dict(found["descriptor"], sha256="f" * 64))
        collection = read_json(FIXTURES / "collection_list.valid.json")
        collection["sources"][0]["media"] = "derived/main/media.json"
        collection["sources"][1]["media"] = "derived/white/media.json"
        result = self.build(collection)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("sources[0] (boulder): 派生主片", result.stdout)
        self.assertIn("sources[1] (difficulty): 派生主片", result.stdout)
        self.assertFalse(self.project["plan_path"].exists())


if __name__ == "__main__":
    unittest.main()
