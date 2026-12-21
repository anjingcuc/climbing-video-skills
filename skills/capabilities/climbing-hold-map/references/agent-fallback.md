# 视觉智能体兜底 · 触发器 → 复核包 → 裁决 → 应用

流水线负责发现「可疑」，带视觉能力的智能体负责「裁决」，GRIP 负责「切掩码」，三者不互相冒充。设计依据见技术报告（SAGE 的候选→独立复核→整批回退；VLM 在全图密集小目标上很差、在瓦片复核与归类上可用）。

## 目录

- 何时触发
- 复核包里有什么
- 怎么调视觉子智能体
- apply 校验什么
- 审计与边界

## 何时触发

`map` 的 stdout 与 `hold_map.json.triggers[]` 非空就触发（任一 kind）。复核不是可选项的“锦上添花”：12-18 三条线路每条都有灯光拆簇或单帧可疑点。触发器为空时不调智能体。

## 复核包里有什么（`run.py review review`）

- `overview.png`：参考帧全图，kept 点按簇色画框与 id，触发器点名的点橙色，removed 灰色，空墙格黄色。
- `tile_r{r}c{c}.png`：参考帧按长边 ≤1024 切成 3×4（竖屏）或更少的瓦片，10% 重叠，框与 id 重绘，左上角写瓦片 id 与它在全图的像素范围。
- `clusters.png`：每簇一行——色块、名字、点数、最多 12 个点的裁剪（下方 id）；顶部列出疑似灯光拆簇的簇对。
- `review_task.json`：机器可读的同一份事实 + 问题 + 输出 schema 名；`review_task.sha256` 是它的哈希。
- `REVIEW_PROMPT.md`：给视觉智能体的完整提示词，可直接整段使用。

## 怎么调视觉子智能体

编排 agent（DSH 里的 lead）用 `subagent` 起 `provider: kimi-coding, model: k3` 的子智能体，prompt = `REVIEW_PROMPT.md` 全文，并告诉它：图片在复核目录，先 `read_image` 看 overview，再按需看瓦片与 clusters；输出只能是一个 JSON 对象，写到复核目录的 `review_decision.json`。编排 agent 收到后跑 `run.py review apply`。没有视觉子智能体时，同一份包也可以给人看，人按同一 schema 写 `review_decision.json`（`by.kind = human`）。

## apply 校验什么

schema（`review_decision.schema.json`）→ `review_id` 与 `packet_sha256` 必须与复核包相符 → 同一 review_id 不能应用两次（`--force` 例外）→ 复核包生成后地图没变过（sha256）→ 决策里的 id、簇、瓦片都在包里 → `add` 的框在瓦片内 0–1 且不与已有点重叠（重叠即拒，提示是哪个点）。通过后：erase/remove/restore/reassign 直接改 `state` / `cluster`；merge 把小 id 簇作为幸存者，名字用 ` / ` 连接，`merged_from` 记录；add 把瓦片框映射回参考像素，在第一个无遮挡关键帧上调 GRIP `edit --add`（框外扩 15%），GRIP 切出的点入图（新 id，`source=grip_add`），切不出来就记 skipped 不伪造。每条改变与整次复核都写进 `history`（`by` = agent / human，`review_id`，谁、何时、为什么）。

## 审计与边界

- 视觉智能体的判断是「智能体复核」，不是人工真值，也不能宣称自动准确率提升；它的价值在于把人工选簇/补点变成有记录、可追溯的一步。
- 智能体给的框只是 GRIP `--add` 的提示，掩码与颜色仍由 GRIP 给出；GRIP 找不到就不入图。
- 灯光拆簇只能由复核合并，流水线不自动并；两条颜色相近的不同线路会被要求「不要合并」。
- 复核后 holds.json 变了，contacts / reveal / numbering 都要重跑；线路图卡用 `numbering.json` 的 `label`。
