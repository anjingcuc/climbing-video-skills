# 成片规格 · 面板、参数与核验清单

本文件是 `climbing-pose-analysis` 入口保留的成片规格。姿态与生物力学的定义归 climbing-pose-tracking，接触三态归 climbing-grip-contact，字幕切条归 climbing-transcribe，画面实现与 tokens 归 climbing-explain-render；这里不复述它们的引擎规则。

## 交付与窗口

- 交付 `segments/pose_analysis/final.mp4`：9:16、1080×1920、30 fps、H.264 视频与教练原声音轨；`meta.json` 是可机检的 ready 记录。
- 源时间只进不退，整片按 1.0 原速播放，不用讲解段的慢放/重放。字幕不设置 flow 锚点，整个窗口保持一段连续源片，避免逐字幕锚点把 4K MCI 拆成几十条并行链。当前渲染器在末尾加 1.0 s 定格，故预期成片时长 = `window[1] - window[0] + 1.0`。
- 默认窗口从 0 开始，保留攀爬前准备；终点是最长连续攀爬段结束后 1.5 s。`--max-seconds` 只从尾部截短，媒体与原声必须覆盖窗口。
- 末尾字幕可延伸到窗口终点，但总显示时长不得超过 7 s；其余字幕时间不改。标题使用分析样式的顶部标题 pill，不另做全屏片头。
- 旧 TUTORIAL 的讲解片分支、难点插剪，以及旧 CAPTIONS 的 L1–L3 转写/纠错引擎不在入口保留；分别由真实叠加讲解段与 climbing-transcribe 承担。

## 面板清单

`film.json.panels` 六项在本入口固定为 true。骨架与三点平衡状态机是分析样式的基础层，不在六键开关里另造副本。

| 面板/图层 | 必须看到 | 唯一事实源 | 核验要点 |
|---|---|---|---|
| 骨架 | 躯干与四肢骨架、关节点 | biomech `frames[].kpts` | 贴在主跟踪攀岩者身上，无他人骨架 |
| 重心轨迹 | 重心点、最近轨迹、重心相对支撑区 | biomech `com`、`com_in_support` | 轨迹连续；默认回看 2.5 s |
| 接触三态 | 左手/右手/左脚/右脚接触、离开、未知与关节圈 | contacts 每帧四肢状态 | on/off/unknown 原样；未知不是离开 |
| 三点平衡状态机 | 顶部状态 pill 与支撑数 | biomech `state`、`n_support` | 三点平衡=三肢支撑；无姿态不是 idle |
| 支撑三角 | 支撑多边形/三角与重心内外 | biomech `support_poly` | 这是支撑判定代理，不与接触三态混称 |
| 重心转移事件 | 「三点平衡转移」或「重心转移」事件卡 | climbing-pose-tracking 的 `biomech.events` | 渲染只翻译并排队显示，不重判生物力学 |
| 技术动作面板 | 当前持续动作或最近事件，兜底常规攀爬 | techniques phases/events | 持续相位优先，事件回看 6 s |
| 语音字幕 | 教练原声逐条字幕与术语高亮 | transcribe cues/terms + 原声 WAV | 一次一条；文本不改写，高亮不跨条 |

设计颜色、字号、面板位置只读渲染技能 tokens；入口不复制旧色板。分析样式使用 `tiles=hidden`，不恢复与原理条重叠的左下瓦片。

## 参数表

| 参数 | 默认 | 含义与调整边界 |
|---|---:|---|
| `speed` | 1.0 | 整片原速；beats 的 min/max 都为 1.0，避免入口规格被 flow 再慢放 |
| `tail_s` | 1.0 s | 片尾定格；当前渲染契约固定值，核验时长必须把它算入 |
| `com_trail_s` | 2.5 s | 重心轨迹回看长度；CLI `--com-trail-s`，允许 0.5–5.0 |
| `debounce.on_s/off_s` | 0.2 / 0.2 s | 事件卡的提前量与卡片间隔；CLI `--on-s` / `--off-s`，不是上游支撑阈值，也不重算事件 |
| `technique_recent_s` | 6.0 s | 无持续相位时最近技术事件的回看窗口 |
| `event_min_s/max_s` | 0.8 / 3.0 s | 单张事件卡的可读时长；新事件到来时前卡让位 |
| `caption_max_s` | 7.0 s | 末尾字幕延伸后的硬上限；超出就缩窗口，不拖长字幕 |
| `window_end` | 最长攀爬段 +1.5 s | 可显式覆盖；同时受媒体时长、原声时长与末尾字幕上限约束 |
| `contracts_root` | 无 | prepare 的外部只读契约根；由 `--contracts-root` 或 `CLIMBING_SKILLS_ROOT` 显式提供，不做祖先扫描；check 不使用 |

`narration_timed.json` 是渲染器的现有输入形状，不代表调用了 climbing-narration。入口把教练原声字幕映射为占位角色，并附 `terms[{term,off}]` 供字幕高亮；所有 cue 的 `wav` 指向同一原声预览，实际音轨以同目录 `narration_preview.wav` 为准。它是渲染工作文件，不是书源口播时间轴产物。

## 机检清单

`make_film.py check` 全过才写 `verification.json`：

- [ ] film 过本入口 schema；beats/meta 分别是渲染器已验证的 `climbing_explain_beats_v1` / `climbing_explain_segment_v1`；段目录就是 `segments/pose_analysis`。check 不重新定位生产者契约。
- [ ] final.mp4 的 sha256、时长与 meta 一致；时长等于窗口长度加片尾；1080×1920、30 fps。
- [ ] 恰有一条视频流且有音轨；ffmpeg 从头到尾解码无错误。
- [ ] data.js 帧数与 meta 一致，源时间单调；六面板全部开启，字幕非空，事件队列存在。

## 交付前目检

机检不能证明叠加层真的画出来。至少从成片解码抽取准备段、三点平衡段、技术动作段、转移事件段与结尾：

- [ ] 首帧是原始画面加局部标题，人物完整；骨架、重心和支撑区贴着同一主跟踪。
- [ ] 接触三态与画面一致，未知没有显示成离开；状态 pill 与支撑数一致。
- [ ] 技术面板与事件卡可读、不互相压住；字幕与语音同步、术语高亮正确。
- [ ] 事件卡确实在动作附近出现，片尾没有不可读的残卡；音轨可听且不是 TTS。
