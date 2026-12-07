# -*- coding: utf-8 -*-
"""测试公用小件：把 scripts/ 放进 import 路径、造媒体假文件、算 sha256。

装配与审计只信 plan 里的媒体描述，从不开打媒体，所以测试用任意字节的假文件
当视频、当 PNG 即可；sha256 按假文件的真实字节算。
"""
import hashlib
import json
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL / "scripts"
CONTRACTS = SKILL / "contracts"
SCHEMA = CONTRACTS / "chapter_plan_v1.schema.json"

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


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
