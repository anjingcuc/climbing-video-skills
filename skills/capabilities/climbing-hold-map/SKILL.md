---
name: climbing-hold-map
description: 固定机位攀爬视频的多帧岩点图：GRIP 关键帧 × 微动配准 × 密集检测融合成稳定 id 的 holds.json，IFSC 沿线编号与接触顺序双轨的 numbering.json，并为带视觉能力的智能体生成复核包与可校验的裁决接口。触发：视频岩点识别、岩点图、沿线编号、编号读线、GRIP 漏点、灯光拆簇、视觉复核。
---

# 岩点图 · 视频多帧融合 → 稳定 id 岩点 → 双轨编号 → 视觉复核闭环

GRIP 只看一张照片；一条线路视频里人一直在墙上，被挡住的点永远检不到，机位会被碰，灯光会把一种颜色拆成两簇。本技能把整段视频变成一张岩点图：固定机位下岩点不动，换帧看被挡住的点，配准掉微动，多次观测取中位色，编号按 IFSC 线路图规则；剩余的可疑之处交给带视觉能力的智能体裁决，裁决经校验后回到图里。`climbing-grip-contact` 的单帧 `holds` 仍是回退路线。

## 前置

- 源片是项目 `assets/` 的本地副本（`climbing-media-prep copy`）；姿态账本 `pose/pose.jsonl` 与 `subject.json` 已由 climbing-pose-tracking 产出（人框与遮挡的来源；没有时用 `--person-weights`）。
- GRIP `climb-cli` 由 `--grip-cli` 或环境变量 `CLIMBING_GRIP_CLI` 指定；密集检测的 YOLO 权重是 ChalkGPT 的 `chalkgpt_holds_best.pt`（GRIP 仓库 `models/` 下同一份）。
- 一律经 `scripts/run.py`；`<命令> --help` 看参数。基础解释器需 numpy、OpenCV、jsonschema；`detect` 需 ultralytics（本机 GPU 或 cuc.gpu）。
- 产物写进项目 `holds/`，中间产物写进 `work/hold-map/`。

## 步骤

1. **选帧配准**：`python scripts/run.py sample <副本> --work-dir <项目>/work/hold-map --pose-ledger <项目>/pose/pose.jsonl --subject <项目>/pose/subject.json [--n-keyframes 4 --stride 15]`。
   完成判据：退出 0；`motion.jsonl` 的 `camera.kind` 是 static 或 micro_shift；参考帧（`role=reference`）人不在墙上。退出 2 且提示 moving = 跟拍/运镜，不在本技能范围。
2. **密集检测**（可选但推荐）：在 GPU 机上 `python scripts/hold_detect_gpu.py <副本> -o <项目>/work/hold-map/detections.jsonl --weights chalkgpt_holds_best.pt --person-weights yolo11n.pt --stride 15 --imgsz 2560`，远端跑完把 JSONL 拷回。
   完成判据：退出 0；meta 的 `video_sha256` 与本地副本一致，帧数 ≈ 视频帧数 / stride。
3. **融合建图**：`python scripts/run.py map --motion <项目>/work/hold-map/motion.jsonl --work-dir <项目>/work/hold-map --out-holds <项目>/holds/holds.json --out-map <项目>/holds/hold_map.json [--detections …] [--mask-right 0.08]`。
   完成判据：退出 0；stdout 列出 kept/usable 数、簇数、orphan 解决数与全部 trigger；`check holds` 与 `check map` 都 OK。
4. **接触与 reveal**：把 `holds.json` 交给 climbing-grip-contact：`contacts --motion <motion.jsonl>`、`reveal --t0/--t1` 限定一次试攀。判据：其 `check` 三项 OK。
5. **编号**：`python scripts/run.py number <项目>/holds/holds.json -o <项目>/holds/numbering.json --reveal <项目>/holds/reveal.json [--start 12,13] [--tie 0.06] [--hands-only]`；只按颜色编号时用 `--cluster` 或 `--color`。
   完成判据：`check numbering --holds holds.json` OK；起步两点同为 1 号，等距备选点同号；图卡用 `label`，进度牌出现顺序仍是接触顺序。
6. **视觉复核**：trigger 非空时 `python scripts/run.py review review --hold-map <hold_map.json> --out-dir <项目>/work/hold-map/review`，把 `REVIEW_PROMPT.md` 全文与复核目录交给带视觉的子智能体（见 references/agent-fallback.md），拿到 JSON 存为同目录 `review_decision.json`，再 `python scripts/run.py review apply --hold-map … --holds … --decision …`。
   完成判据：apply 退出 0 并打印 kept 数；`check map`、`check holds` OK；history 里有一条该 review_id 的 `review` 记录。复核后 reveals/编号要重跑。

## 契约

- `contracts/hold_map.schema.json`：融合图（全部岩点含 removed/erased、帧表、簇、orphans、coverage、triggers、history）。
- `contracts/numbering.schema.json`：一条线路的沿线编号 + 接触顺序。
- `contracts/motion.schema.json`：逐采样帧到参考帧的相似变换；grip-contact `contacts --motion` 消费。
- `contracts/detections.schema.json`：密集检测框（只计可见性与召回，不给掩码）。
- `contracts/review_task.schema.json` / `contracts/review_decision.schema.json`：复核包机器半与裁决。
- holds.json 沿用 climbing-grip-contact 的 `holds`（`climbing_holds_v1`），本技能是它的第二个生产者。
字段含义与例外读 references/contract.md；算法与阈值读 references/pipeline.md；编号规则读 references/numbering.md。

## 分支

- 没有 GPU：跳过第 2 步，只用 3–6 个 GRIP 关键帧；遮挡恢复弱，trigger 仍有 seen_once。
- 右侧可见相邻墙面、地垫、天花板：`--mask-right/--mask-bottom …` 排除。
- 只想要几何编号、没有接触：`number --cluster <ids>` 不传 `--reveal`，接触顺序为空。
- 复核没有问题：`no_change=true` 的裁决同样可以 apply，只留 history。
- 单张照片或确实零位移的干净帧：直接用 climbing-grip-contact 的 `holds`。

## 核对

- 抽看 `work/hold-map/review/overview.png`：框住的是岩点不是衣物；橙色可疑点与黄色空格有解释。
- `numbering.json` 的 `axis.points` 是一条平滑线；`untouched_hold_ids` 里的点是候选不是已爬。
- apply 后 `hold_map.json` 的 `history` 每条都带 `by` 与 `review_id`。

## 排错

- 退出 2 moving：机位移动超出固定机位容许；跟拍不在范围，改用零位移片段。
- GRIP 岩点数 0 或个位数：关键帧被特写/人占满，加 `--n-keyframes`，或 `--reanalyse`。
- `cluster_split_suspect` 很多：灯光不均；交视觉复核裁决合并，不自动并。
- apply 说 packet_sha256 不符：裁决不是为这个复核包做的；重跑 `review review`。
- 其它见 references/pitfalls.md。
