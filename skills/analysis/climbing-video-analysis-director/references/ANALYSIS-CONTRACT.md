# 分析数据契约

## 目录

1. 事实源与坐标
2. 上游基础产物
3. route.json
4. analysis_route.json 与接触语义
5. 技术候选与 dyno 门
6. crux_manifest.json
7. 校验入口与退出码

## 1. 事实源与坐标

共享算法只存在于以下位置，适配器不复制实现：

| 家族 | 默认 scripts 目录 | 覆盖变量 |
|---|---|---|
| crux | `~/.agents/skills/climbing-crux-explainer-jianying/scripts` | `CLIMBING_DIRECTOR_CRUX_SCRIPTS` |
| pose | `~/.agents/skills/climbing-pose-analysis/scripts` | `CLIMBING_DIRECTOR_POSE_SCRIPTS` |
| 安装 | `~/.agents/skills/climbing-collection-jianying/scripts` | `CLIMBING_DIRECTOR_JIANYING_SCRIPTS` |

执行器默认为当前 Python，`CLIMBING_DIRECTOR_PYTHON` 可覆盖。相对参数保持调用者 cwd 语义；不要由调用方预先重排参数。

- 坐标为**源视频显示坐标**，应用旋转元数据后的宽 `fw`、高 `fh`；GRIP 分析坐标通过 `fw/aw`、`fh/ah` 映射。
- 所有 `t0/t1/t_peak`、字幕和词界均为秒。分析与候选使用源片绝对时间；动画字幕使用动画本地时间。
- COCO-17 接触端点：`lh=9`、`rh=10`、`lf=15`、`rf=16`。图像 y 向下。
- 源片身份以解析后的绝对路径核对；plan 的唯一 `kind=source` 必须等于 `analysis_route.meta.video`。

## 2. 上游基础产物

| 文件 | 必需内容/门禁 |
|---|---|
| `words.json` | `segments[]`，每段 `start/end/text/words[]`；词含 `word/start/end`。供字幕和气口吸附 |
| `caps.json` | 数组，每项 `start/end/text`，可有 `terms[]`；caption-llm 不改时间 |
| `pose.json` | `meta`、`frames[]`；逐帧 `i/t/track_id/bbox/kpts`，kpts 为 17 个 `[x,y,conf]`。过 `validate pose` |
| `analysis.json` | `meta/stats/frames/events`；逐帧角度、CoM、旧 contacts、支撑状态等。过 `validate analysis` |
| GRIP `state.json` | `fw/fh/aw/ah/holds/clusters`、每个 hold 的 `own_pixels`，以及颜色选择所需的 `selected` 或可匹配 cluster 名 |

`tech_route.json` 必须在 **analysis_route** 上重新运行 `tech-moves` 产生，不能复用旧 velocity contacts 上的 `tech.json`。其结构为 `phases[]` 与 `events[]`。

## 3. route.json

根节点：

| 字段 | 类型与含义 |
|---|---|
| `schema` | 当前共享输出为 `grip_route_v2` |
| `color` / `cluster` | 用户线路颜色 / 实际 GRIP cluster id；spray wall（多色岩点、胶带分线）用 `--route all`：`color="all"`、`cluster=-1`，全部颜色都是候选，接触确认决定线路 |
| `source` | `GRIP + pose contact evidence` |
| `image_size` | `[fw, fh]` |
| `n_grip_color_holds` | 全线颜色候选数量，等于 `candidate_holds.length` |
| `n` | 接触确认数量，等于 `holds.length` |
| `candidate_holds` | 该颜色全线候选，含 `confirmed` 和 `unconfirmed`，不得只留确认点 |
| `holds` | 供后续动画使用的接触确认点子集 |
| `contact_summary` | `on_frames/unknown_frames/velocity_on_frames/recovered_on_frames`，非负整数 |

每个 hold 的公共字段：

```json
{
  "id": 139,
  "cluster": 1,
  "kind": "Colored",
  "x": 1127.5,
  "y": 2809.4,
  "r": 85.2,
  "bbox": [1053.6, 2726.4, 1224.0, 2896.8],
  "contour": [[1055.0, 2730.0], [1080.0, 2728.0], [1095.0, 2742.0]],
  "contours": [[[1055.0, 2730.0], [1080.0, 2728.0], [1095.0, 2742.0]]],
  "outline_source": "GRIP own_pixels + OpenCV external contour",
  "area": 1456,
  "color_hex": "#77a983",
  "color_source": "GRIP colour cluster mean RGB",
  "on_route": true,
  "n_contact_frames": 534,
  "limbs": ["lf", "lh"],
  "status": "confirmed"
}
```

