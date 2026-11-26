# 口播数据与音频契约

## 目录
- [输入证据](#1-输入证据)
- [principle](#2-principlejson)
- [预 TTS script](#3-预-tts-narrationjsonscript)
- [TTS enriched](#4-tts-enriched-narration_enrichedjson)
- [独立预览](#5-独立预览-narration_timedjson--narration_previewwav)
- [第三技能重排边界](#6-第三技能重排边界)

本契约是新技能与后续动画技能的唯一口播交接格式。所有 JSON 均为 UTF-8；cue 数组保持给定顺序。路径可绝对或相对，但 TTS 产物推荐使用绝对 WAV 路径，跨目录消费时不丢文件。

## 1. 输入证据

启动前必须已有第一技能 `climbing-video-analysis-director` 确认的：

- `work/crux_manifest.json`：`schema=climbing_crux_manifest_v1`，`confirmation.status=confirmed`，`selected` 为 1–3 个已确认难点；
- `work/crux_instances/<crux_id>.json`：第一技能 `export-crux` 从已确认选择导出，携带唯一实例路径；同 tech 的不同 ID 仍分别写入 `narration/<crux_id>/`，原理库才按 tech 复用；
- `work/analysis_route.json`：逐帧姿态、几何和四肢 `on/off/unknown` 接触证据；
- `work/route.json`：全线候选岩点 `candidate_holds` 与接触确认点 `holds`。

本技能读取这些证据来选择 `selected[].tech`、核对教学表述和生成 `principle.json`。它不重跑视频分析、不把 `unknown` 改成 `off`、不重新确认用户难点。

## 2. `principle.json`

一个 JSON object，书籍原理和教练补充分层保存：

```json
{
  "id": "side_on",
  "name_zh": "侧身",
  "name_en": "Twist-lock / Side-on",
  "hook": "为什么侧身更省力？",
  "principle_short": "重心收进支撑三角",
  "principle": "转髋让重心进入支撑三角，缩短重力力臂。",
  "steps": [
    {"t": "转髋贴墙", "d": "踩点脚外旋，髋部贴墙", "focus": ["hips", "lf"], "zoom": 1.8},
    {"t": "重心内收", "d": "重心移进支撑三角", "focus": "com", "focus_at": "peak"}
  ],
  "citation": "《书名》机构/年份",
  "source": {"book": "合法文件名.pdf", "page": 42},
  "coach": {
    "cue": "肚脐找墙，不要只转肩",
    "common_error": "只转肩不转髋，重心仍留在支撑区外",
    "drill": "同线对比正对与侧身的手部负荷"
  }
}
```

必需且非空：`hook`、`principle`、`steps[].d`。`steps` 为 0–3 项。`t` 是短标题，不进入口播；`d` 是完整口播句。

可选镜头元数据只放在对应 step：`focus` 为字符串或数组（`lh/rh/lf/rf/hips/com/shoulders`），`zoom` 为倍率，`focus_at` 可为 `peak`。它们随 cue 原样透传，不在本技能计算镜头或动画窗口。

书源条目必须有可回溯的 `source.book` 和 PDF `page`。查不到合法书源时使用：

```json
"citation": "通用生物力学",
"source": {"book": "通用生物力学"}
```

此时省略 `page`，不得虚构页码。`coach` 永不被当作 `source`。详细版权规则见 `KNOWLEDGE.md`。

## 3. 预 TTS `narration.json`（script）

`run.py narration-script` 从 principle 生成 JSON array：

```json
[
  {"role": "hook", "text": "为什么侧身更省力？"},
  {"role": "step1", "text": "踩点脚外旋，髋部贴墙", "focus": ["hips", "lf"], "zoom": 1.8},
  {"role": "step2", "text": "重心移进支撑三角", "focus": "com", "focus_at": "peak"},
  {"role": "zoom", "text": "肚脐找墙，不要只转肩"},
  {"role": "step3", "text": "右手稳定锁定，肩背保持张力"},
  {"role": "principle", "text": "转髋让重心进入支撑三角，缩短重力力臂。"}
]
```

规则：

- 顺序固定为 `hook → step1 → step2 → zoom（可选，来自 coach.cue）→ step3 → principle`；不存在的 step 和 zoom 直接不占位；
- 每条 `role`、`text` 非空，`role` 唯一；最多三条 step；
- 此文件只允许文本与 `focus/zoom/focus_at` 等镜头元数据，**不得有 `start/end/dur` 或任何估算时长**；
- LLM 可在写 principle 时打磨中文，但脚本组装和时间计算由确定性代码执行。

## 4. TTS enriched `narration_enriched.json`

共享 `gen_narration.py` 在 script 每条 cue 上增加：

```json
{
  "role": "step1",
  "text": "踩点脚外旋，髋部贴墙",
  "wav": "D:/project/narr/cue_step1.wav",
  "dur": 2.36,
  "focus": ["hips", "lf"],
  "zoom": 1.8
}
```

`dur` 是该 WAV 合成完成后测得的真实秒数，不是按字数估计。每条必须具备 `role/text/wav/dur`，`wav` 文件存在，`dur` 为有限正数；条数、顺序、role 和 text 必须与 script 完全一致。焦点元数据保持原值。

语速：`cue_<role>.wav` 是 `cue_<role>.raw.wav`（IndexTTS2 原始合成）经保持音高/共振峰的变速（默认 1.15×，`--speed`）与首尾静音裁剪后的交付音频，`dur` 在交付音频上测量。`pace.json` 记录 `{speed, trim, chain, takes}`，`takes` 是每句文本的哈希：文本变了才重新合成，只改速度则复用原始录音重新拉伸。口播、字幕、两条动画分支听到/用到的始终是同一组交付 WAV。

相关文件：

- `narr/ref.wav`：首次从固定 `anjing.m4a` 截取后复用的参考音；
- `narr/cue_<role>.wav`：逐 cue 合成音频；
- `narr/narration_enriched.json`：唯一完整 TTS 交接 manifest。

## 5. 独立预览 `narration_timed.json` + `narration_preview.wav`

`run.py audio-preview` 在 enriched 数组上增加 `start/end`，保持其余字段不变：

```json
{"role": "hook", "text": "…", "wav": "…", "dur": 2.0, "start": 0.3, "end": 2.3}
```

确定性布局（秒）：

```text
start[0] = 0.30
end[i] = start[i] + dur[i]
start[i+1] = end[i] + 0.45
preview_total = end[last]
```

预览有 0.30s 起始留白、0.45s 句间间隔，末尾不额外追加 gap。ffmpeg 将每个 WAV 按 start 延迟后混流为单声道 22050 Hz PCM WAV。任一文件缺失、role 重复、文本为空或 dur 非正数都整体失败；不会跳过坏 cue 后交付部分预览。生成后实测预览 WAV 总时长，并与 `end[last]` 核对。

## 6. 第三技能重排边界

`climbing-scene-3d-animation` 可按真实动画窗口重新计算各 cue 的 `start/end`，但只能复用 enriched 中同一组 `role/text/wav/dur`，不得改字、换音、重新估时、删句或增加无音频 cue。`focus/zoom/focus_at` 也应保留。

最终动画混流必须再次逐 cue 门禁：期望 role 集合与 enriched 完整一致、文本逐字相同、WAV 全部存在、dur 全部为正、cue 在成片时长内且互不重叠，并确认最终媒体确有音轨。独立 `narration_preview.wav` 只用于口播审听，不替代动画最终混流。

## 7. 教练点评稿（review script，2026-11-26）

点评段不走 §3 的固定顺序：`narration/review_<crux_id>/script.json` 是一个 cue 数组，角色自定（约定 `r0` 开场、`p1…pN` 每条点评、`r9` 练习），
每条仍只有 `role/text`（可带 `focus`），照常走 `tts`（复用同一个 `ref.wav`，输出到 `narr/`）和 `audio-preview`，产物契约同 §4、§5。
口播结构固定为：开场（做得好的有一点，可以改进的有两点）→ 做得比较好的是…… → 第一个可以改进的，是……：你现在……，正确的做法是…… → 第二个可以改进的…… → 练习。
每条点评的书源不写在 script 里，写在下游 beats 的 `source`（姿态叠加技能 4b）；稿子本身只负责说清楚现状与正确做法。

principle.json 的硬约束（下游引擎会直接报错）：`steps[*]` 每条都有 `zoom`；`coach.cue` 只在口播稿里真有 `zoom` 这句时才填，否则为 `null`；
`evidence` 记口播依据的关节数据（哪条腿先伸直、伸展比、离墙时刻、腾空时长），口播里的发力归因从这里来。

