# 段计划 · 口播锚点、慢放与渲染交接

`contracts/direction.schema.json` 定义 `climbing_crux_direction_v1`。段计划只描述一个精讲或点评段如何交给 climbing-explain-render，不是 chapter_plan。

## 产物与输入门禁

- 精讲：`kind=explainer`、`segment_id=<crux_id>`；点评：`kind=review`、`segment_id=review_<crux_id>`。二者都输出 `crux/plan/<segment_id>/{direction.json,beats.json}` 与 `crux/<segment_id>.json`，渲染到 `segments/<segment_id>/`。
- direction 的 `crux` 指向上述原始对象，`beats` 指向同目录 beats，`segment` 是目标目录；旧 `crux/plan/<id>/crux.json` 已退役。
- `plan.py` 先跑 manifest 检查；pending、selected_ids 或 superseded 链异常均拒绝。
- 精讲只接 `narration_timed.kind=principle` 且 `principle_id=selected.tech`；点评只接 kind=review。cue 的 role/text/wav/dur/start/end 原样复制，不改字、换音或估时。
- `--output` 必须位于上述段计划目录。精讲 style 为 explainer/boulder，tiles 只取 top-right/hidden。

## 真实叠加的 R/E 与原片颜色

本节只覆盖 `kind=explainer`、`style=explainer|boulder` 的 `segments/<crux_id>/`；决策见 ADR 0004，主片扩展见 ADR 0006。

1. 两种 style 调 `gen_explainer.py` 都必须显式传 `--reveal <项目>/holds/reveal.json`。reveal 与 holds/contacts 属于当前线路、当前本地副本并通过检查；缺省、借用别线或空 R 不进入渲染。
2. **原片颜色不变**。非 reveal 灰度只属于 `segments/readline/`；crux 不需要也不接受用 `gray` 代替 reveal。R 是叠加白名单，不是原片调色许可。
3. R = `reveal_hold_ids`，只授权岩点显色、高亮与 hold 锚定叠加。E 是清单证据、contacts 与取景所需集合，只服务复核和构图；E 多出的点不能进入显色或箭头锚点。
4. R 可靠时允许有证据的 force；beats 的岩点高亮与 hold 锚点必须是 R 的子集，旁线 hold 锚定箭头在渲染前拒绝，不能回退到 E 或全部 holds。
5. motion 来自人体部位或重心的真实轨迹，不按 R 过滤；仍需 biomech 证据与真实位移，近零运动不画。抽帧分别核对原片保色、R 外无显色或 hold 锚定箭头、E 取景完整。
6. 抱石主片是第三路径，按 ADR 0006 使用双层 overlay_plan 与 Guard；本节的 crux reveal 审计不代替主片实测审计。

## 核心主题与写稿复核

- 一个精讲段只解释 `selected.tech` 在 `t_peak` 对应的一个核心技术主题。窗口内其它动作可以保留在原片里，但不写成完整 beta；所有 step、`zoom` 与 `principle` 只讲该主题及直接力学条件，下一动作不展开。
- 没有同一核心机制内容时省略可选 `zoom` 或 `step3`，不为固定角色凑句。书源只支撑该主题与画面中的真实动作；写作正反例与逐句复核方法见 climbing-narration 的 `references/knowledge-schema.md`。
- `plan.py` 只核 `principle_id=selected.tech` 并原样复制 cue。schema 与 CLI 不判断动作语义；不合题时退回 narration 改稿与重合成，不在 direction 或 beats 里改字凑门禁。生成段计划前完成写稿复核，渲染后再抽帧核对 `t_peak` 的真实动作与口播一致。

## 口播锚点

- `cues[].moment` 是原片秒。优先把首句带 `focus_at=peak` 的 step 对齐 `t_peak`，否则取首句 step；没有 step 时取中间 cue。
- peak 前后的 cue 分别在 `t0 → t_peak`、`t_peak → t1` 内均匀排开；peak 在边界时全窗口均匀排布。moment 必须严格递增并落在窗口内。
- 需要不同教学对位时，先调整确认后的窗口/峰值或口播稿，不在渲染器里挪证据帧。
- 每条 cue 合并 manifest 证据与 `/cues/<index>` 口播引用；点评可追加证据，不能只写观点。

## 连续慢放与 tokens

- `window=[t0,t1]` 是一遍连续源片；`window_limits` 只允许首尾各借 1.5 s。相邻 moment 的中点形成 cue 边界，得到相接、只进不退且覆盖各自 moment 的 `slow_motion.src`。
- 默认 `min_speed=0.25`、`max_speed=1.0`；显式覆盖须满足 `0 < min <= max <= 1`。beats 同步写 moment/src/min/max，实际 play/hold、帧数与速度由渲染器按实测口播计算。
- `tokens={schema: climbing_design_tokens_v1, tiles}` 只记录 token 契约与瓦片选择。默认 top-right，不需要支撑瓦片才用 hidden；颜色、字号与画布锚点仍由 explain-render 的 tokens 决定。
- `plan.py` 生成空 arrows 骨架。渲染前按证据补 force/motion、步骤短标题与岩点高亮；focus/zoom/focus_at 保持口播镜头元数据原意，label/source/correct/tone 只按证据与书源写。

## 完成与交回

1. direction 过本 schema，beats 过 explain-render / beats；`--skip-ffmpeg` 的 meta.draft 不算 ready。
2. `kind=explainer` 的真实段在 `gen_explainer.py --render` 成功后，必须再对两种 style 执行同一 Climber Occlusion Guard 后处理：

   ```bash
   python scripts/climber_occlusion.py crux \
     --segment <项目>/segments/<crux_id> \
     --wall-frame <空墙参考帧.png> \
     --seg-weights <yolo11x-seg.pt>
   ```

   不能仅因生成器渲染成功就标 ready。Guard 会刷新 final 与 meta；`occlusion_audit.json` 必须属于本次处理后的 final，记录实际处理帧数与媒体 sha256。
3. 从 Guard 后的 final.mp4 做编码后抽帧，至少覆盖 `t_peak` 与各 cue 对应画面：确认墙面叠加位于人物身后、HUD/标签不压人，原片保色、R 外无显色或 hold 锚定箭头、E 取景完整、motion 有姿态证据，并核口播仍只讲同一核心主题。构造阶段的零值声明、旧抽帧或 check 通过不能代替这次编码后抽帧；发现问题须修正、重渲染、重跑 Guard 并重抽帧。
4. 上述门全部通过后，入口才接 ready 的 `segments/<segment_id>/{final.mp4,meta.json,beats.json}`；真实段另需同目录 `occlusion_audit.json` 与项目内最终抽帧核验记录。HTML、data.js、逐句 WAV、retimed.mp4 等中间文件不交接。
5. 合规与反例分别见 `direction.valid.json`、`direction.invalid.json`；CLI 测试另覆盖 pending、principle_id、可选 cue 省略和 review 必填项。
