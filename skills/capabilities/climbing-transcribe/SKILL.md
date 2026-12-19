---
name: climbing-transcribe
description: 攀岩口播词级转写：把攀岩词典 DICT.md 与项目 fixes.json 注入 whisperx-subtitles，产出 transcript.json、cues.json、subtitles.srt 与 terms.json。触发：攀岩视频转写、字幕、口播对齐、词级时间戳、字幕纠错。
---

# climbing-transcribe · 转写、纠错与字幕拆条

教练原声 → transcript.json、cues.json、subtitles.srt、terms.json。whisperx-subtitles 是唯一 ASR/对齐引擎；本技能是字幕条 producer，剪映 writer 只消费字幕并在条内折行。

## 前置

- 运行工作区根的 `DICT.md` 管通用热词/纠错，`<项目>/subs/fixes.json` 管本视频专属项；格式与「反剪 → 反肩」这类项目更正的边界见 `references/dict-format.md`。
- 转写 venv 与外部引擎分别由 `--python`、`--engine-dir` 或对应环境变量给出；本机位置见运行工作区依赖表。ASR 引擎才要 GPU venv；recut 指定真实字体时另要 Pillow，音频静音检测用 ffmpeg。
- 只有 `--llm auto` 需要含 `endpoint/api_key/model` 的配置。

## 步骤

1. **词典 → 引擎输入**：
   `python scripts/lexicon.py --dict DICT.md [--fixes <项目>/subs/fixes.json] --outdir <项目>/subs/lexicon`
   完成判据：退出码 0，stderr 无 FAIL；`glossary.txt` 是一行顿号分隔，`corrections.json` 是扁平映射，`sections.json` 给每个热词记了分节（术语 / 专名 / 项目），传入的项目规则确已进入产物。
2. **转写与校对**：
   `python scripts/run.py <媒体> --outdir <项目>/subs --glossary <项目>/subs/lexicon/glossary.txt --corrections <项目>/subs/lexicon/corrections.json --python <转写 python> --llm never`
   需要标点/逐词 LLM 校对时改用 `--llm auto --config <llm.json>` 重跑；环境音拖尾可按 `--speech-end` 截掉。完成判据：退出码 0，transcript/cues/SRT/terms 齐，词时间单调且口播覆盖完整。
3. **producer 重拆为最终字幕**：
   `python scripts/recut.py --transcript <项目>/subs/transcript.json --cues <项目>/subs/cues.json --audio <项目内本地副本或音频> --glossary <项目>/subs/lexicon/glossary.txt --outdir <项目>/subs --font <新青年体.ttf> --max-lines 2 --max-dur 7`
   完成判据：退出码 0，同批写出 cues、SRT、terms 与 `recut_report.json`；每条至多 2 行，保留 gid 恰好一次，起止由首末词派生，terms 已按新 cue id 重算。长静音优先但非必需，其它切点如实记原因；完整参数与失败语义见 `references/recut.md`。
4. **分别验收**：机检 ledger 序列、文本、词派生时间、布局与保护原子；人工审听 ASR 语义和切点自然度。完成判据：硬合规有本次完整报告，语义结论另有人工记录；没有用「文本 100% 保真」冒充「识别准确率 100%」，也没有把长静音切点占比当召回率。
5. **沉淀纠错**：通用错听进 DICT.md，本视频专属进 fixes.json，再从第 1 步重跑。改热词先删 `subs/asr_raw.json`，因为缓存不含提示词。完成判据：规范词进入 transcript，text_audit 能回指规则；项目术语更正没有被当成书源同义证明。
6. **交给下游**：按「技能名 + 契约名」消费同版 transcript/cues/terms。完成判据：三份契约通过，草稿引用的媒体身份与 cues 版本属于本次项目；cue id 重排后没有沿用旧 terms。

## 契约

- `contracts/transcript.schema.json`：词级账本；`contracts/cues.schema.json`：字幕条；`contracts/terms.schema.json`：术语高亮（命中可带词典分节 `section`：术语 / 专名 / 项目，来自 lexicon 的 `sections.json`；合集的术语药丸只取「术语」）。
- `subtitles.srt` 与 cues 同版，不另立 schema。字段、消费方法、退出码与审计文件以 `references/contract.md` 为准。

## 分支

- 重拆、两行/时长/原子门、真实静音证据、报告指标或不可拆失败：读 `references/recut.md`。
- 维护 DICT/fixes、项目术语更正或排查词典解析：读 `references/dict-format.md`。
- 消费契约、处理转写缓存或引擎守卫：读 `references/contract.md`。

## 核对

- [ ] lexicon/run/recut 均退出码 0；四件最终产物与 report 来自同一次 recut，transcript 未改。
- [ ] 每条至多 2 行；文本、gid 顺序、词派生时间与保护原子检查全过，字体实测/估算方法已注明。
- [ ] terms 按新 cue id 重算且 glossary 无缺失 warning；SRT 与 cues 同版。
- [ ] 要出术语药丸的项目：`sections.json` 在，terms 的命中都带分节（stdout 没有「没有分节」的 WARN，recut 报告的 `terms.with_section` 等于命中数）。
- [ ] 长静音只按正词 gap + 重叠音频静音证据报告，非必需；语义/ASR 已另行人工审听。
- [ ] 新错听按通用/项目归属沉淀，用户标签、项目索引、书源与英文名没有混写。

## 排错

- 退出码 1：先查输入、媒体、glossary/corrections 与运行时路径；退出码 3/4 是 LLM 认证或网络问题。
- 转写退出码 2：按首块幻觉、尾部复读、tail_coverage 或 LLM 配置分类，完整处置见 `references/contract.md`。
- recut 不可拆退出 2：按 stderr 的 source cue/token/gid 与宽度/时长原因处理；不让 writer 增行、拆条或硬切保护原子来绕过。
