"""CLI 接缝：python scripts/run.py probe|copy|frames 的进程边界。

只通过进程边界观察行为：退出码、stdout 里的 JSON、stderr 里的原因、写出的文件。
退出码口径（契约的一部分，见 references/contract.md）：
  0 成功；2 输入错误（参数、文件不存在、时间点越界）；3 工具失败或文件不可用；4 复制核对失败。
"""
from __future__ import annotations

import json
import os
import unittest
from datetime import datetime
from pathlib import Path

from support import (
    MEDIA_FIELDS, TempDirCase, contract_errors, digest, make_video, needs_media_tools, png_size, run_cli, truncate,
    write_probing_ffprobe, write_stub,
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

    def test_probe_rejects_truncated_file_with_index_at_start(self) -> None:
        """索引在文件头（faststart）的截断文件：元数据完好、ffprobe 退出码为 0，
        只有把包数完才知道少了。只查元数据的探测会放过它。"""
        video = truncate(make_video(self.tmp / "clip.mp4", faststart=True))
        code, out, err = run_cli("probe", str(video))
        self.assertEqual(code, 3, err)
        self.assertTrue("不完整" in err or "partial file" in err, err)  # 包数核对或 ffprobe 自己的报错
        self.assertEqual(out, "")

    def test_probe_rejects_bytes_gone_bad_inside_a_packet(self) -> None:
        """映射盘坏读的样子：文件大小、索引、包数都对，只是包里的字节坏了。
        ffprobe 数包时会在 stderr 报解码错误而退出码仍为 0——stderr 也必须当失败。"""
        video = make_video(self.tmp / "clip.mp4", seconds=4, faststart=True)
        data = bytearray(video.read_bytes())
        start = data.index(b"mdat") + 1200
        data[start:start + 1500] = bytes(1500)
        video.write_bytes(data)
        code, out, err = run_cli("probe", str(video))
        self.assertEqual(code, 3, err)
        self.assertEqual(out, "")

    def test_probe_fails_on_packet_count_even_if_ffprobe_is_silent(self) -> None:
        """包数核对是第二道防线：即使 ffprobe 不在 stderr 报错，读到的包少于索引声明的也算失败。"""
        video = make_video(self.tmp / "clip.mp4")
        report = ('{"streams": [{"width": 10, "height": 20, "r_frame_rate": "25/1", "avg_frame_rate": "25/1",'
                  ' "nb_frames": "20", "nb_read_packets": "12"}], "format": {"duration": "0.8"}}')
        stub = write_stub(self.tmp / "tools" / "ffprobe", "echo " + report)
        code, out, err = run_cli("probe", str(video), "--ffprobe", str(stub))
        self.assertEqual(code, 3, err)
        self.assertIn("不完整", err)
        self.assertEqual(out, "")

    def test_probe_decode_fails_on_decoder_errors(self) -> None:
        """--decode 把整段解码一遍：解码器报了任何错都算失败，哪怕 ffprobe 退出码是 0。
        默认探测不解码：同一份文件、同一个假 ffprobe，不加 --decode 时应当通过。"""
        video = make_video(self.tmp / "clip.mp4")
        report = ('{"streams": [{"width": 128, "height": 96, "r_frame_rate": "10/1", "avg_frame_rate": "10/1",'
                  ' "nb_frames": "20", "nb_read_packets": "20"}], "format": {"duration": "2.0"}}')
        decoded = ('{"streams": [{"width": 128, "height": 96, "r_frame_rate": "10/1", "avg_frame_rate": "10/1",'
                   ' "nb_frames": "20", "nb_read_frames": "20"}], "format": {"duration": "2.0"}}')
        stub = write_probing_ffprobe(self.tmp / "tools" / "ffprobe", report, decoded, decode_stderr="[hevc] cu_qp_delta is outside the valid range")
        code, out, err = run_cli("probe", str(video), "--ffprobe", str(stub))
        self.assertEqual(code, 0, err)
        code, out, err = run_cli("probe", str(video), "--decode", "--ffprobe", str(stub))
        self.assertEqual(code, 3, err)
        self.assertIn("cu_qp_delta", err)
        self.assertEqual(out, "")

    def test_probe_decode_fails_when_frames_go_missing(self) -> None:
        """解出来的帧少于索引声明的帧数，即使解码器没在 stderr 报错，也算不完整。"""
        video = make_video(self.tmp / "clip.mp4")
        report = ('{"streams": [{"width": 128, "height": 96, "r_frame_rate": "10/1", "avg_frame_rate": "10/1",'
                  ' "nb_frames": "20", "nb_read_packets": "20"}], "format": {"duration": "2.0"}}')
        decoded = ('{"streams": [{"width": 128, "height": 96, "r_frame_rate": "10/1", "avg_frame_rate": "10/1",'
                   ' "nb_frames": "20", "nb_read_frames": "17"}], "format": {"duration": "2.0"}}')
        stub = write_probing_ffprobe(self.tmp / "tools" / "ffprobe", report, decoded)
        code, out, err = run_cli("probe", str(video), "--decode", "--ffprobe", str(stub))
        self.assertEqual(code, 3, err)
        self.assertIn("不完整", err)

    def test_probe_decode_runs_a_real_full_decode_on_clean_file(self) -> None:
        """真实 ffprobe：--decode 解出帧数应等于索引帧数；健康的文件不能被误判。"""
        video = make_video(self.tmp / "clip.mp4")
        code, out, err = run_cli("probe", str(video), "--decode")
        self.assertEqual(code, 0, err)
        self.assertEqual(contract_errors("media_description", json.loads(out)), [])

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

    def test_probe_rejects_unparseable_ffprobe_output(self) -> None:
        video = make_video(self.tmp / "clip.mp4")
        stub = write_stub(self.tmp / "tools" / "ffprobe", "echo not json")
        code, out, err = run_cli("probe", str(video), "--ffprobe", str(stub))
        self.assertEqual(code, 3, err)
        self.assertIn("JSON", err)
        self.assertEqual(out, "")

    def test_probe_rejects_stream_without_duration(self) -> None:
        video = make_video(self.tmp / "clip.mp4")
        report = '{"streams": [{"width": 10, "height": 20, "r_frame_rate": "25/1", "avg_frame_rate": "25/1"}], "format": {}}'
        stub = write_stub(self.tmp / "tools" / "ffprobe", "echo " + report)
        code, out, err = run_cli("probe", str(video), "--ffprobe", str(stub))
        self.assertEqual(code, 3, err)
        self.assertIn("时长", err)
        self.assertEqual(out, "")

    def test_probe_ignores_unreadable_rotation_tag(self) -> None:
        video = make_video(self.tmp / "clip.mp4")
        report = ('{"streams": [{"width": 10, "height": 20, "r_frame_rate": "25/1", "avg_frame_rate": "25/1",'
                  ' "tags": {"rotate": "abc"}}], "format": {"duration": "4.0"}}')
        stub = write_stub(self.tmp / "tools" / "ffprobe", "echo " + report)
        code, out, err = run_cli("probe", str(video), "--ffprobe", str(stub))
        self.assertEqual(code, 0, err)
        self.assertEqual((json.loads(out)["width"], json.loads(out)["height"]), (10, 20))


@needs_media_tools
class CopyTest(TempDirCase):
    """copy：源片 → 项目 assets/ 里的本地副本 + identity.json（身份记录的数组）。"""

    def setUp(self) -> None:
        super().setUp()
        self.clips = self.tmp / "clips"  # 源片所在（代替网络盘）
        self.assets = self.tmp / "project" / "assets"

    def identity(self) -> list:
        return json.loads((self.assets / "identity.json").read_text(encoding="utf-8"))

    def test_copy_writes_identity_record(self) -> None:
        source = make_video(self.clips / "clip.mp4")
        code, out, err = run_cli("copy", str(source), "--dest", str(self.assets))
        self.assertEqual(code, 0, err)
        target = self.assets / "clip.mp4"
        self.assertEqual(target.read_bytes(), source.read_bytes())
        identity = self.identity()
        self.assertEqual(len(identity), 1)
        record = identity[0]
        self.assertEqual(record["source"], str(source.resolve()))
        self.assertEqual(record["local_copy"], str(target.resolve()))
        self.assertEqual(record["bytes"], source.stat().st_size)
        self.assertEqual(record["source_sha256"], digest(source))
        self.assertEqual(record["local_sha256"], digest(target))
        self.assertEqual(record["match"], True)
        self.assertEqual(record["media"]["path"], str(target.resolve()))
        self.assertEqual(record["media"]["sha256"], record["local_sha256"])
        self.assertEqual(contract_errors("identity", record), [])
        self.assertEqual(json.loads(out), identity)  # stdout 与写出的文件一致

    def test_copy_preserves_source_mtime(self) -> None:
        source = make_video(self.clips / "clip.mp4")
        os.utime(source, (1_700_000_000, 1_700_000_000))
        code, out, err = run_cli("copy", str(source), "--dest", str(self.assets))
        self.assertEqual(code, 0, err)
        target = self.assets / "clip.mp4"
        self.assertEqual(target.stat().st_mtime, source.stat().st_mtime)
        self.assertEqual(datetime.fromisoformat(self.identity()[0]["source_mtime"]).timestamp(), 1_700_000_000)

    @unittest.skipUnless(os.name == "nt", "robocopy 只在 Windows 上")
    def test_copy_uses_unbuffered_robocopy_by_default_on_windows(self) -> None:
        """网络盘源片的坏读靠无缓冲复制绕开：Windows 上默认 robocopy /J。"""
        source = make_video(self.clips / "clip.mp4")
        code, out, err = run_cli("copy", str(source), "--dest", str(self.assets))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.identity()[0]["copy_tool"], "robocopy /J")
        self.assertEqual((self.assets / "clip.mp4").read_bytes(), source.read_bytes())

    def test_copy_can_force_stream_copy(self) -> None:
        source = make_video(self.clips / "clip.mp4")
        code, out, err = run_cli("copy", str(source), "--dest", str(self.assets), "--copy-tool", "python")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.identity()[0]["copy_tool"], "python-stream")
        self.assertEqual((self.assets / "clip.mp4").read_bytes(), source.read_bytes())

    def test_copy_reuses_identical_existing_target(self) -> None:
        """已经有一份逐字节相同的副本就不再复制：不重写文件，记录写 reused。"""
        source = make_video(self.clips / "clip.mp4")
        run_cli("copy", str(source), "--dest", str(self.assets))
        target = self.assets / "clip.mp4"
        before = target.stat().st_mtime_ns
        code, out, err = run_cli("copy", str(source), "--dest", str(self.assets))
        self.assertEqual(code, 0, err)
        self.assertEqual(target.stat().st_mtime_ns, before)
        self.assertEqual(len(self.identity()), 1)
        self.assertEqual(self.identity()[0]["copy_tool"], "reused")

    def test_copy_refuses_to_overwrite_a_different_target(self) -> None:
        """同名不同内容的目标不许悄悄覆盖：那可能是另一段视频。"""
        source = make_video(self.clips / "clip.mp4")
        self.assets.mkdir(parents=True)
        target = self.assets / "clip.mp4"
        target.write_bytes(b"some other file with the same name")
        code, out, err = run_cli("copy", str(source), "--dest", str(self.assets))
        self.assertEqual(code, 4, err)
        self.assertIn("--overwrite", err)
        self.assertEqual(target.read_bytes(), b"some other file with the same name")
        self.assertFalse((self.assets / "identity.json").exists())

    def test_copy_overwrites_a_different_target_when_asked(self) -> None:
        source = make_video(self.clips / "clip.mp4")
        self.assets.mkdir(parents=True)
        target = self.assets / "clip.mp4"
        target.write_bytes(b"stale partial copy")
        code, out, err = run_cli("copy", str(source), "--dest", str(self.assets), "--overwrite")
        self.assertEqual(code, 0, err)
        self.assertEqual(target.read_bytes(), source.read_bytes())

    def test_copy_keeps_records_of_other_sources(self) -> None:
        """一个项目可以有多段源片：identity.json 是数组，各留各的记录，重做只换自己那条。"""
        first = make_video(self.clips / "first.mp4")
        second = make_video(self.clips / "second.mp4")
        for source in (first, second, first):
            code, out, err = run_cli("copy", str(source), "--dest", str(self.assets))
            self.assertEqual(code, 0, err)
        identity = self.identity()
        self.assertEqual([Path(record["local_copy"]).name for record in identity], ["first.mp4", "second.mp4"])
        self.assertEqual(identity[0]["copy_tool"], "reused")
        for record in identity:
            self.assertEqual(contract_errors("identity", record), [])

    def test_copy_rejects_truncated_source_and_leaves_nothing_behind(self) -> None:
        """源片自己就不完整（比如没传完）：不在坏副本上分析——非零退出，不留副本、不出身份记录。"""
        source = truncate(make_video(self.clips / "cut.mp4"))
        code, out, err = run_cli("copy", str(source), "--dest", str(self.assets))
        self.assertEqual(code, 3, err)
        self.assertFalse((self.assets / "cut.mp4").exists())
        self.assertFalse((self.assets / "identity.json").exists())

    def test_copy_can_decode_the_fresh_copy_before_vouching_for_it(self) -> None:
        """copy --decode：对刚复制的本地副本整段解码，解码器报错就不出身份记录、不留副本。"""
        source = make_video(self.clips / "clip.mp4")
        report = ('{"streams": [{"width": 128, "height": 96, "r_frame_rate": "10/1", "avg_frame_rate": "10/1",'
                  ' "nb_frames": "20", "nb_read_packets": "20"}], "format": {"duration": "2.0"}}')
        stub = write_probing_ffprobe(self.tmp / "tools" / "ffprobe", report, decode_stderr="[hevc] CABAC_MAX_BIN : 7")
        code, out, err = run_cli("copy", str(source), "--dest", str(self.assets), "--decode", "--ffprobe", str(stub),
                                 "--copy-tool", "python")
        self.assertEqual(code, 3, err)
        self.assertIn("CABAC_MAX_BIN", err)
        self.assertFalse((self.assets / "clip.mp4").exists())
        self.assertFalse((self.assets / "identity.json").exists())

    def test_copy_refuses_to_touch_a_foreign_identity_file(self) -> None:
        self.assets.mkdir(parents=True)
        identity = self.assets / "identity.json"
        identity.write_text('{"route_id": "not-a-list"}', encoding="utf-8")
        source = make_video(self.clips / "clip.mp4")
        code, out, err = run_cli("copy", str(source), "--dest", str(self.assets))
        self.assertEqual(code, 2, err)
        self.assertEqual(identity.read_text(encoding="utf-8"), '{"route_id": "not-a-list"}')

    def test_copy_refuses_a_broken_identity_file(self) -> None:
        for broken in ("not json", "[1, 2]"):
            self.assets.mkdir(parents=True, exist_ok=True)
            identity = self.assets / "identity.json"
            identity.write_text(broken, encoding="utf-8")
            source = make_video(self.clips / "clip.mp4")
            code, out, err = run_cli("copy", str(source), "--dest", str(self.assets))
            self.assertEqual(code, 2, err)
            self.assertEqual(identity.read_text(encoding="utf-8"), broken)

    def test_copy_refuses_to_copy_a_file_onto_itself(self) -> None:
        """副本必须落在项目目录里；把源片目录当目标，「副本」还是网络盘上那一份。"""
        source = make_video(self.clips / "clip.mp4")
        code, out, err = run_cli("copy", str(source), "--dest", str(self.clips))
        self.assertEqual(code, 2, err)
        self.assertFalse((self.clips / "identity.json").exists())

    def test_copy_refuses_a_dest_that_is_a_file(self) -> None:
        source = make_video(self.clips / "clip.mp4")
        not_a_dir = self.tmp / "assets.txt"
        not_a_dir.write_text("x", encoding="utf-8")
        code, out, err = run_cli("copy", str(source), "--dest", str(not_a_dir))
        self.assertEqual(code, 2, err)


