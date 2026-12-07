# -*- coding: utf-8 -*-
"""tts_engine.py — 在 IndexTTS2 的 venv 里跑的合成端：装一次模型，把计划里的每句合成成原始录音。

  <venv python> scripts/tts_engine.py --repo <index-tts 引擎仓> --ref <参考音.wav> \
      --plan <plan.json> --report <report.json> [--device auto|cpu|cuda]

由 tts.py 起子进程调用，不单独用。plan.json 是 [{role, text, out}]，out 写绝对路径；
report.json 是 {device, use_fp16, synthesized}。引擎日志走标准输出，tts.py 原样透出来。

引擎参数全系列固定：fp16（CPU 除外）、不用 BigVGan 的自定义 CUDA kernel、不加载 Qwen 情绪模型
（口播不用情绪文本，省一份显存）。引擎的权重路径都相对仓库根，所以先切到仓库目录再导入；
权重一律读仓库本地，不联网核对（HF_HUB_OFFLINE=1）。
退出码：0 成功；2 参数或计划不合规；3 这个解释器装不下 IndexTTS2；其它非零是引擎自己抛的异常。
只用标准库、本技能的 narration_common.py，以及 IndexTTS2 自己的依赖。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import narration_common as nc


def read_plan(path: str) -> list[dict]:
    """合成计划：非空的 JSON 数组，每条 role 合规、text 是非空单行、out 是要写的路径。"""
    try:
        plan = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise nc.NarrationError(f"读不了合成计划 {path}：{error}") from error
    if not isinstance(plan, list) or not plan:
        raise nc.NarrationError(f"合成计划 {path} 必须是非空的 JSON 数组")
    for index, item in enumerate(plan):
        if not isinstance(item, dict):
            raise nc.NarrationError(f"合成计划第 {index + 1} 条不是对象")
        try:
            nc.require_safe_role(item.get("role"))
        except nc.NarrationError as error:
            raise nc.NarrationError(f"合成计划第 {index + 1} 条：{error}") from error
        text, out = item.get("text"), item.get("out")
        if not isinstance(text, str) or not text.strip() or "\n" in text or "\r" in text:
            raise nc.NarrationError(f"合成计划第 {index + 1} 条的 text 必须是非空的单行文本")
        if not isinstance(out, str) or not out.strip():
            raise nc.NarrationError(f"合成计划第 {index + 1} 条的 out（原始录音的路径）不能为空")
    return plan


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tts_engine.py", description="在 IndexTTS2 的 venv 里把合成计划里的每句合成成原始录音。")
    parser.add_argument("--repo", required=True, help="IndexTTS2 引擎仓的根目录（含 checkpoints/）")
    parser.add_argument("--ref", required=True, help="参考音 WAV")
    parser.add_argument("--plan", required=True, help="合成计划 plan.json：[{role, text, out}]")
    parser.add_argument("--report", required=True, help="写回给 tts.py 的报告 report.json")
    parser.add_argument("--device", choices=["auto", "cpu", "cuda"], default="auto", help="合成用 GPU 还是 CPU")
    return parser


def load_engine(repo: Path, device: str | None, use_fp16: bool):
    """切到引擎仓、导入 IndexTTS2 并装一次模型；装不下就说明该用哪个解释器。"""
    os.chdir(repo)
    sys.path.insert(0, str(repo))
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    try:
        from indextts.infer_v2 import IndexTTS2
    except ImportError as error:
        missing = getattr(error, "name", None) or error
        raise nc.NarrationError(
            f"这个 Python 跑不了 IndexTTS2（缺模块 {missing}）。"
            "引擎要用它自己的 venv：经 tts.py 的 --python 指到 venv 的 python.exe；"
            "--repo 也要指向真正的 IndexTTS2 仓库。", nc.EXIT_NOT_READY) from error
    return IndexTTS2(cfg_path="checkpoints/config.yaml", model_dir="checkpoints",
                     use_fp16=use_fp16, device=device, use_cuda_kernel=False, use_qwen_emo=False)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    try:
        repo = Path(args.repo).resolve()
        if not repo.is_dir() or not (repo / "checkpoints").is_dir():
            raise nc.NarrationError(f"{args.repo} 下没有 checkpoints/：--repo 要指向 IndexTTS2 引擎仓的根目录")
        reference = Path(args.ref).resolve()
        if not reference.is_file():
            raise nc.NarrationError(f"参考音不存在：{args.ref}")
        plan = read_plan(args.plan)
        outputs = [Path(item["out"]).resolve() for item in plan]
    except nc.NarrationError as error:
        print(f"错误：{error}", file=sys.stderr)
        return nc.EXIT_USAGE
    for output in outputs:
        output.parent.mkdir(parents=True, exist_ok=True)

    try:
        engine = load_engine(repo, None if args.device == "auto" else args.device, args.device != "cpu")
    except nc.NarrationError as error:
        print(f"错误：{error}", file=sys.stderr)
        return error.exit_code
    print(f"引擎就绪：设备 {engine.device}，fp16 {engine.use_fp16}")

    for item, output in zip(plan, outputs):
        engine.infer(str(reference), item["text"], str(output))
        if not output.is_file() or output.stat().st_size == 0:
            print(f"错误：引擎没有写出「{item['role']}」的原始录音 {output}", file=sys.stderr)
            return 4
        print(f"已合成「{item['role']}」→ {output.name}")
    report = {"device": engine.device, "use_fp16": bool(engine.use_fp16),
              "synthesized": [item["role"] for item in plan]}
    Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
