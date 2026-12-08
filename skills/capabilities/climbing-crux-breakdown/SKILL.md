---
name: climbing-crux-breakdown
description: 难点精讲段：从姿态与接触证据生成候选、几何复核、用户确认 crux_manifest，再书源口播、渲染讲解段，交回入口拼装。触发：难点精讲、难点拆解、保姆级精讲、慢动作讲解、教练点评纠错。
---

# 难点精讲

姿态 / 接触契约 → 候选与复核 → **用户确认的难点清单** → 书源口播 → 段计划与 ready 讲解段。编排由智能体完成，脚本只消费契约产物，不 import 其它技能。

## 前置

- 固定机位、项目内本地副本；`climbing-pose-tracking` 的 `biomech/techniques` 与 `climbing-grip-contact` 的 `holds/contacts` 已通过各自 `check`。
- base Python 有 `jsonschema`；所有输入与输出路径显式传入。本技能没有引擎路径默认值。
- `candidates.py`、`review.py`、`export_manifest.py`、`plan.py` 共用 `crux_common.py` 做 schema 校验与原子前校验（失败不写目标）；不调用真实上游生产者做消费方测试。
- 生成候选与确认清单前读 [references/contract.md](references/contract.md)；排段前读 [references/direction.md](references/direction.md)。

## 步骤

1. **姿态**：调用 `climbing-pose-tracking` 的 `run.py extract → select → biomech → tech`，再跑对应 `check`。dyno 只读 `techniques.json` 事件的 `air_s/rise`，不逐帧套旧 0.20 s 门。完成判据：姿态、biomech、techniques 契约与检查全过。
2. **接触**：调用 `climbing-grip-contact` 的 `run.py holds → contacts → check`。只认 `on/off/unknown` 三态，unknown 永远不算离开。完成判据：holds/contacts 检查通过，帧数与姿态账本一致。
3. **候选**：

   ```bash
   python scripts/candidates.py --techniques <项目>/pose/techniques.json \
     --contacts <项目>/holds/contacts.jsonl [--directives <用户指定.json>] \
     --output <项目>/crux/candidates.json
   ```

   用户指定项保留 `origin=user` 与 directive id；分数/置信度只排序，不替代用户选择。完成判据：候选带窗口与证据引用。
4. **复核**：用 `climbing-media-prep` 的 `run.py frames` 抽看起点、峰值、终点与相关岩点，再跑：

   ```bash
   python scripts/review.py --candidates <项目>/crux/candidates.json \
     --biomech <项目>/pose/biomech.json --holds <项目>/holds/holds.json \
     --contacts <项目>/holds/contacts.jsonl --output <项目>/crux/reviewed.json
   ```

   逐项看 `review.status`、岩点 id、姿态/接触覆盖与 unknown 数；只有 `ready` 可选。完成判据：几何数字与视觉结论一致。
5. **用户确认（硬门）**：列出 1–3 项的名称、窗口、证据与建议更名，等用户明确选择。把选择与更名写入 confirmation JSON；被更正或舍弃的旧名写 `superseded`，有效用户指令不得暗中丢弃。完成判据：confirmation 为 confirmed，授权人、时间、选择与更名链齐全。
6. **冻结清单**：`python scripts/export_manifest.py build --candidates <reviewed.json> --confirmation <confirmation.json> --video <本地副本> --route-color <颜色> --route-file <reveal.json> --output <项目>/crux/manifest.json`，随后 `export_manifest.py check <manifest>`。**未 confirmed 不写 manifest，也绝不进入第 7–9 步。** 完成判据：build 与 check 均退出 0，manifest 的 selected_ids 与确认一致。
7. **书源口播**：按 `climbing-narration` 的检索 → 原理 → 合成 → 时间轴流程，得到 `narration/narration_timed.json`；技术 id 必须等于清单里的 `tech`，时长只信实测 WAV。完成判据：口播时间轴过契约，kind 与用途一致，逐句 WAV 与实测时长齐全。
8. **段计划**：

   ```bash
   python scripts/plan.py <项目>/crux/manifest.json --crux-id <id> \
     --narration <项目>/narration/narration_timed.json \
     --output <项目>/crux/plan/<id>/direction.json [--style boulder] [--tiles top-right]
   ```

   同目录得到 `beats.json`，原始难点对象写到 `<项目>/crux/<segment_id>.json`，`direction.crux` 记录 `crux/<segment_id>.json`。旧 `crux/plan/<id>/crux.json` 不再是新产物。逐句补上有证据的箭头与 HUD 文案；不要改口播文本、音频或实测时长。完成判据：direction 与 beats 过契约，锚点递增，原始难点对象位于 `crux/<segment_id>.json`。
9. **渲染与交回**：调用 `climbing-explain-render` 的 `gen_explainer.py`，传入本地副本、biomech、holds、contacts、narration_timed、上述 beats 与 `<项目>/crux/<segment_id>.json`，`--out-dir <项目>/segments/<id> --render`。只把含 `final.mp4/meta.json/beats.json` 的 ready 段交回入口写章节计划；本技能不装配草稿。完成判据：渲染段 meta 为 ready 契约且抽帧核对通过。

## 契约

- `contracts/crux_manifest.schema.json`：产物 `crux/manifest.json`，常量 `climbing_crux_manifest_v1`；确认状态、1–3 个选择、几何复核、逐条证据引用与 superseded 更名链。字段与 confirmation 示例见 `references/contract.md`。
- `contracts/direction.schema.json`：产物 `crux/plan/<segment_id>/direction.json`，常量 `climbing_crux_direction_v1`；口播锚点、慢放区间、瓦片 tokens 与逐句证据。细节见 `references/direction.md`。
- 输入契约只按「技能名 + 契约名」引用：pose-tracking / techniques、biomech；grip-contact / holds、contacts；narration / narration_timed。`candidates.json`、`reviewed.json` 是本技能内部复核产物，不是跨技能契约。

## 分支

- 用户要「讲解之后加教练点评 / 纠错」时读 [references/review-segment.md](references/review-segment.md)：先由 `climbing-narration` 出 kind=review 时间轴，再用 `plan.py --kind review --review-content <内容.json>` 出 `review_<crux_id>` 段计划与 beats。
- 入口拼装时：精讲段按入口结构插入；点评段紧跟真实难点 replay，之后回 main，不再回放。

## 核对

- `PYTHONDONTWRITEBYTECODE=1 python -B -m unittest discover -s skills/capabilities/climbing-crux-breakdown/tests` 全过；只用契约夹具。
- `export_manifest.py check` 通过；口播与渲染前不存在 pending 绕过。
- 每条 selected 与 superseded 均可回溯证据；dyno 的 `air_s/rise` 与上游事件一致。
- direction 的 moment 递增且落在窗口内，慢放 src 覆盖 moment；tiles 只用 `top-right/hidden`。
- ready 段目录名等于 segment_id；入口只消费 ready 段。

## 排错

- 输入 schema、用户指令覆盖或更名链失败：按 `references/contract.md` 修输入，不把 unknown 改 off 放行。
- 锚点、速度、瓦片或点评结构失败：分别查 `references/direction.md` 与 `references/review-segment.md`；失败时不写目标文件。
