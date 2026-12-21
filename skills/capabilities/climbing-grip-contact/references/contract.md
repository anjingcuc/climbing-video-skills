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
- `contacts --motion` 时 `meta.source.motion` 记 climbing-hold-map 的 `climbing_camera_motion_v1` 路径，`meta.params.motion` 记 `{camera, max_shift_px, n_frames}`：每帧末端用该帧的 2×3 相似变换（采样帧之间线性插值、两端钳位、跳过 ok=false）归到岩点帧再判；不给则两字段都没有，产物与从前一致。

## 人工标签 contact_labels.json

`labels.schema.json` 的 schema 名为 `climbing_contact_labels_v1`。每条标签以 frame（可选 frame_end 闭区间）× limb × hold 指定 on/off/unknown，并记录 labeler、可选 note/evidence。标签中的 off 仍以 hold_id 指明目标；写入 contacts 后遵守 off.hold_id=null。应用顺序与跨 hold 保护见 `references/labels.md`。

## 线路 reveal.json

Legacy 是颜色候选 ∩ 主攀爬者接触确认；v2 另允许 approved 补点复核覆盖颜色归属。只有 on 且整数 hold_id 的记录计入接触帧；off 与 unknown（包括 human_label unknown）都不计。`--color all` 用于多色点 / 胶带分线；没有线路点被确认时警告，不伪造结果。

`params.window` 是分析窗口 `[t0, t1]`（源片秒）或 null（整段）：只有窗口内的接触帧计入命中与首末时刻，一条视频多次尝试时用 `--t0/--t1` 选一次；事件时刻仍是源片绝对秒。

### 阶段 phases.json

`climbing_climb_phases_v1` 的 `media` 是与 holds/contacts 同一份媒体的六字段描述；`intervals[]` 的 `kind` 为 `readline/climbing/terminal_descent/off_wall/unknown`，`t0/t1` 是源片秒的半开区间。每段必须记录 `source`、`evidence_frames`（帧号、时刻、路径与 SHA-256）和 `agent_review`。智能体复核不是人工接触真值。

`climbing_phase_evidence_v1` 是 `run.py phases` 的证据输入：`media` 加 `frames[]`；每帧除身份外有 `cues`。`readline/off_wall/terminal_descent` 描述观察边界，`weight_start` 支持低髋起步，`dyno` 标记腾空证据，`top/fall/give_up/landing` 是结局证据，`unknown` 不升级成接触或攀爬。只有观察到的 off-wall/terminal 边界切断候选；没有这些观察时，攀爬旗标的间隙本身不另造一次尝试。容器 fps 与名义分析 fps 允许 1% 以内的计时差异，biomech/contacts 的帧号和时刻必须逐帧对齐。

不传 `--reviews` 时输出 pending 候选、`candidate_audit` 和 `degradation=agent_review_required`，不写 reference。reviews JSON 的形状为：

```json
{
  "intervals": {"climb_001": {"status": "approved", "reviewer": "agent:…", "reviewed_at": "…", "note": "…"}},
  "reference": {"interval_id": "climb_002", "agent_review": {"status": "approved", "reviewer": "agent:…", "reviewed_at": "…", "note": "…"}}
}
```

- 所有候选都要完成逐区间复核；pending 会降级。真实攀爬候选可 rejected，因而不参与选择；非攀爬边界被 rejected 时需修正证据重生成。
- 选择严格依次比较 `valid_hold_count`、`upward_coverage`、登顶/落地证据、更早 `t0`。有效岩点与 reveal 自动确认共用同肢连续直接 on 唯一帧 `--min-frames` 门，只计整数 GRIP id；bridge、离散记录与同帧多肢不能抬高选遍分数。phases 不消费 contact_reviews：复核文件绑定已选 phases 的哈希，若反向参与选遍会形成循环；短接触只在参考遍确定后由 reveal 逐候选纳入。向上覆盖为 `(首个 COM.y - 区间最低 COM.y) / torso_px`；登顶与落地分别给结局分 2、1。仍相同取更早一遍。
- `reference` 记录完整排序、规则、理由、证据帧和完整 approved `agent_review`；复核指定必须等于稳定排序赢家，不能借 review 绕过规则。`inputs` 固定 biomech/contacts/evidence 路径与 SHA-256，`candidate_audit` 保留全部候选和缺证据区间。
- 零合格候选、缺证据、COM 不足或复核未完成都只写 `degradation`，不伪造区间/reference；其它线路可继续。正式 reference 与 degradation 不会同时存在。
- 带 reference 的多遍产物只把 `reference.interval_id` 对应的 approved climbing 区间交给 reveal；其它 approved climbing 区间仍留在 phases 供复核，不抢编号。无 reference 的 #43 单 approved climbing 输入继续兼容；零个或多个且无 reference 仍退出 2。

