# 契约：词级账本、字幕条、术语高亮

本技能写三份契约，各一份 schema，放在 `contracts/`。下游技能按「技能名 + 契约名」引用，
字段只在这里和 schema 里定义，要改就改这一份。

| 契约名 | schema | 产物 | 谁产出 |
|---|---|---|---|
| transcript | `contracts/transcript.schema.json` | `<项目>/subs/transcript.json` | 引擎（本技能写下它的形状） |
| cues | `contracts/cues.schema.json` | `<项目>/subs/cues.json` | 引擎（同上） |
| terms | `contracts/terms.schema.json` | `<项目>/subs/terms.json` | 本技能（`scripts/highlight.py`） |

transcript 与 cues 是外部引擎 whisperx-subtitles 的产物。schema 只约束消费方依赖的字段，
引擎以后加字段不影响；引擎的产物先过这里，再交给下游。

## 目录

- 消费方怎么读
- 退出码
- 参数与环境变量
- 审计文件
- 旧格式对照

## 消费方怎么读

### transcript：词级账本

- 读 `words`，每个词有 `gid`、`text`、`start`、`end`。时间是秒、三位小数。
- **只上屏没被删的词**：`dropped` 为 true 的词留在账本里作记录，不显示。删掉的原因在 `reason`
  （`filler_a`、`filler_b` 是语气词，`pref_c` 是偏好删词，`corrections_phrase` 是短语并入后的尾词）。
- 断句看 `punct_after`：词尾标点挂在这个词上，没有标点时该键不出现。
- `masked` 为 true 的词显示 `mask_text`（空串表示不显示），不显示原词。
- `fallback` 为 true 的词，时间来自段级时间戳插值，精度低一档，别拿它做严格的口播对齐。
- 每个词的 `start` 不早于上一个词的 `end`；相邻词首尾相接（上一个的 end 等于下一个的 start）是常态。
  账本按 `gid` 递增排列，`gid` 从 0 起。`audio` 是引擎记下的媒体绝对路径，别写进交付物。

### cues：字幕条

- **顶层是数组**，每条是一条字幕：`id`（从 1 起）、`start`、`end`、`text`、`words`、`reason`。本技能是 producer；剪映 writer 只消费并重排条内视觉行，不改变这些条。
- 每条 `words` 是 transcript 保留词的连续片段。把所有 cue 的 `words[].gid` 按顺序摊平，必须与 transcript 的 kept gid 序列逐项相等：丢词、重复、乱序或跳过保留词都不是合规拆条。
- 只要整条文本，读 `text`。要逐词渲染（卡拉OK），读 `words`：每个词的 `text` 接 `punct_after`，依序拼起来恰好等于 `text`；writer 后来在草稿里加布局 `\n`，不得回写成另一份 cue 文本。
- 时间一律从账本词派生：`end` 等于末词的 `end`；`start` 等于首词的 `start`，除非有 `preroll`——首词不到 1 秒时从 0 秒起显，`preroll` 记提前量，此时 `start` 为 0。
- `reason` 是本条起点的切点原因：`start`、`cut_punct`（标点）、`cut_pause`（停顿）、`cut_long_silence`（长静音）、`cut_deleted`（删词处）、`cut_overflow`（超限强切）。长静音是优先而非必需；非静音降级必须留在原因与报告里。
- 真实静音候选必须有词级对齐边界落入对应间隙，并同时通过词组/保护原子与切后布局检查；VAD 检出间隙本身不是有效切点。recut 的两行约束、失败报告与指标口径见 `references/recut.md`。
- `subtitles.srt` 必须与本次 cues 同版生成，给人工核对和直接交付用，没有 schema。recut 改变 cue id 后必须重跑 highlight 生成 terms.json，旧高亮不得沿用。

### terms：术语高亮

- `terms` 是命中清单，按账本词序。每条：`term`（词典里的写法）、`gid` 与 `gid_end`（命中所在的第一个和最后一个
  账本词的序号）、`start`、`end`（这几个词合起来的起止时间）、`cue`（首词所在字幕条的 id；不在任何字幕条里时为 null）。
- HUD 按条取词：先按 `cue` 分组，再用 `start`、`end` 定时。一个词命中几处就有几条，时间相同。
- 匹配规则：只看没被删的词，被删的词不打断相邻。先看相邻的词拼起来是否恰好是一个热词——分词常把「交叉脚」
  切成「交叉｜脚」——这时记一条跨词的命中，`gid_end` 大于 `gid`；最多拼四个词，取最长的。
  否则看单个词：词里含有热词就算命中（不分大小写、全半角），重叠时取最长的。只拼整词：「地站｜起来」里
  藏着「站起来」，但「站」不在词首，不记。
- `n_glossary` 是参与匹配的热词数，`n_kept` 是没被删的词数。命中为零而 `n_glossary` 也为零，说明 glossary 是空的。
- `section`（可选）：这个热词来自词典的哪一节——`术语`（DICT.md 的口播高频术语）、`专名`（线路 / 人名）或 `项目`
  （项目 fixes.json 的热词，词典管不到它属于哪一节）。`lexicon.py` 把分节表写在 glossary.txt 旁边的 `sections.json`，
  `highlight.py` 与 `recut.py` 按它标注；glossary 旁边没有这份表的旧项目没有这个键，消费方按「不分节」处理。
  合集的术语药丸只取 `术语`，线路名与人名不出药丸；项目词要出药丸，先把这个词沉淀进 DICT.md 的口播高频术语再重转。

