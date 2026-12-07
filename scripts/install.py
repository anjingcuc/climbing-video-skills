#!/usr/bin/env python3
"""把仓库 skills/entries/* 与 skills/capabilities/* 镜像到智能体技能目录，并用安装清单守护覆盖。

用法：
  python scripts/install.py                       安装全部技能（默认目标 ~/.agents/skills）
  python scripts/install.py --skill NAME          只装一个
  python scripts/install.py --check [--strict]    逐文件哈希比对安装副本与仓库，漂移即非零退出
  python scripts/install.py --replace             目标目录不受管时：先 zip 备份再覆盖

安装清单 <dest>/.climbing-skills-install.json 记录受管技能与逐文件 sha256（DSH 只扫
<name>/SKILL.md 与平铺 <name>.md，不会读到它）。安装副本排除 tests/ 与缓存
（__pycache__/、.pytest_cache/、*.pyc），与打包口径一致。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GROUPS = ("entries", "capabilities")
CACHE_DIRS = {"__pycache__", ".pytest_cache"}
CACHE_SUFFIX = ".pyc"
EXCLUDED_DIRS = CACHE_DIRS | {"tests"}
MANIFEST_NAME = ".climbing-skills-install.json"
BACKUP_ENV = "CLIMBING_SKILLS_BACKUP_DIR"
CLIMBING_PREFIX = "climb"


def default_backup_dir(dest: Path) -> Path:
    """--replace 的备份目录：环境变量 CLIMBING_SKILLS_BACKUP_DIR，否则技能目录下的隐藏文件夹。"""
    return Path(os.environ[BACKUP_ENV]) if os.environ.get(BACKUP_ENV) else dest / ".climbing-skills-backup" / "install"


def rel(path: Path, base: Path) -> str:
    return path.relative_to(base).as_posix()


def discover(repo: Path) -> dict[str, tuple[str, Path]]:
    """仓库里的全部技能：name -> (目录组, 路径)。目录组不存在按空处理。

    同名技能同时出现在两个目录组时抛 ValueError：否则后扫到的会静默盖掉先装的。
    """
    skills: dict[str, tuple[str, Path]] = {}
    for group in GROUPS:
        base = repo / "skills" / group
        if base.is_dir():
            for path in sorted(base.iterdir()):
                if path.is_dir():
                    if path.name in skills:
                        raise ValueError(f"{path.name} 同时出现在 {skills[path.name][0]} 与 {group}；技能名必须唯一")
                    skills[path.name] = (group, path)
    return skills


def included_files(skill: Path) -> dict[str, Path]:
    """安装/打包/比对时纳入的文件：posix 相对路径 -> 路径。排除顶层 tests/ 与缓存。"""
    files: dict[str, Path] = {}
    for path in sorted(skill.rglob("*")):
        if not path.is_file():
            continue
        parts = rel(path, skill).split("/")
        if parts[0] in EXCLUDED_DIRS or any(part in CACHE_DIRS for part in parts) or path.suffix == CACHE_SUFFIX:
            continue
        files["/".join(parts)] = path
    return files


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_manifest(dest: Path) -> dict:
    path = dest / MANIFEST_NAME
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"version": 1, "skills": {}}


def save_manifest(dest: Path, manifest: dict) -> Path:
    path = dest / MANIFEST_NAME
    manifest["skills"] = {name: manifest["skills"][name] for name in sorted(manifest["skills"])}
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def mirror(skill: Path, files: dict[str, Path], target: Path) -> None:
    """让 target 与 files 逐文件一致：多出的删掉，内容变化的重写。"""
    for path in sorted(target.rglob("*"), reverse=True) if target.is_dir() else []:
        where = rel(path, target)
        if path.is_file() and where not in files:
            path.unlink()
        elif path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    for where, path in files.items():
        destination = target / where
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.is_file() or destination.read_bytes() != path.read_bytes():
            shutil.copyfile(path, destination)


def backup_directory(target: Path, backup_dir: Path) -> Path:
    """把即将被覆盖的目录完整打包（含缓存），返回 zip 路径。"""
    backup_dir.mkdir(parents=True, exist_ok=True)
    path = backup_dir / f"{target.name}-{datetime.now():%Y%m%d-%H%M%S-%f}.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for item in sorted(target.rglob("*")):
            if item.is_file():
                archive.write(item, f"{target.name}/{rel(item, target)}")
    return path


def install(repo: Path, dest: Path, selected: list[str] | None, replace: bool = False, backup_dir: Path | None = None) -> int:
    skills = discover(repo)
    manifest = load_manifest(dest)
    errors = installed = 0
    for name in selected_skills(repo, selected):
        if name not in skills:
            print(f"error: 仓库里没有技能 '{name}'（skills/entries、skills/capabilities 下都没有）")
            errors += 1
            continue
        target = dest / name
        if target.exists() and name not in manifest["skills"]:
            if not replace:
                print(f"error: {name}: 目标目录已存在且不在安装清单里（不受管），拒绝覆盖；确认无误后用 --replace")
                errors += 1
                continue
            backup = backup_directory(target, backup_dir or default_backup_dir(dest))
            print(f"backup: {backup}")
        group, skill = skills[name]
        files = included_files(skill)
        mirror(skill, files, target)
        manifest["skills"][name] = {"group": group, "files": {where: sha256(path) for where, path in files.items()}}
        print(f"installed {name} ({len(files)} files)")
        installed += 1
    if installed:
        print(f"manifest: {save_manifest(dest, manifest)}")
    print(f"installed {installed} skill(s), {errors} error(s)")
    return 1 if errors else 0


def selected_skills(repo: Path, selected: list[str] | None) -> list[str]:
    return sorted(discover(repo)) if selected is None else selected


def check(repo: Path, dest: Path, selected: list[str] | None, strict: bool) -> int:
    """仓库里每个技能的安装副本必须与仓库逐文件哈希一致。"""
    skills = discover(repo)
    ok = drift = 0
    names = selected_skills(repo, selected)
    for name in names:
        if name not in skills:
            print(f"drift {name}: 仓库里没有这个技能（skills/entries、skills/capabilities 下都没有）")
            drift += 1
            continue
        target = dest / name
        if not target.is_dir():
            print(f"drift {name}: 未安装（技能目录不存在）")
            drift += 1
            continue
        repo_files = {where: sha256(path) for where, path in included_files(skills[name][1]).items()}
        installed = {where: sha256(path) for where, path in included_files(target).items()}
        diffs = [f"{where} missing (安装副本缺这个文件)" for where in sorted(repo_files) if where not in installed]
        diffs += [f"{where} changed (安装副本 != 仓库)" for where in sorted(repo_files)
                  if where in installed and repo_files[where] != installed[where]]
        diffs += [f"{where} extra (安装副本多出文件)" for where in sorted(installed) if where not in repo_files]
        if diffs:
            drift += 1
            for diff in diffs:
                print(f"drift {name}: {diff}")
        else:
            ok += 1
            print(f"ok    {name} ({len(repo_files)} files)")
    # 已安装但仓库没有的 climb* 目录：旧技能或别的工作树正在做的，只提示；--strict 才算失败。
    extras = sorted(path.name for path in dest.iterdir()
                    if path.is_dir() and path.name.startswith(CLIMBING_PREFIX) and path.name not in skills) if dest.is_dir() else []
    for name in extras:
        print(f"extra {name} (已安装但仓库没有；{'--strict 下算失败' if strict else '不受管，不算失败'})")
    print(f"checked {len(names)} skill(s): {ok} ok, {drift} drift; {len(extras)} extra")
    return 1 if drift or (strict and extras) else 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="Mirror skills/entries and skills/capabilities into the agent skills directory.")
    parser.add_argument("--repo", type=Path, default=ROOT, help="仓库根（默认：脚本所在的仓库）")
    parser.add_argument("--dest", type=Path, default=Path.home() / ".agents" / "skills", help="智能体技能目录")
    parser.add_argument("--backup-dir", type=Path, default=None, help="--replace 时存放被覆盖目录 zip 的目录")
    parser.add_argument("--skill", action="append", help="只处理这个技能（可重复）")
    parser.add_argument("--check", action="store_true", help="只比对不安装：安装副本与仓库逐文件哈希一致才通过")
    parser.add_argument("--strict", action="store_true", help="--check 时把 extra（已安装但仓库没有的 climb* 目录）也算失败")
    parser.add_argument("--replace", action="store_true", help="目标目录不受管时：先 zip 备份到 --backup-dir 再覆盖")
    args = parser.parse_args(argv)
    try:
        if args.check:
            return check(args.repo, args.dest, args.skill, args.strict)
        return install(args.repo, args.dest, args.skill, args.replace, args.backup_dir)
    except ValueError as error:
        print(f"error: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
