---
name: climbing-grip-contact
description: GRIP 识点与颜色候选，结合姿态输出逐肢接触三态，经参考遍接触与补点复核确认线路。触发：岩点识别、颜色候选、岩点轮廓、接触确认、GRIP 漏点补点、读线的线路 reveal。需要 climbing-pose-tracking 的输出。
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
3. **定线路**（读线段、封面或整线标注才做）：先准备 `climbing_phase_evidence_v1`：媒体六字段加证据帧，`cues` 标出 readline / weight_start / dyno / off_wall / terminal_descent / top / fall / give_up / landing / unknown。运行：
   `python scripts/run.py phases <项目>/pose/biomech.json <项目>/holds/contacts.jsonl -o <项目>/holds/phases.json --evidence <项目>/holds/phase_evidence.json`。
   候选区间以 pending 输出，不选择参考遍；智能体看证据后准备 `phase_reviews.json`（逐区间 review + `reference.interval_id/agent_review`），加 `--reviews <项目>/holds/phase_reviews.json` 重跑。低髋但已承重的起步用 weight_start 帧和该肢支撑共同确认，不要求双脚离垫；下降、横移、降重心、无支撑本身都不切段。再跑：
   `python scripts/run.py reveal <项目>/holds/holds.json <项目>/holds/contacts.jsonl -o <项目>/holds/reveal.json --color <线路颜色> --phases <项目>/holds/phases.json [--t0 <秒> --t1 <秒>]`。
   完成判据：phases 只有唯一 `reference.interval_id`，review 与规则排序一致；没有观察到 off-wall/terminal 边界时，攀爬旗标间隙本身不另造一遍。reveal 退出 0，只重算参考遍内的接触，其它 approved 真实段仅留作复核。没有 `no hold of the line was touched` 警告；全片 contacts 字节与三态不变。未知或证据不足只降级本条，不伪造 reference。spray wall 用 `--color all`。
   reveal 的 `n_frames` 按唯一视频帧去重，自动确认默认要求同一肢体连续四个直接 `on` 帧；桥接与 unknown 不凑门。事件分开记录 `t`、`confirmed_t`、`confirmation`，order 按 `t`。
    每个不足门的连续段都写入 `contact_review_candidates`，同点已有长 run 也不例外；pending/rejected run 不贡献事件首末、帧数、肢体或顺序。智能体按候选帧复核后写 `climbing_contact_reviews_v1`（绑定 media、contacts/phases 哈希与证据帧），带 `--contact-reviews <项目>/holds/contact_reviews.json` 重跑；批准的短接触以候选末帧为 `confirmed_t`，拒绝或 pending 保持未确认。v2 的 `filter_audit` 另记录过滤前后、按阶段/原因和逐岩点的排除证据，check 同源重算。这不是人工接触真值，不用于自动准确率宣称。
4. **补点闭环**（有漏点/可疑接触时）：`python scripts/run.py supplements candidates <holds> <biomech> <contacts> --phases <phases> --evidence <phase_evidence> -o <supplement_candidates.json>`。missing/suspicious/neighbor/route 候选都带证据，不改 contacts；keypoint unknown 不升级，终端下降不产候选。复核写 `climbing_supplement_reviews_v1`：approved `route=in` 新点默认给确认 center+bbox 走 pixels；`geometry_type=region` 给确认 center+bbox；`geometry_type=center` 只给确认 center+center_radius、bbox 写 null。借点/误触/旁线可 approved `out`。运行 `supplements apply <candidates> --reviews <reviews> --out-holds <supplemented_holds> -o <supplement_apply> [--grip-cli …]`，新点仍由 GRIP `edit --add` 取得稳定 id/色簇；pixels 必须得到可用像素轮廓，region/center 则只保留复核几何，不把 GRIP 掩码冒充确认结果。再用新 holds 重跑 contacts，reveal/check 都加 `--supplements <supplement_apply>`，并重出受影响图卡与进度牌。缺确认中心、region 缺区域或 center 缺正半径都拒绝。
   完成判据：候选/复核/apply 过各自契约；补点后 contacts、reveal 与静帧使用同一稳定 id、首触和顺序，原 contacts 不被候选改写。改配到另一既有 id 时只迁移候选内的直接 on，unknown/bridge 不升级；改配后的短触仍须以新 id 另行 contact review。
