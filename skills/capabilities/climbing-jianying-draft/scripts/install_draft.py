# -*- coding: utf-8 -*-
"""install_draft.py — 把暂存草稿装进剪映草稿库；也负责移除装进去后没在剪映里
打开过的草稿（冒烟、重装时用）。

零转码：草稿只是三份 JSON，媒体仍按绝对路径链接在原处，不复制任何素材。

草稿库的位置不写死在技能里：--drafts-root 优先，其次环境变量
CLIMBING_JIANYING_DRAFTS（剪映「草稿位置」那个目录：下面是一个个草稿文件夹和
首页索引 root_meta_info.json）。

安装：
    python install_draft.py <暂存草稿目录> [--name 草稿名] [--drafts-root 草稿库]
                            [--plan plan.json] [--project DIR] [--record 路径] [--dry-run]
  1. 读暂存草稿的三份 JSON；草稿名取 --name，不给就用暂存草稿自己的名字。
  2. 在草稿库之外先把草稿名、路径、时间戳改好，过一遍 audit_draft.audit_draft
     （给了 --plan 再核对媒体哈希）；不过就不写进草稿库。
  3. 目标目录里有剪映自己的文件（说明被打开过）就拒绝：那是用户的活文档，
     要更新请换新草稿名。没打开过的同名草稿是本工具装的，原位替换。
  4. 写进 <草稿库>/<草稿名>/，更新首页索引，在暂存草稿的上一级写安装记录
     install.json。

移除：
    python install_draft.py --remove <草稿名> [--drafts-root 草稿库] [--dry-run]

剪映运行时会盖写首页索引，所以正式安装或移除前安装器自己把它关掉：先正常关闭
（taskkill 不带 /F），CLOSE_GRACE_SECONDS 内没退再强制结束；dry-run 只报告不关。
--no-close-jianying 或环境变量 CLIMBING_JIANYING_NO_CLOSE 关掉这一步（测试与
想自己管剪映的调用方用）。装完不替用户重新打开剪映。

退出码：0 完成；1 草稿没过审计（没有写进草稿库）；2 输入不对；
3 被拒绝（剪映已接管的草稿，不覆盖也不移除）。
"""
import argparse
import json
import os
import subprocess
import shutil
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import audit_draft

DRAFT_FILES = audit_draft.DRAFT_FILES
DRAFTS_ROOT_ENV = "CLIMBING_JIANYING_DRAFTS"
NO_CLOSE_ENV = "CLIMBING_JIANYING_NO_CLOSE"
NO_CLOSE_FLAG = "--no-close-jianying"
INDEX_NAME = "root_meta_info.json"
RECORD_NAME = "install.json"
JIANYING_IMAGE = "JianyingPro.exe"
JIANYING_UNIX = "JianyingPro"
CLOSE_GRACE_SECONDS = 3.0
# 剪映打开过草稿后会在目录里留下自己的文件：内容重写成它的富格式，出现
# draft_content.json.bak、subdraft/、Timelines/。
ADOPTED_MARKERS = ("draft_content.json.bak", "subdraft", "Timelines")
NAME_FORBIDDEN = '<>:"/\\|?*'
NAME_MAX = 80
MICROSECOND = 10 ** 15      # 时间戳至少 16 位微秒；13 位毫秒会被首页排到 1970 年


class InputError(Exception):
    """输入不对：读不了暂存草稿或 plan、草稿名不合法。"""


class Refused(Exception):
    """拒绝操作：草稿已被剪映接管。"""


def fold(path):
    return str(path).replace("\\", "/")


def drafts_root(flag, env=os.environ):
    """草稿库根目录：--drafts-root 优先，其次环境变量；都没有返回 None。"""
    if flag is not None:
        return Path(flag)
    value = (env.get(DRAFTS_ROOT_ENV) or "").strip()
    return Path(value) if value else None


