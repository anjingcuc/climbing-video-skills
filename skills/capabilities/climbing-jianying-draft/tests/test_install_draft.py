# -*- coding: utf-8 -*-
"""install_draft.py：暂存草稿 → 剪映草稿库。

草稿库在本测试里是一个临时目录，带一份首页索引 root_meta_info.json；
剪映一旦打开过草稿（目录里出现它自己的文件），那份草稿就归用户，永不覆盖。
"""
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _support
import install_draft

THREE = ("draft_content.json", "draft_info.json", "draft_meta_info.json")
NAME = "冒烟草稿"


class InstallDraftCliTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root, self.plan = _support.make_project(
            Path(self._tmp.name) / "project")
        self.plan_path = self.root / "draft" / "plan.json"
        self.staging = self.root / "draft" / "staging"
        result = _support.run_cli("build_draft.py", "--plan", self.plan_path)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.library = Path(self._tmp.name) / "drafts"
        self.index = self.library / "root_meta_info.json"
        _support.write_json(self.index, {"all_draft_store": [{
            "draft_name": "旧草稿",
            "draft_fold_path": str(self.library / "旧草稿").replace("\\", "/"),
            "tm_draft_create": 1_700_000_000_000_000,
            "tm_draft_modified": 1_700_000_000_000_000}]})

    def install(self, *extra, env=None):
        return _support.run_cli("install_draft.py", self.staging,
                                "--drafts-root", self.library, *extra, env=env)

    def installed(self, name=NAME):
        return self.library / name

    def index_entries(self):
        return _support.read_json(self.index)["all_draft_store"]

    def entry_for(self, name=NAME):
        fold = str(self.installed(name)).replace("\\", "/")
        return [entry for entry in self.index_entries()
                if str(entry.get("draft_fold_path", "")).replace("\\", "/") == fold]

    def test_install_copies_the_draft_under_the_requested_name(self):
        """三份 JSON 装进 <草稿库>/<草稿名>/，名字与路径都指向安装位置；
        timeline.json 是装配记录，不进草稿库；暂存草稿原样不动。"""
        result = self.install("--name", NAME)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        target = self.installed()
        for name in THREE:
            self.assertTrue((target / name).is_file(), name)
        self.assertFalse((target / "timeline.json").exists())
        self.assertEqual(
            sorted(path.name for path in target.iterdir()), sorted(THREE))

        content = _support.read_json(target / "draft_content.json")
        self.assertEqual(content["name"], NAME)
        self.assertEqual(_support.read_json(target / "draft_info.json")["name"], NAME)
        meta = _support.read_json(target / "draft_meta_info.json")
        self.assertEqual(meta["draft_name"], NAME)
        self.assertEqual(Path(meta["draft_fold_path"]), target)
        self.assertEqual(Path(meta["draft_root_path"]), self.library)
        for key in ("tm_draft_create", "tm_draft_modified"):
            self.assertIsInstance(meta[key], int)       # 微秒，16 位
            self.assertGreater(meta[key], 10 ** 15)
        self.assertNotEqual(
            _support.read_json(self.staging / "draft_content.json")["name"], NAME)

    def test_install_upserts_the_home_list_index(self):
        """首页列表的事实源是草稿库根的 root_meta_info.json：装进去就要有条目，
        时间戳是微秒，已有的别的条目不动。"""
        before = self.index_entries()
        result = self.install("--name", NAME)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        entries = self.entry_for()
        self.assertEqual(len(entries), 1)
        meta = _support.read_json(self.installed() / "draft_meta_info.json")
        self.assertEqual(entries[0]["tm_draft_modified"], meta["tm_draft_modified"])
        self.assertEqual(entries[0]["tm_draft_create"], meta["tm_draft_create"])
        self.assertEqual(len(self.index_entries()), len(before) + 1)
        self.assertIn(before[0], self.index_entries())

    def test_install_records_itself_next_to_the_staging(self):
        """安装记录写在项目目录 draft/install.json（暂存草稿的上一级）。"""
        result = self.install("--name", NAME)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        record = _support.read_json(self.root / "draft" / "install.json")
        self.assertEqual(record["draft_name"], NAME)
        self.assertEqual(Path(record["draft_dir"]), self.installed())
        self.assertEqual(Path(record["drafts_root"]), self.library)
        self.assertEqual(Path(record["staging"]), self.staging)
        self.assertIsNone(record["plan"])
        self.assertTrue(record["installed_at"])
        self.assertTrue(record["audit"]["ok"])
        self.assertEqual(record["audit"]["protected_atoms"], "not_verified")
        self.assertIn("protected_atoms: not_verified", result.stdout)
        self.assertIn("footage(video,8)", record["tracks"])

    def test_without_a_name_the_staging_draft_keeps_its_own(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        content = _support.read_json(
            self.installed("mellow-black-v3-example") / "draft_content.json")
        self.assertEqual(content["name"], "mellow-black-v3-example")

    def test_drafts_root_comes_from_the_flag_then_the_environment(self):
        """草稿库位置不写死在技能里：--drafts-root 优先，其次环境变量
        CLIMBING_JIANYING_DRAFTS；都没有就说清怎么给。"""
        result = _support.run_cli("install_draft.py", self.staging, "--name", NAME)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("--drafts-root", result.stdout)
        self.assertIn("CLIMBING_JIANYING_DRAFTS", result.stdout)

        elsewhere = Path(self._tmp.name) / "elsewhere"
        _support.write_json(elsewhere / "root_meta_info.json",
                            {"all_draft_store": []})
        result = _support.run_cli(
            "install_draft.py", self.staging, "--name", NAME,
            env={"CLIMBING_JIANYING_DRAFTS": str(elsewhere)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((elsewhere / NAME / "draft_content.json").is_file())

    def test_dry_run_changes_nothing(self):
        before = self.index.read_bytes()
        result = self.install("--name", NAME, "--dry-run")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(str(self.installed()), result.stdout)
        self.assertFalse(self.installed().exists())
        self.assertEqual(self.index.read_bytes(), before)
        self.assertFalse((self.root / "draft" / "install.json").exists())

    def test_a_draft_jianying_has_opened_is_never_touched(self):
        """剪映接管过的草稿是用户的活文档：不覆盖，也不移除，请换新草稿名。"""
        adopted = self.installed()
        adopted.mkdir()
        (adopted / "draft_content.json.bak").write_text("{}", encoding="utf-8")
        (adopted / "draft_content.json").write_text("我的修改", encoding="utf-8")
        result = self.install("--name", NAME)
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("新草稿名", result.stdout)
        self.assertEqual(
            (adopted / "draft_content.json").read_text(encoding="utf-8"), "我的修改")

        result = _support.run_cli("install_draft.py", "--remove", NAME,
                                  "--drafts-root", self.library)
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertTrue(adopted.exists())

    def test_an_unopened_draft_is_replaced_in_place(self):
        self.assertEqual(self.install("--name", NAME).returncode, 0)
        for name in ("draft_content.json", "draft_info.json"):
            content = _support.read_json(self.staging / name)
            content["create_time"] = 123
            _support.write_json(self.staging / name, content)
        result = self.install("--name", NAME)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("替换", result.stdout)
        installed = _support.read_json(self.installed() / "draft_content.json")
        self.assertEqual((installed["name"], installed["create_time"]),
                         (NAME, 123))
        self.assertEqual(len(self.entry_for()), 1)

    def test_names_that_cannot_be_a_folder_are_refused(self):
        for bad in ("a/b", "a\\b", "..", "x.", " 两边 ", ""):
            with self.subTest(bad):
                result = self.install("--name", bad)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("草稿名", result.stdout)
        self.assertFalse(self.library.joinpath("a").exists())

    def test_remove_deletes_an_unopened_draft_and_its_index_entry(self):
        self.assertEqual(self.install("--name", NAME).returncode, 0)
        result = _support.run_cli("install_draft.py", "--remove", NAME,
                                  "--drafts-root", self.library)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.installed().exists())
        self.assertEqual(self.entry_for(), [])
        self.assertEqual(len(self.index_entries()), 1)

        result = _support.run_cli("install_draft.py", "--remove", NAME,
                                  "--drafts-root", self.library)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)

    def test_remove_honours_dry_run(self):
        self.assertEqual(self.install("--name", NAME).returncode, 0)
        before = self.index.read_bytes()
        result = _support.run_cli("install_draft.py", "--remove", NAME,
                                  "--drafts-root", self.library, "--dry-run")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.installed().exists())
        self.assertEqual(self.index.read_bytes(), before)

    def test_a_broken_staging_never_reaches_the_library(self):
        """装进去的草稿要先过审计；不过就不写进草稿库——目录与首页索引条目
        都不留，上一版没打开过的草稿也原样保留。"""
        self.assertEqual(self.install("--name", NAME).returncode, 0)
        good = (self.installed() / "draft_content.json").read_bytes()
        for name in ("draft_content.json", "draft_info.json"):
            content = _support.read_json(self.staging / name)
            content["tracks"][1]["segments"][0]["common_keyframes"].append(
                {"id": "leak", "material_id": "",
                 "property_type": "KFTypeAlpha", "keyframe_list": []})
            _support.write_json(self.staging / name, content)
        result = self.install("--name", NAME)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("KFTypeAlpha", result.stdout)
        self.assertIn("撤回", result.stdout)
        self.assertEqual((self.installed() / "draft_content.json").read_bytes(),
                         good)
        self.assertEqual(len(self.entry_for()), 1)

        # 上一版的安装记录留着（它记的是上一版）；失败的安装不写记录
        record = _support.read_json(self.root / "draft" / "install.json")
        self.assertEqual(record["draft_name"], NAME)

        result = self.install("--name", "冒烟草稿-新", "--record",
                              self.root / "draft" / "another.json")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertFalse(self.installed("冒烟草稿-新").exists())
        self.assertEqual(self.entry_for("冒烟草稿-新"), [])
        self.assertFalse((self.root / "draft" / "another.json").exists())

    def test_plan_option_verifies_media_hashes_before_installing(self):
        result = self.install("--name", NAME, "--plan", self.plan_path)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        record = _support.read_json(self.root / "draft" / "install.json")
        self.assertEqual(Path(record["plan"]), self.plan_path.resolve())
        self.assertEqual(record["audit"]["protected_atoms"], "verified")

        _support.make_file(self.root / "assets" / "source.mp4",
                           "换过的源片".encode("utf-8"))
        result = self.install("--name", "冒烟草稿-2", "--plan", self.plan_path)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("sha256", result.stdout)
        self.assertFalse(self.installed("冒烟草稿-2").exists())
        self.assertTrue(self.installed(NAME).is_dir())

    def test_plan_option_verifies_upstream_evidence_before_installing(self):
        """证据在 staging 建好后变化：安装前审计拒绝，不写新草稿或首页索引，也不动已装好的旧草稿。"""
        evidence = _support.make_file(self.root / "holds" / "phases.json", b"reviewed-v1")
        self.plan["evidence"] = [{"route": self.plan["chapters"][0]["id"], "kind": "phases",
                                  "path": "holds/phases.json", "sha256": _support.sha256_file(evidence)}]
        _support.write_json(self.plan_path, self.plan)
        rebuilt = _support.run_cli("build_draft.py", "--plan", self.plan_path)
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stdout + rebuilt.stderr)
        result = self.install("--name", NAME, "--plan", self.plan_path)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        original = (self.installed(NAME) / "draft_content.json").read_bytes()

        evidence.write_bytes(b"reviewed-v2")
        result = self.install("--name", "冒烟草稿-证据变化", "--plan", self.plan_path)

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("evidence[0]", result.stdout)
        self.assertIn("旧章节计划已失效", result.stdout)
        self.assertFalse(self.installed("冒烟草稿-证据变化").exists())
        self.assertEqual(self.entry_for("冒烟草稿-证据变化"), [])
        self.assertEqual((self.installed(NAME) / "draft_content.json").read_bytes(), original)


