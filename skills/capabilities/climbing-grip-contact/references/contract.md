# 契约 · 岩点与接触

写消费这些产物的代码时读这份；改 schema 时同步 `contracts/` 与测试夹具。坐标一律是显示像素、原点左上、y 向下；距离用「身位」（torso 像素）归一。

## 岩点 holds.json

一帧岩壁上 GRIP 找到的全部岩点与颜色候选。每点带 `id`、`bbox`、`usable`、颜色簇、contours 与 `outline_source`；`usable=false` 的碎点不是接触目标。同帧复用 `--session`，人工编辑通过会话进入产物。

## 接触 contacts.jsonl

JSON Lines：首行 meta，之后每帧一行。每帧每肢一个 `{status, reason, hold_id, nearest_hold_id, edge_d}`。

- **接触三态只在这里定义**：`on` / `off` / `unknown`。未知不等于离开；reveal 只消费 on。
- on：`grip`（GRIP 岩点）、`ground`（垫子）、`dwell`（推断脚点），或人工 `human_label`。on 的 hold_id 非空。
- off：`away`、`pass_through`，或人工 `human_label`。off 的 hold_id 必为 null。
- unknown：`no_pose`、`keypoint`（含原始主 track 缺失或腕/踝 conf 低于门槛）、`no_holds`、`contour_gap`、`ambiguous_motion`，或人工 `human_label`。unknown 的 nearest_hold_id 与 edge_d 必为 null。
- 普通进入半径为手 0.18、脚 0.27 身位；锁定支撑代理可放宽到 0.30 身位。原始 conf 门槛取 biomech 的 `params.min_conf`，缺省 0.30。完整遮挡与运动规则见 `references/occlusion.md`。
- 短离地帧只在同一点两次接触之间桥接；unknown 永不桥接。自动 unknown 不会变成 on/off，显式人工标签是唯一例外。
- `meta.source` 记录 holds、biomech、必需 ledger 与可选 labels；`meta.params` 记录全部阈值（含 min_conf），`meta.anchors` 是推断脚点，`meta.stats` 统计最终三态。
- `contacts --motion` 时 `meta.source.motion` 记 climbing-hold-map 的 `climbing_camera_motion_v1` 路径，`meta.params.motion` 记 `{camera, max_shift_px, n_frames}`：每帧末端用该帧的 2×3 相似变换（采样帧之间线性插值、两端钳位、跳过 ok=false）归到岩点帧再判；不给则两字段都没有，产物与从前一致。

## 人工标签 contact_labels.json

`labels.schema.json` 的 schema 名为 `climbing_contact_labels_v1`。每条标签以 frame（可选 frame_end 闭区间）× limb × hold 指定 on/off/unknown，并记录 labeler、可选 note/evidence。标签中的 off 仍以 hold_id 指明目标；写入 contacts 后遵守 off.hold_id=null。应用顺序与跨 hold 保护见 `references/labels.md`。

## 线路 reveal.json

颜色候选 ∩ 主攀爬者接触确认的岩点集合，按首次接触排序。只有 on 且整数 hold_id 的记录计入接触帧；off 与 unknown（包括 human_label）都不计。`--color all` 用于多色点 / 胶带分线；没有线路点被确认时给出警告而不是伪造结果。

`params.window` 是分析窗口 `[t0, t1]`（源片秒）或 null（整段）：只有窗口内的接触帧计入命中与首末时刻，一条视频多次尝试时用 `--t0/--t1` 选一次；事件时刻仍是源片绝对秒。
