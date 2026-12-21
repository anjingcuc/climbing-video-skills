# -*- coding: utf-8 -*-
"""测试公用小件：把 scripts/ 放进 import 路径、造媒体假文件、算 sha256。

装配与审计只信 plan 里的媒体描述，从不开打媒体，所以测试用任意字节的假文件
当视频、当 PNG 即可；sha256 按假文件的真实字节算。
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL / "scripts"
CONTRACTS = SKILL / "contracts"
SCHEMA = CONTRACTS / "chapter_plan_v1.schema.json"
FIXTURES = SKILL / "tests" / "fixtures"

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def load_fixture(name):
    return read_json(FIXTURES / name)


# 源片本地时间上的字幕（秒），与合规样例 plan 的各段时间线段对得上。
# 词界特意避开各切点 ±1.2 s 的搜索窗，所以这份项目装配时不会发生气口吸附；
# 气口吸附的测试另造数据。
CUES = [
    {"start": 5.95, "end": 8.45, "text": "这条线其实没有大动态"},
    {"start": 31.00, "end": 33.50, "text": "起步挂脚要高"},
    {"start": 48.10, "end": 49.90, "text": "回放这一下"},
    {"start": 55.10, "end": 56.40, "text": "这一甩"},
    {"start": 56.40, "end": 58.30, "text": "力量就流动起来了"},
    {"start": 80.00, "end": 82.30, "text": "站起来"},
]
CRUX_CUES = [
    {"start": 0.2, "end": 3.0, "text": "重心先压到左脚"},
    {"start": 3.2, "end": 6.5, "text": "再反手去抓这个点"},
]
REVIEW_CUES = [
    {"start": 0.1, "end": 2.8, "text": "做得好的是重心压得低"},
    {"start": 3.0, "end": 5.5, "text": "可以改进的是出手再果断一点"},
]


def words_from_cues(cues, step=0.4):
    """把字幕切成 step 秒一个的词，得到一份扁平词级账本（climbing-transcribe 的
    transcript.json 形状：顶层 words 数组）。"""
    words = []
    for cue in cues:
        start = cue["start"]
        while start < cue["end"] - 1e-9:
            end = min(round(start + step, 3), cue["end"])
            words.append({"gid": "w%04d" % len(words), "text": "词",
                          "start": round(start, 3), "end": round(end, 3)})
            start = end
    return {"engine": "test", "words": words}


def _realise(root, descriptor):
    """按描述里的相对路径造一个假文件，并把 sha256 换成这个文件的真实值。"""
    path = make_file(root / descriptor["path"])
    descriptor["sha256"] = sha256_file(path)


def make_project(root, fixture="chapter_plan_v1.valid.json", cues=CUES):
    """造一个完整的项目目录：夹具 plan 引用到的媒体、图片、字幕、词账本
    都是真实存在的假文件，描述里的 sha256 按它们重算。媒体描述的 path 是
    绝对路径（指向 root 下），图片与字幕用项目内相对路径。plan 写在
    <root>/draft/plan.json。返回 (root, plan)。

    fixture 是 tests/fixtures 下的章节计划夹具；v01 的字幕用 cues（词账本由它
    切出），讲解段字幕只在 plan 引用时才写。
    """
    root = Path(root)
    plan = load_fixture(fixture)
    for source in plan["sources"]:
        if source["kind"] != "still":
            # 夹具里的占位绝对路径是 /video-project/<项目内相对路径>，换成 root 下的真实路径
            inside = source["media"]["path"].lstrip("/").split("/", 1)[1]
            source["media"]["path"] = str(root / inside)
        _realise(root, source["media"])
    for overlay in plan["overlays"]:
        for clip in overlay["clips"]:
            _realise(root, clip["image"])
    for evidence in plan.get("evidence", []):
        _realise(root, evidence)
    captioned = {caption["file"] for caption in plan.get("captions", [])}
    if "subs/cues.json" in captioned:
        write_json(root / "subs" / "cues.json", cues)
        write_json(root / "subs" / "transcript.json", words_from_cues(cues))
    if "narration/cues_crux_01.json" in captioned:
        write_json(root / "narration" / "cues_crux_01.json", CRUX_CUES)
    if "narration/cues_review_01.json" in captioned:
        write_json(root / "narration" / "cues_review_01.json", REVIEW_CUES)
    write_json(root / "draft" / "plan.json", plan)
    return root, plan


def run_cli(script, *args, cwd=None, env=None):
    """跑 scripts/ 下的一个 CLI，返回 CompletedProcess（文本输出按 UTF-8 解码）。
    env 里给的变量会叠加到当前环境上（设为 None 表示移除）。测试永远不关
    运行中的剪映：CLIMBING_JIANYING_NO_CLOSE 默认置 1，要测关闭逻辑的用例自己传 None。"""
    child_env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
                     CLIMBING_JIANYING_NO_CLOSE="1")
    for key, value in (env or {}).items():
        if value is None:
            child_env.pop(key, None)
        else:
            child_env[key] = value
    return subprocess.run([sys.executable, str(SCRIPTS / script), *map(str, args)],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", cwd=cwd, env=child_env)


def write_json(path, document):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    return path


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def make_file(path, payload=b"not-a-real-media-file"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path
