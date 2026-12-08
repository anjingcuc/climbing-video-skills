---
name: climbing-difficulty-explainer
description: 难度/顶绳线路的零转码剪映草稿：默认从激光读线开始，后半边爬边讲，可插难点精讲段。触发：难度线路讲解、读线讲解、顶绳线路、激光读线、灰度背景岩点显色。抱石走 climbing-boulder-explainer。
---

# 难度讲解 · 激光读线 → 边爬边讲 → 零转码剪映草稿

交付形态是**剪映草稿**，不是整部渲染成片。读线是默认首章：灰度画面里只有颜色候选 ∩ 接触确认的岩点保留本色，激光按 reveal 事件跟随；后半保留真实攀爬与教练口播，可插用户确认的难点精讲段。智能体负责编排，入口只做读线段计划、章节计划与蓝图 HUD；真实读线渲染按名调用 climbing-explain-render，不 import 或按路径执行其它技能。

## 前置

- 固定机位、单条难度 / 顶绳线路；移动机位、抱石与纯难点精讲不走本入口。
- 按名调用：climbing-media-prep、climbing-transcribe、climbing-pose-tracking、climbing-grip-contact、climbing-narration、climbing-crux-breakdown、climbing-explain-render、climbing-jianying-draft。
- 本技能脚本需要 Python、jsonschema 与 Pillow；读线渲染所需 OpenCV、numpy 与 ffmpeg 由 climbing-explain-render 声明。
- 蓝图 HUD 字体用 `--font`，回退环境变量 `CLIMBING_BLUEPRINT_FONT`，再回退系统中文字体。引擎与草稿库位置见运行工作区依赖表。
- 本技能脚本只写项目的 `segments/readline/` 与 `draft/`；其它产物由对应能力技能写。

## 步骤

1. **源片准备**：调 climbing-media-prep 的 `copy`，只使用身份记录里的本地副本；调 climbing-transcribe 产出 `cues.json/transcript.json`，调 climbing-pose-tracking 完成 extract → select → biomech → tech 与检查。把身份记录中那条 `media` 原样提取为 `work/source.media.json`，不要重探测源片。判据：身份核对通过，字幕、词账本与姿态契约齐全。
2. **岩点与接触（reveal）**：用 climbing-media-prep 取岩壁帧，调 climbing-grip-contact 的 holds → contacts → reveal → check。每条新线都从当前源片重算，不能拿别线 holds / contacts / reveal。判据：三门禁通过，`reveal_hold_ids` 非空。
3. **读线段**：按名调用 climbing-explain-render 的读线段渲染，传入 holds、reveal、源片媒体描述与入出点；命令、规则与输出字段见该技能的 references/readline.md，本入口的 references/readline.md 只说明交接。随后用 climbing-media-prep 的 `probe` 探测读线 MP4，把输出保存为 `work/readline.media.json`。判据：meta/audit 已写出且 `passed=true`，实际编码帧数与 fps 已复核，旁线没有显色。
4. **边爬边讲**：以原片的 main 段承接读线，教练原声字幕来自本片 `cues.json`，切点气口来自本片 `transcript.json`。判据：主跟踪、字幕与动作属于同一攀岩者、同一线路，不用别线文案。
5. **可选难点精讲段**：调 climbing-crux-breakdown 完成候选、复核与**用户确认**；确认后调 climbing-narration 出书源原理、口播与实测时间轴，再调 climbing-explain-render 出 ready 段。只消费 `segments/<crux_id>/final.mp4` 及自带字幕，用 climbing-media-prep `probe` 出它的媒体描述 JSON。判据：manifest 已确认，段目录 ready；未确认不得渲染或插入。
6. **计划与草稿装配**：按 `contracts/difficulty_direction.schema.json` 写 `draft/difficulty.json`，运行 `python scripts/build_plan.py <项目>/draft/difficulty.json --project <项目>`，得到 `draft/plan.json` 与蓝图 HUD PNG；入口内部的 `contract_utils.py` 统一负责 schema 定位与跨文件校验。再交 climbing-jianying-draft 依次 audit plan → build → audit staging → install，新草稿名不得复用。判据：读线章在开头，章节按序全覆盖，四次审计通过，原生字幕与关键帧可在剪映里编辑。
7. **交给人**：请用户在剪映里拖查读线顺序、切点、字幕、难点位置与章节进度条，确认后由用户导出；本入口不渲染整部成片。判据：用户已在 GUI 确认草稿内容与可编辑性；人工打开与全量重算待后续，自动审计通过不等于完成这项人工验收。

## 契约

- 输入只认生产者契约：climbing-media-prep 的身份记录 / 媒体描述，climbing-grip-contact 的 holds / reveal，climbing-transcribe 的字幕与词账本；难点精讲输入由 climbing-crux-breakdown 与 climbing-narration 定义。
- `draft/difficulty.json`：本入口自己的难度讲解清单，schema 是 `contracts/difficulty_direction.schema.json`。字段与引用规则见 references/blueprint-hud.md。
- `segments/readline/final.meta.json` 与 `final.audit.json`：读线段的实测渲染记录与审计，契约分别是 climbing-explain-render 的 `readline_meta`、`readline_audit`；本入口只消费，不持有其定义。
- `draft/plan.json`：复用 climbing-jianying-draft 的 `chapter_plan_v1`，本入口不重复定义其字段。`draft/assets/` 是计划声明的全画布透明蓝图 HUD PNG。

## 分支

- 要把读线段接入难度清单：读 references/readline.md；要改渲染参数或排查 reveal / meta / audit：读 climbing-explain-render 的 references/readline.md。
- 要改难度讲解清单、蓝图 HUD 图层、进度分宽或字体：读 references/blueprint-hud.md。
- 用户明确不要难点精讲：跳过第 5 步，主体仍由读线章与真实攀爬章组成。
- 三维、AI 换机位、教练点评与封面都不是默认分支；用户明确要求时按对应技能另行调用，不改本入口的读线证据。

## 核对

- [ ] 读线是首章；全部 reveal 岩点从首帧保色，事件没有越出交集，unknown 没被偷换成 off
- [ ] 读线 meta / audit 通过，帧数与 fps 来自编码后实测
- [ ] 每个源的媒体描述六字段齐全；章节按序覆盖全部时间线段，不重不漏
- [ ] 蓝图 HUD 只有疏网格 / 无网格语言；本实现为无网格四层 PNG，无密网格
- [ ] 原生字幕完整；每章有 ScaleX / PositionX 原生关键帧，全草稿没有 KFTypeAlpha
- [ ] 难点精讲若存在，已用户确认且只引用 ready 段；草稿用新名安装并审计通过

## 排错

- `交集为空`、`交集之外`、`事件重复/乱序`：回 climbing-grip-contact 修 reveal，不手改事件或给旁线补色。
- `schema` / `未写计划`：按 JSON 路径修输入；两个入口脚本失败都不写新产物。
- `找不到中文字体`：给 build_plan.py 传 `--font`，或设 `CLIMBING_BLUEPRINT_FONT`。
- 装配、字幕线、气口或草稿库问题：查 climbing-jianying-draft 的 references/jianying-notes.md。