def draft_name_error(name):
    """草稿名就是文件夹名；合法返回 None，否则返回说明。"""
    if not isinstance(name, str) or not name or name != name.strip():
        return "草稿名不能为空，也不能以空格开头或结尾：%r" % (name,)
    if name in (".", "..") or name.endswith("."):
        return "草稿名 %r 不能当文件夹名" % name
    if any(character in NAME_FORBIDDEN or ord(character) < 32
           for character in name):
        return "草稿名 %r 含不能出现在文件夹名里的字符" % name
    if len(name) > NAME_MAX:
        return "草稿名超过 %d 个字符：%r" % (NAME_MAX, name)
    return None


def is_adopted(draft_dir):
    """目录里有剪映自己的文件 = 剪映打开过这份草稿。"""
    draft_dir = Path(draft_dir)
    return any((draft_dir / marker).exists() for marker in ADOPTED_MARKERS)


def running_jianying():
    """运行中的剪映进程 pid 列表（含托盘）；查不到或不在 Windows/macOS 上返回空。"""
    try:
        if os.name == "nt":
            out = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq %s" % JIANYING_IMAGE,
                 "/FO", "CSV", "/NH"],
                capture_output=True, text=True, errors="replace",
                timeout=15).stdout
            pids = []
            for line in out.splitlines():
                cells = [cell.strip('"') for cell in line.split('","')]
                if len(cells) >= 2 and cells[0] == JIANYING_IMAGE:
                    pids.append(int(cells[1]))
            return pids
        out = subprocess.run(["pgrep", "-x", JIANYING_UNIX], capture_output=True,
                             text=True, errors="replace", timeout=15).stdout
        return [int(token) for token in out.split() if token.isdigit()]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def close_jianying(grace_seconds=CLOSE_GRACE_SECONDS):
    """关掉运行中的剪映：先正常关闭，等 grace_seconds 没退再强制结束。

    剪映自己会随时保存草稿，关掉它比装一个首页看不见的草稿便宜。返回报告
    {found, closed, forced, remaining}；不在运行返回 None。"""
    pids = running_jianying()
    if not pids:
        return None
    report = {"found": len(pids), "closed": 0, "forced": False, "remaining": 0}
    if os.name == "nt":
        for pid in pids:
            subprocess.run(["taskkill", "/PID", str(pid)], capture_output=True,
                           text=True, errors="replace", timeout=15)
    else:
        for pid in pids:
            try:
                os.kill(pid, 15)
            except OSError:
                pass
    deadline = time.monotonic() + grace_seconds
    while time.monotonic() < deadline:
        if not running_jianying():
            report["closed"] = len(pids)
            return report
        time.sleep(0.5)
    left = len(running_jianying())
    report["closed"] = len(pids) - left
    report["forced"] = True
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/IM", JIANYING_IMAGE],
                       capture_output=True, text=True, errors="replace", timeout=15)
    else:
        for pid in running_jianying():
            try:
                os.kill(pid, 9)
            except OSError:
                pass
    time.sleep(0.5)
    report["remaining"] = len(running_jianying())
    return report


def settle_jianying(no_close, dry_run):
    """安装/移除前的剪映处置：默认关掉它；--no-close 或环境变量只提示。
    dry-run 不关只报告。返回写进安装记录的报告或 None。"""
    if no_close or (os.environ.get(NO_CLOSE_ENV) or "").strip():
        return None
    if dry_run:
        count = len(running_jianying())
        if count:
            print("dry-run：剪映正在运行（%d 个进程），正式安装时会先把它关掉" % count)
        return None
    report = close_jianying()
    if report:
        print("jianying: 已关闭运行中的剪映（%d 个进程%s）" % (
            report["found"], "，正常关闭未退后强制结束" if report["forced"] else ""))
        if report["remaining"]:
            print("jianying: 仍有 %d 个进程没退，首页索引可能被它盖写" % report["remaining"])
    return report


