"""测试辅助：把 scripts/ 下的脚本当模块加载、写临时文件。

技能目录里不许留缓存（套件校验 R7），所以加载前关掉字节码写入；
跑测试仍建议带 -B：python -B -m unittest discover -s skills/capabilities/climbing-transcribe/tests
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SKILL = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL / "scripts"
CONTRACTS = SKILL / "contracts"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def load_script(name: str):
    """按文件路径加载 scripts/<name>.py（不走包机制，技能不是包）。"""
    spec = importlib.util.spec_from_file_location(f"climbing_transcribe_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_cli(name: str, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    """跑 scripts/<name>.py，返回完成结果（文本按 UTF-8 解码）。

    子进程统一用 UTF-8 输出（PYTHONIOENCODING），测试不受控制台代码页影响。"""
    merged = dict(os.environ)
    if env:
        merged = dict(env)
    merged["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPTS / f"{name}.py"), *args],
        capture_output=True, text=True, encoding="utf-8", env=merged,
    )


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def write_json(path: Path, doc) -> Path:
    return write(path, json.dumps(doc, ensure_ascii=False, indent=1))


def read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))
