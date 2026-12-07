# 产物契约 · 字段含义、来源与例外

四个产物各有一份 schema（`contracts/`），这里只写 schema 表达不了的东西：字段从哪来、单位是什么、
哪些情况是已知例外。消费方按「技能名 + 契约名」引用，字段只在这里和 schema 里定义。
读取与校验的入口是 `scripts/poseio.py`（`read_ledger` / `main_detections` / `read_json`）。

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
- **身位**：躯干长，即两肩中点到两髋中点距离的全片中位数（像素）；所有速度、位移、力臂除以身位，
  与人物在画面里的大小无关。像素值在 `stats.torso_px`。
- **肢体代码**：`lh` 左手、`rh` 右手、`lf` 左脚、`rf` 右脚。每只手脚用它的末端关节代表：
  手用腕（`lwr` / `rwr`），脚用踝（`lank` / `rank`）。
- **关节**：COCO-17，顺序见账本 `meta.keypoints`，一律 `[x, y, conf]`。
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

读主跟踪不要自己过滤：`poseio.main_detections(frames, subject.main_track_id)` 给出每帧该轨
置信度最高的那一个检出（没有则为 `None`）。

## 主跟踪记录 subject.json

契约：`contracts/subject.schema.json`。它只记「哪条轨是攀岩者、凭什么、覆盖多少」，不复制关节。

- `main_track_id`：账本里攀岩者的跟踪 id。规则见 `references/thresholds.md`「主跟踪」。
- `selection`：`mode=auto` 是按规则自动选；`mode=track_id` 是用 `--track-id` 指定，`requested_track_id` 记下给的值。
- `frames_present`、`coverage`、`time_bounds_s`：主跟踪有检出的帧数、占全片的比例、首末时刻。
- `reliable_bounds_s`：人工复核后的可信区间 `[t0, t1]`；`null` 表示没有复核。给了之后，区间外的
  主跟踪检出在算生物力学时当作「没有姿态」。
- `candidates`：账本里每一条有编号的轨的证据，按轨置信度从高到低，`chosen` 标出选中的那条。
  被否决的轨（绳、灯架、保护员）留在这里备查。
- 已知例外：同一个人被跟成两段（轨断裂）时覆盖率偏低，自动规则只会选其中一段——
  看 `candidates`，用 `--track-id` 配 `--t0` / `--t1` 人工定。
