#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run.py：攀岩视频的词级转写——转调 whisperx-subtitles 的 run_pipeline.py。

本脚本是薄壳（任意 Python 可跑，只用标准库）：把 lexicon.py 产出的 glossary.txt 与
corrections.json 连同媒体交给转写引擎，引擎的退出码原样返回；成功后用同一份 glossary
求术语高亮，在 outdir 里多写一个 terms.json。

用法：
  python run.py <媒体> --outdir subs --glossary subs/lexicon/glossary.txt \
      --corrections subs/lexicon/corrections.json [--llm auto|never] [--config llm.json] \
      [--python <转写 venv 的 python>] [--engine-dir <whisperx-subtitles 技能目录>] \
      [--speech-end <口播结束的秒数>] [-- <引擎的其余参数，如 --head-context ... --tail-repair ...>]

--speech-end：口播在某刻之后没有了（落地声、环境音）。引擎会把末 30 秒里没转写出来的声音
当成丢段而停线，所以先把声音截到那一刻再交给它；起点不动，账本的时间轴与源片一致。

环境变量（参数优先）：
  CLIMBING_PYTHON_WHISPERX         转写 venv 的 python
  CLIMBING_WHISPERX_SUBTITLES_DIR  whisperx-subtitles 技能目录（缺省取本技能旁边的同名技能）

退出码沿用引擎的五个：0 成功；1 输入/预检失败；2 质量闸或一致性闸未过、LLM 配置缺失；
3 LLM 认证失败；4 网络/超时。含义与处置见 references/contract.md。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True            # 技能目录里不留 __pycache__（套件校验 R7）
sys.path.insert(0, str(Path(__file__).resolve().parent))
import highlight  # noqa: E402

EXIT_MEANING = {
    0: "成功",
    1: "输入/预检失败：媒体读不出，或近静音被拒识",
    2: "质量闸或一致性闸未过；--llm auto 时也可能是 LLM 配置缺失",
    3: "LLM 认证失败：api_key 无效或过期",
    4: "网络/超时",
}
EXIT_HINTS = {
    2: "上面列着违例的 gid/文本/原因。头部幻觉用 `-- --head-context`、尾部复读环用 "
       "`-- --tail-repair` 重跑；缺 LLM 配置就补上再跑，或先用 --llm never。",
    3: "检查 LLM 配置里的 api_key（--config 指的文件），或先用 --llm never 出无标点的底稿。",
    4: "网络恢复后重跑；asr_raw.json 缓存命中，不会重转写。",
}


def split_engine_args(argv: list[str]) -> tuple[list[str], list[str]]:
    """命令行在第一个 `--` 处分成两段：前段是本脚本的参数，后段原样交给引擎。"""
    if "--" in argv:
        cut = argv.index("--")
        return argv[:cut], argv[cut + 1:]
    return argv, []


