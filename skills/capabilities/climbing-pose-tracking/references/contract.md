# 产物契约 · 字段含义、来源与例外

四个产物各有一份 schema（`contracts/`），这里只写 schema 表达不了的东西：字段从哪来、单位是什么、
哪些情况是已知例外。消费方按「技能名 + 契约名」引用，字段只在这里和 schema 里定义。
读取的入口是 `scripts/poseio.py`（`read_ledger` / `main_detections` / `read_json`）。

## 目录

- 读法约定
- 姿态账本 pose.jsonl
- 主跟踪记录 subject.json
- 生物力学摘要 biomech.json
- 技术动作 techniques.json
- 消费方怎么读

## 读法约定

- **坐标系**：显示画面的像素坐标（手机竖屏的旋转元数据已应用），原点在左上，y 向下。
  画面宽高记在账本的 `meta.width` / `meta.height`。
- **时间**：秒。帧时刻 `t = i / fps`，`fps` 是源片的标称帧率（30.034 这类抖动均值会被归到 30）。
- **身位**：躯干长，即两肩中点到两髋中点距离的全片中位数（像素）。所有速度、位移、力臂除以身位，
  与人物在画面里的大小无关。像素值在 `stats.torso_px`。
- **肢体代码**：`lh` 左手、`rh` 右手、`lf` 左脚、`rf` 右脚。每只手脚用它的末端关节代表：
  手用腕（`lwr` / `rwr`），脚用踝（`lank` / `rank`）。
- **关节**：COCO-17，顺序见账本 `meta.keypoints`，账本里是 `[x, y, conf]`，摘要里是 `[x, y]`。
- **兼容**：消费方必须忽略不认识的字段；新增字段不改 `schema` 版本，改字段含义或删字段才升版本。
- 文件一律 UTF-8、LF 换行；JSON 不转义非 ASCII 字符。

## 姿态账本 pose.jsonl

契约：`contracts/pose-ledger.schema.json`，一行一条记录，逐行校验。

- 第 1 行 `kind=meta`：源片绝对路径、`fps`、`n_frames`、显示宽高、权重、检测置信下限 `conf`、
  `imgsz`、跟踪器。其后恰好有 `n_frames` 行帧记录。
- 帧记录 `kind=frame`：`i` 从 0 连续递增，**没有检出人的帧也保留**（`people` 为空数组）。
- `people[]` 是这一帧里的**每一个**检出：跟踪 id、检出置信度、框、17 个关节。
  细绳、灯架、保护员、旁观者都在里面，不过滤——选主跟踪是后一步，被否决的轨留作审计。
- `track_id` 为 `null`：跟踪器没给这一检出编号（通常只在首帧）。`conf` 是人形检出的置信度，
  关节置信度在 `kpts` 各自第三位，0 表示没定位到。
- 跨行承诺（schema 管不了，由 `poseio.py` 的 `read_ledger` 强制）：首行是 meta、帧号连续、行数等于 `n_frames`。

## 主跟踪记录 subject.json

契约：`contracts/subject.schema.json`。它只记「哪条轨是攀岩者、凭什么、覆盖多少」，不复制关节。

- `main_track_id`：账本里攀岩者的跟踪 id。取它的姿态用 `poseio.main_detections(frames, main_track_id)`，
  每帧给该轨置信度最高的那一个检出，没有则为 `None`。
- `selection`：`mode=auto` 是按规则自动选；`mode=track_id` 是用 `--track-id` 指定，`requested_track_id` 记下给的值。
  规则与校准见 `references/thresholds.md`「主跟踪选择」。
- `frames_present`、`coverage`、`time_bounds_s`：主跟踪有检出的帧数、占全片的比例、首末时刻。
- `reliable_bounds_s`：人工复核后的可信区间 `[t0, t1]`；`null` 表示没有复核。给了之后，区间外的
  主跟踪检出在算生物力学时当作「没有姿态」。
- `candidates`：账本里每一条有编号的轨的证据，按轨置信度从高到低，`chosen` 标出选中的那条。
  被否决的轨（绳、灯架、保护员）留在这里备查。