### reveal v2 与 legacy

带 `--phases` 时产出 `climbing_reveal_v2`：先从全片 contacts 选出合格区间帧，再计算有效接触与线路归属。只有直接 on 且整数 hold_id 的记录计入；bridge、off 与 unknown（包括 human_label unknown）都不计。首末时刻、唯一视频帧 `n_frames`、肢体与 order 全部从过滤后的证据重算，不能照抄全片 v1。同帧多肢接触同一点只计一帧。

- 自动确认默认要求同一肢体连续 `--min-frames=4` 个唯一帧；不同肢体、离散一帧和桥接记录不能相加过门。事件只聚合自动合格或逐run获批的证据，`t/t_end/n_frames/limbs` 不由同点的 pending/rejected run 贡献；`confirmed_t` 是合格run达到门槛的帧时刻，`confirmation.method=automatic` 并记录肢体；`order` 按 `t`，同刻按 hold_id 稳定决胜。生成与 check 使用同一run切分、复核与聚合函数。
- 每个不足门的同肢连续run成为一个 `contact_review_candidates` 项，即使同点另一肢或另一段已经自动合格也不省略。每项记录稳定 `candidate_id`、hold/phase/limb、frame_indices、首末时刻与唯一帧数，初始 `review_status=pending`。没有 on 的岩点与 unknown 帧不生成候选。
- 短接触复核使用独立 `climbing_contact_reviews_v1`：`media` 必须等于 phases；`identity` 绑定当前 contacts/phases SHA-256；每条 review 以 candidate_id 引用当前候选，证据帧必须属于该候选，并显式记录 `agent_review`。批准后事件使用 `confirmation.method=agent_review` 与 candidate_id，`confirmed_t` 取该候选末帧；pending/rejected 不纳入。复核不改写 contacts，也不是人工接触真值或自动准确率证据。
- `source` 增加 phases 与可选 contact_reviews / supplements 路径；`identity` 记录对应 SHA-256；`phase_scope` 嵌入已批准区间与复核证据。事件以 `phase_id` 指向它，并记录 `contact_source`（contacts / agent_review）、`hold_source`（grip / grip_edit_add）与实际 `geometry_type`（pixels / bbox / region / center）；复核纳入时还记录 supplement_candidate_id。center 事件另镜像 holds 的 `center_radius` 与 `center_radius_source=agent_review`，check 逐项核对，不能只改枚举放行。
- `filter_audit` 是 v2 必填的过滤账本：`contacts_before/after` 是过滤前后逐肢整数岩点 on 记录数，`unique_hold_frames_before/after` 去重同点同帧；`excluded_by_phase` 与 `excluded_by_reason` 给出计数，`excluded_holds` 按岩点、视频阶段、主排除原因记录肢体、逐肢记录数、唯一帧数与首末时刻。原因涵盖 phase_scope、route_out、bridge、pending/rejected short contact 与 other_color；check 从当前输入完整重算并拒绝篡改。旧 real summary 不能替代这份契约内审计。
- 多遍时 `reference` 原样镜像 phases 的参考遍选择；`check reveal` 同时核对 phase_scope 和 reference 快照，阶段或选择变化使旧 reveal 失效。
- `check reveal <reveal> --holds <holds> --contacts <contacts> --phases <phases>` 是未用额外复核时 v2 的完整校验形式；用过短接触复核/补点则还必须传 `--contact-reviews` / `--supplements`。check 重新过滤并重算候选、确认方式、所有事件与集合，同时核对阶段/reference 快照和输入字节。任一输入改变后旧 reveal 失效。
- 不传 `--phases` 仍可读旧 `climbing_reveal_v1`，保留全片旧口径供 legacy 项目与既有真实叠加；它不能生成新图卡或合集进度牌。`--color all` 的用途不变；零合格事件给出警告并降级，不伪造线路。
- phases 的有效岩点选择指标与 reveal 自动确认共用唯一帧、直接 on、同肢连续门；contact_reviews 不反向参与选遍，reveal 的短接触复核与 `confirmed_t` 在参考遍确定后按上述 #45 口径校验。
- `--t0/--t1` 在两条路径都保留：v1 用它选择旧口径的一次尝试；与 `--phases` 同用时，它在参考遍半开区间之上再加闭区间边界。生成与 check 共用这两个过滤器，事件仍用源片绝对秒。