def default_engine_dir(skill_dir) -> Path:
    """引擎目录的缺省值：与本技能装在同一个技能目录下的 whisperx-subtitles。"""
    return Path(skill_dir).resolve().parent / "whisperx-subtitles"


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(
        description="攀岩视频词级转写：转调 whisperx-subtitles，透传退出码，成功后出 terms.json")
    parser.add_argument("media", help="音视频文件")
    parser.add_argument("--speech-end", type=float, default=None,
                        help="口播结束的时刻（秒，媒体时间轴）：之后的声音不交给引擎；时间轴不变")
    parser.add_argument("--outdir", required=True, help="产物目录（项目内即 subs/）")
    parser.add_argument("--glossary", required=True, help="lexicon.py 产出的 glossary.txt")
    parser.add_argument("--corrections", required=True, help="lexicon.py 产出的 corrections.json")
    parser.add_argument("--llm", choices=["auto", "never"], default="never",
                        help="auto=命令内真调用 LLM 校对；never=不调用（默认）")
    parser.add_argument("--config", default="", help="LLM 配置文件（引擎默认找 ~/.course-llm.json）")
    parser.add_argument("--python", default="", help="转写 venv 的 python"
                        "（省略时取 CLIMBING_PYTHON_WHISPERX）")
    parser.add_argument("--engine-dir", default="", help="whisperx-subtitles 技能目录"
                        "（省略时取 CLIMBING_WHISPERX_SUBTITLES_DIR，再缺省取旁边的同名技能）")
    argv = list(sys.argv[1:] if argv is None else argv)
    own, engine_args = split_engine_args(argv)
    args, unknown = parser.parse_known_args(own)
    if unknown:
        parser.error(f"不认识的参数 {unknown}：引擎的参数要写在 `--` 后面，"
                     "例如 `-- --head-context <音频> <秒>`")

    for label, path in (("media", Path(args.media)), ("glossary", Path(args.glossary)),
                        ("corrections", Path(args.corrections))):
        if not path.is_file():
            return fail(f"{label} 不存在：{path}")
    if args.speech_end is not None and args.speech_end <= 0:
        return fail(f"--speech-end 要是正数秒：{args.speech_end}")
    python = args.python or os.environ.get("CLIMBING_PYTHON_WHISPERX", "")
    if not python:
        return fail("没给 --python，环境变量 CLIMBING_PYTHON_WHISPERX 也没设："
                    "转写要用装了 whisperx 的独立 venv")
    if not Path(python).is_file():
        return fail(f"转写 venv 的 python 不存在：{python}")
    engine_dir = (args.engine_dir or os.environ.get("CLIMBING_WHISPERX_SUBTITLES_DIR", "")
                  or default_engine_dir(Path(__file__).resolve().parents[1]))
    runner = Path(engine_dir) / "scripts" / "run_pipeline.py"
    if not runner.is_file():
        return fail(f"找不到引擎入口 run_pipeline.py：{runner}\n"
                    "      指南：用 --engine-dir 或 CLIMBING_WHISPERX_SUBTITLES_DIR "
                    "指向 whisperx-subtitles 技能目录")

    outdir = Path(args.outdir)
    stale = outdir / "terms.json"             # 上一次成功留下的高亮不能冒充这次的产物
    if stale.is_file():
        stale.unlink()
    media = args.media
    if args.speech_end is not None:
        try:
            media = str(speech_cut(args.media, args.speech_end, outdir))
        except (RuntimeError, OSError) as error:
            return fail(str(error))
    cmd = [python, str(runner), media, "--outdir", str(outdir),
           "--glossary", args.glossary, "--corrections", args.corrections,
           "--llm", args.llm]
    if args.config:
        cmd += ["--config", args.config]
    cmd += engine_args                         # 同名参数以 `--` 之后的为准（引擎取后出现的）
    print(f"[climbing-transcribe] 转调 whisperx-subtitles：{runner}", flush=True)
    code = subprocess.run(cmd).returncode
    if code != 0:
        meaning = EXIT_MEANING.get(code, "引擎异常退出（不在约定的五个退出码里）")
        print(f"[climbing-transcribe] 引擎退出码 {code}：{meaning}", file=sys.stderr)
        if code in EXIT_HINTS:
            print(f"      处置：{EXIT_HINTS[code]}", file=sys.stderr)
        return code

    try:
        doc = highlight.terms_for(outdir / "transcript.json", outdir / "cues.json", args.glossary)
    except highlight.HighlightError as error:
        return fail(f"转写成功但术语高亮没做成：{error}")
    out = highlight.write(outdir, doc)
    print(f"[climbing-transcribe] 术语高亮 {len(doc['terms'])} 处 → {out}")
    return 0


def speech_cut(media, end: float, outdir) -> Path:
    """把媒体的声音从开头截到 end 秒，写给引擎；源片与截点都没变就沿用上一次的。

    沿用是为了转写缓存：引擎按输入文件的时间与大小做键，每次重截都会让缓存失效。"""
    outdir, media = Path(outdir), Path(media)
    wav, note = outdir / "narration_cut.wav", outdir / "narration_cut.json"
    status = media.stat()
    key = {"source": str(media.resolve()), "size": status.st_size,
           "mtime": int(status.st_mtime), "speech_end": round(end, 3)}
    if wav.is_file() and note.is_file():
        try:
            if json.loads(note.read_text(encoding="utf-8")) == key:
                return wav
        except (OSError, ValueError):
            pass
    outdir.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(media),
                        "-t", f"{end:.3f}", "-vn", "-ac", "1", "-ar", "16000", str(wav)],
                       check=True)
    except FileNotFoundError:
        raise RuntimeError("找不到 ffmpeg：按 --speech-end 截取口播要用它") from None
    except subprocess.CalledProcessError as error:
        raise RuntimeError(f"ffmpeg 按 --speech-end 截取失败（退出码 {error.returncode}）：{media}")
    note.write_text(json.dumps(key, ensure_ascii=False, indent=1) + "\n",
                    encoding="utf-8", newline="\n")
    return wav


def fail(message: str) -> int:
    print(f"[climbing-transcribe] FAIL {message}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
