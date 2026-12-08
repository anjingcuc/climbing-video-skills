# 设计 tokens

`assets/tokens.json` 是讲解段色板、字号、画布锚点、原理来源条与瓦片位置的唯一事实源；生成器把它注入 `data.tokens`，三个 HTML 模板只消费它，不另立一套设计值。

## 当前取值

- 画布 1080×1920，主体落点 `(54%, 47%)`，原生字幕留在 88% 线。
- 一级字 30 px（步骤标题与箭头标签），二级字 24 px；boulder 技术卡 62 px、原理标题 38 px、支撑药丸 26 px。
- 发力琥珀、位移青、骨架青、接触绿、离开红、岩点橙；具体 hex 只读 tokens。
- `"tiles": "top-right"` 是默认且写进 beats 的值。旧左下瓦片的底边到 1613 px，会与 1522–1638 px 的原理来源条重叠；右上瓦片在 108–450 px，与来源条没有交叠。
- `hidden` 只给不需要支撑瓦片的点评画面与分析样式；不要为了腾出左下角而恢复 `bottom-left`。
- 分析样式的接触/技术面板、事件卡、口播区分别取 `analysis_panel`、`analysis_event`、`analysis_caption`；面板底边 1506，与原理条顶边 1522 相隔 16 px。
- 三维分支由 `gen_anim.py` 把本文件写进 data.tokens，`gen_anim3d.py` 再注入 `window.__CLIMBING_TOKENS__`；`anim3d_template.html` 的 HUD、重心、接触、发力与支撑视觉读取同一 palette/typography。

改设计时先改 `assets/tokens.json`，再跑契约测试与两种样式的抽帧；不要在 SKILL、beats 或模板里新增颜色/字号常量。