@needs_media_tools
class FramesTest(TempDirCase):
    """frames：时间点列表 → 每个时间点一张 PNG（显示方向，即已应用旋转）。"""

    def setUp(self) -> None:
        super().setUp()
        self.frames = self.tmp / "work" / "frames"

    def test_frames_writes_a_png_per_timestamp(self) -> None:
        video = make_video(self.tmp / "clip.mp4")
        code, out, err = run_cli("frames", str(video), "--at", "0.5", "1.25", "--out-dir", str(self.frames))
        self.assertEqual(code, 0, err)
        self.assertEqual(sorted(path.name for path in self.frames.iterdir()),
                         ["frame_000_0.500s.png", "frame_001_1.250s.png"])
        report = json.loads(out)
        self.assertEqual([item["t"] for item in report], [0.5, 1.25])
        self.assertEqual(Path(report[0]["path"]).name, "frame_000_0.500s.png")
        self.assertEqual((report[0]["width"], report[0]["height"]), (128, 96))
        self.assertEqual(png_size(self.frames / "frame_000_0.500s.png"), (128, 96))

    def test_frames_follows_display_rotation(self) -> None:
        video = make_video(self.tmp / "portrait.mp4", rotation=90)
        code, out, err = run_cli("frames", str(video), "--at", "1", "--out-dir", str(self.frames))
        self.assertEqual(code, 0, err)
        self.assertEqual(png_size(self.frames / "frame_000_1.000s.png"), (96, 128))

    def test_frames_scales_down_to_max_side(self) -> None:
        video = make_video(self.tmp / "clip.mp4")
        code, out, err = run_cli("frames", str(video), "--at", "1", "--out-dir", str(self.frames), "--max-side", "64")
        self.assertEqual(code, 0, err)
        self.assertEqual(png_size(self.frames / "frame_000_1.000s.png"), (64, 48))

    def test_frames_rejects_timestamps_outside_the_video(self) -> None:
        video = make_video(self.tmp / "clip.mp4")
        code, out, err = run_cli("frames", str(video), "--at", "1", "5", "--out-dir", str(self.frames))
        self.assertEqual(code, 2, err)
        self.assertIn("5", err)
        self.assertFalse(self.frames.exists())

    def test_frames_rejects_a_non_numeric_timestamp(self) -> None:
        video = make_video(self.tmp / "clip.mp4")
        code, out, err = run_cli("frames", str(video), "--at", "abc", "--out-dir", str(self.frames))
        self.assertEqual(code, 2, err)

    def test_frames_reports_ffmpeg_failure(self) -> None:
        video = make_video(self.tmp / "clip.mp4")
        stub = write_stub(self.tmp / "tools" / "ffmpeg", "echo boom 1>&2" if os.name == "nt" else "echo boom >&2\nexit 1")
        code, out, err = run_cli("frames", str(video), "--at", "1", "--out-dir", str(self.frames), "--ffmpeg", str(stub))
        self.assertEqual(code, 3, err)
        self.assertIn("boom", err)


if __name__ == "__main__":
    unittest.main()
