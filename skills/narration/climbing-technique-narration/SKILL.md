---
name: climbing-technique-narration
description: 攀岩 crux 原理与专业口播产线：消费第一技能已确认的 crux_manifest + analysis_route/route 证据，检索合法 climbing-books，分层撰写书源/coach principle，生成固定顺序口播稿，以固定 anjing.m4a 参考音通过 IndexTTS2 合成逐 cue WAV/真实 dur，并输出独立完整讲解预览与确定性时间轴；也能为「教练点评段」合成逐条点评口播。Use when 用户要「攀岩原理口播」「crux 书源提炼」「逐句 TTS 旁白」「讲解音频预览/时间轴」「教练点评口播」。不负责视频分析或动画渲染；后续交给 climbing-scene-3d-animation（三维版）或 climbing-pose-overlay-explainer（真实影像版、教练点评片），草稿组装交给导演技能。
---

# 攀岩技术原理与口播

把已确认难点变成可审听、可交接的完整口播资产。LLM 只负责原理提炼和文案写作；cue 顺序、完整性校验、时间轴和音频拼接全部由确定性脚本完成。

## 输入与边界

启动前接收第一技能 `climbing-video-analysis-director` 已确认的 `crux_manifest.json`、`crux_instances/<crux_id>.json`、`analysis_route.json`、`route.json`。只处理 manifest 中 `confirmation.status=confirmed` 的 `selected` 难点，用证据约束技术名称和教学表述。实例的 `crux_id` 决定 `narration/<crux_id>/`；`tech` 只决定可复用的 `knowledge/principles/<tech>.json`。

本技能产出 principle、script、逐 cue WAV、真实 dur、独立音频预览和时间轴；不重新分析视频，不生成 3D 动画，不组装剪映草稿。字段定义见 [references/NARRATION-CONTRACT.md](references/NARRATION-CONTRACT.md)；撰写 principle 前必须读 [references/KNOWLEDGE.md](references/KNOWLEDGE.md)。

## 工作流

### 1. 检索合法书源并写 principle

书库路径由项目提供。调用共享书页提取器：

```powershell
$SK="C:\Users\anjing\.agents\skills\climbing-technique-narration\scripts"
python $SK/run.py book-pages <project>/climbing-books `
  --tech side_on -o <project>/knowledge/raw_extracts.md
```

阅读命中原文，把书源原理写入 `source/principle`，把教练口令、常见错误和练习写入独立 `coach`。合法书籍查不到时写 `source.book="通用生物力学"` 且省略 page，不虚构引用。按契约写 `<project>/knowledge/principles/<tech>.json`。

引用要分清三种东西（dyno_2400 踩过）：书里的**原理句**（逐字抄进 `quotes`，标 PDF 页码和印刷页）；
书里只是**类别名**的（训练大纲里的「动态、跳跃、重心转移」是技术类别，不是原理）只能写成「该书把 X 列为要学习的技术」，不能当原理引用；
**教练在片里说的话**（「摆的有点大」）标成「教练同期原话」，不要冒充书里的结论。
`evidence` 里记下口播依据的关节数据（哪条腿先伸直、伸展比、离墙时刻、腾空时长）——口播里的发力归因从这里来，不凭印象。

### 2. 生成无估算时间的 script

```powershell
python $SK/run.py narration-script <project>/knowledge/principles/<tech>.json `
  -o <project>/narration/<crux_id>/narration.json
```

固定顺序是 `hook → step1 → step2 → zoom（coach.cue，可选）→ step3 → principle`。脚本验证非空文本、唯一 role 和最多三步，保留 step 的 `focus/zoom/focus_at`，绝不写 `start/end/dur` 或字数估时。

动作有两段发力时（右腿先蹬直、左腿再站直），把第二段放进 `zoom` 这句口令，一句一段，下游的口播锚点才对得上各自的那一下。
每句说的是源片里一个固定的瞬间，两句锚点之间的源片长度是定值：句子越长只能放得越慢。锚点之间只有零点几秒源片时，句子控制在 3 秒上下，否则慢放会被压到下限、画面定格。

### 3. 用 IndexTTS2 合成全部 cue

```powershell
python $SK/run.py tts <project>/narration/<crux_id>/narration.json `
  --repo <项目提供的 index-tts repo> --out-dir <project>/narration/<crux_id>/narr --device cuda
