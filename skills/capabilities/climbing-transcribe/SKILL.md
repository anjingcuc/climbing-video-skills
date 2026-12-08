---
name: climbing-transcribe
description: 攀岩口播词级转写：把攀岩词典 DICT.md 与项目 fixes.json 注入 whisperx-subtitles，产出 transcript.json、cues.json、subtitles.srt 与 terms.json。触发：攀岩视频转写、字幕、口播对齐、词级时间戳、字幕纠错。
---

# climbing-transcribe · 转写与纠错

教练原声 → 词级账本 transcript.json、字幕条 cues.json、subtitles.srt、术语高亮 terms.json。
攀岩视频的转写只有这一个引擎：whisperx-subtitles（外部技能，不改它）；攀岩词典经 lexicon.py 注入。

## 前置

- **攀岩词典** `DICT.md`：在运行工作区根目录。`lexicon.py --dict` 指定，省略时取环境变量 `CLIMBING_WORKSPACE` 目录下的 `DICT.md`。
- **转写引擎** whisperx-subtitles：转写 venv 的 python 用 `--python` 指定（回退环境变量 `CLIMBING_PYTHON_WHISPERX`）；外部转写引擎位置用 `--engine-dir` 指定（回退 `CLIMBING_WHISPERX_SUBTITLES_DIR`，再缺省取与本技能装在一起的 whisperx-subtitles 外部引擎）。本机位置见运行工作区 AGENTS.md 的依赖表。
- **项目 fixes**（可选）`<项目>/subs/fixes.json`：本视频专属的热词与纠错，写法见 references/dict-format.md。
- **LLM 配置**（只有 `--llm auto` 要）：`--config` 指向一份含 `endpoint`、`api_key`、`model` 的 JSON；不指定时引擎找 `~/.course-llm.json`。
- 下文 `<技能目录>` 是本技能的目录，`<项目>` 是项目目录 `runs/<project-id>/`。三个脚本只用标准库，任意 Python 可跑；只有引擎要 GPU venv。

## 步骤

1. **词典 → 引擎输入**：`python <技能目录>/scripts/lexicon.py --dict DICT.md --fixes <项目>/subs/fixes.json --outdir <项目>/subs/lexicon`（没有 fixes 文件就去掉 `--fixes`）。判据：退出码 0；`subs/lexicon/glossary.txt` 是一行（顿号分隔），`corrections.json` 是 `{错写: 正写}`；stderr 只有 WARN（说的是废弃或不认识的节），没有 FAIL。
2. **转写**：`python <技能目录>/scripts/run.py <媒体> --outdir <项目>/subs --glossary <项目>/subs/lexicon/glossary.txt --corrections <项目>/subs/lexicon/corrections.json --python <转写 venv 的 python> --llm never`。口播结束后还有落地声、环境音的，加 `--speech-end <口播结束的秒数>`（引擎只拿到截到那一刻的声音，时间轴不变）。判据：退出码 0；`subs/` 下有 transcript.json、cues.json、subtitles.srt、terms.json。
3. **验收账本**：读 `subs/terms.json` 与 `subtitles.srt` 抽查。判据：每个词的 start 不早于上一个词的 end；口播覆盖整段，首尾没有大段空白；说到的术语是词典里的写法。terms.json 由 run.py 在引擎成功后自动求出（脚本是 `scripts/highlight.py`）；改了 glossary 可单独重跑它。
4. **要标点与逐词校对时**：第 2 步的命令加 `--llm auto --config <llm.json>` 重跑。判据：退出码 0；账本词带上 `punct_after`，字幕条按标点断句。转写结果有缓存（asr_raw.json），这一步不重新转写。
5. **沉淀纠错**：发现新的错听，通用的写进 DICT.md 的 `## 纠错映射`，本视频专属的写进 `subs/fixes.json`，再从第 1 步重跑。判据：这个词在 transcript.json 里已是规范写法，`text_audit.json` 的 fixes 里有这一条。改的是热词（不是纠错）时先删 `subs/asr_raw.json`：转写缓存不认提示词的变化。
6. **交给下游**：下游技能按「技能名 + 契约名」读 transcript、cues、terms（见下一节），不读引擎的其它文件。判据：三份产物均通过各自契约，路径与媒体身份属于本次项目。

## 契约

产物都在 `<项目>/subs/`。transcript 与 cues 两份契约描述的是引擎产物的形状，terms 是本技能求得的；字段含义、消费方读法、退出码与审计文件见 references/contract.md。

| 契约 | schema | 何时读 |
|---|---|---|
| transcript · 词级账本 | `contracts/transcript.schema.json` | 要按词取文本与时间（口播对齐、逐词渲染）时 |
| cues · 字幕条 | `contracts/cues.schema.json` | 要上字幕、按条取文本时（顶层是数组） |
| terms · 术语高亮 | `contracts/terms.schema.json` | HUD 要标出说到的攀岩术语时 |

同目录的 `subtitles.srt` 是引擎直接给出的交付物，与 cues.json 同源，不另立契约。

## 分支

- 要改攀岩词典、写项目 fixes.json，或拿不准热词与纠错怎么写时，读 references/dict-format.md。
- 消费账本、字幕条、术语高亮，或要看懂退出码与审计文件时，读 references/contract.md。
- 引擎守卫报首块幻觉或尾部复读环（退出码 2）：用 `-- --head-context <音频> <起点秒> [提前秒]`、`-- --tail-repair <音频> <终点秒> [窗口秒]` 重跑。`--` 之后的参数原样交给引擎，细则看 whisperx-subtitles 的 SKILL.md。

## 核对

- [ ] lexicon 退出码 0，stderr 无 FAIL；传了 fixes.json 时它的条目确实进了产物
- [ ] run.py 退出码 0；`subs/` 下 transcript.json、cues.json、subtitles.srt、terms.json 四件齐
- [ ] 账本词时间单调；首尾都有口播词，时长对得上媒体
- [ ] 抽查到的攀岩术语都是词典里的规范写法
- [ ] 新发现的错听已沉淀：通用进 DICT.md，专属进 `subs/fixes.json`

## 排错

- 退出码 1：输入或预检失败——媒体读不出、近静音被拒识、glossary / corrections / 引擎路径不对。看 stderr 第一条 FAIL。
- 退出码 2：质量闸或一致性闸未过，上面列着违例的 gid 与原因。头部幻觉用 `-- --head-context`，尾部复读环用 `-- --tail-repair`；**只有 tail_coverage 且口播早就说完了**，是口播之后的落地声、环境音被当成没转写出来的语音，加 `--speech-end` 重跑；`--llm auto` 时也可能是缺 LLM 配置。
- 退出码 3、4：LLM 认证失败、网络超时。先用 `--llm never` 出底稿，补好配置再重跑。
- 账本是乱码（满屏 I. I. I.）：交给引擎的 glossary 不是一行顿号分隔的清单。用 lexicon.py 重新生成，删 `subs/asr_raw.json` 重跑。
- 五个退出码的完整含义与处置见 references/contract.md。
