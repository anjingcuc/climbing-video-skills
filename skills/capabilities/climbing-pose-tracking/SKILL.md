---
name: climbing-pose-tracking
description: 固定机位攀岩视频的 YOLO 姿态追踪（唯一主跟踪）、重心轨迹、支撑判定、三点平衡状态机、支撑三角与重心转移事件，产出姿态账本与生物力学摘要。触发：姿态提取、extract-pose、主跟踪清洗、重心与三点平衡分析。
---

# 姿态与生物力学 · 固定机位视频 → 姿态账本、主跟踪记录、生物力学摘要

固定机位的攀岩视频先逐帧提出所有人的姿态，选出唯一主跟踪（攀岩者），再算重心与三点平衡。
本技能只输出关节与重心：逐肢接触三态归 climbing-grip-contact，叠加渲染归 climbing-explain-render。
移动机位跟拍不适用。

## 前置

- 源片是固定机位；网络映射盘上的源片先由 climbing-media-prep 做字节级副本，只读副本。
- 姿态环境：带 ultralytics、torch（CUDA）、scipy、opencv 的 Python 环境；YOLO11x-pose 权重（`.pt`）。
  两者的本机位置见运行工作区 AGENTS.md 的依赖表，不写在这里。
- 一律经 `scripts/run.py` 调用：`--python` 指姿态环境的解释器，缺省回退环境变量 `CLIMBING_PYTHON_POSE`；
  `--model` 缺省回退 `CLIMBING_YOLO_WEIGHTS`。命令后的参数原样转交，`<命令> --help` 看引擎参数。

## 步骤

1. **提姿态**：`python scripts/run.py extract <视频> -o <项目>/pose/pose.jsonl [--model 权重] [--fps 帧率]`。
   完成判据：命令末行 `with_person` 接近 100%，`top_tracks` 里有一轨明显长于其余。
   `--fps` 填 climbing-media-prep 探测到的帧率；不给则脚本自己测。
2. **定主跟踪**：`python scripts/run.py select <项目>/pose/pose.jsonl -o <项目>/pose/subject.json [--track-id N] [--t0 秒 --t1 秒]`。
   完成判据：打印的 `main_track_id` 那一轨 `kpt_conf` 高、帧数远多于其余，`coverage` 合理；攀岩者不是它时用 `--track-id` 重跑。

## 契约

| 产物 | 契约 | 何时读 |
|---|---|---|
| `pose/pose.jsonl` 姿态账本 | `contracts/pose-ledger.schema.json` | 需要逐帧关节、置信度或跟踪 id 时 |
| `pose/subject.json` 主跟踪记录 | `contracts/subject.schema.json` | 需要知道哪条轨是攀岩者、它覆盖哪段时间时 |

字段含义、单位与例外见 [references/contract.md](references/contract.md)。

## 核对

- 姿态账本能被 `poseio.py` 的 `read_ledger` 读出：首行是 meta、帧号连续、行数等于 `n_frames`。
- 主跟踪记录里 `candidates` 恰有一条 `chosen`，且就是 `main_track_id`。

## 排错

- 首帧都解不出：多半在读映射盘上的源片，顺序读也会坏；换成本地字节副本。
- 找不到权重：`--model` 或 `CLIMBING_YOLO_WEIGHTS` 二者必须给一个。
