# 难点清单契约 · 候选、复核、确认与更名

`contracts/crux_manifest.schema.json` 是已确认难点清单的唯一字段事实源。这里写计算口径、智能体要完成的判断与跨字段门禁。

## 产物顺序

| 顺序 | 文件 | 性质 | 谁写 |
|---|---|---|---|
| 1 | `crux/candidates.json` | 内部候选，不是跨技能契约 | `candidates.py` |
| 2 | `crux/reviewed.json` | 内部几何复核，不是跨技能契约 | `review.py` |
| 3 | `crux/manifest.json` | 契约 `climbing_crux_manifest_v1` | 用户确认后 `export_manifest.py build` |
| 4 | `crux/<segment_id>.json` | selected 原始对象，供渲染 `--crux`；旧 `crux/plan/<id>/crux.json` 已退役 | `plan.py`，或 `export_manifest.py instance` |

未确认时没有 manifest：pending 只存在于 confirmation 输入，不得改文件后缀冒充已确认清单。

## 候选来源

- `phases[]` 直接用相位窗口，峰值取中点；`events[]` 以事件时刻为峰值，向前后各借 0.75 s（dyno 腾空较长时增加半个 `air_s`）。
- 用户 `--directives` 是 JSON 数组，每项 `{id, tech, t0, t1, t_peak?, note?}`。它只保留用户来源，仍需几何复核与最终确认；低置信度不能淘汰它。
- 接触候选只从完整的 `on → off+ → on` 链提出 `contact_transition`。off 帧才计 `off_s`；中间 unknown 单独计数，既不计 off，也不把链伪造成连续腾空。没有回点的未完链不产候选。
- `contact_transition` 是待复核的泛化名，不应直接拿去写书源口播；用户可把它更正为具体技术，更名留在 `superseded`。

## 几何复核

`review.py` 联合三种几何事实，而不是再跑一套姿态或接触检测：

1. 窗口内有主跟踪姿态帧与接触帧；坐标/尺寸来自上游同一固定机位。
2. `on` 的整数岩点 id 必须存在于 `holds.json` 且 `usable=true`；无效 id 进 `invalid_hold_ids`，候选不能 ready。
3. `unknown_frames` 是逐肢 unknown 计数，只用于证据质量审计。`both_feet_off_frames` 只是接触旁证，不是 dyno 新门。

`ready` 表示可以拿给用户看，不表示用户已确认，也不等于视觉抽帧已经做好。智能体仍须核对起点、峰值、终点、岩点框和接触圈，把结论写进 confirmation 的 `vision_check`。

### dyno 唯一门

直接读取 `climbing-pose-tracking / techniques` 的 dyno 事件：

- `0.25 <= air_s <= 2.0` 秒；
- `rise > 1.0` 身位/s；
- `refine.dyno.gate = techniques.events.air_s/rise` 且 `sufficient=true`；`review.py` 直接用 climbing-pose-tracking 的 techniques 事件 schema 校验证据，不另存一套数值门。

旧 director 的「逐帧双脚 off >= 0.20 s」已退役。接触里的双脚 off 只作旁证，unknown 不得升格为 off。门通过也不证明「双脚蹬墙起跳」：单脚起跳、扣点后荡出等命名边界要写进 `evidence.naming_boundary`，口播不得改写成没看到的动作。

## 证据引用

每条引用 `{artifact, path, pointer}`：

- `artifact`：`techniques/biomech/holds/contacts/vision/user/narration`。
- `path`：产物路径；项目产物优先用相对项目目录路径，不猜其它技能目录。
- `pointer`：事件/帧定位。JSON 用 JSON Pointer（如 `/events/3`、`/frames/60`）；JSONL 用 `line:<行号>/<limb>`，行号从 1 起且含 meta。

`selected[].evidence.refs` 至少一条；`superseded[].evidence_refs` 也不能断链。路径是否存在由智能体在项目里核对，schema 管形状与必填，不打开媒体。

## confirmation 输入示例

```json
{
  "status": "confirmed",
  "selected": [{
    "candidate_id": "cand_side_on_0057930_04",
    "id": "crux_black_side_on_5793",
    "tech": "side_on",
    "vision_check": "起点、峰值与终点帧均确认侧身及真实接触。"
  }],
  "superseded": [{
    "id": "cand_contact_transition_lh_0057867",
    "tech": "contact_transition",
    "superseded_by": {"id": "crux_black_side_on_5793", "tech": "side_on"},
    "reason": "用户把泛化接触转移更正为侧身。"
  }],
  "authorized_by": "user",
  "authorization": "用户明确确认名称、窗口与顺序。",
  "confirmed_at": "2026-12-08T13:00:00+08:00",
  "note": "只讲这一个难点。"
}
```

- `selected` 为 1–3 项；`candidate_id` 指向 reviewed，`id/tech` 是用户确认后的最终值。`id` 用小写 snake_case，后续目录名复用它。
- `superseded_by=null` 表示舍弃而没有替代；非 null 时必须引用当前 selected 的同 id、同 tech 项。
- 被 superseded 的用户 directive 不再算有效指令；其余每个 directive 必须由 `origin=user` 且 `directive_id` 相同的 selected 覆盖，用户项排在候选项前。
- `authorized_by/authorization/confirmed_at/note` 是审计信息。智能体不得自己伪造用户确认；测试/冒烟必须明确标 fixture 或 smoke。

## 导出与检查

- `export_manifest.py build ...`：先检查 confirmed、review.ready、引用、覆盖与顺序，全部通过才写 manifest。
- `export_manifest.py check <manifest>`：已落盘清单的复核门。
- `export_manifest.py instance <manifest> --crux-id <id> --output <项目>/crux/<id>.json`：导出 selected 原始对象；pending 或 id 不唯一均拒绝。
- 退出码：0 通过；2 输入、契约、确认或写出失败。契约失败不写目标；不把警告当通过。

## 契约夹具

- `crux_manifest.valid.json`：含更名链与证据引用的合规例。
- `crux_manifest.invalid.json`：`confirmation.status=pending`，必须拒绝。
- 夹具只验证字段形状；CLI 测试另覆盖跨字段确认门与实例导出。
