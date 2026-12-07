"""CLI 接缝：python scripts/run.py probe|copy|frames 的进程边界。

只通过进程边界观察行为：退出码、stdout 里的 JSON、stderr 里的原因、写出的文件。
退出码口径（契约的一部分，见 references/contract.md）：
  0 成功；2 输入错误（参数、文件不存在、时间点越界）；3 工具失败或文件不可用；4 复制核对失败。
"""
from __future__ import annotations

import json
import unittest

from support import (
    MEDIA_FIELDS, TempDirCase, contract_errors, digest, make_video, needs_media_tools, run_cli, truncate,
    write_stub,
)


@needs_media_tools
class ProbeTest(TempDirCase):
    def test_probe_writes_media_description(self) -> None:
        video = make_video(self.tmp / "clip.mp4")
        code, out, err = run_cli("probe", str(video))
        self.assertEqual(code, 0, err)
        media = json.loads(out)
        self.assertEqual(set(media), MEDIA_FIELDS)
        self.assertEqual(media["path"], str(video.resolve()))
        self.assertEqual(media["sha256"], digest(video))
        self.assertAlmostEqual(media["duration"], 2.0, places=2)
        self.assertEqual((media["width"], media["height"]), (128, 96))
        self.assertEqual(media["fps"], 10.0)
        self.assertEqual(contract_errors("media_description", media), [])

    def test_probe_reports_missing_file(self) -> None:
        missing = self.tmp / "nope.mp4"
        code, out, err = run_cli("probe", str(missing))
        self.assertEqual(code, 2, err)
        self.assertIn(missing.name, err)
        self.assertEqual(out, "")

    def test_probe_rejects_non_media_file(self) -> None:
        text = self.tmp / "notes.txt"
        text.write_text("not a video", encoding="utf-8")
        code, out, err = run_cli("probe", str(text))
        self.assertEqual(code, 3, err)
        self.assertIn("ffprobe", err)
        self.assertIn("Invalid data found", err)  # ffprobe 自己的原因要带出来
        self.assertEqual(out, "")

    def test_probe_rejects_truncated_file_with_index_at_end(self) -> None:
        """索引在文件尾的截断文件：ffprobe 直接失败，必须查它的返回码。"""
        video = truncate(make_video(self.tmp / "clip.mp4"))
        code, out, err = run_cli("probe", str(video))
        self.assertEqual(code, 3, err)
        self.assertIn("moov atom not found", err)
        self.assertEqual(out, "")

    def test_probe_applies_rotation_for_display_size(self) -> None:
        """手机竖拍是「横着存的码流 + 旋转」：宽高必须是显示尺寸。"""
        video = make_video(self.tmp / "portrait.mp4", rotation=90)
        code, out, err = run_cli("probe", str(video))
        self.assertEqual(code, 0, err)
        media = json.loads(out)
        self.assertEqual((media["width"], media["height"]), (96, 128))

    def test_probe_reports_missing_ffprobe(self) -> None:
        video = make_video(self.tmp / "clip.mp4")
        code, out, err = run_cli("probe", str(video), "--ffprobe", str(self.tmp / "no-such-ffprobe"))
        self.assertEqual(code, 3, err)
        self.assertIn("ffprobe", err)
        self.assertEqual(out, "")

    def test_probe_falls_back_to_base_frame_rate(self) -> None:
        """有的容器不报平均帧率（0/0）：退到基础帧率，而不是交出一个 fps=0 的描述。"""
        video = make_video(self.tmp / "clip.mp4")
        report = '{"streams": [{"width": 10, "height": 20, "r_frame_rate": "25/1", "avg_frame_rate": "0/0"}], "format": {"duration": "4.0"}}'
        stub = write_stub(self.tmp / "tools" / "ffprobe", "echo " + report)
        code, out, err = run_cli("probe", str(video), "--ffprobe", str(stub))
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["fps"], 25.0)

    def test_probe_fails_when_no_frame_rate_at_all(self) -> None:
        video = make_video(self.tmp / "clip.mp4")
        report = '{"streams": [{"width": 10, "height": 20, "r_frame_rate": "0/0", "avg_frame_rate": "0/0"}], "format": {"duration": "4.0"}}'
        stub = write_stub(self.tmp / "tools" / "ffprobe", "echo " + report)
        code, out, err = run_cli("probe", str(video), "--ffprobe", str(stub))
        self.assertEqual(code, 3, err)
        self.assertIn("帧率", err)
        self.assertEqual(out, "")


if __name__ == "__main__":
    unittest.main()
