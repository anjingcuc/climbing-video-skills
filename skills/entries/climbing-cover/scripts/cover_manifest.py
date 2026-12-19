#!/usr/bin/env python3
"""封面清单：check（校验）与 render（渲染三平台文案）。

封面清单（项目 work/cover/cover_manifest.json）是一次封面交付的记录：所用帧或照片、
整版成图、封面文字、三平台文案与有出处的动作说法。契约是 contracts/cover_manifest.schema.json。

  python scripts/cover_manifest.py check <cover_manifest.json> [--project <项目目录>] [--schema <schema.json>]
  python scripts/cover_manifest.py render <cover_manifest.json> --out <文案-三平台.md> [--project <项目目录>]

check 查三层，全过才退出 0：
  1. 契约：清单过 schema。
  2. 清单规则：每个平台的文案都含焦点词；每条动作说法都出现在某个平台的文案里；
     整版成图为 3:4，来源与实际提示词完整，简约风提示词满足可读性与净空声明；
     所有路径都是项目目录内的相对路径（视频写本地副本，不写网络盘源片）。
  3. 文件（给了 --project 才查）：清单指向的文件都在，底图与成图的实际尺寸与清单一致。
render 先跑同样的检查，过了才把三平台文案写成 Markdown（小红书 → 抖音 → 视频号）。

退出码：0 通过；2 输入错误（清单读不到、不是 JSON、参数不对）；3 清单不合规；4 缺依赖（jsonschema，或查文件时的 Pillow）。
结果以 JSON 写到 stdout：{"ok": …, "manifest": …, "violations": […]}。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath

from cover_prompt import validate_prompt

SKILL = Path(__file__).resolve().parents[1]
SCHEMA = SKILL / "contracts" / "cover_manifest.schema.json"
PLATFORMS = (("xiaohongshu", "小红书"), ("douyin", "抖音"), ("weixin_channels", "视频号"))
RATIO = 3 / 4
RATIO_TOLERANCE = 0.01
ROUTE_KEYS = ("gym", "month", "area", "grade", "color")
EXIT_OK, EXIT_INPUT, EXIT_FAILED, EXIT_DEPENDENCY = 0, 2, 3, 4


class InputError(Exception):
    """清单读不到或不是 JSON。"""


class DependencyError(Exception):
    """缺 jsonschema 或 Pillow。"""


def load_manifest(path: Path) -> dict:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise InputError(f"读不到清单 {path}：{error.strerror or error}") from error
    try:
        return json.loads(text)
    except ValueError as error:
        raise InputError(f"清单不是合法的 JSON：{path}（{error}）") from error


def schema_violations(manifest: dict, schema_path: Path) -> list[str]:
    try:
        from jsonschema import Draft202012Validator
    except ImportError as error:
        raise DependencyError("校验契约需要 jsonschema（pip install jsonschema）") from error
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise InputError(f"读不到契约 {schema_path}：{error}") from error
    violations = []
    for error in Draft202012Validator(schema).iter_errors(manifest):
        where = "/".join(str(part) for part in error.absolute_path) or "(根)"
        violations.append(f"schema: {where}: {error.message}")
    return violations


def is_three_by_four(width: int, height: int) -> bool:
    return abs(width / height - RATIO) <= RATIO_TOLERANCE


def escapes_project(path: str) -> bool:
    """绝对路径，或带 .. 的相对路径：都在项目目录之外。"""
    return PureWindowsPath(path).is_absolute() or PurePosixPath(path).is_absolute() or ".." in PurePosixPath(path.replace("\\", "/")).parts


def platform_text(platform_copy: dict) -> str:
    return f"{platform_copy['title']}\n{platform_copy['body']}"


def manifest_violations(manifest: dict) -> list[str]:
    """清单规则（第 2 层）。调用前清单已过 schema，字段齐全、类型正确。"""
    violations = []
    focus = manifest["text"]["focus"]
    texts = {key: platform_text(value) for key, value in manifest["copy"].items()}
    for key, label in PLATFORMS:
        if focus not in texts[key]:
            violations.append(f"copy.{key}: {label}文案里没有焦点词「{focus}」")
    for index, claim in enumerate(manifest["claims"]):
        if not any(claim["action"] in text for text in texts.values()):
            violations.append(f"claims[{index}]: 动作说法「{claim['action']}」没有出现在任何平台的文案里")
    for section in ("plate", "cover"):
        if not is_three_by_four(manifest[section]["width"], manifest[section]["height"]):
            violations.append(f"{section}: 清单写的是 {manifest[section]['width']}×{manifest[section]['height']}，不是 3:4")
    for section, where, path in walk_paths(manifest):
        if escapes_project(path):
            violations.append(f"{section}: 路径必须在项目目录内（视频写本地副本），现在是 {where}={path}")
    violations.extend(validate_prompt(manifest))
    return violations


def walk_paths(manifest: dict):
    """(小节, 字段位置, 路径)：source.file、source.video、plate.file、cover.file。"""
    source = manifest["source"]
    yield "source", "file", source["file"]
    if source["kind"] == "frame":
        yield "source", "video", source["video"]
    yield "plate", "file", manifest["plate"]["file"]
    yield "cover", "file", manifest["cover"]["file"]


def file_violations(manifest: dict, project: Path) -> list[str]:
    try:
        from PIL import Image
    except ImportError as error:
        raise DependencyError("查文件需要 Pillow（pip install Pillow）") from error
    violations = []
    for section, where, relative in walk_paths(manifest):
        path = project / relative
        if not path.is_file():
            violations.append(f"{section}: 找不到文件 {relative}")
    for section in ("plate", "cover"):
        relative = manifest[section]["file"]
        path = project / relative
        if not path.is_file():
            continue
        with Image.open(path) as image:
            actual = f"{image.width}×{image.height}"
        declared = f"{manifest[section]['width']}×{manifest[section]['height']}"
        if (image.width, image.height) != (manifest[section]["width"], manifest[section]["height"]):
            violations.append(f"{section}: 清单写 {declared}，文件 {relative} 实际是 {actual}")
        elif not is_three_by_four(image.width, image.height):
            violations.append(f"{section}: 文件 {relative} 是 {actual}，不是 3:4")
    return violations


def check(manifest_path: Path, schema_path: Path, project: Path | None) -> list[str]:
    manifest = load_manifest(manifest_path)
    violations = schema_violations(manifest, schema_path)
    if violations:
        return violations  # 字段都不齐，后面的规则无从谈起
    violations = manifest_violations(manifest)
    if project is not None:
        violations += file_violations(manifest, project)
    return violations


def route_line(route: dict) -> str:
    return " ".join(str(route[key]) for key in ROUTE_KEYS if route.get(key))


def platform_section(label: str, platform_copy: dict) -> str:
    lines = [f"## {label}", "", f"**标题**：{platform_copy['title']}", "", "**正文**：", "", platform_copy["body"], ""]
    if platform_copy["hashtags"]:
        lines += [" ".join("#" + tag for tag in platform_copy["hashtags"]), ""]
    return "\n".join(lines)


def render_markdown(manifest: dict) -> str:
    text = manifest["text"]
    lines = [f"# 三平台发布文案 · {route_line(manifest['route'])}「{text['focus']}」", ""]
    main_copy = " ".join(text[key] for key in ("lead", "focus") if text.get(key))  # 封面上是两行，稿里用空格分开
    lines.append(f"- 主文案（封面）：**{main_copy}**")
    for key, label in (("subtitle", "副标题"), ("series", "系列名")):
        if text.get(key):
            lines.append(f"- {label}：{text[key]}")
    cover = manifest["cover"]
    lines += [f"- 封面文件：`{cover['file']}`（{cover['width']}×{cover['height']}）", ""]
    for key, label in PLATFORMS:
        lines += ["---", "", platform_section(label, manifest["copy"][key])]
    return "\n".join(lines).rstrip("\n") + "\n"


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="封面清单：校验与渲染三平台文案。")
    sub = root.add_subparsers(dest="command", required=True)
    for name, help_text in (("check", "校验封面清单"), ("render", "把三平台文案渲染成 Markdown")):
        command = sub.add_parser(name, help=help_text)
        command.add_argument("manifest", type=Path, help="cover_manifest.json")
        command.add_argument("--project", type=Path, help="项目目录；给了才查清单指向的文件")
        if name == "check":
            command.add_argument("--schema", type=Path, default=SCHEMA, help="契约 schema（默认：本技能 contracts/ 下的那份）")
        else:
            command.add_argument("--out", type=Path, required=True, help="输出 Markdown（如 dist/文案-三平台.md）")
    return root


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = parser().parse_args(argv)
    report = {"ok": False, "manifest": str(args.manifest), "violations": []}
    try:
        schema_path = getattr(args, "schema", SCHEMA)
        report["violations"] = check(args.manifest, schema_path, args.project)
        report["ok"] = not report["violations"]
        if report["ok"] and args.command == "render":
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(render_markdown(load_manifest(args.manifest)), encoding="utf-8")
    except InputError as error:
        print(f"cover_manifest.py {args.command}: {error}", file=sys.stderr)
        return EXIT_INPUT
    except DependencyError as error:
        print(f"cover_manifest.py {args.command}: {error}", file=sys.stderr)
        return EXIT_DEPENDENCY
    print(json.dumps(report, ensure_ascii=False))
    return EXIT_OK if report["ok"] else EXIT_FAILED


if __name__ == "__main__":
    raise SystemExit(main())
