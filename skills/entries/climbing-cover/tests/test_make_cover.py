"""出图接缝：scripts/make-cover.ps1 的进程边界——用假的 libtv 和本机 HTTP 服务把
「建画布 / 绑定 / 上传 / 建节点 / run / 读回 / 下载」整条走一遍。

接缝说明见 test_contracts.py 的模块注释。不调真 libtv（计费）：
STUB 是一个按参数回话的 pwsh 脚本，把每次调用记进日志；底图由本机 HTTP 服务提供。

这里守的是钱的纪律：
  - 一次出图恰好一次 `--run`：失败不自动重试（重试就是再付一次钱）。
  - `--run` 的 stdout 在 JSON 后带尾随文本时照样成功（靠读回节点的 data.url）。
  - 节点必须是图生图、3:4、max、4K、指定模型，参考图连在左边。
  - 给了 -Plate 就完全不碰 libtv。
只在有 pwsh 的机器上跑（Windows）。
"""
from __future__ import annotations

import http.server
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / "scripts" / "make-cover.ps1"
UUID = "11111111-1111-1111-1111-111111111111"

STUB = r"""
$mode = $env:COVER_STUB_MODE
# 每次调用记一行 JSON 数组：含空格的参数（如 "model=Lib Image 2.6 Pro"）仍是一个参数
Add-Content -LiteralPath $env:COVER_STUB_LOG -Value (ConvertTo-Json -InputObject @($args) -Compress) -Encoding utf8
$url = $env:COVER_STUB_URL
if ($args[0] -eq 'project' -and $args[1] -eq 'create') {
  '{"projectMeta":{"uuid":"11111111-1111-1111-1111-111111111111"}}'
} elseif ($args[0] -eq 'upload') {
  '{"nodeKey":"i-src"}'
} elseif ($args[0] -eq 'node' -and ($args -contains 'create')) {
  '{"newNodeKey":"i-gen"}'
} elseif ($args[0] -eq 'node' -and ($args -contains '--run')) {
  if ($mode -eq 'fail') { '{"status":1,"data":{"url":[]}}'; exit 1 }
  if ($mode -eq 'polluted') { '{"status":2,"data":{"url":["' + $url + '"]}}'; '生成完成' }
  else { '{"status":2,"data":{"url":["' + $url + '"]}}' }
} elseif ($args[0] -eq 'node') {
  if ($mode -eq 'fail') { '{"nodeKey":"i-gen","data":{"url":[],"taskInfo":{"status":1}}}' }
  else { '{"nodeKey":"i-gen","nodeType":"image","name":"封面","data":{"url":["' + $url + '"],"taskInfo":{"status":2,"progressPercent":100}}}' }
} else { '{}' }
"""