- 已知例外：同一个人被跟成两段（轨断裂）时覆盖率偏低，自动规则只会选其中一段——
  看 `candidates`，用 `--track-id` 配 `--t0` / `--t1` 人工定。

## 生物力学摘要 biomech.json

契约：`contracts/biomech.schema.json`。`frames[i]` 对应账本第 i 帧。

- 没有主跟踪姿态的帧：`com`、`kpts`、`state` 等一律 `null`（schema 强制「没有重心就没有状态」）——
  短于 0.5 s 的丢帧会被桥接，更长的缺帧不插值，首末检出之外不外推。
- `kpts`：平滑后的 17 个关节；从没检出过的关节是 `null`，不参与重心、不算支撑。
- `com`：全身重心（Winter/Dempster 分段质量，按可得的分段加权）；`com_speed` 单位身位/s。
- `limbs`：支撑判定所用的腕 / 踝位置与速度。算逐肢接触三态的一方从这里取末端位置，不要按关节序号自己摸。
- `support`：**支撑判定**（布尔）与 `n_support`。它是运动学代理，**不是接触三态**；定义见 `references/techniques.md`。
- `state` / `state_since`：三点平衡状态机。`idle` = 有姿态但不在攀爬；`null` = 没有姿态。
- `support_poly`、`com_in_support`、`support_margin`：支撑多边形（2–4 个顶点的凸包）、重心是否在内、
  到最近一条边的距离（身位）。
- `barn_door`：侧倾力臂（身位），只在三点平衡的帧里有值。
- `angles`：关节屈伸角（度，180 = 伸直），`lel` / `rel` 肘、`lsho` / `rsho` 肩、`lhip` / `rhip` 髋、`lknee` / `rknee` 膝。
  `leg_ext`：左右腿的伸展比。两者怎么用见 `references/thresholds.md`。
- `events`：重心转移。`moved` 是肢体代码；`dx` `dy` `disp` 是破点前 0.4 s 到回点后 0.6 s 的重心位移（身位）；
  `kind` 为 `three_point_transfer`（两端都是三点平衡）或 `weight_shift`。
- `stats`：`torso_px`、`leg_len_px`、`pose_rate`、`climbing_s`、`state_s`、`transfers`、`max_barn_door`。
  `state_s` 只覆盖有姿态的帧，合计等于 `pose_frames / fps`。`params` 是这份摘要用的全部阈值。
- 已知例外：时间上重叠的几步会合并成一件 3–5 s 的大事件；落地后的下放段髋仍高，记为攀爬加 `no_support`。

## 技术动作 techniques.json

契约：`contracts/techniques.schema.json`。

- `phases` 是持续的姿态（`t0` `t1`），`events` 是瞬时的动作（`t`）。名称、判据、阈值依据只在 `references/techniques.md`。
- `side`：`l` / `r` / `""`。手上的动作指那只手，脚上的动作指那只脚，不分左右的不给。
- `conf`：规则置信 0–1，只用来排序和过滤，不是概率。
- `dyno` 事件必带 `air_s`（双脚不稳的时长）与 `rise`（重心升速峰值，身位/s）：它们就是 dyno 门的证据，
  判 dyno 直接读，不必逐帧重算。
- `from_t` 是检测起点；所有时间都是全片时间。只在攀爬帧上触发，地面上的演示不识别。
- `source.biomech` 指向它依赖的摘要；摘要重算后要重跑。

## 消费方怎么读

- 要主跟踪的原始关节与置信度：账本 + `poseio.main_detections`。要平滑后的关节、重心、状态：`biomech.json`。
- 逐肢接触三态（climbing-grip-contact）：末端位置取 `frames[].limbs`，稳不稳可参考 `support`；
  「未知」要自己按岩点判。
- 叠加层（climbing-explain-render）：骨架 `kpts`、重心 `com`、支撑多边形 `support_poly`、状态 `state`、
  事件字幕 `events[].kind`、动作面板 `techniques.json`。显示用的消抖由叠加层自己做。
- 难点精讲（climbing-crux-breakdown）：动作候选看 `techniques.json` 的 `events`，重心位移看 `biomech.json` 的 `events`。
- 开工前让上游产物过一遍 `run.py check`；数字的来历与调法在 `references/thresholds.md`。
