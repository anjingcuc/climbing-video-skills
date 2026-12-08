# 分析样式 · 面板、箭头轨与事件消抖

分析样式是讲解段渲染的真实影像分支之一：沿用基座 flow、固定相机、tokens、`scripts/hf.py` 与 `segments/<crux_id>/` 交付，不重放、不调用 GPU。公开入口是 `scripts/gen_overlay.py`，实现与面板数据在 `scripts/analysis_style.py`，模板是 `assets/overlay_template.html`。

## 运行

```bash
python scripts/gen_overlay.py --video <本地副本> --biomech <biomech.json> \
  --holds <holds.json> --contacts <contacts.jsonl> --tech <techniques.json> \
  --cues <narration_timed.json> --beats <beats.json> --crux <crux.json> \
  --out-dir <项目>/segments/<crux_id> --render
```

入口自动固定 `style=analysis`，`--tech` 必填且必须是 `climbing_techniques_v1`。`--skip-ffmpeg` 只写合成工作文件与 meta.draft.json；`--duration 3` 只用于短冒烟。ready meta 为 `branch=analysis`、`style=analysis`，beats 与 segment 仍分别过基座两份 schema。

## 面板规格

`beats.analysis.panels` 是分析样式的扩展位；输入可省略键，生成器把下表缺省值补全并写回 beats.json。六个键均为布尔值；`captions` 缺省 `false`（讲解段把字幕留给草稿原生轨，避免烧录字幕遮人），其余缺省 `true`。姿态分析整片需要烧录字幕时由票 18 显式打开。

| 键 | 画面内容 | 事实源与约束 |
|---|---|---|
| `contacts` | 四肢接触三态面板与关节圈 | `contacts.jsonl`：on=接触、off=离开、unknown=未知；未知使用 muted 虚线圈，绝不当 off |
| `technique` | 当前技术动作面板与人物上方跟随牌 | `techniques.json` 的 phases/events；按当前源时间读取，持续相位优先，事件回看 6 s |
| `events` | 重心转移事件卡 | 本分支逐肢消抖重算，见下节 |
| `com_trail` | 重心点与轨迹 | `biomech.frames[].com`；轨迹长度取 `analysis.com_trail_s`，默认 2.5 s |
| `support_polygon` | 支撑三角/多边形与重心内外 | `support_poly` 与 `com_in_support` 是支撑判定代理，不与接触三态混用 |
| `captions` | 口播字幕与词典热词高亮 | narration_timed 的 cues；`scripts/gen_tutorial.py` 负责转义与热词 HTML |

面板、事件卡、口播区的位置分别读 `tokens.layout.analysis_panel/analysis_event/analysis_caption`，原理条仍读 `principle_bar`。字号只取 primary/secondary，色板只取 tokens.palette；分析面板底边与原理条顶边之间保留 16 px，不恢复旧左下瓦片。

## 口播同步箭头轨

`beats.analysis.arrow_track[]` 至少一条。作者写 `cue/kind/from,to`（force、torque）或 `cue/kind/motion`（motion），可附 label；from/to/motion 使用基座 focus 词（lh/rh/lf/rf/hips/shoulders/com/body）。

- 缺省 `t0/t1` 取该 cue 的 start/end；显式给出时必须落在同一 cue 内且 t0 < t1。生成器把实测时间写回 beats.json，并同步生成基座 `arrows[]` 的 beat 形式。
- 模板只在 `[t0,t1]` 内画箭头，力/旋转跟随当前姿态，motion 从轨起点到当前帧取真实位移；两端各 0.35/0.25 s 淡入淡出。
- 颜色与线宽继续取 tokens：force 琥珀、motion 青虚线、torque 红弧线。二维位移不换算成力矩数值。

## 逐肢事件消抖

不直接消费 `biomech.events` 的字幕窗口：上游按重叠合并适合统计，但会把连续动作并成 3–5 s，掩盖「三点平衡转移」。本分支从 `frames[].support` 重建：

1. 每只手脚独立做进入/离开消抖，时长取 `analysis.debounce.on_s/off_s`（默认各 0.2 s）；缺帧保持原状态，短抖动不翻转。
2. 每个「有支撑 → 离开 → 重新支撑」区间独立成事件，不与其他肢体合并。前后支撑数都为 3 才标「三点平衡转移」，否则标「重心转移」。
3. 起止都有 CoM，且位移达到 `biomech.params.transfer_min_disp`（缺省 0.08 身位）才显示；dx/dy/disp 均以身位计。
4. 映射到输出时间后按先后排队，单卡显示 0.8–3.0 s；前一张为后一张让位，不再把重叠证据合成长窗口。片尾不足 0.45 s 时不放不可读残卡。

## 迁移边界与核对

脚本与模板取材自已安装 climbing-pose-analysis 的 2026-12-01 版 `gen_overlay.py/overlay_template.html`；`gen_tutorial.py` 的 caption_html 也已迁入。旧整片 tutorial_template.html 与整段教程编排属于票 18 的入口成片规格，不在本讲解段分支复制。旧技能目录按本票纪律保持只读，其退役由后续入口与清理票完成。

抽帧至少看：骨架贴身、重心轨迹连续、接触三态与 contacts 一致、技术面板跟随源时间、箭头只在其 cue 内出现、事件不再合成大窗口、面板不压原理条。最终检查 final.mp4 与 meta 的时长/帧率/sha256，并重跑本技能 tests。
