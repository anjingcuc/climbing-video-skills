# 遮挡、轮廓与运动复核

当原始关键点不可信、bbox 与 contour 不一致、或需要解释 `pass_through` / `ambiguous_motion` 时读这份。字段枚举以 `contracts/contacts.schema.json` 为准。

## 原始可见性

`contacts` 必须给 `--ledger`。读取 `biomech.source.main_track_id` 对应人的原始 COCO 关键点：左右腕 `lwr/rwr`、左右踝 `lank/rank`。置信度门槛取 `biomech.params.min_conf`，缺省 0.30，并写入 `meta.params.min_conf`。

原始主 track、关键点或置信度缺失，以及 conf 低于门槛时，biomech 中平滑或插值出的末端不能产生 `on` 或 `off`：输出 `unknown/keypoint`，nearest/edge 为 null。没有整帧姿态时仍为 `no_pose`。躯干与岩点重合只是遮挡风险，不能单独把高置信末端改为 `off`。

## bbox 候选 + contour 补充

最近点与接触候选仍由现有 bbox/支撑几何产生。只有 `outline_source=pixels` 且有 contours 时才计算末端到轮廓的有符号距离：轮廓内为正，外部为负。

旧规则已为 `on`，但有符号距离小于对应负容差时：

- 普通候选用手/脚各自的 `enter_hand/enter_foot`；超出普通半径、由锁定支撑挂点几何产生的候选用 `enter_still`。
- 仅当原始 conf 达标、该肢 support 可靠（support=true 且全局不是 `no_support`）、且旧 bbox/support 几何本来就为 `on`，才保留 `on/grip`。
- 其余输出 `unknown/contour_gap`，nearest/edge 为 null；不把 unknown 桥接成 on。

contour 缺失或 `outline_source=bbox` 时回退旧几何。腕/踝只是测量点，不把点周围的假想区域当成岩点接触面。

## 可见短段

时间复核的候选是同肢、同 GRIP hold、连续 `on/grip` 且不超过 `PASS_FRAMES` 的段；到点、离点与换点的邻接保护保持优先，长于窗口的段不改。全局 `no_support` 且该段无可靠 support 时：

- 每帧速度都大于 `PASS_SPEED`：全段 `off/pass_through`，hold_id=null。
- 速度有快有慢：全段 `unknown/ambiguous_motion`，nearest/edge 为 null。
- 未超过速度门槛：保留原结果。

先移动后稳定、且超过短段窗口的接触不因前几帧速度被整段切掉。自动阶段的 `unknown` 不被桥接，也不在运动复核中变成 `off`；唯一的人工覆盖例外见 `references/labels.md`。

同点短 off 间隙的桥接写 `on/bridge`，保留原始距离并明确区别于直接 `on/grip`。legacy 仍按原状态消费；reveal v2 的唯一帧计数、连续确认与短接触候选都排除 bridge，不让推断帧暗中补足证据门。
