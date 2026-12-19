import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))


class HyperframesLauncherTests(unittest.TestCase):
    def test_default_and_environment_version_override(self):
        import hf
        self.assertEqual(hf.DEFAULT_HF_VERSION, "0.10.45")
        self.assertEqual(hf.selected_version({}, None), "0.10.45")
        self.assertEqual(hf.selected_version({"HF_VERSION": "0.8.6"}, None), "0.8.6")
        self.assertEqual(hf.selected_version({"HF_VERSION": "0.8.6"}, "0.10.45"), "0.10.45")

    def test_cached_bin_only_selects_requested_version_and_honours_override(self):
        import hf
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            package = root / "npm-cache" / "_npx" / "abc" / "node_modules" / "hyperframes"
            (package / "bin").mkdir(parents=True)
            (package / "package.json").write_text(json.dumps({"version": "0.9.84"}), encoding="utf-8")
            binary = package / "bin" / "hyperframes.mjs"
            binary.write_text("", encoding="utf-8")
            env = {"LOCALAPPDATA": str(root)}
            self.assertEqual(hf.cached_bin("0.9.84", env), binary)
            self.assertIsNone(hf.cached_bin("0.8.6", env))
            override = root / "custom.mjs"
            override.write_text("", encoding="utf-8")
            self.assertEqual(hf.cached_bin("0.8.6", dict(env, HYPERFRAMES_BIN=str(override))), override)

    def test_local_environment_file_and_process_override(self):
        import hf
        with tempfile.TemporaryDirectory() as td:
            config = Path(td) / "hf.env"
            config.write_text(
                "HF_VERSION='0.10.45'\nCLIMBING_HF_NODE=gpu-a\n"
                "CLIMBING_HF_GPU_A_SSH=private-alias\n", encoding="utf-8")
            env = hf.local_environ({"HF_VERSION": "0.9.84"}, str(config))
            self.assertEqual(env["HF_VERSION"], "0.9.84")
            self.assertEqual(env["CLIMBING_HF_NODE"], "gpu-a")
            self.assertEqual(hf.selected_version(env), "0.9.84")

    def test_environment_file_is_discovered_from_project_path(self):
        import hf
        with tempfile.TemporaryDirectory() as td:
            workspace = Path(td)
            segment = workspace / "runs" / "demo-1215" / "segments" / "crux-a"
            segment.mkdir(parents=True)
            (workspace / "hf-render.env").write_text(
                "CLIMBING_HF_NODE=gpu-a\nHF_VERSION=0.10.45\n", encoding="utf-8")
            env = hf.local_environ({}, cwd=segment)
            self.assertEqual(env["CLIMBING_HF_NODE"], "gpu-a")
            self.assertEqual(hf.selected_version(env), "0.10.45")

    def test_remote_render_uses_node_launcher_without_local_binary(self):
        import hf
        import hf_node
        with tempfile.TemporaryDirectory() as td:
            cwd = Path(td)
            config = cwd / "hf.env"
            config.write_text("CLIMBING_HF_NODE=gpu-a\n", encoding="utf-8")
            argv = ["hf.py", "--cwd", str(cwd), "--env-file", str(config), "--", "render"]
            with mock.patch.object(sys, "argv", argv), mock.patch.object(
                    hf_node, "render_remote", return_value=(0, "remote ok")) as remote, \
                    mock.patch.object(hf.subprocess, "run") as local, self.assertRaises(SystemExit) as raised:
                hf.main()
            self.assertEqual(raised.exception.code, 0)
            remote.assert_called_once()
            self.assertEqual(remote.call_args.args[2], "0.10.45")
            local.assert_not_called()
            self.assertIn("node=gpu-a", (cwd / "hf_last.log").read_text(encoding="utf-8"))

    def test_browser_startup_failure_retries_once_with_browser_path(self):
        import hf
        with tempfile.TemporaryDirectory() as td:
            cwd = Path(td)
            browser = cwd / "browser.exe"
            browser.write_bytes(b"")
            calls = []

            def fake_run(cmd, **kwargs):
                calls.append((cmd, kwargs))
                if len(calls) == 1:
                    return subprocess.CompletedProcess(cmd, 1, stdout="Failed to launch Chrome", stderr="")
                return subprocess.CompletedProcess(cmd, 0, stdout="render ok", stderr="")

            argv = ["hf.py", "--cwd", str(cwd), "--browser", str(browser), "--bin", str(browser), "--", "render"]
            with mock.patch.object(sys, "argv", argv), mock.patch.object(hf.shutil, "which", return_value="node"), mock.patch.object(hf.subprocess, "run", side_effect=fake_run), self.assertRaises(SystemExit) as raised:
                hf.main()
            self.assertEqual(raised.exception.code, 0)
            self.assertEqual(len(calls), 2)
            second_cmd, second_kw = calls[1]
            self.assertIn("--browser-gpu=software", second_cmd)
            self.assertEqual(second_kw["env"]["HYPERFRAMES_BROWSER_PATH"], str(browser))
            if os.name == "nt":
                self.assertEqual(second_kw["env"]["PRODUCER_WINDOWS_BEGINFRAME"], "true")
            self.assertNotIn("creationflags", second_kw)
            self.assertIn("retry log boundary", (cwd / "hf_last.log").read_text(encoding="utf-8"))

    def test_composition_failure_is_not_retried(self):
        import hf
        with tempfile.TemporaryDirectory() as td:
            cwd = Path(td)
            binary = cwd / "hf.mjs"
            binary.write_text("", encoding="utf-8")
            calls = []

            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 2, stdout="layout overlap at #step1", stderr="")

            argv = ["hf.py", "--cwd", str(cwd), "--bin", str(binary), "--", "check"]
            with mock.patch.object(sys, "argv", argv), mock.patch.object(hf.shutil, "which", return_value="node"), mock.patch.object(hf.subprocess, "run", side_effect=fake_run), self.assertRaises(SystemExit) as raised:
                hf.main()
            self.assertEqual(raised.exception.code, 2)
            self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