def read_staging(staging):
    """暂存草稿的三份 JSON。"""
    documents = {}
    for name in DRAFT_FILES:
        try:
            documents[name] = json.loads(
                (Path(staging) / name).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise InputError("暂存草稿的 %s 读不了：%s" % (name, exc))
    return documents


def read_plan(plan_path, project):
    if plan_path is None:
        return None, None
    try:
        plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InputError("plan 读不了 %s：%s" % (plan_path, exc))
    return plan, (Path(project) if project is not None
                  else Path(plan_path).resolve().parent.parent)


def stage(documents, name, library):
    """在草稿库之外把三份 JSON 改成安装后的样子，放进系统临时目录。

    草稿名与路径都指向安装位置；时间戳用微秒——首页按它降序，13 位毫秒会被
    排到 1970 年沉底。返回 (暂放目录, 时间戳)。
    """
    content = documents["draft_content.json"]
    content["name"] = name
    target = library / name
    timestamp = time.time_ns() // 1000
    meta = dict(documents["draft_meta_info.json"])
    meta.update({
        "draft_name": name,
        "draft_fold_path": str(target),
        "draft_root_path": str(library),
        "tm_draft_create": timestamp,
        "tm_draft_modified": timestamp,
    })
    folder = Path(tempfile.mkdtemp(prefix="jianying-install-"))
    for filename, document in (("draft_content.json", content),
                               ("draft_info.json", content),
                               ("draft_meta_info.json", meta)):
        (folder / filename).write_text(
            json.dumps(document, ensure_ascii=False, separators=(",", ":")) + "\n",
            encoding="utf-8")
    return folder, timestamp


def write_atomic(path, text):
    """先写临时文件再换名，免得写到一半把首页索引弄坏。"""
    temporary = Path("%s.tmp-%d" % (path, os.getpid()))
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def load_index(library):
    """首页索引 root_meta_info.json；没有就返回 (None, None)。"""
    index = Path(library) / INDEX_NAME
    if not audit_draft.file_exists(index):
        return None, None
    try:
        return index, json.loads(index.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InputError("首页索引 %s 读不了：%s（剪映可能正在运行）" % (index, exc))


def upsert_index(library, target, timestamp):
    """首页列表的事实源是草稿库根的 root_meta_info.json（all_draft_store 按
    tm_draft_create 降序）：剪映扫描时吸收一次时间戳后不再回读各草稿的 meta，
    所以条目要在这里直接写对，排序从第一次打开就是对的。"""
    index, document = load_index(library)
    if index is None:
        return False
    store = document.setdefault("all_draft_store", [])
    entry = next((item for item in store if isinstance(item, dict)
                  and fold(item.get("draft_fold_path", "")) == fold(target)), None)
    if entry is None:
        entry = json.loads(
            (Path(target) / "draft_meta_info.json").read_text(encoding="utf-8"))
        entry["draft_fold_path"] = fold(target)
        store.append(entry)
    for key in ("tm_draft_create", "tm_draft_modified"):
        value = entry.get(key)
        if (not isinstance(value, int) or isinstance(value, bool)
                or value <= MICROSECOND):
            entry[key] = timestamp
    entry["tm_draft_modified"] = timestamp
    write_atomic(index, json.dumps(document, ensure_ascii=False))
    return True


def drop_index_entry(library, target, name):
    """从首页索引里撤掉这个草稿的条目；没有索引返回 False。"""
    index, document = load_index(library)
    if index is None:
        return False
    store = document.get("all_draft_store", [])

    def mine(item):
        if not isinstance(item, dict):
            return False
        where = item.get("draft_fold_path")
        return (fold(where) == fold(target)) if where else (
            item.get("draft_name") == name)

    kept = [item for item in store if not mine(item)]
    if len(kept) != len(store):
        document["all_draft_store"] = kept
        write_atomic(index, json.dumps(document, ensure_ascii=False))
        return True
    return False


def install(args, library, settled=None):
    documents = read_staging(args.staging)
    name = (documents["draft_content.json"].get("name")
            if args.name is None else args.name)
    error = draft_name_error(name)
    if error:
        raise InputError(error)
    target = library / name
    occupied = target.exists()
    if occupied and is_adopted(target):
        raise Refused(
            "草稿「%s」已被剪映打开过（目录里有剪映自己的文件），它归你所有，"
            "不覆盖；要更新请换一个新草稿名，用 --name 安装" % name)
    plan, project = read_plan(args.plan, args.project)

    staged, timestamp = stage(documents, name, library)
    try:
        errors, summary = audit_draft.audit_draft(staged, plan, project)
        if errors:
            for item in errors:
                print(item)
            print("草稿没过审计，已撤回：没有写进草稿库")
            return 1
        if args.dry_run:
            print("dry-run：将把 %s 装进 %s" % (args.staging, target))
            if occupied:
                print("dry-run：会替换没打开过的同名草稿")
            print("dry-run：审计通过，没有动任何文件")
            return 0

        if occupied:
            shutil.rmtree(target)
        shutil.copytree(staged, target)
    finally:
        shutil.rmtree(staged, ignore_errors=True)

    print("installed: %s" % target)
    if occupied:
        print("替换了没打开过的同名草稿")
    if upsert_index(library, target, timestamp):
        print("index: 已更新首页索引 %s" % INDEX_NAME)
    print("tracks: %s" % " ".join(summary.get("tracks", [])))
    print("protected_atoms: %s" % summary.get("protected_atoms", "not_verified"))

    staging = Path(args.staging).absolute()
    record_path = (Path(args.record) if args.record is not None
                   else staging.parent / RECORD_NAME)
    record = {
        "draft_name": name,
        "drafts_root": str(library),
        "draft_dir": str(target),
        "staging": str(staging),
        "plan": str(Path(args.plan).resolve()) if args.plan is not None else None,
        "installed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "tracks": summary.get("tracks", []),
        "audit": {"ok": True, "errors": [],
                  "protected_atoms": summary.get(
                      "protected_atoms", "not_verified")},
    }
    if settled is not None:
        record["jianying"] = settled
    record_path.parent.mkdir(parents=True, exist_ok=True)
    record_path.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n",
                           encoding="utf-8")
    print("record: %s" % record_path)
    return 0


def remove_draft(name, library, dry_run):
    error = draft_name_error(name)
    if error:
        raise InputError(error)
    target = library / name
    if not target.exists():
        raise InputError("草稿库里没有叫「%s」的草稿：%s" % (name, target))
    if is_adopted(target):
        raise Refused(
            "草稿「%s」已被剪映打开过，它归你所有，不移除" % name)
    if dry_run:
        print("dry-run：将移除 %s 和它的首页索引条目" % target)
        return 0
    shutil.rmtree(target)
    print("removed: %s" % target)
    if drop_index_entry(library, target, name):
        print("index: 已撤掉它的首页索引条目")
    return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(
        description="把暂存草稿装进剪映草稿库，或移除没在剪映里打开过的草稿。")
    parser.add_argument("staging", nargs="?", help="暂存草稿目录（build_draft.py 的产物）")
    parser.add_argument("--name", help="草稿名（也是文件夹名）；默认用暂存草稿自己的名字")
    parser.add_argument("--drafts-root", help="剪映草稿库根目录；默认取环境变量 %s"
                        % DRAFTS_ROOT_ENV)
    parser.add_argument("--plan", type=Path,
                        help="装配这份草稿用的章节计划；给了就再核对媒体哈希")
    parser.add_argument("--project", type=Path,
                        help="plan 里相对路径的基准目录；默认取 plan 所在目录的上一级")
    parser.add_argument("--record", type=Path,
                        help="安装记录的路径；默认写在暂存草稿的上一级（%s）"
                        % RECORD_NAME)
    parser.add_argument("--dry-run", action="store_true", help="只检查和说明，不动任何文件")
    parser.add_argument("--remove", help="移除这个草稿名的草稿（没在剪映里打开过的）")
    parser.add_argument(NO_CLOSE_FLAG, action="store_true",
                        help="不关运行中的剪映（默认先关再装；%s=1 同效）" % NO_CLOSE_ENV)
    args = parser.parse_args(argv)

    library = drafts_root(args.drafts_root)
    if library is None:
        print("不知道草稿库在哪：用 --drafts-root 给出剪映的草稿位置，"
              "或设环境变量 %s" % DRAFTS_ROOT_ENV)
        return 2
    try:
        settled = settle_jianying(args.no_close_jianying, args.dry_run)
        if args.remove is not None:
            return remove_draft(args.remove, library, args.dry_run)
        if args.staging is None:
            parser.error("要么给暂存草稿目录，要么用 --remove <草稿名>")
        return install(args, library, settled)
    except InputError as exc:
        print(exc)
        return 2
    except Refused as exc:
        print(exc)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
