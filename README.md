<div align="center">

# Climbing Video Skills · 攀岩视频技能

[![skills](https://img.shields.io/badge/skills-15-blue?style=flat-square)](#技能清单)
[![推理](https://img.shields.io/badge/本地推理-姿态%20%2B%20转写%20%2B%20TTS-green?style=flat-square)](#环境要求)
![platform](https://img.shields.io/badge/platform-Windows%20%2B%20GPU-0078D4?style=flat-square)
[![License](https://img.shields.io/badge/License-MIT-yellow?style=flat-square)](LICENSE)

把固定机位攀爬素材变成**可继续修订的剪映草稿、证据叠加成片与封面图**。

6 个入口技能 × 9 个能力技能，以契约衔接，不靠跨技能脚本目录拼装。

[生产线总览](#生产线总览) · [技能清单](#技能清单) · [环境要求](#环境要求) · [安装](#安装) · [典型用法](#典型用法) · [仓库结构](#仓库结构)

</div>

> [!NOTE]
> 每个技能是一个自包含目录（`SKILL.md`、references、scripts 与按需 contracts），供 DSH、Claude Code、Codex 等智能体按 description 加载。`tests/` 只留在仓库，不进安装副本或 `.skill` 包。

## 生产线总览

```mermaid
flowchart LR
    source([固定机位源片]) --> prep[climbing-media-prep<br/>本地副本 · 媒体描述 · 取帧]
    photo([照片]) --> cover[climbing-cover]

    prep --> boulder[climbing-boulder-explainer]
    prep --> difficulty[climbing-difficulty-explainer]
    prep --> collection[climbing-collection]
    prep --> posefilm[climbing-pose-analysis]
    prep --> caption[climbing-caption-motion]
    prep -. 取帧 .-> cover

    boulder & difficulty & collection & posefilm --> transcribe[climbing-transcribe<br/>词级账本 · 字幕条]
    boulder & difficulty & posefilm --> tracking[climbing-pose-tracking<br/>主跟踪 · 生物力学]
    tracking --> holdmap[climbing-hold-map<br/>视频岩点图 · 微动配准 · 沿线编号 · 视觉复核]
    tracking --> grip[climbing-grip-contact<br/>岩点 · 接触三态 · reveal]
    holdmap --> grip

    grip --> crux[climbing-crux-breakdown<br/>复核 · 用户确认 · 段计划]
    boulder & difficulty -. 可选精讲 .-> crux
    crux --> narration[climbing-narration<br/>书源原理 · 口播时间轴]
    narration --> render[climbing-explain-render<br/>真实叠加 / 三维 / 换机位]
    tracking & grip --> render
    posefilm --> render
    boulder & difficulty -. 标注引擎 .-> render

    transcribe --> draft[climbing-jianying-draft<br/>章节计划 → 零转码草稿]
    render --> draft
    boulder & difficulty & collection --> draft

    draft --> drafts([可编辑剪映草稿])
    render --> films([讲解段 / 姿态分析成片])
    caption --> captionout([字幕动效成片])
    cover --> coverout([3:4 封面 + 三平台文案])
```

入口按交付形态组织流程；能力技能各自拥有唯一引擎与事实源。讲解段默认用真实影像慢放叠加，三维与 AI 换机位是用户明确要求后才走的可选分支。抱石、难度与合集入口只交剪映草稿，不渲染整部成片。

## 技能清单

### 入口技能 · 一种交付物一个入口

| 技能 | 交付形态 | 做什么 |
|---|---|---|
| [climbing-boulder-explainer](skills/entries/climbing-boulder-explainer/SKILL.md) | 剪映草稿 | 教练原声对齐、岩点/箭头/力量流动标注，可插已确认难点精讲段 |
| [climbing-difficulty-explainer](skills/entries/climbing-difficulty-explainer/SKILL.md) | 剪映草稿 | 激光读线 → 边爬边讲，蓝图 HUD，可插难点精讲段 |
| [climbing-collection](skills/entries/climbing-collection/SKILL.md) | 剪映草稿 | 多线路、多源片合集，原生字幕与关键帧章节进度条 |
| [climbing-cover](skills/entries/climbing-cover/SKILL.md) | 封面图 | libtv 整版图生图与中文排版、小红书/抖音/视频号文案 |
| [climbing-pose-analysis](skills/entries/climbing-pose-analysis/SKILL.md) | 渲染成片 | 骨架、重心、接触三态、三点平衡、技术动作面板与教练原声字幕 |
| [climbing-caption-motion](skills/entries/climbing-caption-motion/SKILL.md) | 渲染成片 | 设计系统驱动的字幕、步骤角标、考点红词与圈注 |

### 能力技能 · 一个引擎与一个事实源

| 技能 | 唯一职责 | 核心产物 |
|---|---|---|
| [climbing-media-prep](skills/capabilities/climbing-media-prep/SKILL.md) | 探测、字节副本、sha256 身份核对、取帧 | 媒体描述、`assets/identity.json` |
| [climbing-transcribe](skills/capabilities/climbing-transcribe/SKILL.md) | 攀岩词典注入 whisperx-subtitles，转写与纠错 | `transcript.json`、`cues.json`、SRT、`terms.json` |
| [climbing-pose-tracking](skills/capabilities/climbing-pose-tracking/SKILL.md) | YOLO 主跟踪、重心、支撑判定与技术动作 | 姿态账本、主跟踪、生物力学摘要 |
| [climbing-grip-contact](skills/capabilities/climbing-grip-contact/SKILL.md) | GRIP 识点、逐肢接触三态与线路 reveal | `holds.json`、`contacts.jsonl`、`reveal.json` |
| [climbing-hold-map](skills/capabilities/climbing-hold-map/SKILL.md) | 固定机位视频的多帧岩点图、微动配准、沿线编号与视觉复核闭环 | `hold_map.json`、`holds.json`、`numbering.json`、`motion.jsonl`、复核包 |
| [climbing-narration](skills/capabilities/climbing-narration/SKILL.md) | 书源检索、原理与口播稿、IndexTTS2 实测时间轴 | `principle.json`、`script.json`、`narration_timed.json` |
| [climbing-explain-render](skills/capabilities/climbing-explain-render/SKILL.md) | 真实叠加、分析样式及可选三维/换机位讲解段；抱石标注对齐与分层叠加图层计划 | `final.mp4`、`meta.json`、`beats.json`、`overlay_plan.json` |
| [climbing-jianying-draft](skills/capabilities/climbing-jianying-draft/SKILL.md) | 章节计划装配、审计、安装与移除草稿 | 暂存草稿、`install.json` |
| [climbing-crux-breakdown](skills/capabilities/climbing-crux-breakdown/SKILL.md) | 难点候选、几何复核、用户确认与段计划 | `crux/manifest.json`、段计划 |

## 环境要求

> [!IMPORTANT]
> 几何分析假设固定机位。姿态、转写与 TTS 在本地 GPU 运行；封面图生图和换机位分支使用外部 libtv 服务，可能产生费用。

| 组件 | 用途 | 备注 |
|---|---|---|
| Windows + CUDA GPU | 姿态、转写、TTS 与渲染 | 当前流程在 RTX 3060 12GB 验证 |
| Python 3.8+、`jsonschema`、Pillow | 清单、契约与图片脚本 | 各引擎使用独立 venv |
| YOLO 姿态环境 + `yolo11x-pose.pt` | 姿态追踪 | 解释器与权重路径可配置 |
| whisperx-subtitles + 独立 WhisperX venv | 词级转写与字幕 | 转写环境不含 funasr |
| GRIP `climb-cli` | 岩点检测与线路几何 | 本地 Rust 引擎 |
| ChalkGPT YOLO11s 权重（GRIP 仓库 `models/`）+ ultralytics | 视频岩点图的密集检测（可选，GPU） | 本机或 cuc.gpu 的 torch venv；没有时只用 GRIP 关键帧 |
| [IndexTTS2](https://github.com/index-tts/index-tts) + 本地权重 | 固定音色口播 | 只读本地权重 |
| ffmpeg / ffprobe、Node、HyperFrames | 媒体探测与渲染 | 启动器路径可配置 |
| 剪映 Windows 桌面版 | 草稿宿主 | 安装后仍需人工拖查 |
| Blender 4.5 + 分资产人物 GLB | 可选三维分支 | 资产与许可逐项审计 |
| [libtv](https://libtv.art) CLI ≥1.2.0 | 封面与可选换机位分支 | 真实生成前先 dry-run |
| 中文字体 | 封面、章节卡、HUD 与标注 | 可用显式参数或环境变量指定 |

书源 PDF 不入库。`climbing-narration` 的书源清单按 sha256、license 与 source 判定可用范围；默认检索 The Climbing Bible 两卷，未登记 PDF 不可提取或引用。

运行工作区的实际引擎路径、字体与环境变量集中在工作区 `AGENTS.md`；项目目录契约集中在工作区 `runs/README.md`。技能仓库不保存个人机器路径或密钥。

## 安装

```powershell
git clone https://github.com/anjingcuc/climbing-video-skills.git
cd climbing-video-skills

# 校验权威源，安装全部 15 个技能到 ~/.agents/skills
python scripts/check_skills.py
python scripts/install.py

# 逐文件哈希检查：0 drift，且没有未受管的 climb* extra
python scripts/install.py --check --strict
```

安装副本排除 `tests/` 与缓存，是只读产物。日常维护在仓库中改技能或工具，统一运行：

```powershell
python scripts/finish_skill.py --skill <name>
```

在带有 `tools/package_climbing_skills.py` 的运行工作区打包 15 个 `.skill`：

```powershell
python tools\package_climbing_skills.py --repo <仓库检出路径>
```

打包器先执行套件校验与安装漂移检查，再逐文件回读 ZIP 核对 sha256。

## 典型用法

对智能体说：

- **抱石讲解**：「把这条黑 V3 的教练口播剪成剪映草稿，标出岩点和发力方向；难点先让我确认。」
- **难度讲解**：「把这条 5.10c 做成先激光读线、后边爬边讲的草稿。」
- **难点精讲**：「用真实影像慢放精讲这个折膝难点；不要换机位。」
- **教练点评**：「给这个难点加一段做得好的和可以改进的点评。」
- **合集**：「把这些线路剪成带章节进度条的竖屏合集草稿。」
- **封面**：「用这张照片做攀岩封面，并起草三平台文案。」
- **姿态分析**：「把这条抱石视频做成骨架、重心转移和三点平衡分析成片。」
- **视频岩点图**：「把这条视频的岩点做成岩点图，按线路沿线编号，可疑的点让视觉智能体复核。」
- **字幕动效**：「按这份设计方案给教学视频做步骤角标和考点动效。」

所有项目产物留在运行工作区的 `runs/<project-id>/`；最终交付与安装记录按项目目录契约落盘。

## 仓库结构

```
climbing-video-skills/
├── skills/
│   ├── entries/                 # 6 个入口技能
│   │   └── <name>/
│   └── capabilities/            # 9 个能力技能
│       └── <name>/
│           ├── SKILL.md
│           ├── references/
│           ├── scripts/
│           ├── contracts/       # 该技能拥有的产物 schema
│           └── tests/           # 测试与契约夹具；不安装、不打包
├── scripts/
│   ├── install.py               # 安装、哈希漂移与 extra 检查
│   ├── check_skills.py          # 套件级结构与披露规则
│   └── tests/
├── docs/
│   ├── adr/                     # 两层模型、按名调用、单一权威源
│   └── agents/                  # issue、triage 与领域文档
├── GLOSSARY.md                  # 术语与新旧技能名映射
└── AGENTS.md                    # 仓库维护流程
```

## 设计原则

- **证据优先**：岩点、接触、重心与技术动作来自可核验产物；难点必须经用户确认，LLM 不猜几何。
- **书源可回溯**：原理与口播引用来自已登记书源，页码可回查；无合法覆盖时明确使用通用生物力学。
- **默认真实影像**：三维与换机位仅按需启用，声明几何与生成画面不冒充真实测量。
- **零转码草稿**：源片以本地副本绝对路径与入出点接入，字幕和关键帧保持可编辑。
- **契约衔接**：一种产物只有一个生产者与一份 schema；消费者测试吃契约夹具，不调真实生产者。
- **单一权威源**：仓库改、测试、安装、严格检查、再打包；安装副本不手改。

用词与历史名称去向见 [GLOSSARY.md](GLOSSARY.md)，架构理由见 [docs/adr/](docs/adr/)。