### 自己校验

消费方的测试用契约夹具：一份合规样例过、一份反例拒，校验用生产者的 schema，按仓库内相对路径引用：

```
skills/capabilities/climbing-transcribe/contracts/<契约名>.schema.json
```

本技能自己的合规与反例样例在 `tests/fixtures/<契约名>.valid.json`、`<契约名>.invalid.json`。
消费方不跑本技能的脚本，也就不需要引擎和 GPU。

## 退出码

`run.py` 沿用引擎的五个退出码，原样返回：

| 码 | 含义 | 处置 |
|---|---|---|
| 0 | 成功 | `subs/` 下四件齐：transcript.json、cues.json、subtitles.srt、terms.json |
| 1 | 输入或预检失败 | 媒体读不出、近静音被拒识；本脚本自己发现的路径问题（媒体、glossary、corrections、引擎 python 与入口不存在）也是 1 |
| 2 | 质量闸或一致性闸未过；LLM 配置缺失 | 违例的 gid 与原因打印在上面。首块幻觉用 `-- --head-context`，尾部复读环用 `-- --tail-repair`；只有 tail_coverage 且口播早已说完，是尾部的落地声、环境音被算成了没转写出来的语音，加 `--speech-end`；`--llm auto` 缺配置就补上，或先用 `--llm never` |
| 3 | LLM 认证失败 | api_key 无效或过期；`--llm never` 不需要配置 |
| 4 | 网络或超时 | 恢复后重跑，转写有缓存，不会重算 |

- 退出码不是 0 时没有这次的 terms.json；上一次成功留下的那份，run.py 在调引擎前先删掉。
- 引擎不清旧产物。转写层守卫失败（退出码 2）时这次并不写账本，`subs/` 里如果有 transcript.json，那是上一次留下的；
  一致性闸失败时账本已写出，但字幕条不可信。失败之后别拿 `subs/` 里的文件当这次的产物。
- `lexicon.py` 与 `highlight.py`：0 成功，1 输入读不出或格式不对，2 是命令行用法错。
- 「LLM 配置缺失」是 2，「认证失败」是 3，两者可区分：前者是没找到配置文件或缺字段，后者是配置在、key 不对。

## 参数与环境变量

| 给谁 | 参数 | 回退环境变量 | 缺省 |
|---|---|---|---|
| lexicon.py | `--dict` | `CLIMBING_WORKSPACE` 下的 `DICT.md` | 无则报错 |
| run.py | `--python`（转写 venv） | `CLIMBING_PYTHON_WHISPERX` | 无则报错 |
| run.py | `--engine-dir`（外部转写引擎位置） | `CLIMBING_WHISPERX_SUBTITLES_DIR` | 与本技能装在一起的 whisperx-subtitles 外部引擎 |
| run.py | `--llm`、`--config` | 无 | `--llm never` |
| run.py | `--speech-end`（口播结束的秒数） | 无 | 不截，整段交给引擎 |
| run.py | `--` 之后的参数 | 无 | 原样接在引擎命令末尾；同名时以它为准 |

`--speech-end` 只截尾巴不动起点：run.py 用 ffmpeg 把媒体的声音截到这一刻（单声道 16k）写成 `subs/narration_cut.wav`，
记下源片与截点（`narration_cut.json`），交给引擎的就是它，账本的时间轴与源片一致，`audio` 与 `duration` 记的是截断后的文件。
源片与截点没变时沿用上一次的截断文件，转写缓存才不失效。
`--llm never` 不调用 LLM，账本没有标点，字幕条只按停顿、静音和删词的位置切；要标点和逐词校对用 `--llm auto --config <llm.json>`。
LLM 配置是含 `endpoint`、`api_key`、`model` 的 JSON，键名是 `endpoint` 不是 `base_url`。

## 审计文件

引擎在 `subs/` 下另写几份，排错时看，不是契约：

- `asr_raw.json`：转写原始缓存，键只有音频的修改时间与大小，不含 glossary。同一媒体重跑不重新转写；
  改了纠错只重算后面的层，改了热词要删掉它才会按新提示词重新转写。
- `text_audit.json`：确定性文本层做了什么——`fixes` 里每条修字记着词的 gid、用的规则、改前改后；`unsure` 是文稿对齐时不敢定的。
- `polish_audit.json`：LLM 校对的分组、门禁拦截与回写明细。`--llm never` 时没有。
- `cue_quality.json`：切点原因分布、低于阅读地板的条数。`quiet_cut_ratio` 之类软统计只描述词间 gap 命中，不等于真实长静音准确率；后者必须另报有效切点的分子、分母与证据类型。
- recut 的逐条布局、文本、原子与不可拆报告：文件名、命令与严格/降级语义见 `references/recut.md`。这些审计不能证明 ASR 语义正确率。

## 旧格式对照

旧技能的 `words.json` 是 `segments[].words[{word,start,end}]`，标点嵌在 `word` 里；现在的账本是扁平的 `words[]`，
标点在 `punct_after`。旧的 `caption_fix.py`、`caption_llm.py` 与内置的 `TERM_FIX` 已退役：纠错全部走攀岩词典，
由 lexicon.py 注入引擎。