class CloseJianyingTest(unittest.TestCase):
    """安装前剪映在运行：默认自己关掉它；dry-run、--no-close 与环境变量都不关。"""

    def test_nothing_running_returns_none(self):
        with mock.patch.object(install_draft, "running_jianying", return_value=[]):
            self.assertIsNone(install_draft.settle_jianying(False, False))

    def test_no_close_flag_or_env_skips_closing(self):
        with mock.patch.object(install_draft, "close_jianying") as close:
            self.assertIsNone(install_draft.settle_jianying(True, False))
            with mock.patch.dict(os.environ, {install_draft.NO_CLOSE_ENV: "1"}):
                self.assertIsNone(install_draft.settle_jianying(False, False))
            close.assert_not_called()

    def test_dry_run_reports_but_never_closes(self):
        out = io.StringIO()
        with mock.patch.object(install_draft, "running_jianying", return_value=[1, 2]), \
                mock.patch.object(install_draft, "close_jianying") as close, \
                contextlib.redirect_stdout(out):
            self.assertIsNone(install_draft.settle_jianying(False, True))
            close.assert_not_called()
        self.assertIn("2 个进程", out.getvalue())

    def test_running_jianying_is_closed_and_the_report_returned(self):
        report = {"found": 3, "closed": 3, "forced": True, "remaining": 0}
        out = io.StringIO()
        with mock.patch.object(install_draft, "close_jianying", return_value=report), \
                contextlib.redirect_stdout(out):
            self.assertEqual(install_draft.settle_jianying(False, False), report)
        self.assertIn("3 个进程", out.getvalue())
        self.assertIn("强制结束", out.getvalue())

    def test_close_asks_nicely_then_forces_after_the_grace_period(self):
        """先 taskkill 不带 /F，宽限期过了还在就 /F /T 强制结束；报告写清关了几个。"""
        running = iter([[7], [7], []])
        commands = []

        def fake_run(command, **_):
            commands.append(command)
            return subprocess.CompletedProcess(command, 0, "", "")

        with mock.patch.object(install_draft.os, "name", "nt"), \
                mock.patch.object(install_draft, "running_jianying",
                                  side_effect=lambda: next(running)), \
                mock.patch.object(install_draft.subprocess, "run", side_effect=fake_run), \
                mock.patch.object(install_draft.time, "sleep"):
            report = install_draft.close_jianying(grace_seconds=0)
        self.assertEqual(commands[0][:3], ["taskkill", "/PID", "7"])
        self.assertIn("/F", commands[-1])
        self.assertEqual(report, {"found": 1, "closed": 0, "forced": True, "remaining": 0})

    def test_install_record_notes_that_jianying_was_closed(self):
        """关过剪映的安装把报告写进 install.json；没关过就没有这个键。"""
        with tempfile.TemporaryDirectory() as tmp:
            root, plan = _support.make_project(Path(tmp) / "project")
            library = Path(tmp) / "drafts"
            staging = root / "draft" / "staging"
            _support.run_cli("build_draft.py", "--plan", root / "draft" / "plan.json")
            report = {"found": 2, "closed": 2, "forced": False, "remaining": 0}
            with mock.patch.object(install_draft, "settle_jianying", return_value=report):
                code = install_draft.main([str(staging), "--name", "关过剪映",
                                           "--drafts-root", str(library)])
            self.assertEqual(code, 0)
            self.assertEqual(_support.read_json(root / "draft" / "install.json")["jianying"],
                             report)
            with mock.patch.object(install_draft, "settle_jianying", return_value=None):
                code = install_draft.main([str(staging), "--name", "没关过",
                                           "--drafts-root", str(library)])
            self.assertEqual(code, 0)
            self.assertNotIn("jianying", _support.read_json(root / "draft" / "install.json"))


if __name__ == "__main__":
    unittest.main()
