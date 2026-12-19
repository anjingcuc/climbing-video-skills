#!/usr/bin/env python3
"""climbing-caption-motion 的公开命令行。"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from jsonschema import Draft202012Validator


EXIT_MISSING = 2
EXIT_INVALID = 3
EXIT_RUNTIME = 4


class CaptionMotionError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def parse_env_file(path: Path) -> dict[str, str]:
    values = {}
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def hf_environ(explicit_file: str | None = None, cwd: str | None = None) -> dict[str, str]:
    process = dict(os.environ)
    selected = explicit_file or process.get("CLIMBING_HF_ENV")
    if selected and selected == os.devnull:
        files = []
    elif selected:
        path = Path(selected)
        if not path.is_file():
            raise CaptionMotionError(EXIT_MISSING, f"HF 环境文件不存在：{path}")
        files = [path]
    elif process.get("CLIMBING_WORKSPACE"):
        workspace = Path(process["CLIMBING_WORKSPACE"])
        files = [workspace / ".env", workspace / "hf-render.env"]
    else:
        start = Path(cwd or os.getcwd()).resolve()
        files = []
        for candidate in (start, *start.parents):
            if (candidate / "hf-render.env").is_file():
                files = [candidate / ".env", candidate / "hf-render.env"]
                break
            if (candidate / "runs").is_dir() and (candidate / ".env").is_file():
                files = [candidate / ".env"]
                break
    values = {}
    for path in files:
        if path.is_file():
            values.update(parse_env_file(path))
    values.update(process)
    if files and files[-1].name == "hf-render.env":
        values["CLIMBING_HF_ENV"] = str(files[-1])
    return values


TIME = r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
TIMECODE = re.compile(r"^" + TIME + r"\s*-->\s*" + TIME + r"$")


def seconds(match: re.Match[str], offset: int = 0) -> float:
    hour, minute, second, millisecond = (int(match.group(offset + index)) for index in range(1, 5))
    return round(hour * 3600 + minute * 60 + second + millisecond / 1000, 3)


def parse_srt(text: str, duration: float) -> list[dict]:
    captions = []
    previous_end = 0.0
    for block in re.split(r"\r?\n\s*\r?\n", text.strip()):
        lines = block.strip().splitlines()
        indexed = bool(lines) and lines[0].strip().isdigit()
        time_index = 1 if indexed else 0
        if len(lines) < time_index + 2:
            raise CaptionMotionError(EXIT_INVALID, "带时间码字幕不是合规 SRT 或同形 txt")
        match = TIMECODE.match(lines[time_index].strip())
        if not match:
            raise CaptionMotionError(EXIT_INVALID, "字幕条缺少合规时间码：" + lines[0].strip())
        start, end = seconds(match), seconds(match, 4)
        if end <= start:
            raise CaptionMotionError(EXIT_INVALID, "字幕条结束时间必须晚于开始时间：" + lines[0].strip())
        if start < previous_end:
            raise CaptionMotionError(EXIT_INVALID, "字幕时间码顺序必须递增且不重叠：" + lines[0].strip())
        previous_end = end
        captions.append({
            "idx": int(lines[0].strip()) if indexed else len(captions) + 1,
            "start": start, "end": min(end, duration),
            "text": "\n".join(lines[time_index + 1:]).strip(),
        })
    if not captions:
        raise CaptionMotionError(EXIT_INVALID, "带时间码字幕没有任何字幕条")
    return captions


def project_path(project: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(project.resolve()).as_posix()
    except ValueError as error:
        raise CaptionMotionError(EXIT_INVALID, f"输入必须放在项目目录内：{path}") from error


def media_for(video: Path) -> dict:
    identity = video.parent / "identity.json"
    if not identity.is_file():
        raise CaptionMotionError(EXIT_MISSING, "视频缺身份记录；先调用 climbing-media-prep copy")
    try:
        records = json.loads(identity.read_text(encoding="utf-8"))
    except ValueError as error:
        raise CaptionMotionError(EXIT_INVALID, f"身份记录不是合法 JSON：{error}") from error
    for record in records if isinstance(records, list) else []:
        if os.path.normcase(str(record.get("local_copy"))) != os.path.normcase(str(video.resolve())):
            continue
        if record.get("match") is True and isinstance(record.get("media"), dict):
            return record["media"]
    raise CaptionMotionError(EXIT_INVALID, "身份记录没有这份本地副本的已核对媒体描述")


def write_json(path: Path, document: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def cmd_prepare(args: argparse.Namespace) -> int:
    project = Path(args.project)
    video, subtitles, design = Path(args.video), Path(args.subtitles), Path(args.design)
    prerequisites = (("视频", video), ("带时间码字幕", subtitles), ("设计方案", design))
    missing = [label for label, path in prerequisites if not path.is_file()]
    if missing:
        raise CaptionMotionError(EXIT_MISSING, "缺少前置，不起跑：" + "、".join(missing))
    media = media_for(video)
    duration, fps = float(media["duration"]), float(media["fps"])
    captions = parse_srt(subtitles.read_text(encoding="utf-8-sig"), duration)
    output_dir = project / "work" / "caption-motion"
    manifest = {
        "schema": "climbing_caption_motion_manifest_v1",
        "video": project_path(project, video),
        "subtitles": project_path(project, subtitles),
        "design": project_path(project, design),
        "captions": "work/caption-motion/captions.json",
        "plan": "work/caption-motion/PLAN.md",
        "generator": "work/caption-motion/build.mjs",
        "composition": "work/caption-motion/public/index.html",
        "duration": duration,
        "fps": fps,
        "caption_count": len(captions),
    }
    write_json(output_dir / "captions.json", captions)
    write_json(output_dir / "manifest.json", manifest)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


def read_json(path: Path, label: str) -> object:
    if not path.is_file():
        raise CaptionMotionError(EXIT_MISSING, f"缺少{label}：{path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise CaptionMotionError(EXIT_INVALID, f"{label}不是合法 JSON：{error}") from error


def validate_contract(name: str, document: object) -> None:
    schema_path = Path(__file__).resolve().parents[1] / "contracts" / f"{name}.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    errors = sorted(Draft202012Validator(schema).iter_errors(document), key=lambda error: list(error.path))
    if errors:
        detail = "; ".join(error.message for error in errors[:3])
        raise CaptionMotionError(EXIT_INVALID, f"{name} 契约不合规：{detail}")


def cmd_check(args: argparse.Namespace) -> int:
    project = Path(args.project)
    work = project / "work" / "caption-motion"
    manifest = read_json(work / "manifest.json", "字幕动效清单")
    validate_contract("caption_motion", manifest)
    assert isinstance(manifest, dict)
    for key, label in (("video", "视频"), ("subtitles", "带时间码字幕"), ("design", "设计方案")):
        if not (project / manifest[key]).is_file():
            raise CaptionMotionError(EXIT_MISSING, f"缺少{label}：{manifest[key]}")
    captions_path = project / manifest["captions"]
    captions = read_json(captions_path, "字幕条账本")
    validate_contract("captions", captions)
    if len(captions) != manifest["caption_count"]:
        raise CaptionMotionError(EXIT_INVALID, "清单 caption_count 与字幕条账本不一致")
    plan_path = project / manifest["plan"]
    if not plan_path.is_file():
        raise CaptionMotionError(EXIT_MISSING, f"方案未落盘，不构建：{plan_path.name}")
    plan = plan_path.read_text(encoding="utf-8")
    required = ("全片结构图", "预算台账", "逐句字幕决策表", "元素落位总表")
    absent = [heading for heading in required if heading not in plan]
    if absent:
        raise CaptionMotionError(EXIT_INVALID, "方案缺表：" + "、".join(absent))
    print(json.dumps({"ok": True, "stage": "plan", "captions": len(captions)}, ensure_ascii=False, indent=2))
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    env = hf_environ(args.env_file, args.cwd)
    cwd = Path(args.cwd).resolve()
    if not cwd.is_dir():
        raise CaptionMotionError(EXIT_MISSING, f"渲染工作目录不存在：{cwd}")
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    hf_args = ["render", args.composition, "-o", str(output), "--fps", str(args.fps)]
    if not args.software:
        hf_args += ["--gpu", "--browser-gpu"]
    launcher_value = args.hf_launcher or env.get("CLIMBING_HF_LAUNCHER", "")
    binary_value = args.hyperframes_bin or env.get("HYPERFRAMES_BIN", "")
    if launcher_value:
        launcher = Path(launcher_value)
        if not launcher.is_file():
            raise CaptionMotionError(EXIT_MISSING, f"共享 HF 启动器不存在：{launcher}")
        command = [sys.executable, str(launcher.resolve()), "--cwd", str(cwd)]
        if args.env_file or env.get("CLIMBING_HF_ENV"):
            command += ["--env-file", str(args.env_file or env["CLIMBING_HF_ENV"])]
        if args.hf_version:
            command += ["--version", args.hf_version]
        if binary_value:
            command += ["--bin", binary_value]
        if args.node:
            command += ["--node-bin", args.node]
        command += ["--", *hf_args]
    else:
        binary = Path(binary_value)
        if not binary.is_file():
            raise CaptionMotionError(
                EXIT_MISSING, "缺 HyperFrames CLI；用 --hyperframes-bin / HYPERFRAMES_BIN，或配置 CLIMBING_HF_LAUNCHER")
        node = args.node or shutil.which("node") or "node"
        command = [node, str(binary.resolve()), *hf_args]
    try:
        result = subprocess.run(command, cwd=str(cwd), env=env, check=False)
    except OSError as error:
        raise CaptionMotionError(EXIT_RUNTIME, f"无法启动渲染器：{error}") from error
    if result.returncode:
        raise CaptionMotionError(EXIT_RUNTIME, f"渲染器退出码 {result.returncode}")
    if not output.is_file() or output.stat().st_size == 0:
        raise CaptionMotionError(EXIT_RUNTIME, "渲染器成功退出但没有产出成片")
    print(json.dumps({"ok": True, "output": str(output)}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="检查三个前置并准备字幕动效项目")
    prepare.add_argument("--project", required=True)
    prepare.add_argument("--video", required=True)
    prepare.add_argument("--subtitles", required=True)
    prepare.add_argument("--design", required=True)
    prepare.set_defaults(handler=cmd_prepare)
    check = commands.add_parser("check", help="校验清单、字幕条与方案落盘门禁")
    check.add_argument("--project", required=True)
    check.add_argument("--stage", choices=("plan",), required=True)
    check.set_defaults(handler=cmd_check)
    render = commands.add_parser("render", help="直接调用 HyperFrames CLI 渲染合成")
    render.add_argument(
        "--hyperframes-bin", default=None,
        help="hyperframes.mjs 路径；缺省读 HYPERFRAMES_BIN，不引用其它技能脚本",
    )
    render.add_argument(
        "--hf-launcher", default=None,
        help="共享 HF 启动器；缺省读 CLIMBING_HF_LAUNCHER，远程渲染必须配置",
    )
    render.add_argument("--hf-version", default=None, help="共享启动器的固定 HF 版本")
    render.add_argument("--env-file", default=None, help="本地 HF 环境文件；缺省读 CLIMBING_HF_ENV")
    render.add_argument("--node", default=None, help="Node.js 可执行文件；缺省在 PATH 查找")
    render.add_argument("--cwd", required=True, help="合成与渲染日志所在工作目录")
    render.add_argument("--composition", required=True, help="HyperFrames 合成目录，如 public")
    render.add_argument("--output", required=True, help="输出 MP4（项目 dist/ 内）")
    render.add_argument("--fps", type=int, default=30)
    render.add_argument("--software", action="store_true", help="不传 --gpu --browser-gpu")
    render.set_defaults(handler=cmd_render)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except CaptionMotionError as error:
        print(f"run.py {args.command}: {error}", file=sys.stderr)
        return error.code


if __name__ == "__main__":
    sys.exit(main())
