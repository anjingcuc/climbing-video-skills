---
name: climbing-pose-tracking
description: 固定机位攀岩视频的 YOLO 姿态追踪（唯一主跟踪）、重心轨迹、支撑判定、三点平衡状态机、支撑三角与重心转移事件，产出姿态账本与生物力学摘要。触发：姿态提取、extract-pose、主跟踪清洗、重心与三点平衡分析。
---

# 姿态与生物力学 · 固定机位视频 → 姿态账本、主跟踪记录、生物力学摘要、技术动作

固定机位的攀岩视频先逐帧提出所有人的姿态，选出唯一主跟踪（攀岩者），再算重心与三点平衡；需要时识别技术动作。
本技能只输出关节与重心：逐肢接触三态归 climbing-grip-contact，叠加渲染归 climbing-explain-render。移动机位跟拍不适用。

## 前置

- 源片固定机位；网络映射盘上的源片先由 climbing-media-prep 做字节级副本，只读副本，并把探测到的帧率传给 `--fps`。
- 姿态环境：带 ultralytics、torch（CUDA）、scipy、opencv 的 Python；YOLO11x-pose 权重（`.pt`）。本机位置见运行工作区 AGENTS.md 的依赖表。
- 一律经 `scripts/run.py`：`--python` 指姿态环境，缺省回退环境变量 `CLIMBING_PYTHON_POSE`；`--model` 缺省回退 `CLIMBING_YOLO_WEIGHTS`。`<命令> --help` 看参数。
- 提取要占显卡：先看 `nvidia-smi`，显存被别的任务占着就等它跑完再开。4K 视频 90 s 约 9 分钟（12 GB 显卡）。
- 产物写进项目目录的 `pose/`，下文记作 `<项目>/pose/`。

## 步骤

1. **提姿态**：`python scripts/run.py extract <视频> -o <项目>/pose/pose.jsonl [--model 权重] [--fps 帧率]`。
   完成判据：末行 `with_person` 接近 100%，`top_tracks` 里有一轨明显长于其余。源片、权重、参数与提取器未变时自动验证并复用完整账本；`--no-resume` 强制重算，损坏或不完整的账本不能命中。
2. **定主跟踪**：`python scripts/run.py select <项目>/pose/pose.jsonl -o <项目>/pose/subject.json`。
   完成判据：`main_track_id` 那一轨 `kpt_conf` 高、帧数远多于其余，`coverage` 合理；打印了 WARNING 或攀岩者不是它，加 `--track-id N` 重跑。
3. **算生物力学**：`python scripts/run.py biomech <项目>/pose/pose.jsonl <项目>/pose/subject.json -o <项目>/pose/biomech.json`。
   完成判据：`state_s` 里 `idle` 对得上「在垫上讲」的时间，`pose_rate` 接近主跟踪的覆盖率，四点与三点占攀爬时间的大头。
4. **过门禁**：`python scripts/run.py check ledger <账本>`、`check subject <主跟踪记录>`、`check biomech <摘要>`，三个都打印 OK。完成判据：三项检查均退出 0，techniques 与 biomech 使用同一主跟踪和阈值记录。
   `check biomech` 顺带打印各肢体的速度与支撑率；有肢体明明在点上却长期算移动时，按 [references/thresholds.md](references/thresholds.md) 调 `--on-speed` 重跑第 3 步。

## 契约

| 产物 | 契约 | 何时读 |
|---|---|---|
| `pose/pose.jsonl` 姿态账本 | `contracts/pose-ledger.schema.json` | 需要逐帧关节、置信度或跟踪 id 时 |
| `pose/subject.json` 主跟踪记录 | `contracts/subject.schema.json` | 需要知道哪条轨是攀岩者、它覆盖哪段时间时 |
| `pose/biomech.json` 生物力学摘要 | `contracts/biomech.schema.json` | 需要重心、支撑判定、三点平衡状态、支撑三角或重心转移事件时 |
| `pose/techniques.json` 技术动作 | `contracts/techniques.schema.json` | 需要知道什么时候发生了哪个技术动作时 |

字段含义、单位与例外见 [references/contract.md](references/contract.md)。

## 分支

- 需要技术动作的相位与事件时：`python scripts/run.py tech <项目>/pose/biomech.json -o <项目>/pose/techniques.json [--from-t 秒]`。
- 一个数为什么是这个数、要调阈值时，读 [references/thresholds.md](references/thresholds.md)。
- 要判断「这算不算三点平衡 / 算不算某个技术动作」时，读 [references/techniques.md](references/techniques.md)。
- 攀岩者落地后镜头前出现别人，或同一个人被跟成两段：`select --track-id N --t0 秒 --t1 秒`，再重跑第 3 步。

## 核对

- 三个产物都过 `check`；`subject.json` 的 `coverage` 不低于一半。
- 抽几帧目检：骨架在攀岩者身上；`four_point` 的时刻人在休息，`one_point` / `no_support` 的时刻在甩身或腾空。
- `techniques.json` 里的 `dyno`、`foot_swap` 与口播时间对得上；对不上先看 [references/thresholds.md](references/thresholds.md) 的校准结论。

## 排错

- 首帧都解不出：多半在读映射盘上的源片，顺序读也会坏；换成本地字节副本。
- 中途报 `cannot decode frame N`：内存不够或文件有坏字节。关掉别的解码 / 显卡任务再跑；缺帧的账本不会写出。
- 找不到权重：`--model` 或 `CLIMBING_YOLO_WEIGHTS` 二者必须给一个。
- 状态全是两点、一点，脚几乎不算支撑：人物小、关节抖动大，照第 4 步的校准表调 `--on-speed`。
