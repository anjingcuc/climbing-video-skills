# 合成、时间轴与点评口播

书源口播的下半张票：把 `script.json` 变成时间可信的语音。三条命令都在本技能 `scripts/` 下，用 base Python
（要 jsonschema 与 ffmpeg）；引擎只在 `tts_engine.py` 里出现，由 `tts.py` 放进 IndexTTS2 的 venv 里跑。

| 命令 | 做什么 | 产物（都在口播目录下） |
|---|---|---|
| `python scripts/tts.py <script.json> --out-dir <项目>/narration` | 逐句合成，交出交付音频与实测时长 | `wav/ref.wav`、`wav/cue_<role>.wav`、`wav/cue_<role>.raw.wav`、`wav/takes.json` |
| `python scripts/timeline.py <script.json> --out-dir <项目>/narration` | 按实测时长排时间轴，拼整段预览 | `narration_timed.json`、`narration_preview.wav` |
| `python scripts/review_lines.py <review.draft.json> --out-dir <项目>/narration/review_<crux_id>` | 教练点评：结构句 → 合成 → 时间轴 | `review.json`，其余同上（kind = review） |

## 运行时：引擎在哪

| 要什么 | 显式参数 | 环境变量 | 说明 |
|---|---|---|---|
| IndexTTS2 的 venv 解释器 | `--python` | `CLIMBING_PYTHON_TTS` | 引擎的依赖（torch、indextts…）只在这个 venv 里 |
| 引擎仓根目录 | `--repo` | `CLIMBING_INDEXTTS_REPO` | 要含 `checkpoints/`；权重一律读本地，不联网核对 |
| 固定的音色参考 | `--voice-ref` | `CLIMBING_VOICE_REF` | 全系列同一份；参考音已在时不需要 |
| ffmpeg | `--ffmpeg` | 无（取 PATH） | 变速、裁静音、截参考音 |

三个运行时参数先看命令行、再看环境变量，用到哪项才解析哪项：全部复用现成音频的一次重跑什么都不用给。
`--speed`（0.5–2.0）、`--device auto|cpu|cuda`、`--keep-silence` 三个脚本共用一套。退出码：0 成功；
2 口播稿、草稿、参数或 WAV 不合规；3 上一步没做（缺音频、文案改过没重新合成）或依赖不在、引擎失败。

## 引擎参数：全系列只有一套

- IndexTTS2 零样本克隆：`infer_v2.IndexTTS2`，配置与权重取引擎仓的 `checkpoints/`；GPU 上用 fp16（CPU 不用），
  不用 BigVGan 的自定义 CUDA kernel，不加载 Qwen 情绪模型（口播不用情绪文本，省一份显存）。
- 输出是 22050 Hz 单声道 16 位 PCM，这是引擎的原生格式，交付音频与预览沿用。
- 语速默认 **1.15**：IndexTTS2 没有原生语速控制，交付音频 = 原始录音经 ffmpeg rubberband 保持音高与共振峰的变速
  （没有 rubberband 时退回 atempo），再把首尾静音裁到各留 40 ms（低于 -45 dB 算静音）。`--speed` 只在用户要求时改；
  旧难点讲解的 1.0 作废。
- 解码是随机采样：同一句重合成会换一口气。所以按文本指纹增量——文案变了的句子才重新合成，只改语速则复用原始录音重新拉伸。

## 参考音与合成记录

- `wav/ref.wav`：第一次从音色参考里截一段 10 s 的连续讲话，之后一直复用。截法沿用旧系列：静音检测 -30 dB、0.6 s 分段，
  一段讲话 = 上一段静音结束 → 下一段静音开始，够 10 s 的里取居中的一段（话速更稳）。同一份音色参考截出的是同一枚参考音
  （现有那份实测起点 594.63 s），前后期数音色一致；换了项目把它复制过去，不重新截。
- `wav/takes.json`（合成记录，不是契约）：`speed`、`trim`、`chain`（用到的 ffmpeg 滤镜）、`voice`（音色参考与参考音的
  sha256、截取起点）、`engine`（设备、fp16）、`takes`（每句文本的指纹）。`timeline.py` 靠它认出「文案改了没重新合成」；
  删掉它重跑会重新合成全部句子。

## 口播时间轴（契约 `narration_timed`）