```

适配器固定使用 IndexTTS venv `D:\workspace\AI-video-cut\.venv-tts\Scripts\python.exe` 调共享 `gen_narration.py`，不要求外层 shell 激活该环境。repo 路径由项目通过 `--repo` 或 `CLIMBING_INDEX_TTS_REPO` 提供，repo 内须含 `checkpoints/`。

首次从固定 `D:\workspace\anjing.m4a` 生成 `narr/ref.wav`；之后复用同一 ref，保持全系列音色和参数一致。不要每条 cue 换参考音。

**语速（用户 2026-11-25：口播速度加快一些）**：默认 `--speed 1.15`（或 `CLIMBING_TTS_SPEED`）。IndexTTS2 没有原生语速控制，
共享引擎把每条合成得到的 `cue_<role>.raw.wav` 用 ffmpeg rubberband 做保持音高/共振峰的变速，并裁掉首尾静音（各留 40 ms），
交付的 `cue_<role>.wav` 才是计时的那一条；`pace.json` 记录本次速度与滤镜，换速度只重新拉伸同一条原始录音，音色不变。
改了某句文案时该句自动重新合成（按文本哈希），其余句复用。`--keep-silence` 保留首尾静音。
提示：起步这类 0.7 s 的动作如果拆成三条短口播，慢放会被压到 0.07× 以下；把口令并进一步，比一味放慢画面更有效。

TTS 结束后逐条检查：script 与 enriched 的条数、顺序、role、text 完全一致；每条 WAV 存在且 `dur>0`。`dur` 只能来自实际 WAV 测量。

principle JSON 与下游引擎的硬约束（dyno_2400 案例踩过）：`steps[*]` 每条都要有 `zoom`（三维分支的 focus shot 倍率）；
`coach.cue` 只在口播稿里真的有一句「口令」（role=`zoom`）时才填，否则填 `null` 并把原话写进 `cue_note`——
填了口令而口播没有对应句，共享引擎生成 `zoom` cue 时会因为没有这条音频直接报错。

### 4. 生成独立完整音频预览

```powershell
python $SK/run.py audio-preview <project>/narration/<crux_id>/narr/narration_enriched.json
```

默认在 enriched 同目录写 `narration_timed.json` 与 `narration_preview.wav`。首句 lead 为 0.30s，句间 gap 为 0.45s，按 manifest 顺序无重叠排布。缺任一句文本/role/WAV/真实 dur 都整体失败，不能漏句后静默交付。完成时实测预览 WAV 时长，应等于最后一个 `end`（允许一个短采样/编码容差）。

### 5. 教练点评口播（用户要「讲解之后加一段点评和纠错」时）

点评稿不走 `narration-script` 的固定顺序：直接写 `<project>/narration/review_<crux_id>/script.json`，角色自定
（`r0` 开场、`p1…pN` 每条点评、`r9` 练习），同样跑 `tts`（复用同一个 `ref.wav`，输出到 `narr/review_<crux_id>/narr/`）和 `audio-preview`。

口播结构（用户 2026-11-26：不能只说「三点」，要分得清哪个对哪个错）：

- 开场：做得好的有一点，可以改进的有两点，我分开说；
- 做得比较好的是……（说清对在哪）；
- 第一个可以改进的，是……：你现在……（现状），正确的做法是……；
- 第二个可以改进的，是……：你现在……，正确的做法是……；
- 练习：……

点评只说片子里量得出来的事（膝角、伸展比、离墙时刻、腾空时长、摆幅），由画面推出来的教练判断不要写成测量结论；
每条点评的书源写进下游 beats 的 `source`（见姿态叠加技能 4b），口播稿本身不带引用。

## 共享适配器与环境覆盖

共享实现只读复用 `C:\Users\anjing\.agents\skills\climbing-crux-explainer-jianying\scripts`，本技能不复制其书页提取或 TTS 实现。缺脚本、Python、repo、固定参考音或 ffmpeg 时会指出缺失路径和对应覆盖变量。

| 环境变量 | 用途/默认值 |
|---|---|
| `CLIMBING_CRUX_SCRIPTS` | 覆盖共享 crux-explainer scripts 目录 |
| `CLIMBING_BOOK_PYTHON` | 书页提取解释器；默认当前 Python（需 pypdf） |
| `CLIMBING_TTS_PYTHON` | 覆盖 IndexTTS venv Python |
| `CLIMBING_INDEX_TTS_REPO` | 项目 IndexTTS repo；也可传 `--repo` |
| `CLIMBING_ANJING_M4A` | 覆盖固定 anjing.m4a 的安装位置；已有 ref.wav 始终优先复用 |
| `CLIMBING_FFMPEG` | 覆盖 ffmpeg 可执行文件 |
| `CLIMBING_TTS_SPEED` | 口播语速（保持音高的变速），默认 1.15；也可传 `--speed` |

`book-pages --keyword/--tech` 可重复出现（旧版只有最后一个生效）。

## 与第三技能交接

把 `narration_enriched.json` 交给 `climbing-scene-3d-animation`（三维版），把 `narration_timed.json` 交给 `climbing-pose-overlay-explainer`（真实影像版、教练点评片）；
独立 timed/preview 用于审听和核对，不代替动画音轨。第三技能可以按动画窗口重排 `start/end`，但必须复用相同 `role/text/wav/dur` 及镜头元数据，不得重新估时、改词、换音或漏句。
两条分支共用同一组 cue WAV：真实影像版用 `timed` 的确定性排布（0.30 s 起始、0.45 s 句间）做口播锚点，三维版经 `--flow-beats` 读同一张表，同一句话说同一一下。

第三技能最终混流仍须做逐 cue 门禁：期望/实际 role 集合一致，文本逐字一致，全部 WAV 存在且 dur 为正，cue 不重叠并落在成片内，最终媒体确有音轨。任何部分音频预览都不得进入 final/草稿。

## 验证

```powershell
python -m pytest <skill>/tests -q
```

测试使用临时小 PCM WAV 验证真实预览时长和缺文件门禁，不加载或运行 IndexTTS 模型。