5. **过门禁**：依次跑 `check holds <holds.json>`、`check contacts <contacts.jsonl> --holds <holds.json>`、`check reveal <reveal.json> --holds <holds.json> --contacts <contacts.jsonl> --phases <phases.json> [--contact-reviews <reviews>] [--supplements <apply>]`。
   完成判据：三项都打印 OK，contacts/reveal 引用同一批 holds；v2 的 check 与生成使用同一阶段范围、确认规则和输入身份。生成时用过 contact reviews / supplements，check 也必须传对应参数。
   legacy 旧路径不传 phases，可用 `--t0/--t1` 选择一次尝试，并用不带 `--phases` 的 `check reveal` 审阅；它不能生成新图卡或合集进度牌。

## 契约

写消费代码或改 schema 时读 `references/contract.md`，并同步契约夹具。

- `contracts/holds.schema.json`：一帧全部岩点、bbox/contour 与颜色候选。
- `contracts/contacts.schema.json`：逐帧逐肢接触三态，JSON Lines；**接触三态只在这里定义**。
- `contracts/labels.schema.json`：可选 frame × limb × hold 人工真值。
- `contracts/phase_evidence.schema.json`：阶段候选的媒体、真实证据帧与观察 cues。
- `contracts/phases.schema.json`：阶段候选/正式区间、逐区间复核、唯一参考遍、稳定排序证据与单条降级。
- `contracts/contact-reviews.schema.json`：短接触候选的智能体复核；与人工真值 labels 分开。
- `contracts/supplement-candidates.schema.json` / `supplement-reviews.schema.json` / `supplement-apply.schema.json`：补点候选、in/out 与几何复核、稳定 id 和证据应用记录。
- `contracts/reveal.schema.json`：v2 为参考遍内有效接触，颜色候选或 approved 补点归属决定线路，带复核与输入身份；v1 只作 legacy。

退出码：0 成功；1 门禁不过；2 输入错误；3 GRIP 工具失败。

## 分支

- 遮挡、低 conf、bbox/contour 冲突、support/no_support、掠过或混合速度：读 `references/occlusion.md`。
- 人工真值、批量帧区间、`--labels` 或 `--audit`：读 `references/labels.md`。
- 人工排除误检或补区域：在会话跑 `grip edit --session <目录> --remove <id> / --add …`，再重跑识点；`--reanalyse` 才重调 GRIP。
- 只要接触、不要读线：完成第 2、5 步即交接。
- 旧 `climbing_reveal_v1` 只供旧项目审阅与既有真实叠加路径；不得生成新图卡或合集进度牌。无 `--phases` 的 reveal 命令保留这一 legacy 兼容，新合集必须显式传 phases。
- phases 的 `--min-frames` 与 reveal 自动确认共用同肢连续直接 on 唯一帧门；bridge/离散帧不抬高参考遍分数。contact_reviews 绑定已选 phases，不能反向参与选遍形成哈希循环；短接触复核在参考遍确定后由 reveal 执行。补点走 supplements，不在 phases 中创建。
- GRIP 漏点、调试图导出、颜色簇对应：读 `references/grip-pitfalls.md`。

## 核对与排错

- 抽看叠加帧：on 的末端确实在点上，off 确实悬空；unknown 可能来自低 conf、contour gap、混合运动或人工保留，不等于离开。
- reveal v2 连点应符合线路，首末时刻、唯一帧数、确认时刻、肢体和 order 只能来自参考遍，不得包含读线、其它尝试或终端下降；多色点或胶带分线用 `--color all`。
- `GRIP analyze exited …`：看括号内 stderr；`--max-dim 1600` 的旧会话加 `--reanalyse`。
- 岩点数为 0 或个位数：换岩壁完整且无人的帧。
- 画面尺寸/帧率不一致：检查姿态与 GRIP 是否来自同一源片。
- `only …% of the frames have a pose`：回 climbing-pose-tracking 修正主跟踪；不要用人工作标签掩盖大面积跟踪失败。