`status=confirmed` 等价于 `on_route=true`，未接触确认的颜色候选是 `unconfirmed`。`holds` 中 ID 必须属于 `candidate_holds`；没有确认点时停止，不能把全色候选直接当真实线路。三维动画所需 hold 必须尽可能携带从 `own_pixels` 恢复的真实 `contour/contours`；`outline_source=bbox_fallback` 只能作显式降级，不能默认用椭球替代真实形状。

## 4. analysis_route.json 与接触语义

保留上游 `meta/stats/frames/events`，并新增/改写：

- `meta.contact_model`：标识 `grip_route` 派生模型。
- `frames[].contacts_velocity`：旧速度检测快照，只作辅助证据。
- `frames[].contact_evidence`：四肢逐帧三态证据，是 dyno 和再接触判断的事实源。
- `frames[].contacts`：由三态映射的布尔值；只有 `on` 为 true，`off/unknown` 均为 false。
- `frames[].n/state`：按修正后 contacts 重算，沿用上游状态词表。
- `frames[].margin/inside`：旧支撑多边形已失效，置 null；`bd` 置 0，等待需要时重算。

单个肢体的证据字段：

| 字段 | 含义 |
|---|---|
| `status` | `on` / `off` / `unknown` |
| `hold_id` | `on` 时命中的 GRIP 岩点；其他状态为 null |
| `nearest_hold_id` | 最近可用岩点，用于审计 |
| `on_route` | 最近/命中点是否属于接触确认线路 |
| `edge_d` | 端点到 hold bbox 外边距离，框内为 0 |
| `speed_torso_s` | 躯干长归一化速度 |
| `velocity_contact` | 旧布尔接触，仅辅助 |
| `reason` | `unknown` 的原因，如 `keypoint/no_holds` |

语义不可逆转：

- `on`：有效端点接近真实岩点，并通过短时稳定性处理。
- `off`：有效端点明确离开所有可用岩点，或明确高速掠过；不是“布尔值为 false”这么简单。
- `unknown`：原始关键点缺失/低置信、无可用岩点等。**遮挡和漏踩不能当腾空**。

`contact-v2` 在此之上只消除假 `off`：`on` 的 `hold_id` 可以是字符串 `"ground"`（站在垫子上）或
`"inf_<limb>_<帧号>"`（驻留推断脚点，几何在 `meta.inferred_anchors`），两者 `on_route=false`；
跟踪离群帧四肢为 `unknown` 且 `climbing=false`。`meta.contact_model` 仍含 `grip_route`。

**人工接触复核**（`contact-v2 --review contact_review.json`，2026-11-25 起）：自动规则分不清的假 `on`
（悬停在岩点下方的脚、近墙处抬起却被地面锚点接住的脚）由操作者抽帧核对后记录。允许 `on→off`、`on→unknown`、
`off→unknown`、`off→on`、`unknown→on`；**`unknown→off` 被拒绝**（会给 dyno 门禁伪造腾空证据）。
每条复核至少两个抽帧时间与一句说明，改动写进逐帧证据的 `reviewed{from, frames_checked, note}`，
报告列出 `review_applied` 与「复核造成的双脚同时 off 帧数」供审计；`contact_model` 追加 `+review`。

## 5. 技术候选与 dyno 门

`mine-cruxes` 输出数组，每项至少：

```json
{
  "tech": "side_on",
  "t0": 12.0,
  "t1": 15.0,
  "dur_s": 3.0,
  "score": 4.2,
  "evidence": {"kind": "phase", "max_disp": 0.5}
}
```

分数只排序，不是用户选择权。`refine-tech` 保留上述字段并加入 `refine`；重判时加入 `orig_tech`。常见字段：

- `proj_shoulder_med`：肩投影中位数（身位）。
- `high_step_landing` / `foot_swap_pattern`：明确接触链支持的几何判别。
- `both_off_frames` / `both_feet_off_s`：双脚同时明确 off 的帧数/秒数。
- `unknown_foot_frames` / `evidenced_frames`：证据质量审计。
- `dyno_evidence_sufficient`：正向腾空是否充分。
- `relabel`：重判原因及数值。

**dyno 硬条件**：候选或用户窗口内，逐帧 `lf` 与 `rf` 的 `contact_evidence.status` 同时为 `off`，累计至少 0.20s，且存在有效证据帧。`unknown` 不计时，只有一脚 off 不计时，旧 `contacts=false` 不计时。导演门禁会用 `analysis_route` 重算，不能只凭 manifest 摘要。

