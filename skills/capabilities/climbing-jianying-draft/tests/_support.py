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
CUES = [
    {"start": 5.90, "end": 8.40, "text": "这条线其实没有大动态"},
    {"start": 9.00, "end": 12.50, "text": "主要是一路的衔接"},
    {"start": 28.50, "end": 31.00, "text": "起步挂脚要高"},
    {"start": 46.00, "end": 48.20, "text": "看这一下"},
    {"start": 50.50, "end": 53.00, "text": "回来接着爬"},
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


def make_project(root):
    """造一个完整的项目目录：合规样例 plan 引用到的媒体、图片、字幕、词账本
    都是真实存在的假文件，媒体描述按它们重算 sha256。plan 写在
    <root>/draft/plan.json。返回 (root, plan)。"""
    root = Path(root)
    plan = load_fixture("chapter_plan_v1.valid.json")
    for source in plan["sources"]:
        _realise(root, source["media"])
    for overlay in plan["overlays"]:
        for clip in overlay["clips"]:
            _realise(root, clip["image"])
    write_json(root / "subs" / "cues.json", CUES)
    write_json(root / "subs" / "transcript.json", words_from_cues(CUES))
    write_json(root / "narration" / "cues_crux_01.json", CRUX_CUES)
    write_json(root / "narration" / "cues_review_01.json", REVIEW_CUES)
    write_json(root / "draft" / "plan.json", plan)
    return root, plan


def run_cli(script, *args, cwd=None):
    """跑 scripts/ 下的一个 CLI，返回 CompletedProcess（文本输出按 UTF-8 解码）。"""
    env = dict(os.environ, PYTHONUTF8="1")
    return subprocess.run([sys.executable, str(SCRIPTS / script), *map(str, args)],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", cwd=cwd, env=env)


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


def media(path, duration=90.0, width=2160, height=3840, fps=30.0):
    """源片准备的媒体描述：path, sha256, duration, width, height, fps。"""
    return {"path": str(path), "sha256": sha256_file(path),
            "duration": duration, "width": width, "height": height,
            "fps": fps}


def image(path, width=1080, height=1920):
    """叠加图层与静帧的图片描述。"""
    return {"path": str(path), "sha256": sha256_file(path),
            "width": width, "height": height}
