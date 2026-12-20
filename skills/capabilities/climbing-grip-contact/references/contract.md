# 契约 · 岩点与接触

写消费这些产物的代码时读这份；改 schema 时同步 `contracts/` 与测试夹具。坐标一律是显示像素、原点左上、y 向下；距离用「身位」（torso 像素）归一。

## 岩点 holds.json

一帧岩壁上 GRIP 找到的全部岩点与颜色候选。每点带 `id`、`bbox`、`usable`、颜色簇、contours 与 `outline_source`；`usable=false` 的碎点不是接触目标。同帧复用 `--session`，人工编辑通过会话进入产物。

## 接触 contacts.jsonl

JSON Lines：首行 meta，之后每帧一行。每帧每肢一个 `{status, reason, hold_id, nearest_hold_id, edge_d}`。

- **接触三态只在这里定义**：`on` / `off` / `unknown`。未知不等于离开；reveal 只消费 on。
- on：`grip`（GRIP 岩点）、`bridge`（同点短 off 间隙的显式桥接）、`ground`（垫子）、`dwell`（推断脚点），或人工 `human_label`。on 的 hold_id 非空。
- off：`away`、`pass_through`，或人工 `human_label`。off 的 hold_id 必为 null。
- unknown：`no_pose`、`keypoint`（含原始主 track 缺失或腕/踝 conf 低于门槛）、`no_holds`、`contour_gap`、`ambiguous_motion`，或人工 `human_label`。unknown 的 nearest_hold_id 与 edge_d 必为 null。
- 普通进入半径为手 0.18、脚 0.27 身位；锁定支撑代理可放宽到 0.30 身位。原始 conf 门槛取 biomech 的 `params.min_conf`，缺省 0.30。完整遮挡与运动规则见 `references/occlusion.md`。
- 短离地帧只在同一点两次接触之间桥接并保留 `reason=bridge`；unknown 永不桥接。自动 unknown 不会变成 on/off，显式人工标签是唯一例外。bridge 保留给全片账本与 legacy reveal，但不是 reveal v2 的直接确认证据。
- `meta.source` 记录 holds、biomech、必需 ledger 与可选 labels；`meta.params` 记录全部阈值（含 min_conf），`meta.anchors` 是推断脚点，`meta.stats` 统计最终三态。

## 人工标签 contact_labels.json

`labels.schema.json` 的 schema 名为 `climbing_contact_labels_v1`。每条标签以 frame（可选 frame_end 闭区间）× limb × hold 指定 on/off/unknown，并记录 labeler、可选 note/evidence。标签中的 off 仍以 hold_id 指明目标；写入 contacts 后遵守 off.hold_id=null。应用顺序与跨 hold 保护见 `references/labels.md`。

## 线路 reveal.json

### 阶段 phases.json

`climbing_climb_phases_v1` 的 `media` 是与 holds/contacts 同一份媒体的六字段描述；`intervals[]` 的 `kind` 为 `readline/climbing/terminal_descent/off_wall/unknown`，`t0/t1` 是源片秒的半开区间。每段必须记录 `source`、`evidence_frames`（帧号、时刻、路径与 SHA-256）和 `agent_review`。智能体复核不是人工接触真值。

#43/#45 的 reveal v2 只接受恰好一个 `kind=climbing` 且 `agent_review.status=approved` 的区间；零个、多个、非正时长或媒体画幅不符都退出 2。多遍候选、参考遍选择与补点不在本契约版本内。

### reveal v2 与 legacy

带 `--phases` 时产出 `climbing_reveal_v2`：先从全片 contacts 选出合格区间帧，再计算颜色候选 ∩ 主攀爬者接触确认。只有直接 on 且整数 hold_id 的记录计入；bridge、off 与 unknown（包括 human_label unknown）都不计。首末时刻、唯一视频帧 `n_frames`、肢体与 order 全部从过滤后的证据重算，不能照抄全片 v1。同帧多肢接触同一点只计一帧。

- 自动确认默认要求同一肢体连续 `--min-frames=4` 个唯一帧；不同肢体、离散一帧和桥接记录不能相加过门。事件 `t` 是过滤证据中的首次接触，`confirmed_t` 是首个合格run达到门槛的帧时刻，`confirmation.method=automatic` 并记录肢体；`order` 按 `t`，同刻按 hold_id 稳定决胜。
- 每个不足门的同肢连续run成为一个 `contact_review_candidates` 项，记录稳定 `candidate_id`、hold/phase/limb、frame_indices、首末时刻与唯一帧数，初始 `review_status=pending`。没有 on 的岩点与 unknown 帧不生成候选。
- 短接触复核使用独立 `climbing_contact_reviews_v1`：`media` 必须等于 phases；`identity` 绑定当前 contacts/phases SHA-256；每条 review 以 candidate_id 引用当前候选，证据帧必须属于该候选，并显式记录 `agent_review`。批准后事件使用 `confirmation.method=agent_review` 与 candidate_id，`confirmed_t` 取该候选末帧；pending/rejected 不纳入。复核不改写 contacts，也不是人工接触真值或自动准确率证据。
- `source` 增加 phases 与可选 contact_reviews 路径；`media` 原样记录媒体描述；`identity` 记录 media/holds/contacts/phases 及可选 contact_reviews 的 SHA-256；`phase_scope` 嵌入已批准区间与复核证据；事件以 `phase_id` 指向它。
- `check reveal <reveal> --holds <holds> --contacts <contacts> --phases <phases>` 是未用短接触复核时 v2 的完整校验形式；用过复核则还必须传 `--contact-reviews <reviews>`。check 重新过滤并重算候选、确认方式、所有事件与集合，同时核对阶段快照和输入字节。阶段、媒体、holds、contacts 或 reviews 改变后旧 reveal 失效。
- 不传 `--phases` 仍可读旧 `climbing_reveal_v1`，保留全片旧口径供 legacy 项目与既有真实叠加；它不能生成新图卡或合集进度牌。`--color all` 的用途不变；零合格事件给出警告并降级，不伪造线路。
