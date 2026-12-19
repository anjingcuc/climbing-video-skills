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
- 每批先看 `scripts/project_status.py <项目>` 的小状态；连续执行、复用与禁止 `sleep` 轮询读 [references/execution.md](references/execution.md)。

## 步骤

1. **源片与姿态**：调 media-prep、transcribe、pose-tracking，取得同一本地副本的身份、字幕与姿态产物。判据：契约齐全且属于同一线路。
2. **岩点与 reveal**：调 grip-contact 完成 holds → contacts → reveal → check。判据：检查通过，`reveal_hold_ids` 非空。
3. **读线段**：调 explain-render，显式传 `climbing_readline_events_v1`；再用 media-prep 探测读线 MP4。事件、laser/numbered 与灰度规则读 references/readline。判据：meta/audit 通过，模式与缺漏明确，编码实测和像素门通过。
4. **边爬边讲**：需要标注时按 climbing-explain-render 的抱石标注清单声明，用该技能的 `annotate.py` 生成双层 overlay_plan（`--hud-offset-y 96`），再调它的公共 `main`，把派生 `media.json` 与 HUD-only 计划写入难度清单；原片字幕时间轴不变。交接读 references/blueprint-hud。判据：派生 SHA-256、实测审计通过，标注只落 main。
5. **可选难点精讲**：调 crux-breakdown 完成确认、口播、段计划与真实渲染；每段只讲 `t_peak` 的一个核心技术主题及直接力学条件，不展开下一动作。boulder 渲染传 `--hud-top 96` 避开章节条。随后执行 `climber_occlusion.py crux` 并做编码后抽帧；规则读它的 direction。判据：写稿与最终画面复核通过，只消费 ready 段。
6. **计划与装配**：写 `draft/difficulty.json`，用 `scripts/build_plan.py` 生成计划与 HUD，交 jianying-draft 审计、build、staging 审计与安装。判据：读线为首章，时间线不重不漏，审计全过。
7. **人工验收**：请用户在剪映拖查读线、切点、字幕、难点与进度条，由用户导出。判据：GUI 内容与可编辑性经用户确认。

## 契约

- 本入口只持有 `difficulty_direction_v1`；字段与 HUD 见 blueprint-hud，跨文件校验由 `scripts/contract_utils.py` 负责。章节计划、读线与难点产物各归其生产者，入口只消费契约。

## 分支

- 不要难点精讲则跳过第 5 步；三维、换机位、点评与封面按对应技能另行调用，不改本片证据。

## 核对

- 读线、派生主片与难点段的 meta/audit、编码实测和各自像素门通过；R/E 与颜色边界符合 references。
- 原生字幕与 HUD 可编辑，媒体描述和章节覆盖完整，无 KFTypeAlpha。
- 难点已确认、单主题写稿复核与 Guard 后核验齐全；草稿用新名安装并经用户拖查。

## 排错

- reveal 交集或旁线问题回 grip-contact / explain-render；难度清单、HUD 问题查本入口 references；装配问题查 jianying-draft。不得手改证据或生成后的 plan 凑门禁。