- 一个对象：`schema`、`kind`（`principle` / `review`）、`speed`、`total`、`cues`；`kind = principle` 时另有 `principle_id` 与 `citation`。
- 每句：`role`、`text`、`wav`、`dur`、`start`、`end`；镜头元数据（`focus`、`zoom`、`focus_at`）从口播稿原样带来，只在 step 句上。
- 布局是确定的：首句 0.30 s 起始，句间 0.45 s，`end = start + dur`，`total` 是最后一句的 `end`。
- `wav` 是相对 `narration_timed.json` 所在目录的路径（`wav/cue_<role>.wav`），项目目录搬走也找得到。
- 消费方只引用不改：可以按自己的画面窗口重排 `start`、`end`，但要复用同一组 `role`、`text`、`wav`、`dur`，不改字、不换音、不重新估时。

## 预览

`narration_preview.wav` 只用于审听，不进成片：各句按起点铺开、空处补静音，用标准库 wave 拼成单声道 16 位 PCM（采样率同各句），
不依赖 ffmpeg。写完实测总帧数，必须等于 `total × 采样率`；任何一句缺失、过期或格式不对，时间轴与预览都不落盘。

## 教练点评口播

草稿只写内容，是一个 JSON 对象：

```json
{"good": [{"point": "脚点踩得稳", "detail": "右脚全程踩在岩点上"}],
 "improve": [{"point": "出手时机", "now": "脚还没蹬直就先出手了", "correct": "先蹬直右腿，身体上去了再松手"}],
 "drill": "先在地面做三遍慢动作，再上墙"}
```

- `good`、`improve` 各 1–3 条且至少各一条：点评两头都说，分得清哪个对、哪个错。要改的每一条先写现状（`now`）再写正确做法（`correct`）。
  `point` 不超过 20 字，其余不超过 60 字，`drill` 不超过 120 字（可省）。句末标点不用写，脚本统一加。
- 结构句只在 `review_lines.py` 里有一份：`r0` 开场报个数（「做得好的有一点，可以改进的有两点，我分开说」）→
  `g1…gN`「做得比较好的是<要点>：<好在哪>」→ `f1…fN`「第 N 个可以改进的，是<要点>：你现在<现状>，正确的做法是<改正>」→ `r9` 练习。
- `review.json` 是落盘的点评（每条带 `role`），不是契约；下游渲染要「现状 / 正确做法」时按 role 对回它。
- 点评只说片子里量得出来的事；每条点评的书源写在下游的段计划里，点评稿本身不带引用。

## 坑

- 引擎的权重路径都相对仓库根（`checkpoints/…`），所以合成端先切到引擎仓再导入；`--repo` 不是仓库根会在装模型前被拒绝。
- 拿 base Python 直接跑 `tts_engine.py` 会在导入引擎时失败：报错点名缺的模块，并指回 `--python`。
- 引擎日志走标准输出、原样透出来；时长这类结构化结果以 `narration_timed.json` 为准，别去日志里抠。
- 显存与耗时（2026-12-07 实测，12 GB 的卡）：开跑前桌面程序已占 3.3 GB，fp16 引擎照样跑完；装模型加两句短口播共约 170 s。
  与别的 GPU 任务并行前先看 `nvidia-smi`，显存吃紧就等。合成端一次把所有句子做完，不逐句起进程。
- 改了口播稿没重跑 `tts.py`：`timeline.py` 退出码 3 并指出是哪一句。重跑 `tts.py` 只会重新合成改过的句子。

## 与旧口径的取舍

| 旧写法 | 现在 | 原因 |
|---|---|---|
| 语速 1.0（难点讲解）与 1.15（口播技能）并存 | 只有一个默认 1.15 | 结束两套口径 |
| `narration_enriched.json`（往口播稿里加 wav、dur） | 口播稿不动；`wav/takes.json` 记合成，`narration_timed.json` 记时间 | 口播稿契约不带时长 |
| `wav` 写绝对路径 | 相对口播目录 | 项目可搬，不带个人机器路径 |
| 预览靠 ffmpeg adelay + amix 混流 | 标准库拼接并实测核对 | 少一个依赖，时长逐帧可核 |
| `CLIMBING_CRUX_SCRIPTS`、`CLIMBING_TTS_PYTHON`、`CLIMBING_INDEX_TTS_REPO`、`CLIMBING_ANJING_M4A`、`CLIMBING_TTS_SPEED` | `--python`、`--repo`、`--voice-ref` 与三个同名环境变量；语速只留命令行参数 | 跨技能不引脚本目录，变量只描述引擎位置 |
| 点评稿手写 `script.json`（结构句四份复述） | 草稿只写内容，结构句由 `review_lines.py` 生成 | 同一系列点评说法一致 |
