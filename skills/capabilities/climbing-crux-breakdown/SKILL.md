---
name: climbing-crux-breakdown
description: 难点精讲段：从姿态与接触证据生成候选、几何复核、用户确认 crux_manifest，再书源口播、渲染讲解段，交回入口拼装。触发：难点精讲、难点拆解、保姆级精讲、慢动作讲解、教练点评纠错。
---

# 难点精讲

姿态 / 接触 / reveal → 候选与复核 → **用户确认的难点清单** → 书源口播 → 段计划与 ready 讲解段。智能体按名编排技能，脚本只消费契约产物。

## 前置

- 固定机位与项目内本地副本；pose-tracking 的 biomech/techniques、grip-contact 的 holds/contacts/reveal 均已通过检查，且属于当前线路。
- 候选与确认前读 [references/contract.md](references/contract.md)；排段与真实渲染前读 [references/direction.md](references/direction.md)。
- 脚本参数以 `--help` 与契约为准；失败不写目标，不用真实上游生产者代替契约夹具。

## 步骤

1. **姿态**：调 climbing-pose-tracking 完成 extract → select → biomech → tech 与检查。dyno 只读 techniques 事件的 `air_s/rise`。判据：姿态契约与检查全过。
2. **接触与线路**：调 climbing-grip-contact 完成 holds → contacts → reveal → check；每条新线从当前源片重算。unknown 不算离开。判据：三项检查通过，帧数对齐，`reveal_hold_ids` 非空且可靠。
3. **候选**：用 `scripts/candidates.py` 从 techniques、contacts 与可选用户 directives 生成 `crux/candidates.json`。保留用户来源与 directive id；分数只排序。判据：候选带窗口和证据引用。
4. **复核**：抽看起点、峰值、终点与相关岩点，用 `scripts/review.py` 联合 biomech、holds、contacts 写 `crux/reviewed.json`。判据：几何与视觉一致，仅 `ready` 可选。
5. **用户确认（硬门）**：给出 1–3 项的名称、窗口、证据与建议更名，等用户明确选择；confirmation 保存授权、选择和 superseded 链。判据：status=confirmed，有效用户指令均可追溯。
6. **冻结清单**：用 `scripts/export_manifest.py build` 写入当前视频、线路颜色与 `--route-file <reveal.json>`，再运行 `check`。判据：`crux/manifest.json` 通过检查，selected_ids 与确认一致；未 confirmed 不进入后续步骤。
7. **书源口播**：调 climbing-narration 出 `narration_timed.json` 与逐句 WAV，按 references/direction 复核 `t_peak` 的单核心主题。判据：kind、principle_id、用途与实测时长相符，写稿语义复核通过。
8. **段计划**：用 `scripts/plan.py` 从 manifest、crux_id 与 narration 生成 direction/beats，可选 `--style explainer|boulder`。判据：契约、锚点和慢放区间通过检查。
9. **真实渲染**：调 explain-render，显式传当前线路 `--reveal`，按 references/direction 保持原片颜色与 R/E 边界。判据：final/meta/beats 生成，motion 有姿态证据；渲染成功尚不等于 ready。
10. **Guard 与交回**：按 references/direction 执行公共 `crux` Guard 和编码后抽帧。判据：人物/HUD、R/E、口播与真实动作核验通过；重渲染后重跑，全部通过才交回 ready 段。

## 契约

- `crux/manifest.json` 与 `crux/plan/<segment_id>/direction.json` 的字段、跨文件门禁和夹具见上述两份 references；本文件不复制 schema。
- 输入只按「生产者技能 + 契约名」消费；candidates/reviewed 是内部产物，ready 段才交回入口。脚本共用 `scripts/crux_common.py` 做 schema 校验与原子前校验，失败不写目标。

## 分支

- 教练点评 / 纠错：读 [references/review-segment.md](references/review-segment.md)，使用 kind=review 口播与 `plan.py --kind review`；点评紧跟真实难点 replay。
- 入口只按章节计划插入 ready 段；本技能不装配草稿，也不处理抱石主片静态 PNG。

## 核对

- 确认、证据与技术事件链均可回溯，pending 不进入口播或渲染。
- 真实段的 R/E、单主题写稿、Guard 审计与编码后抽帧均按 references 验收；入口只消费 ready 段。

## 排错

- 契约、确认或更名链问题查 contract；锚点、reveal、箭头或点评结构问题分别查 direction 与 review-segment。不得改 unknown 或证据凑门禁。
