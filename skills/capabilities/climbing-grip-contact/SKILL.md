---
name: climbing-grip-contact
description: GRIP 引擎识别全线岩点与颜色候选，结合姿态输出逐肢接触三态（接触 / 离开 / 未知），并由颜色候选与接触的交集确认线路。触发：岩点识别、颜色候选、岩点轮廓、接触确认、读线的线路 reveal。需要 climbing-pose-tracking 的输出。
---

# 岩点与接触 · 一帧岩壁 + 姿态 → 岩点、逐肢接触三态、线路 reveal

固定机位下岩点不动：GRIP 在一帧上找出全部岩点与颜色候选，姿态末端对照岩点得到每肢每帧的接触 / 离开 / 未知。
GRIP 只负责识点，本技能判接触；叠加渲染归 climbing-explain-render，难点确认归 climbing-crux-breakdown。移动机位跟拍不适用。

## 前置

- 岩点、姿态账本、视频是同一显示画面；坐标原点在左上，y 向下。
- 取岩壁完整可见、攀爬者不在墙上的帧（通常是起步前）：`climbing-media-prep` 的 `frames`。
- `climbing-pose-tracking` 的 `pose/biomech.json` 已过其 `check biomech`；`pose/pose.jsonl` 提供主 track 的原始腕/踝置信度，判接触时不可缺。
- GRIP 的 `climb-cli` 由 `--grip-cli` 或环境变量 `CLIMBING_GRIP_CLI` 指定。
- 一律经 `scripts/run.py`；`<命令> --help` 看参数。需要 numpy、OpenCV、jsonschema。
- 产物写进项目 `holds/`，下文记作 `<项目>/holds/`。

## 步骤

1. **识点**：`python scripts/run.py holds <帧> -o <项目>/holds/holds.json --session <项目>/work/grip_session`。
   完成判据：退出 0；岩点数与颜色簇符合整面墙，而非人、地面或特写。
2. **判接触**：`python scripts/run.py contacts <项目>/holds/holds.json <项目>/pose/biomech.json -o <项目>/holds/contacts.jsonl --ledger <项目>/pose/pose.jsonl [--motion <motion.jsonl>]`。
   完成判据：退出 0；缺 ledger 会退出 2。逐肢三态与 meta 统计已写出；unknown 是保守结果，不得当成 off。
   垫子不按固定画面比例：脚低于全部可用岩点、或姿态技能判定不在攀爬时为 ground。
   机位有微动（三脚架被碰）时加 `--motion`，传 climbing-hold-map 的 motion.jsonl：每帧末端先归到岩点帧再判。
3. **定线路**（读线段、封面或整线标注才做）：
   `python scripts/run.py reveal <项目>/holds/holds.json <项目>/holds/contacts.jsonl -o <项目>/holds/reveal.json --color <线路颜色> [--t0 <秒> --t1 <秒>]`。
   完成判据：退出 0；reveal 是实际接触确认的线路点，没有 `no hold of the line was touched` 警告。spray wall 用 `--color all`；一条视频多次尝试时用 `--t0/--t1` 只算这一次。
4. **过门禁**：依次跑 `check holds <holds.json>`、`check contacts <contacts.jsonl> --holds <holds.json>`、`check reveal <reveal.json> --holds <holds.json> --contacts <contacts.jsonl>`。
   完成判据：三项都打印 OK，contacts/reveal 引用同一批 holds。

## 契约

写消费代码或改 schema 时读 `references/contract.md`，并同步契约夹具。

- `contracts/holds.schema.json`：一帧全部岩点、bbox/contour 与颜色候选。
- `contracts/contacts.schema.json`：逐帧逐肢接触三态，JSON Lines；**接触三态只在这里定义**。
- `contracts/labels.schema.json`：可选 frame × limb × hold 人工真值。
- `contracts/reveal.schema.json`：颜色候选 ∩ 接触确认，按首次接触排序；unknown 不计接触。

退出码：0 成功；1 门禁不过；2 输入错误；3 GRIP 工具失败。

## 分支

- 遮挡、低 conf、bbox/contour 冲突、support/no_support、掠过或混合速度：读 `references/occlusion.md`。
- 人工真值、批量帧区间、`--labels` 或 `--audit`：读 `references/labels.md`。
- 人工排除误检或补区域：在会话跑 `grip edit --session <目录> --remove <id> / --add …`，再重跑识点；`--reanalyse` 才重调 GRIP。
- 只要接触、不要读线：完成第 2、4 步即交接。
- GRIP 漏点、调试图导出、颜色簇对应：读 `references/grip-pitfalls.md`。

## 核对与排错

- 抽看叠加帧：on 的末端确实在点上，off 确实悬空；unknown 可能来自低 conf、contour gap、混合运动或人工保留，不等于离开。
- reveal 连点应符合线路；多色点或胶带分线用 `--color all`。
- `GRIP analyze exited …`：看括号内 stderr；`--max-dim 1600` 的旧会话加 `--reanalyse`。
- 岩点数为 0 或个位数：换岩壁完整且无人的帧。
- 画面尺寸/帧率不一致：检查姿态与 GRIP 是否来自同一源片。
- `only …% of the frames have a pose`：回 climbing-pose-tracking 修正主跟踪；不要用人工作标签掩盖大面积跟踪失败。
