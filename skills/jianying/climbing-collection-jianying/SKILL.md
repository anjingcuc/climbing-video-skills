---
name: climbing-collection-jianying
description: 把一批攀岩线路讲解视频剪成竖屏合集并导出为剪映草稿：源视频零转码以绝对路径+入出点接入、字幕为原生文本轨、章节进度条用原生关键帧（ScaleX 渐进填充）可拖拽调整、零黑场零渲染。当用户要"攀岩/抱石线路合集导出剪映草稿"、"合集剪辑但我要在剪映里审阅修订"、"做章节进度条合辑"、"下个月新线合集"时使用。不渲染成片、不转码素材是硬约束；封面走 climbing-cover-xhs 技能。
---

# 攀岩合集 → 剪映草稿（零转码 · 原生字幕 · 关键帧进度条）

交付物只有一个：**剪映草稿库里一份可审阅、可修订、可导出的草稿**。
源视频永远以绝对路径链接 + 入出点裁剪接入，一处都不转码、不复制、不渲染成片——用户发现不对时在剪映里直接调。

## 红线（违反即返工）

1. 不渲染成片 MP4；不做 ffmpeg 重编码源素材。
2. 不写 KFTypeAlpha 关键帧（剪映实机黑场，见 [references/jianying-draft-notes.md](references/jianying-draft-notes.md)）。
3. 同轨片段禁止时间重叠；相邻视频段零间隙（≤1 帧），唯一保留槽位=钩子后的标题卡。
4. 颜色判定以口播为准，视觉仅交叉验证；口播未报色的标注"待确认"问用户。

## 项目布局

```
<project>/
  assets/        源视频（硬链接或原位置），文件名排序即 v01..vNN
  routes.json    线路地图（本技能的判断产物）
  cuts.json      每源保留区间 [[in,out,role],...]
  DICT.md        本批术语热词（可复用工作区旧表+新增）
  data/          plan.json / timeline.json（脚本生成）
  draft_assets/  进度条与标题卡 PNG（脚本生成）
  subs.vtt       影片时间轴字幕（脚本生成）
<work>/          转写与结构分析中间产物（words_/struct_/probe/caps）
```

## 步骤

每步的脚本在 `scripts/`，均以 `<project> <work>` 为前两个参数。

1. **转写**：`transcribe_all.py <videos> <work> --dict DICT.md`，然后 `realign.py <work>`。
   完成：每个视频有 words json，且末词 end ≤ 视频时长 +2s（warp 漂移已修）。
2. **结构分析**：`probe_struct.py <videos> <work>`；通读 struct 的 runs/markers 与转写摘要，产出 routes.json（每条：n/srcs/color/hex/attempts）与 cuts.json。
   完成：每条线路颜色有口播依据（或已标注待确认）；保留区间覆盖全部讲解段，剪除静默≥3s 的下降、TOP 后无解说下攀、尾聊；每条线两遍攀爬完整（用户标准：第一遍读线，第二遍减少多余调整）。
3. **方案**：`build_plan.py <project> <work>`。
   完成：脚本自检输出 `gap check: OK`，只有标题槽允许间隙。
4. **字幕**：按 plan 把源时间 caps 映射为影片时间，写 `<project>/subs.vtt`（cue 内可带词级时间戳，text 层由 build_draft 剥离）。
   完成：cue 数与 caps 一致量级；跨切点 bleed ≤0.4s。
5. **素材**：`gen_assets.py <project>`（进度条全家桶；标题卡内容按本批文案改 gen_assets.title_card 后加 `--title` 重跑）。
   完成：draft_assets 齐（bar_bg/cum_NN/segfill_NN/chip_NN/title_card）；不透明底上的半透明一律预混合实色（坑册）。
6. **草稿**：`build_draft.py <project> <work> <草稿名>` + `inject_kf.py <work>/draft-test <project>`。
   完成：轨数=footage(含标题卡)+bar-bg+bar-segs+bar-fill+bar-chips+Subtitles；bar-fill 每段恰有 ScaleX/PositionX 各 2 帧；同轨零重叠（脚本外可用一段 jq/python 复核）。
7. **视觉核验**：PIL 按"底轨+累积层+增长层+胶囊"合成 3-4 个状态图，`askvision.py` 问二元问题（已播不透明？未播半透明？当前段渐进？切换不重置？）。
   完成：全部"是"；标题卡另做一次像素级文字区检查（>bg+40 亮像素存在）。
8. **安装**：`install_draft.py <work>/draft-test <草稿名>`。PNG 内容变过就先换文件名（剪映按路径缓存）。
   完成：用户在剪映首页看到草稿，拖动确认零黑场、字幕可改、进度条关键帧可拖。
9. **封面**：转 [climbing-cover-xhs](../../climbing-cover-xhs/SKILL.md)（3:4、libtv 图生图；文案确认后再生成，省 token）。

## 参考（按需读）

- [references/jianying-draft-notes.md](references/jianying-draft-notes.md) — 时间线 schema、关键帧数学、草稿库路径与缓存坑。
- [references/pipeline-gotchas.md](references/pipeline-gotchas.md) — PIL alpha、warp 漂移、颜色判定权威级、同轨重叠等实测坑。

