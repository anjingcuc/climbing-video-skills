# 人工标签与 audit

使用 `--labels`、编写 `climbing_contact_labels_v1`、或解读 `--audit` 时读这份。

## 标签

标签是针对 **frame × limb × hold** 的显式人工真值，不是批量把整肢切成某一状态的开关。最小结构：

```json
{"schema":"climbing_contact_labels_v1","labels":[
  {"frame":120,"frame_end":125,"limb":"lh","hold_id":17,"status":"off",
   "labeler":"reviewer","note":"角度重合，实际未接触","evidence":["人工逐帧复核"]}
]}
```

`frame_end` 是可选的闭区间结束帧；省略时只标 `frame`。`labeler` 必填，`note` 与字符串数组 `evidence` 可选。on 的 hold_id 必须非空；off 标签也用 hold_id 指明要撤销哪个点，但写进 contacts 后仍为 `hold_id=null`。完整字段约束见 `contracts/labels.schema.json`。

应用顺序在全部自动复核之后，输出 `reason=human_label`：

- **on**：明确接触指定 hold；可覆盖自动 off/unknown（包括 no_pose），on.hold_id 非空。
- **off / unknown**：撤销对指定 hold 的自动断言；低 conf/插值 unknown 可由 biomech 位置保留目标候选并被人工覆盖。若该帧该肢实际保持另一个 hold 的 on，不受影响。没有目标关联的 no_pose 不被批量 off/unknown 标签改写。unknown 的 nearest/edge 必为 null。
- 未标注的肢与帧保持自动结果。自动规则自身绝不会把 unknown 改成 on/off；人工标签是唯一例外。

运行：

```powershell
python scripts/run.py contacts <holds.json> <biomech.json> -o <contacts.jsonl> --ledger <pose.jsonl> --labels <contact_labels.json> --audit <audit.json>
```

## 紧凑 audit

`--audit` 写单行紧凑 JSON，不含逐帧副本。`baseline=bbox_rules` 是仅在内存中重算的旧 bbox 对照，不是可绕开新规则的生产输出。

- `automatic`：新自动规则结果相对旧 bbox 基线。
- `human_label_assisted`：应用人工标签后的结果相对同一基线。
- 两栏分别记录 `on_to_unknown`、`on_to_off`、`unknown`、`unknown_ratio`（未知肢帧 / 全部肢帧）、`baseline_on`、`retained_on`（基线 on 且仍在同一 hold 的数量）。

这些计数用于定位保守化和人工覆盖，不是准确率、召回率或提升倍数。没有独立标注样本时不作效果宣称。

短接触的 `climbing_contact_reviews_v1` 是另一条交付复核链：它引用 reveal v2 当前候选并记录 `agent_review`，不写人工真值、不改 contacts，也不进入这里的自动/人工辅助指标。不得用同一批智能体复核材料宣称自动准确率提升。