## 6. crux_manifest.json

文件名固定推荐 `crux_manifest.json`，schema 为 `climbing_crux_manifest_v1`。它冻结“候选如何变成用户确认的选择”。

```json
{
  "schema": "climbing_crux_manifest_v1",
  "video": "D:/videos/source.mp4",
  "route_color": "orange",
  "route_file": "work/route.json",
  "candidates_file": "work/crux_candidates_refined.json",
  "user_directed": [
    {"id": "user_01", "tech": "undercling", "t0": 115.5, "t1": 125.5, "note": "用户指定"}
  ],
  "selected": [
    {
      "id": "crux_user_01",
      "directive_id": "user_01",
      "origin": "user",
      "tech": "undercling",
      "t0": 115.5,
      "t1": 125.5,
      "t_peak": 121.5,
      "evidence": {
        "kind": "user-directed + GRIP + pose + visual",
        "route_hold_ids": [118, 63],
        "vision_check": "关键帧已确认反提和接触",
        "pose_note": "连续真实姿态，无虚构动作"
      }
    }
  ],
  "confirmation": {
    "status": "confirmed",
    "selected_ids": ["crux_user_01"],
    "note": "用户确认讲解此难点"
  }
}
```

规则：

1. `selected` 为 1–3 项、顺序即导演优先级；用户项在前，每项 `id` 唯一，`0 <= t0 < t1`，`t_peak` 在窗口内。
2. 每个用户 directive 必须被一项 `origin=user` 且 `directive_id` 相同的 selected 覆盖；不允许因低分消失。
3. `origin=candidate` 必须有 `refine`；用户自定义技术仍需 `evidence.vision_check` 与 `pose_note`。dyno 无论来源都需要 refine 摘要和逐帧重算。
4. `confirmation.status` 只有用户确认后才能写 `confirmed`；`selected_ids` 按顺序完整等于 selected ID。
5. 后续技能以 manifest 的真实窗口/姿态为输入，不根据文案另编动作。每个 `id` 还必须匹配 `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`，作为唯一 `crux_id` 实例目录；允许多个不同 ID 使用同一 `tech`，不得按 tech 覆盖资产。
6. 用 `run.py export-crux <manifest> --crux-id <id> -o work/crux_instances/<id>.json` 导出单难点交接。输出 `schema=climbing_crux_instance_v1`，保留原窗口/证据，并加入 `crux_id`、`manifest_source` 和 `paths{narration_dir,scene_file,anim_data_dir,anim3d_dir}`。这些相对路径分别固定为 `narration/<id>`、`scene/<id>/scene.json`、`anim/<id>`、`anim3d/<id>`；后续技能不得另猜 `<tech>` 目录。

## 7. 校验入口与退出码

```bash
python scripts/run.py check-contract route work/route.json
python scripts/run.py check-contract analysis work/analysis_route.json
python scripts/run.py check-contract crux work/crux_manifest.json --analysis work/analysis_route.json
```

本地检查：0=通过，1=契约不符，2=输入无法读取/参数错误。外部适配器：0 或其他数值均来自原引擎；缺引擎为 3，进程启动失败为 4。任何失败都停止后续阶段，不以警告代替修复。

### 6.4 难点定位、被更正的指令与命名边界（dyno_2400，2026-11-25/26）

- **定位**：用户点名的是动作名时，用运动学扫全片（重心上行速度峰、双脚同时 off 的片段）加教练同期口播找时间窗，并分清「线路上的实攀」和「教练在垫上的讲解示范」；
  把用到的证据写进 `selected[].evidence.locating`。
- **`user_directed` 只列仍然有效的指令**：被用户更正的旧指令从这里移走，记到 `superseded: [{id, reason}]`；
  留在 `user_directed` 而没有对应 `selected` 会被判为「用户指定难点未全部纳入」。
- **用户指定的 dyno 也要 `refine`**：`{dyno_evidence_sufficient: true, both_off_frames, both_feet_off_s}`，数值来自逐帧重算；契约会用 analysis 再算一遍。
- **门禁 ≠ 双脚起跳**：窗口里有 ≥0.20 s 双脚明确 off 只说明有腾空段。单脚起跳、扣点后才荡出双脚的，照样可以记 `tech=dyno`（用户与教练的叫法），
  但必须在 `evidence.naming_boundary` 里写清逐帧看到的事实和口播因此不说的话（如「双脚蹬墙跳起」）。

