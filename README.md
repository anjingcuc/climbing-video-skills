<div align="center">

# Climbing Video Skills · 攀岩视频技能

[![skills](https://img.shields.io/badge/skills-10-blue?style=flat-square)](skills)
[![推理](https://img.shields.io/badge/推理-全本地GPU-green?style=flat-square)](#环境要求)
![platform](https://img.shields.io/badge/platform-Windows%20%2B%20GPU-0078D4?style=flat-square)
[![License](https://img.shields.io/badge/License-MIT-yellow?style=flat-square)](LICENSE)

把一段固定机位的攀爬视频，变成一支**有书源依据、克隆音色口播、姿态/3D/换机位可视化**的竖屏讲解视频。

10 个可组合的 Agent 技能，覆盖从素材到发布的整条生产线。

[技能清单](#技能清单) · [生产线总览](#生产线总览) · [环境要求](#环境要求) · [安装](#安装) · [典型用法](#典型用法) · [仓库结构](#仓库结构)

</div>

> [!NOTE]
> 每个「技能」是一个目录（`SKILL.md` + 配套脚本），供 Claude Code、Codex、DSH 等编码智能体按需加载。
> 你用自然语言描述任务，智能体加载对应技能并执行其中的脚本与流程约定。

## 生产线总览

```mermaid
flowchart LR
    video([固定机位攀爬视频])
    video --> director["climbing-video-analysis-director<br/>GRIP 岩点 + 接触 + 难点确认"]
    director --> narration["climbing-technique-narration<br/>书源原理 + 克隆音色口播"]
    narration --> anim3d["climbing-scene-3d-animation<br/>Three.js 难点动画（三选一）"]
    narration --> overlay["climbing-pose-overlay-explainer<br/>真实影像慢放叠加（三选一）"]
    narration --> genangle["climbing-gen-angle-explainer<br/>MAGI-2 换机位重拍 + PiP 真实机位（三选一）"]
    anim3d & overlay & genangle --> assembler["climbing-crux-explainer-jianying<br/>剪映草稿组装"]
    assembler --> draft([零转码剪映草稿 / 讲解成片])
    video --> pose["climbing-pose-analysis<br/>姿态分析标注成片"]
    video --> caption["climb-caption-motion<br/>字幕动效成片"]
    video --> collection["climbing-collection-jianying<br/>线路合集草稿"]
    director -. 取帧 .-> cover["climbing-cover-xhs<br/>小红书封面"]
```

主线（难点讲解片）由 4 个技能接力，第三步三选一（3D 动画 / 真实影像叠加 / AI 换机位），其余技能可独立使用。

## 技能清单

### [analysis · 看懂视频](skills/analysis)

| 技能 | 做什么 | 产出 |
|---|---|---|
| [climbing-pose-analysis](skills/analysis/climbing-pose-analysis/SKILL.md) | 本地 GPU 姿态追踪 + 生物力学分析（三点平衡、重心转移、接触检测） | 竖屏骨架/轨迹标注成片 |
| [climbing-video-analysis-director](skills/analysis/climbing-video-analysis-director/SKILL.md) | 分析编排：GRIP 全线岩点、逐肢三态接触、crux 候选几何复核与人工确认 | 已确认的 crux 证据 + 导演剪辑计划 |

### [narration · 讲出来](skills/narration)

| 技能 | 做什么 | 产出 |
|---|---|---|
| [climbing-technique-narration](skills/narration/climbing-technique-narration/SKILL.md) | 从合法书源 PDF 提炼原理（带页码回溯），撰写口播稿，IndexTTS2 克隆音色合成 | 逐 cue WAV + 确定性时间轴 + 独立讲解音频预览 |

### [visuals · 画出来](skills/visuals)

| 技能 | 做什么 | 产出 |
|---|---|---|
| [climbing-scene-3d-animation](skills/visuals/climbing-scene-3d-animation/SKILL.md) | 单张岩壁照片 → GRIP 驱动 2.5D/轻量 3D 场景 + 人物 GLB + 口播对齐动画 | Three.js 难点动画 |
| [climbing-pose-overlay-explainer](skills/visuals/climbing-pose-overlay-explainer/SKILL.md) | 真实攀爬分段慢放 + 骨架/接触圈/岩点轮廓/发力箭头叠加；同流水线出教练点评片 | 讲解成片 / 点评成片 |
| [climbing-gen-angle-explainer](skills/visuals/climbing-gen-angle-explainer/SKILL.md) | 用 libtv CLI 驱动 MAGI-2 按真实难点片段换机位重拍（正侧/低角/手脚特写）；主画面生成镜头 + PiP 真实机位同步 + 构图锚定 HUD，常驻「AI 生成机位 · 示意」标识 | 多机位讲解成片 |
| [climb-caption-motion](skills/visuals/climb-caption-motion/SKILL.md) | 设计系统驱动的字幕与动效叠加层（步骤角标/考点红词/圈注） | 9:16 成片（1080p/4K） |

### [jianying · 组装](skills/jianying)

| 技能 | 做什么 | 产出 |
|---|---|---|
| [climbing-crux-explainer-jianying](skills/jianying/climbing-crux-explainer-jianying/SKILL.md) | 难点讲解片总编排：组合 director + narration + 二选一 visuals | 零转码剪映草稿 |
| [climbing-collection-jianying](skills/jianying/climbing-collection-jianying/SKILL.md) | 一批线路讲解视频剪成竖屏合集，章节进度条用原生关键帧 | 合集剪映草稿 |

### [covers · 封面](skills/covers)

| 技能 | 做什么 | 产出 |
|---|---|---|
| [climbing-cover-xhs](skills/covers/climbing-cover-xhs/SKILL.md) | libtv 图生图把攀岩照片做成描边突出的竖版封面 + 主文案/系列标题 | 小红书 3:4 封面 |

## 环境要求

> [!IMPORTANT]
> 管线假设 **固定机位（locked-off）** 拍摄——所有几何推断都依赖机位坐标恒定。
> 全流程本地推理，实测环境为 RTX 3060 12GB（Windows）。

| 组件 | 用途 | 获取 |
|---|---|---|
| GRIP 岩点引擎（Rust `climb-cli`） | 岩点检测与全线几何 | 本地构建 |
| [IndexTTS2](https://github.com/index-tts/index-tts) + 模型权重 | 音色克隆口播 | 开源，权重约 5GB |
| WhisperX / FunASR（torch cu124） | 词级转写与对齐 | Python venv |
| Blender 4.5 | 相机匹配（fSpy）与人物定型 | 便携版即可 |
| 剪映（JianYing）Windows 桌面版 | 草稿宿主，人工审阅修订 | 官网安装 |
| [libtv](https://libtv.art) CLI | 封面图生图；**换机位讲解片**驱动 MAGI-2（`mixed2video` 带参考视频，需 CLI ≥ 1.2.0，按秒计费） | `npm` 外独立安装 |
| ZhipuAI API key（可选） | 字幕 LLM 纠错层 | `.env` 读取 |

> [!NOTE]
> 讲解原理只引用**合法书源**：`climbing-technique-narration` 检索项目提供的 `climbing-books/` 目录
> （6 份公版/授权 PDF）。版权原因 PDF 不入本仓库，请自备并按技能内说明建目录。

## 安装

```powershell
git clone https://github.com/anjingcuc/climbing-video-skills.git
cd climbing-video-skills

# 安装全部 9 个技能（以 ~/.agents/skills 为例，按需替换你的技能目录）
Get-ChildItem skills -Directory | ForEach-Object { Get-ChildItem $_.FullName -Directory } |
  Copy-Item -Destination "$HOME\.agents\skills\" -Recurse

# 或只装一个
Copy-Item skills/visuals/climb-caption-motion "$HOME\.agents\skills\" -Recurse
```

也支持 [skills.sh](https://skills.sh) 安装器（Claude Code / Codex / Cursor 等常见 agent）：

```bash
npx skills@latest add anjingcuc/climbing-video-skills
```

安装后无需配置——对你的 agent 用自然语言触发即可（见下），详细触发词与流程约定见各技能的 `SKILL.md`。

## 典型用法

对你正在使用的编码智能体说：

- **难点讲解片（主线）**：「把这条视频的 5.10d 难点做成讲解片」——director 确认难点 → narration 出书源口播 → 选 3D 动画或真实慢放 → crux-explainer 组装零转码剪映草稿
- **教练点评片**：「对我的摆荡 Dyno 做教练点评」——pose-overlay-explainer 出「做得好的 + 可以改进的（现状 + 正确做法）」
- **月度线路合集**：「把这 12 条线路剪成竖屏合集，导出剪映草稿」——collection-jianying；再补一句「给合集做小红书封面」——cover-xhs
- **纯字幕动效**：「给这条教学视频加字幕和考点动效」——climb-caption-motion 直出 9:16 成片
- **多机位看难点**：「从侧面和低角度看一下起步挂脚，挂得高不高」——gen-angle-explainer 用 MAGI-2 把同一下动作换机位重拍，右上小窗同步真实机位，常驻「AI 生成机位 · 示意」

> [!TIP]
> 每个视频项目建议单独建一个工作目录，所有中间产物与成片都留在项目目录内，
> 术语热词表（DICT.md）跨项目复用。

## 仓库结构

```
climbing-video-skills/
├── skills/
│   ├── analysis/    # 看懂视频：姿态、接触、难点确认（2 个技能）
│   ├── narration/   # 讲出来：书源原理 + 克隆音色口播（1 个技能）
│   ├── visuals/     # 画出来：3D 动画 / 姿态叠加慢放 / AI 换机位 / 字幕动效（4 个技能）
│   ├── jianying/    # 组装：剪映草稿编排（2 个技能）
│   └── covers/      # 封面：小红书竖版封面（1 个技能）
├── scripts/check_skills.py     # SKILL.md frontmatter 校验（CI 使用）
└── .github/workflows/check.yml # 推送时自动校验全部技能
```

## 设计原则

- **证据优先**：岩点、接触、重心等事实由 GRIP 与姿态追踪输出，LLM 只组织语言，不猜几何；AI 换机位画面是示意重构，常驻标识且与真实机位 PiP 同步
- **书源可回溯**：讲解原理句句带 `source{book,page}`，杜绝编造引文
- **全本地**：姿态、转写、TTS 都在本地 GPU 完成，视频不上传
- **零转码**：剪映草稿以绝对路径 + 入出点引用源视频，无重编码损耗，可人工修订
- **单一职责、落盘衔接**：每个技能只做一件事，中间产物（JSON/WAV/草稿）是技能间的契约

仓库结构参考 [mattpocock/skills](https://github.com/mattpocock/skills)。
