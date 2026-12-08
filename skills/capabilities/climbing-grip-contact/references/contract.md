# 契约 · 岩点与接触

写消费这些产物的代码时读这份；要改 schema 时读这份并同步改 `contracts/` 与测试夹具。

三份 schema 在 `contracts/`：`holds.schema.json`、`contacts.schema.json`、`reveal.schema.json`。坐标一律是显示像素、原点左上、y 向下；距离用「身位」（torso 像素）归一。

## 岩点 holds.json

一帧岩壁上 GRIP 找到的全部岩点与颜色候选。每点带 `id`、`bbox`、`usable`、颜色簇标签；`usable=false` 的点是误检或太小的碎点，不是接触目标。同帧重复识点复用会话（`--session`），不重新调 GRIP。

## 接触 contacts.jsonl

JSON Lines：首行 meta，之后每帧一行。每帧每肢一个 `{status, reason, hold_id, nearest_hold_id, edge_d}`。

- **接触三态只在这里定义**：`on` / `off` / `unknown`。**未知 ≠ 离开**：没有姿态、关节没检出、墙上没有可用岩点，都是 unknown，不是 off。
- `reason` 细分：`grip`（末端在岩点框的身位半径内且不快，或锁定末端在 0.30 身位内）、`ground`（脚低于全部可用岩点，或姿态技能判定不在攀爬）、`dwell`（脚停在所有岩点之外，推出一个推断脚点）；`away`、`pass_through`（在点上但过快）；`no_pose`、`keypoint`、`no_holds`。
- 半径：手 0.18 身位、脚 0.27 身位；**锁定末端**（姿态技能的支撑代理）放宽到 0.30 身位——挂点时掌在点上、腕在框下 0.20–0.28 身位。离地帧只在移动半径内、且被同一点两次接触夹住时才桥接；超出锁定半径的离地帧不会被桥接成接触。
- `meta.params` 记录全部阈值（含 `enter_still`），`meta.anchors` 是推断脚点，`meta.stats` 统计三态分布。

## 线路 reveal.json

颜色候选 ∩ 主攀爬者接触确认的岩点集合，按首次接触排序。读线段只点亮这个集合；`--color all` 用于多色点 / 胶带分线的岩壁，线路全凭接触确认。没有接触落在任何线路点上时给出警告而不是空结果。