### 补充接触点闭环（#46–#47）

`run.py supplements candidates <holds> <biomech> <contacts> --phases <phases> --evidence <phase_evidence> -o <candidates>` 只读唯一参考遍，输出 `climbing_supplement_candidates_v1`：

- `missing_hold`：稳定 off/away 手腕或脚踝、以及已有 dwell 推断脚点；`suspicious_contact`：contour_gap、ambiguous_motion、pass_through；`neighbor_mismatch`：超出普通进入半径、仅靠支撑锁存到邻点；`route_contact`：普通直接匹配run，供明确 in/out。keypoint/no-pose 不造候选，候选从不改 contacts 或自动变 on。
- 每项有稳定 candidate_id、phase/limb、帧号与首末时刻、观测末端、逐帧三态/支撑和证据帧。`observed_tip` 不是岩点中心，`confirmed_center` 在候选中永远为 null；证据图缺失只降级，不能 apply。
- contacts 使用 hold-map `motion.jsonl` 时，复用同一公开契约把候选末端转到参考帧。holds 也可由 hold-map 产出；本技能不复制其检测/建图。hold-map 的瓦片复核没有参考遍逐肢与线路 in/out 语义，本票不直接消费其 review_decision；多帧无遮挡补点仍走 hold-map 自己的公开 review apply。

复核文件 `climbing_supplement_reviews_v1` 以 candidates SHA-256 和媒体绑定当前队列。每项显式 `agent_review`，不是人工真值。approved `route=out` 用于借点、误触、旁线，不带几何；approved `route=in` 可指向既有 hold_id，或给新点确认几何：省略 `geometry_type` / 写 `pixels` 时给 center+bbox，`region` 给 center+bbox，`center` 只给 center+center_radius 且 bbox=null。pending/rejected 不产生应用效果；既有 id 不用 replacement geometry，直接镜像当前 holds 的几何级别。

`run.py supplements apply <candidates> --reviews <reviews> --out-holds <holds> -o <apply> [--grip-cli …]` 校验输入身份和证据子集。新点只通过现有 GRIP 会话 `edit --add` 取得恰好一个位于确认区域内的新稳定 id/色簇。pixels 路径仍必须是可用像素轮廓；region/center 路径不依赖该掩码，只保存复核区域或中心，center 的 bbox 由中心与半径派生，不冒充确认区域。既有 id 不需要新几何。输出 `climbing_supplement_apply_v1` 保存候选快照、稳定 id、来源、复核者、证据帧和几何类型；center 另存固定半径与 agent_review 来源。

补点后以新 holds 重跑受影响 contacts，再 `reveal --supplements <apply>`。approved in 的 id 不受颜色簇否决；out 只排除候选帧/肢/旧 id，不把整条岩点全局删除。邻点改配到另一个既有 id 时，只有候选内的直接 on 证据随复核迁到新 id，unknown/bridge 不升级；旧 id 的对应证据被排除。改配后的短接触仍以新 id 生成短接触候选，需另行 contact review 才可纳入。没有足够直接 on/短接触复核仍不进 reveal。check 必须传同一 apply，并核对 candidates/reviews 文件、decision 内容、当前 holds/phases 和参考遍。

图卡与进度牌用同一 reveal 重出并镜像事件顺序、阶段、来源与几何：pixels 整点保色，region 只画虚线区域圈，center 只画固定半径点圈；region/center 不整框保色、不随腕踝漂移。缺确认中心、未知几何或身份不一致明确拒绝。#48 的媒体 SHA 完整门和 #49 的真实 GPU/批量重算不在此闭环。
