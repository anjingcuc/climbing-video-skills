"""Thin subprocess adapters for the shared climbing engines.

This module deliberately contains no pose, route, drafting, or title-card
implementation. The shared scripts remain the only source of those algorithms.
"""
from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence

PYTHON_ENV = "CLIMBING_DIRECTOR_PYTHON"
EXIT_MISSING_ENGINE = 3
EXIT_LAUNCH_ERROR = 4


@dataclass(frozen=True)
class EngineSpec:
    script: str
    family: str
    purpose: str


FAMILIES = {
    "crux": (
        "CLIMBING_DIRECTOR_CRUX_SCRIPTS",
        "climbing-crux-explainer-jianying",
    ),
    "pose": (
        "CLIMBING_DIRECTOR_POSE_SCRIPTS",
        "climbing-pose-analysis",
    ),
    "jianying": (
        "CLIMBING_DIRECTOR_JIANYING_SCRIPTS",
        "climbing-collection-jianying",
    ),
}

ENGINES = {
    # Verified engines shared by climbing-crux-explainer-jianying.
    "grip-route": EngineSpec("grip_route.py", "crux", "GRIP 岩点与三态接触"),
    "mine-cruxes": EngineSpec("mine_cruxes.py", "crux", "难点候选挖掘"),
    "refine-tech": EngineSpec("refine_tech.py", "crux", "技术候选几何复核"),
    "build-draft": EngineSpec("build_draft.py", "crux", "剪映 staging 组装"),
    "title-card": EngineSpec("gen_title_card.py", "crux", "标题卡生成"),
    # Contact model v2 + hold-aware detectors (ground/dwell anchors, rail
    # hang / leg hook / barndoor; run after grip-route and tech-moves).
    "contact-v2": EngineSpec("contact_v2.py", "crux", "接触模型 v2（地面/驻留/掠过/离群）"),
    "tech-holds": EngineSpec("tech_holds.py", "crux", "GRIP 几何 + 骨骼的技术检测"),
    "qa-strip": EngineSpec("qa_strip.py", "crux", "岩点框 + 接触圈抽帧核对图"),
    # Upstream climbing-pose-analysis engines.
    "transcribe": EngineSpec("transcribe.py", "pose", "词级转写"),
    "caption": EngineSpec("caption_fix.py", "pose", "确定性字幕修整"),
    "caption-llm": EngineSpec("caption_llm.py", "pose", "可选字幕 LLM 校对"),
    "extract-pose": EngineSpec("extract_pose.py", "pose", "姿态提取"),
    "biomech": EngineSpec("biomech.py", "pose", "生物力学分析"),
    "tech-moves": EngineSpec("tech_moves.py", "pose", "技术动作初检"),
    "validate": EngineSpec("validate.py", "pose", "姿态/分析质量门禁"),
    # Installation stays separate from staging so it is always an explicit act.
    "install-draft": EngineSpec("install_draft.py", "jianying", "安装剪映草稿"),
}


class EngineNotFound(RuntimeError):
    """An actionable missing-shared-engine error (never a silent fallback)."""

    def __init__(self, command: str, path: Path, family: str):
        env_name, skill_name = FAMILIES[family]
        self.path = path
        self.env_name = env_name
        super().__init__(
            f"找不到 {command} 的共享引擎：{path}\n"
            f"请确认技能 {skill_name} 已安装，且其中存在 scripts/{path.name}；"
            f"或将 {env_name} 设置为该 scripts 目录的绝对路径后重试。\n"
            "本技能只做转发，不会复制或隐式替换共享引擎实现。"
        )


def canonical_command(command: str) -> str:
    """Accept CLI-friendly hyphens and the upstream underscore spellings."""
    return command.strip().lower().replace("_", "-")


def scripts_dir(family: str, environ: Mapping[str, str] | None = None) -> Path:
    env = os.environ if environ is None else environ
    env_name, skill_name = FAMILIES[family]
    override = env.get(env_name)
    if override:
        return Path(override).expanduser()
    return Path.home() / ".agents" / "skills" / skill_name / "scripts"


def resolve_engine(command: str, environ: Mapping[str, str] | None = None) -> Path:
    name = canonical_command(command)
    try:
        spec = ENGINES[name]
    except KeyError as exc:
        raise KeyError(f"未知引擎子命令：{command}") from exc
    path = scripts_dir(spec.family, environ) / spec.script
    if not path.is_file():
        raise EngineNotFound(name, path, spec.family)
    return path


def run_engine(
    command: str,
    args: Sequence[str],
    *,
    environ: Mapping[str, str] | None = None,
    runner=None,
) -> int:
    """Forward args byte-for-byte as argv items and return the engine exit code.

    No argument parsing, path rewriting, output capturing, or exit-code mapping
    happens here. Relative engine arguments remain relative to the caller's cwd.
    """
    env = os.environ if environ is None else environ
    engine = resolve_engine(command, env)
    python = env.get(PYTHON_ENV) or sys.executable
    call = subprocess.call if runner is None else runner
    return call([python, str(engine), *args])
