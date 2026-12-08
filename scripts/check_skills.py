#!/usr/bin/env python3
"""套件级校验：只扫 skills/entries/* 与 skills/capabilities/*，其它目录组不扫不动。

Stdlib only. 每条违规输出一行 `技能: 文件: 规则: 说明`，有违规即非零退出；
`--json` 输出同样的内容为 JSON。零技能算成功（报 0 个）。

规则（文件路径都相对技能目录）：
  R1  frontmatter name = 目录名，且匹配 ^[a-z0-9]+(?:-[a-z0-9]+)*$
  R2  description 去掉全部空白后 ≤150 字
  R3  SKILL.md ≤120 行
  R4  references/ 只有一层，且每个文件名都在 SKILL.md 正文出现
  R5  references/ 里超过 100 行的文件，前 30 行内有目录（标题含「目录」或 Contents，且下面有列表项）
  R6  零孤儿：技能目录内每个文件（SKILL.md、references/、tests/、缓存除外）的文件名，
      至少在 SKILL.md / references/*.md / scripts 下文本 / tests 下文本之一出现（文件自身不算）；
      references/ 下的文件由更严的 R4 管，不在这里重复报
  R7  无 __pycache__、.pytest_cache、*.pyc（tests/ 下的缓存不报：安装与打包都排除 tests/）
  R8  SKILL.md / references / scripts 文本里无个人机器绝对路径
  R9  frontmatter 只有 name、description 两个键
  R10 SKILL.md 至少含前置、步骤、契约、分支、核对、排错核心节（允许相近标题）
  R11 步骤节里的数字步骤与 S1/S2 节必须有判据 / 完成判据 / 完成标准行
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GROUPS = ("entries", "capabilities")
NAME_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DESCRIPTION_MAX = 150
SKILL_LINES_MAX = 120
ALLOWED_KEYS = {"name", "description"}
REFERENCE_LINES_MAX = 100
TOC_HEAD_LINES = 30
CACHE_DIRS = {"__pycache__", ".pytest_cache"}
CACHE_SUFFIX = ".pyc"
# (输出用的写法, 匹配规则)：盘符不区分大小写，斜杠两种写法都算。
PERSONAL_PATHS = (
    ("C:\\Users\\", re.compile(r"c:[\\/]users[\\/]", re.I)),
    ("D:\\workspace\\", re.compile(r"d:[\\/]workspace[\\/]", re.I)),
    ("/home/", re.compile(r"/home/")),
    ("~/.agents", re.compile(r"~/\.agents")),
    ("~/.dsh", re.compile(r"~/\.dsh")),
)
FRONTMATTER = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.S)
KEY_LINE = re.compile(r"^([A-Za-z_][\w.-]*)[ \t]*:(?:[ \t]*(.*))?$")
CORE_SECTIONS = {
    "前置": ("前置", "准备"),
    "步骤": ("步骤", "流程", "工作流"),
    "契约": ("契约", "产物", "输入输出"),
    "分支": ("分支", "可选", "模式"),
    "核对": ("核对", "验收", "检查"),
    "排错": ("排错", "故障", "调试"),
}
CRITERION = re.compile(r"(?:判据|完成判据|完成标准)\s*[:：]")
NUMBERED_STEP = re.compile(
    r"^\s*(\d+)[.)]\s+(?!(?:\*\*)?(?:判据|完成判据|完成标准)\s*[:：])")
S_STEP = re.compile(r"^#{3,6}\s+(S\d+)\b")


@dataclass(frozen=True)
class Violation:
    skill: str
    file: str
    rule: str
    message: str

    def line(self) -> str:
        return f"{self.skill}: {self.file}: {self.rule}: {self.message}"


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """行级解析 frontmatter 的顶层键（不依赖 PyYAML）；返回 (键值, 正文)。"""
    match = FRONTMATTER.match(text)
    if not match:
        return {}, text
    fields: dict[str, str] = {}
    current: str | None = None
    for line in match.group(1).splitlines():
        key = KEY_LINE.match(line)
        if key and not line[:1].isspace():
            current = key.group(1)
            fields[current] = (key.group(2) or "").strip()
        elif current and line[:1].isspace():
            fields[current] += " " + line.strip()
    return fields, text[match.end():]


def rel(path: Path, skill: Path) -> str:
    return path.relative_to(skill).as_posix()


def unquote(value: str) -> str:
    """去掉块标量指示符（>、|- 等）与成对引号；空白由调用方决定是否计数。"""
    value = value.strip()
    if value in {">", "|", ">-", "|-", ">+", "|+"}:
        return ""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def discover(root: Path) -> list[Path]:
    skills: list[Path] = []
    for group in GROUPS:
        base = root / "skills" / group
        if base.is_dir():
            skills.extend(path for path in sorted(base.iterdir()) if path.is_dir())
    return skills


def missing_core_sections(body: str) -> list[str]:
    titles = [match.group(1) for line in body.splitlines()
              if (match := re.match(r"^##\s+(.*\S)\s*$", line))]
    missing = []
    for canonical, aliases in CORE_SECTIONS.items():
        if not any(any(alias in title for alias in aliases) for title in titles):
            missing.append(canonical)
    return missing


def steps_without_criteria(body: str) -> list[str]:
    """Return structural step labels whose block has no criterion line."""
    lines = body.splitlines()
    section = None
    for index, line in enumerate(lines):
        match = re.match(r"^##\s+(.*\S)\s*$", line)
        if match and any(alias in match.group(1) for alias in CORE_SECTIONS["步骤"]):
            section = index + 1
            break
    if section is None:
        return []
    end = next((index for index in range(section, len(lines))
                if re.match(r"^##\s+", lines[index])), len(lines))
    starts = []
    for index in range(section, end):
        numbered = NUMBERED_STEP.match(lines[index])
        s_step = S_STEP.match(lines[index])
        if numbered:
            starts.append((index, "步骤 " + numbered.group(1)))
        elif s_step:
            starts.append((index, s_step.group(1)))
    missing = []
    for position, (start, label) in enumerate(starts):
        block_end = starts[position + 1][0] if position + 1 < len(starts) else end
        if not any(CRITERION.search(line) for line in lines[start:block_end]):
            missing.append(label)
    return missing


def check_skill(skill: Path) -> list[Violation]:
    name = skill.name
    found: list[Violation] = []

    def add(file: str, rule: str, message: str) -> None:
        found.append(Violation(name, file, rule, message))

    doc = skill / "SKILL.md"
    if not doc.is_file():
        add("SKILL.md", "R9", "缺少 SKILL.md")
        return found
    text = read_text(doc)
    if text is None:
        add("SKILL.md", "R9", "SKILL.md 不是 UTF-8 文本，无法解析")
        return found
    fields, body = parse_frontmatter(text)

    # R1
    if "name" not in fields:
        add("SKILL.md", "R1", "frontmatter 缺少 name")
    elif fields["name"] != name:
        add("SKILL.md", "R1", f"name '{fields['name']}' != 目录名 '{name}'")
    elif not NAME_PATTERN.match(name):
        add("SKILL.md", "R1", f"name '{name}' 不匹配 {NAME_PATTERN.pattern}")

    # R2
    if "description" not in fields:
        add("SKILL.md", "R2", "frontmatter 缺少 description")
    else:
        length = len("".join(unquote(fields["description"]).split()))
        if length > DESCRIPTION_MAX:
            add("SKILL.md", "R2", f"description 去空白后 {length} 字 > {DESCRIPTION_MAX}")

    # R3
    lines = len(text.splitlines())
    if lines > SKILL_LINES_MAX:
        add("SKILL.md", "R3", f"{lines} 行 > {SKILL_LINES_MAX}")

    # R9
    extra = sorted(set(fields) - ALLOWED_KEYS)
    if extra:
        add("SKILL.md", "R9", f"frontmatter 只允许 name、description 两个键，多出：{', '.join(extra)}")

    # R10 / R11：渐进披露只查轻量结构，不判断判据的语义质量。
    missing_sections = missing_core_sections(body)
    if missing_sections:
        add("SKILL.md", "R10", "缺少核心节：" + "、".join(missing_sections))
    for label in steps_without_criteria(body):
        add("SKILL.md", "R11", f"{label} 缺少「判据 / 完成判据 / 完成标准」行")

    # R4 / R5
    refs = skill / "references"
    if refs.is_dir():
        for path in sorted(refs.rglob("*")):
            if path.is_dir():
                add(rel(path, skill), "R4", "references 只允许一层，不能有子目录")
        for path in sorted(p for p in refs.rglob("*") if p.is_file()):
            if not mentions(body, path.name):
                add(rel(path, skill), "R4", "文件名未在 SKILL.md 正文出现")
            content = read_text(path)
            if content is not None:
                count = len(content.splitlines())
                if count > REFERENCE_LINES_MAX and not has_toc(content):
                    add(rel(path, skill), "R5", f"{count} 行 > {REFERENCE_LINES_MAX}，且前 {TOC_HEAD_LINES} 行内没有目录"
                        "（标题含「目录」或 Contents，且下面有列表项）")

    # R6（references/ 下的文件由 R4 更严地管着，这里不重复报）
    corpus: list[tuple[Path, str]] = []
    sources: list[Path] = [doc]
    if refs.is_dir():
        sources.extend(sorted(refs.glob("*.md")))
    for folder in ("scripts", "tests"):
        base = skill / folder
        if base.is_dir():
            sources.extend(sorted(p for p in base.rglob("*") if p.is_file()))
    for path in sources:
        if is_cache(rel(path, skill)):
            continue
        content = read_text(path)
        if content is not None:
            corpus.append((path, content))
    for path in sorted(p for p in skill.rglob("*") if p.is_file()):
        where = rel(path, skill)
        if path == doc or where.startswith("references/") or is_test(where) or is_cache(where):
            continue
        if not any(mentions(text, path.name) for source, text in corpus if source != path):
            add(where, "R6", "孤儿文件：文件名未在 SKILL.md / references/*.md / scripts 下文本 / tests 下文本出现")

    # R7（缓存目录只报目录本身，不逐个报里面的文件；tests/ 下的缓存不报——安装与打包都排除 tests/）
    for path in sorted(skill.rglob("*")):
        where = rel(path, skill)
        if is_test(where):
            continue
        if path.is_dir() and path.name in CACHE_DIRS:
            add(where, "R7", f"缓存目录 {path.name} 不应出现在技能目录")
        elif path.is_file() and path.suffix == CACHE_SUFFIX and not any(part in CACHE_DIRS for part in where.split("/")[:-1]):
            add(where, "R7", f"缓存文件 {path.name} 不应出现在技能目录")

    # R8
    scanned = [doc]
    if refs.is_dir():
        scanned.extend(sorted(p for p in refs.rglob("*") if p.is_file()))
    scripts = skill / "scripts"
    if scripts.is_dir():
        scanned.extend(sorted(p for p in scripts.rglob("*") if p.is_file()))
    for path in scanned:
        content = read_text(path)
        if content is None:
            continue
        hits = [label for label, pattern in PERSONAL_PATHS if pattern.search(content)]
        if hits:
            add(rel(path, skill), "R8", "含个人机器绝对路径 " + ", ".join(f"'{hit}'" for hit in hits))

    return found


def is_cache(rel_path: str) -> bool:
    return rel_path.endswith(CACHE_SUFFIX) or any(part in CACHE_DIRS for part in rel_path.split("/"))


def is_test(rel_path: str) -> bool:
    return rel_path == "tests" or rel_path.startswith("tests/")


def mentions(text: str, filename: str) -> bool:
    """文件名作为完整单词出现（前后不紧贴字母、数字、下划线、点、连字符）。"""
    pattern = r"(?<![A-Za-z0-9_.-])" + re.escape(filename) + r"(?![A-Za-z0-9_.-])"
    return re.search(pattern, text) is not None


def read_text(path: Path) -> str | None:
    """UTF-8 文本返回内容；二进制或解码失败返回 None（文本类规则对其不适用）。"""
    try:
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None


HEADING = re.compile(r"^#{1,6}\s+(.*\S)\s*$")
LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\S")


def has_toc(text: str) -> bool:
    """前 TOC_HEAD_LINES 行内是否有目录：标题含「目录」或 Contents，且到下一个标题前有列表项。"""
    lines = text.splitlines()
    for index, line in enumerate(lines[:TOC_HEAD_LINES]):
        heading = HEADING.match(line)
        if not heading:
            continue
        title = heading.group(1)
        if "目录" not in title and "contents" not in title.lower():
            continue
        for follow in lines[index + 1:]:
            if HEADING.match(follow):
                break
            if LIST_ITEM.match(follow):
                return True
    return False


def check_suite(root: Path) -> tuple[list[str], list[Violation]]:
    skills = discover(root)
    violations: list[Violation] = []
    for skill in skills:
        violations.extend(check_skill(skill))
    return [skill.name for skill in skills], violations


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="Validate skills under skills/entries and skills/capabilities.")
    parser.add_argument("--root", type=Path, default=ROOT, help="仓库根（默认：脚本所在的仓库）")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    args = parser.parse_args(argv)
    names, violations = check_suite(args.root)
    if args.json:
        report = {
            "ok": not violations,
            "skills": names,
            "violations": [asdict(violation) for violation in violations],
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for violation in violations:
            print(violation.line())
        print(f"checked {len(names)} skill(s), {len(violations)} violation(s)")
    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())
