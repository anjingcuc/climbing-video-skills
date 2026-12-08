# 段计划 · 口播锚点、慢放与渲染交接

`contracts/direction.schema.json` 定义 `climbing_crux_direction_v1`。段计划不是旧 director 的草稿 plan，也不是 `chapter_plan_v1`；它只描述一个精讲或点评段如何交给 `climbing-explain-render`。

## 目录与产物

```text
crux/
├── <segment_id>.json           # 渲染所需的已确认难点原始对象
└── plan/<segment_id>/
    ├── direction.json          # 本契约：口播、原片与证据的对应关系
    └── beats.json              # climbing-explain-render / beats 的输入
```

- 精讲：`kind=explainer`，`segment_id=<crux_id>`，渲染到 `segments/<crux_id>/`。
- 点评：`kind=review`，`segment_id=review_<crux_id>`，渲染到 `segments/review_<crux_id>/`；原始难点窗口不变，`crux/review_<crux_id>.json` 的 id 换成 segment_id。
- `manifest/narration` 记录输入来源；`crux` 是项目相对的 `crux/<segment_id>.json`，`beats` 固定为段计划同目录的 `beats.json`；`segment` 是给入口的目标目录。旧 `crux/plan/<id>/crux.json` 已退役。

## 输入门禁

1. `plan.py` 先调用本技能同一套 manifest 检查；pending、selected_ids 不一致或更名链断掉都拒绝。
2. 精讲只接 `narration_timed.kind=principle`，并要求 `principle_id == selected.tech`；点评只接 `kind=review`。
3. 每句原样复制 `role/text/wav/dur/start/end`；`end=start+dur` 由上游保证。段计划不改字、不换音、不估时。
4. `--output` 必须是 `crux/plan/<segment_id>/direction.json`。精讲可用 `--style explainer|boulder`；瓦片只接受 `--tiles top-right|hidden`。

## 口播锚点

`cues[].moment` 是原片秒，不是口播本地时间：

- 有 step 句时，优先把第一句带 `focus_at=peak` 的 step 对齐 `t_peak`；没有该标记则取第一句 step；完全没有 step 时取中间 cue。
- peak 前的 cue 在 `t0 → t_peak` 内均匀排开，peak 后的 cue 在 `t_peak → t1` 内均匀排开；`t_peak` 恰在边界时退化为全窗口均匀排布。
- 所有 moment 严格递增并落在 `[t0,t1]`。需要不同的教学对位时，智能体先调整确认后的难点窗口/峰值或口播稿，不在渲染器里暗中挪证据帧。

每条另有 `evidence_refs`：清单里的姿态/接触/视觉证据 + `/cues/<index>` 口播引用。点评内容可以再加自己的证据，不得只写观点没有来源。

## 连续慢放区间

- `window=[t0,t1]` 是一遍连续源片范围；`window_limits` 允许首尾各借 1.5 s，不是回放许可。
- 相邻 moment 的中点形成 cue 边界，得到 `slow_motion.src=[src_t0,src_t1]`；因此 src 相接、源时间只进不退，且每个 src 覆盖自己的 moment。
- 默认 `min_speed=0.25`、`max_speed=1.0`，可用 `--min-speed/--max-speed` 改，但必须 `0 < min <= max <= 1`。
- `beats.json` 同步写 `moment/src/min_speed/max_speed`；最终能否 play/hold、实际输出帧数与速度由渲染器按实测口播计算，段计划不伪造 `segment.meta`。

## tokens 与 HUD

`tokens={schema: climbing_design_tokens_v1, tiles}` 只记录本段使用的 token 契约与瓦片选择：

- 默认 `top-right`，避免左下瓦片压原理来源条；`bottom-left` 不是合法值。
- 不需要支撑瓦片才用 `hidden`。颜色、字号、画布锚点不复制到 direction，仍由 `climbing-explain-render` 的 tokens 唯一决定。
- `plan.py` 生成空 `arrows` 的 beats 骨架。渲染前智能体必须按已确认证据补发力/运动箭头、步骤短标题和必要的岩点高亮；没有证据的箭头不画。

## 与 narration_timed 的字段关系

| direction cue | 来源 | 可否改 |
|---|---|---|
| `role/text/wav/dur/start/end` | narration_timed 同名字段 | 否 |
| `focus/zoom/focus_at` | step cue 的镜头元数据 | 保持原意；缺省由渲染默认 |
| `moment/slow_motion` | 本技能按 crux 窗口计算 | 是，本段计划的新内容 |
| `label/source/correct/tone` | 原理 citation 或点评内容 | 只按证据与书源写 |

`narration_preview.wav` 是渲染音轨输入之一，但它的存在与实测由 narration / explain-render 各自检查；direction 不复制媒体描述，也不把逐句 WAV 直接交给章节计划。

## 完成与交回

1. direction 过本 schema，beats 过 `climbing-explain-render / beats`。
2. 渲染只引用 ready 输入与补全后的 beats；`--skip-ffmpeg` 的 meta.draft 不算 ready。
3. 入口只接 `segments/<segment_id>/{final.mp4,meta.json,beats.json}`，另按章节计划决定插入位置。中间 HTML、data.js、逐句 WAV、retimed.mp4 都不交回入口。

## 契约夹具

- `direction.valid.json`：两句口播、递增锚点、相接慢放区间与 top-right tokens 的合规例。
- `direction.invalid.json`：瓦片误用 `bottom-left`，必须拒绝。
- CLI 测试另覆盖 pending 硬门、principle_id 对齐，以及 review 的 fN 缺 `correct` 必拒。
