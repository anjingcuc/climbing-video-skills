import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))

import hf_node


class HyperframesNodeTests(unittest.TestCase):
    def config_env(self):
        return {
            "CLIMBING_HF_NODE": "gpu-a",
            "CLIMBING_HF_GPU_A_SSH": "private-alias",
            "CLIMBING_HF_GPU_A_BROWSER": "/opt/chrome/chrome",
            "CLIMBING_HF_GPU_A_LANES": "2",
            "CLIMBING_HF_GPU_A_MAX_LOAD1": "8",
            "CLIMBING_HF_GPU_A_MAX_GPU": "50",
        }

    def test_node_config_keeps_connection_details_out_of_identity(self):
        config = hf_node.node_config(self.config_env())
        self.assertEqual(config["lanes"], 2)
        self.assertEqual(config["max_load1"], "8.0")
        self.assertEqual(hf_node.selected_node(self.config_env()), "gpu-a")
        self.assertNotIn("private-alias", hf_node.identity(self.config_env(), "0.10.45"))

    def test_prepare_output_translates_output_and_removes_local_gpu_flags(self):
        with tempfile.TemporaryDirectory() as td:
            cwd = Path(td)
            output, args = hf_node.prepare_output(
                cwd,
                ["render", "public", "-o", "dist/out.mp4", "--gpu", "--browser-gpu=software"],
                "abc")
            self.assertEqual(output, (cwd / "dist" / "out.mp4").resolve())
            self.assertEqual(args, ["render", "public"])
            default_output, _ = hf_node.prepare_output(cwd, ["render"], "abc")
            self.assertEqual(default_output, cwd / "renders" / "remote-abc.mp4")

    def test_remote_script_has_lock_detachment_cache_and_load_guard(self):
        config = hf_node.node_config(self.config_env())
        script = hf_node.remote_script(
            config, "0.10.45", "/tmp/job", "/tmp/job/work", "/tmp/job/out/render.mp4",
            ["render", "--gpu", "--browser-gpu"], "/tmp/cache/lane-1", "/tmp/lanes/lane-1.lock", 900)
        self.assertIn("HYPERFRAMES_RENDER_LOCK=off", script)
        self.assertIn("setsid -f", script)
        self.assertIn("flock -w 4500", script)
        self.assertIn("nice -n 10", script)
        self.assertIn("umask 022", script)
        self.assertIn("nvidia-smi", script)
        self.assertIn('[ "${GPU:-100}" -lt 50 ]', script)
        self.assertIn("/tmp/cache", script)
        self.assertNotIn("\\tmp\\cache", script)

    def test_project_render_context_rejects_node_or_version_change(self):
        with tempfile.TemporaryDirectory() as td:
            segment = Path(td) / "project" / "segments" / "crux-a"
            segment.mkdir(parents=True)
            context = hf_node.pin_render_context(segment, "gpu-a", "0.10.45")
            self.assertEqual(context, segment.parents[1] / "work" / "hf-render-context.json")
            hf_node.pin_render_context(segment, "gpu-a", "0.10.45")
            with self.assertRaisesRegex(RuntimeError, "同一项目已固定"):
                hf_node.pin_render_context(segment, "gpu-b", "0.10.45")
            document = json.loads(context.read_text(encoding="utf-8"))
            self.assertEqual(document, {
                "schema": "climbing_hf_render_context_v1",
                "node": "gpu-a", "version": "0.10.45",
            })
            self.assertNotIn("private-alias", context.read_text(encoding="utf-8"))

    def test_legacy_project_cannot_mix_existing_local_segments_with_remote_render(self):
        with tempfile.TemporaryDirectory() as td:
            segment = Path(td) / "project" / "segments" / "crux-a"
            segment.mkdir(parents=True)
            (segment / "meta.json").write_text(json.dumps({
                "hyperframes": {"version": "0.9.84"},
            }), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "旧项目已有本机 ready 段"):
                hf_node.pin_render_context(segment, "gpu-a", "0.10.45")
            self.assertFalse((segment.parents[1] / "work" / "hf-render-context.json").exists())

    def test_invalid_threshold_is_rejected_before_shell_script_generation(self):
        env = self.config_env()
        env["CLIMBING_HF_GPU_A_MAX_LOAD1"] = "8;whoami"
        with self.assertRaisesRegex(ValueError, "阈值"):
            hf_node.node_config(env)


if __name__ == "__main__":
    unittest.main()
