---
name: climbing-jianying-draft
description: 把章节计划装配成零转码剪映草稿：原生文本轨字幕、关键帧、staging、安装与核验。触发：剪映草稿、安装草稿、staging、草稿核验。被抱石/难度讲解与合集复用。
---

# 剪映草稿装配 · 章节计划 → 零转码剪映草稿

把章节计划装成剪映草稿只有这一条路：一套 plan 契约、一个 writer、一份审计。抱石讲解、难度讲解与合集都把各自的 `draft/plan.json` 交到这里，不在入口里另写装配。装好的草稿在剪映里可以继续改：拖切点、改字幕、调关键帧。

## 前置

- 输入是一份合规的章节计划 `chapter_plan_v1`，由调用方（入口或你）写进项目目录的 `draft/plan.json`。它引用的产物来自别的技能，本技能不重做：媒体描述来自 climbing-media-prep（每个源内嵌一份），字幕与词级账本来自 climbing-transcribe（`cues.json`、`transcript.json`），讲解段成片来自 climbing-explain-render。装配不探测、不转写、不渲染、不转码。
- Python 3.8+、`jsonschema` 与 `jieba`。有 Pillow 且新青年体文件可读时按真实字体测宽，否则用保守字宽估算；脚本只读 JSON，不开打媒体。
- 草稿库的位置用 `--drafts-root` 给出，或设环境变量 `CLIMBING_JIANYING_DRAFTS`；本机实际值见运行工作区 AGENTS.md 的依赖表。可选环境变量 `CLIMBING_SUBTITLE_FONT`：字体声明与测量共用的新青年体文件；不设时从当前用户的剪映字体缓存定位。
- 本技能只写项目目录的 `draft/staging/` 与 `draft/install.json`。装之前先退出剪映（含托盘）。

## 步骤

脚本在本技能的 `scripts/` 下：`build_draft.py`（建）、`install_draft.py`（装），两步都调用 `audit_draft.py` 的同一份审计；`jianying_writer.py` 是它们共用的 writer，不单独运行。退出码：0 完成；1 不合规（逐条列出）；2 输入读不了；3 被拒绝。

1. **校验 plan**（写完 plan 就跑；媒体还没齐可加 `--skip-media`）：
   `python scripts/audit_draft.py --plan <项目>/draft/plan.json`
   完成判据：退出码 0。不合规时每行一条，带位置。
2. **建**（plan → 暂存草稿，零转码）：
   `python scripts/build_draft.py --plan <项目>/draft/plan.json [--name 草稿名]`
   完成判据：退出码 0，输出 `audit: 通过`；`<项目>/draft/staging/` 里有剪映的三份 JSON 与 `timeline.json`。plan 不合规时什么都不写。
3. **审**（暂存草稿 + 媒体哈希）：
   `python scripts/audit_draft.py <项目>/draft/staging --plan <项目>/draft/plan.json`
   完成判据：退出码 0。它查关键帧类型、轨的间隙与重叠、字幕线、字体字号、逐行折行与底框、媒体的绝对路径与存在性，并把草稿和 plan 对一遍。
4. **装**（用一个没用过的草稿名）：
   `python scripts/install_draft.py <项目>/draft/staging --name <草稿名> --drafts-root <草稿库> [--plan <项目>/draft/plan.json]`
   完成判据：退出码 0；`<草稿库>/<草稿名>/` 里是三份 JSON，首页索引里有它，`<项目>/draft/install.json` 记下了位置。装之前会再审计一遍，不过就不写进草稿库。想先看一遍加 `--dry-run`。
5. **交给人**：请用户在剪映里打开草稿拖查——切点与气口、字幕有没有缺句、讲解段的位置、进度条关键帧；确认后由用户导出。本技能不渲染成片。完成判据：用户在 GUI 确认可打开、可编辑且内容正确；人工打开与全量重算待后续，不能用自动审计替代。

重装或修订：换一个新草稿名再走 2–4。草稿只要在剪映里打开过就归用户，不会被覆盖。

## 契约

- `contracts/chapter_plan_v1.schema.json`：章节计划，输入文件 `<项目>/draft/plan.json`（schema 名 `climbing_chapter_plan_v1`）。顶层是 `sources`（源片 / 讲解段 / 静帧，各带媒体描述）、`segments`（时间线段：入点、出点、倍速、角色）、`chapters`、`captions`、`breaths`、`overlays`（叠加图层与进度条填充）、`explain_subtitle_y`。
- 输出：`draft/staging/` 里的三份剪映 JSON 与 `timeline.json`（成片上的时间线段、章节窗口、气口吸附记录）；`draft/install.json`（草稿名、草稿库、草稿目录、暂存目录、plan、安装时刻、轨摘要、审计结果）。
- 原生字幕固定新青年体、字号 10；writer 在字幕条内部按标点与词组边界写入真实换行，避免横向溢出和随意断词，不改字幕条时间或除换行外的字符。折行优先级、字体路径与底框规则见 references/jianying-notes.md 的「字幕线」。
- 写 plan、改 schema、排查校验报错时读 references/plan-contract.md。
- 草稿的内部约定与实机的坑（气口、字幕线、进度条关键帧、零转码、草稿库）在 references/jianying-notes.md：动 writer 或装配逻辑、字幕或进度条不对、草稿打不开时读。

## 分支

- 旧项目的 plan 迁到本契约：读 references/plan-contract.md 的「旧 plan 怎么转」。
- 教练点评段、静默变速、静帧标题卡怎么写：读 references/plan-contract.md 的「时间线段与角色」。
- 章节进度条、蓝图 HUD 怎么铺进草稿：读 references/jianying-notes.md 的「叠加图层与进度条关键帧」。图片由入口自己生成，本技能只负责铺。
- 剪映里素材丢失、首页看不到草稿、草稿被剪映接管：读 references/jianying-notes.md 的「排错」。

## 核对

- [ ] `audit_draft.py --plan`、build、安装三处的审计都是退出码 0；build 输出 `audit: 通过`。
- [ ] 暂存草稿里的媒体全是绝对路径；项目目录与草稿库里都没有媒体副本。
- [ ] footage 轨首尾相接、铺满时间线；Subtitles 是原生文本轨，字幕为新青年体、字号 10，逐文本行与底框不超宽；叠加图层同轨不重叠。
- [ ] 全草稿没有 `KFTypeAlpha`；进度条填充是原生关键帧，在剪映里能拖。
- [ ] 用的是没用过的草稿名；`draft/install.json` 记下了草稿目录。
- [ ] 用户已在剪映里拖查过切点、字幕与关键帧。

## 排错

- `plan 不合规，未装配`：按逐条提示改 plan；`schema:` 开头的是形状错误，带 JSON 路径。
- `文件不存在`、`sha256 与媒体描述不符`：媒体被挪动或重渲染过 → 重做源片准备，重写 plan。
- `…是旧转写引擎的 words.json`：`breaths` 指向旧的嵌套词账本 → 改用 climbing-transcribe 的 `subs/transcript.json`。
- `…已被剪映打开过`：那个草稿名下是用户的活草稿 → 换一个新草稿名。
- 其余见 references/jianying-notes.md 的「排错」表。