@unittest.skipUnless(shutil.which("pwsh"), "这台机器上没有 pwsh")
class MakeCoverCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.out = self.root / "canvas"
        self.log = self.root / "calls.log"
        self.stub = self.root / "libtv-stub.ps1"
        self.stub.write_text(STUB, encoding="utf-8")
        from PIL import Image

        self.image = self.root / "source.png"
        Image.new("RGB", (75, 100), (10, 90, 200)).save(self.image)
        self.served = self.root / "served"
        self.served.mkdir()
        Image.new("RGB", (75, 100), (200, 90, 10)).save(self.served / "plate.png")

        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), lambda *args, **kwargs: Quiet(*args, directory=str(self.served), **kwargs))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)   # 清理按后进先出：先 shutdown 再 server_close
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/plate.png"

    def run_script(self, mode: str, *extra: str, prompt_file: bool = False) -> subprocess.CompletedProcess:
        prompt_args = ["-Prompt", "描边突出攀岩者"]
        if prompt_file:
            prompt = self.root / "prompt.txt"
            prompt.write_text("高脚与倒重心，黄色，360×480\n", encoding="utf-8")
            prompt_args = ["-PromptFile", str(prompt)]
        env = dict(
            os.environ,
            COVER_STUB_LOG=str(self.log),
            COVER_STUB_MODE=mode,
            COVER_STUB_URL=self.url,
            PYTHONIOENCODING="utf-8",
        )
        try:
            # 带超时：万一哪一步卡住，得到的是明确的失败而不是挂死的测试
            return subprocess.run(
                ["pwsh", "-NoProfile", "-File", str(SCRIPT), "-Image", str(self.image), *prompt_args, "-OutDir", str(self.out), "-Name", "测试", "-Libtv", str(self.stub), *extra],
                capture_output=True, text=True, encoding="utf-8", env=env, timeout=120, stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired as error:
            self.fail(f"make-cover.ps1 120 秒没有结束：stdout={error.stdout!r} stderr={error.stderr!r}")

    def calls(self) -> list[list[str]]:
        # ConvertTo-Json 会把形似数字的参数（"520"）写成数字，读回时统一成字符串
        return [[str(arg) for arg in json.loads(line)] for line in self.log.read_text(encoding="utf-8-sig").splitlines() if line.strip()]

    def test_one_run_creates_the_canvas_then_downloads_the_plate(self) -> None:
        done = self.run_script("polluted")  # --run 的 stdout 带尾随文本：照样要成功
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual((result["ok"], result["reused"], result["uuid"]), (True, False, UUID))
        self.assertEqual(result["canvas"], f"https://www.liblib.tv/canvas?projectId={UUID}")
        self.assertEqual(result["prompt"], "描边突出攀岩者")
        self.assertEqual(len(result["plates"]), 1)
        plate = Path(result["plates"][0]["file"])
        self.assertEqual((plate.read_bytes(), plate.parent), ((self.served / "plate.png").read_bytes(), self.out))
        self.assertEqual((result["plates"][0]["width"], result["plates"][0]["height"]), (75, 100))

        calls = self.calls()
        self.assertEqual(calls[0][:3], ["project", "create", "封面-测试"])
        self.assertEqual(calls[1][:3], ["project", "use", UUID])
        self.assertEqual(calls[2][:4], ["upload", "源图", "-t", "image"])
        create = calls[3]
        self.assertEqual(create[:7], ["node", "--x", "520", "--y", "60", "create", "封面"])  # 坐标写在 create 前
        for setting in ("-t", "image", "-s", "model=Lib Image 2.6 Pro", "-s", "modeType=image2image", "-s", "ratio=3:4", "-s", "quality=max", "-s", "resolution=4K", "--left", "源图"):
            self.assertIn(setting, create, setting)
        self.assertEqual(create[create.index("--prompt") + 1], "描边突出攀岩者")
        runs = [call for call in calls if "--run" in call]
        self.assertEqual(len(runs), 1, "一次出图恰好一次 --run")
        self.assertEqual(runs[0], ["node", "封面", "--run"])
        self.assertEqual(calls[-1], ["node", "封面"])  # 最后读回节点
        self.assertEqual(len(calls), 6)

    def test_prompt_file_preserves_the_exact_prompt(self) -> None:
        done = self.run_script("ok", prompt_file=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        result = json.loads(done.stdout)
        expected = "高脚与倒重心，黄色，360×480"
        self.assertEqual(result["prompt"], expected)
        create = self.calls()[3]
        self.assertEqual(create[create.index("--prompt") + 1], expected)

    def test_a_reused_plate_never_touches_libtv(self) -> None:
        done = self.run_script("ok", "-Plate", str(self.served / "plate.png"))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual((result["ok"], result["reused"]), (True, True))
        self.assertEqual(Path(result["plates"][0]["file"]).read_bytes(), (self.served / "plate.png").read_bytes())
        self.assertFalse(self.log.exists(), "复用底图时不应有任何 libtv 调用")

    def test_a_failed_generation_is_not_retried(self) -> None:
        done = self.run_script("fail")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("make-cover.ps1", done.stderr)
        self.assertEqual(len([call for call in self.calls() if "--run" in call]), 1, "失败不自动重试")
        failed = json.loads((self.out / "failed.json").read_text(encoding="utf-8-sig"))
        self.assertEqual(failed["node"]["data"]["taskInfo"]["status"], 1)
        self.assertEqual(list(self.out.glob("plate-*")), [])

    def test_a_reused_plate_must_be_three_by_four(self) -> None:
        from PIL import Image

        square = self.root / "square.png"
        Image.new("RGB", (90, 90), (1, 2, 3)).save(square)
        done = self.run_script("ok", "-Plate", str(square))
        self.assertEqual(done.returncode, 2)
        self.assertIn("3:4", done.stderr)
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()
