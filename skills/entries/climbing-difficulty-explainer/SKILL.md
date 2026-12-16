---
name: climbing-difficulty-explainer
description: 难度/顶绳线路的零转码剪映草稿：默认从激光或编号读线开始，后半边爬边讲，可插难点精讲段。触发：难度线路讲解、读线讲解、顶绳线路、激光读线、编号读线、灰度背景岩点显色。抱石走 climbing-boulder-explainer。
---

# 难度讲解 · 激光/编号读线 → 边爬边讲 → 零转码剪映草稿

交付形态是**剪映草稿**。读线默认首章；真实攀爬与教练原声随后，可插用户确认的难点精讲段。智能体按名编排能力，入口只写读线交接、难度清单与章节计划。

## 前置

- 固定机位、单条难度 / 顶绳线路与项目内本地副本；抱石走 climbing-boulder-explainer。
- 接入读线前读 [references/readline.md](references/readline.md)；写难度清单或调整 HUD 前读 [references/blueprint-hud.md](references/blueprint-hud.md)。
- 引擎、字体与草稿库使用显式参数或运行工作区环境；脚本字段以其契约和 `--help` 为准。

## 步骤

1. **源片与姿态**：调 media-prep 核对本地副本，transcribe 出词账本与字幕，pose-tracking 完成姿态链与检查；源片媒体描述直接取身份记录。判据：身份、字幕与姿态属于同一线路且契约齐全。
2. **岩点与 reveal**：调 grip-contact 完成 holds → contacts → reveal → check；每条新线从当前源片重算。判据：三项检查通过，`reveal_hold_ids` 非空。
3. **读线段**：调 explain-render 的读线渲染，显式传 `climbing_readline_events_v1`；零可用激光事件用 numbered 回退，随后用 media-prep 探测读线 MP4。**非 reveal 灰度只属于读线**。判据：meta/audit 通过且模式与缺漏原因明确，编码帧数与 fps 经实测，R 外保持灰度。
4. **边爬边讲**：main 使用原片与教练原声，字幕和切点分别来自本片 cues/transcript。可选同步标注按 climbing-boulder-explainer 的 annotations 契约生成双层 overlay_plan，再调 explain-render 的公共 `climber_occlusion.py main` 只烘焙墙面层；difficulty.json 的 source.media 指派生 media.json，overlay_plan 指 Guard 输出，装配只叠加可编辑 HUD。判据：派生 SHA-256、构造/编码像素与完整解码审计通过，标注只落 main 且不拆原章节。
5. **可选难点精讲**：调 crux-breakdown 完成候选、复核与**用户确认**，再出 narration 和段计划；每段只讲 `t_peak` 的一个核心技术主题及直接力学条件，step/zoom/principle 不展开下一动作，无同主题内容的可选 cue 省略。explain-render 的真实 explainer/boulder 均显式传当前线路 `--reveal`，随后必须执行 `climber_occlusion.py crux` 并对处理后的 final 做编码后抽帧。原片保色，R 限制叠加，E 服务证据与取景；规则见 crux-breakdown 的 direction。判据：写稿语义复核、Guard 审计与最终抽帧均通过，只消费 ready 的 `segments/<crux_id>/`，旁线无显色或 hold 锚定箭头。
6. **计划与装配**：按本技能契约写 `draft/difficulty.json`，用 `scripts/build_plan.py` 生成 `draft/plan.json` 与 HUD，再交 jianying-draft 依次 audit plan → build → audit staging → install。判据：读线为首章，时间线不重不漏，审计全过。
7. **人工验收**：请用户在剪映拖查读线顺序、切点、字幕、难点与进度条，由用户导出。判据：GUI 内容与可编辑性经用户确认；自动审计不代替这一步。

## 契约

- 本入口只持有 `difficulty_direction_v1`；字段、引用与 HUD 见 blueprint-hud。`scripts/contract_utils.py` 统一负责 schema 定位与跨文件校验；章节计划复用 jianying-draft 的 chapter_plan_v1。
- 读线 meta/audit 归 explain-render，难点清单与段计划归 crux-breakdown；入口只消费生产者契约。

## 分支

- 读线交接与「非 R 灰度」边界：读 references/readline.md；渲染参数与 reveal 排错读 explain-render 的 readline。
- 难度清单、蓝图 HUD 与字体：读 references/blueprint-hud.md。
- 不要难点精讲则跳过第 5 步；三维、换机位、点评与封面按对应技能另行调用，不改本片证据。

## 核对

- 读线 R 从首帧保色，非 R 灰度，事件不越界；难点原片保色，未把 gray 套给 crux。
- 媒体描述与章节覆盖完整；原生字幕与关键帧可编辑，无 KFTypeAlpha。
- 难点已确认且只讲 `t_peak` 的一个核心技术主题，未展开下一动作；Guard 后处理、审计与编码后抽帧通过后才 ready，旁线无显色或 hold 锚定箭头，motion 有姿态证据；草稿用新名安装并经用户拖查。

## 排错

- reveal 交集或旁线问题回 grip-contact / explain-render；难度清单、HUD 问题查本入口 references；装配问题查 jianying-draft。不得手改证据或生成后的 plan 凑门禁。
