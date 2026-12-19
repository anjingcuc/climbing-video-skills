# 字幕重拆（recut）· producer 的两行与证据门

何时读：字幕条过长、超过两行、切点要按标点/词组/真实静音重做，或解释 recut 报告时。词级字段见 `references/contract.md`；草稿的两行与保护原子复核见 `climbing-jianying-draft/references/draft-gates.md`。

## 边界

`recut.py` 是字幕条 producer：不重跑 ASR、不改 transcript，只用审核显示文本与既有词级时间重划 cues。writer 是下游消费者，只在每条 cue 内折行，不能代替这一步。

- `--cues` 提供旧 cues，其 `text` 是经审核的显示文本；省略时由 transcript 的保留词逐词重建。审核改字只落到新 cues，不回写账本。
- 每个保留 gid 在输出中恰好出现一次且顺序不变。cue.start/end 分别等于首词 start、末词 end；文本仍满足逐词 `text + punct_after` 重建。
- `--max-lines` 只接受 1 或 2，默认 2，是不可突破的上限。recut 为切分可行性计算条内 `lines`，不是用更多行规避拆条；writer 后续仍在同一 cue 内做草稿折行。

## 命令

```powershell
python scripts/recut.py `
  --transcript <项目>/subs/transcript.json `
  --cues <项目>/subs/cues.json `
  --audio <项目内本地副本或音频> `
  --glossary <项目>/subs/lexicon/glossary.txt `
  --outdir <项目>/subs `
  --font <新青年体.ttf> --font-px 108 --content-width-px 920 `
  --max-lines 2 --max-dur 7 --min-dur 1
```

常用参数：

| 参数 | 缺省与含义 |
|---|---|
| `--cues` | 可省；提供时其审核文本优先，字符仍锚定 transcript gid |
| `--audio` | 可省；提供后由 ffmpeg `silencedetect` 给真实静音证据。省略或 ffmpeg 不可用时只禁用长静音标记，不伪造命中 |
| `--glossary` | 可省但交付应显式给出；用于同次重算 terms。找不到词表会留下 warning 且命中为 0，不能当成正常高亮验收 |
| `--font` | 回退 `CLIMBING_SUBTITLE_FONT`；指定后用 Pillow `ImageFont.getlength` 实测。缺省是确定性保守字宽估算，不冒充 TTF 实测 |
| `--font-px` / `--content-width-px` | 108 / 920，与草稿字幕共享测量口径 |
| `--max-dur` / `--min-dur` | 7 s 硬上限 / 1 s 阅读地板。地板只在合并且仍过全部硬门时生效 |
| `--pause` | 0.30 s；只有正词间 gap 达到阈值才记 `cut_pause` |
| `--long-silence` / `--silence-db` | 0.80 s / −40 dB；长静音还须同时满足下述音频证据 |

## 切点与优先级

1. 以 gid 为最小词级所有权。中文保护原子由现有 `jieba.lcut` 分词、glossary 多字术语与 `[左右][手脚]` 领域复合词共同识别；URL、邮箱、连续英文、数字/难度（如 `10c`、`5.10c`）与小数等 ASCII 原子同样保护。任一原子跨 gid 时先合成不可分单元。
2. 词间 gap 是 `next.start − previous.end`。`gap=0` 永远不能记停顿或长静音；保护原子内部也不是合法 cue 边界。
3. `cut_long_silence` 要求正词间 gap 达到声明阈值，并有与之重叠、同样达到阈值的 ffmpeg 静音区间。音频里检出静音但词级对齐不支持切点，不能算有效切点。
4. 可行边界按**长静音 → 标点 → 普通停顿 → 词组边界 → 其它超限边界**排序。后两类没有静音时会如实记 `cut_overflow`，这就是非静音降级，不能包装成长静音命中。
5. recut 的 reason 只取 `start/cut_punct/cut_pause/cut_long_silence/cut_overflow`；旧引擎的 `cut_deleted` 不在重拆中复用，因为 dropped 词已从 kept 序列排除。
6. 长静音是优先策略而非成功必要条件。没有音频、没有静音或可行切点是标点/词组时，只要其它硬门全过，仍可成功；其比率会反映真实原因分布。

中文词组、glossary 术语、领域复合词与 ASCII 原子都既不能跨 cue，也不能跨条内视觉行。一个原子或原子单元自身超宽/超长时，原子失败并拒绝整批提交，不按字硬切，也不靠拆坏文本求通过。

## 失败与原子写出

- 没有同时满足时长、两行、宽度与原子约束的分段时退出 2。stderr 指明能定位的 source cue、token、gid 范围、实测宽度或不可拆原因。
- 输入读取/路径等一般失败退出 1；成功为 0。参数与内部完整性错误按脚本实际退出码处理，不把任何非零当 PASS。
- 四件产物作为一个批次提交：先完成全部检查，再替换目标。不可拆或任一完整性门失败时，不留下半套新 cues/SRT/terms/report；旧产物也不得冒充本次结果。
- 失败时没有本次成功的 `recut_report.json` 可供宣称合规。保留 stderr 与外部失败记录，修正输入或回人工决定后重跑。

## 产物与报告口径

输出目录包含：

| 产物 | 内容 |
|---|---|
| `cues.json` | 新字幕条，附 `lines`、`line_count`、`line_widths_px` 等布局结果；`text` 本身不靠换行拆句 |
| `subtitles.srt` | 与本次 cues 同版的交付文本 |
| `terms.json` | 复用 `highlight.find_hits` 按新 cue id 重算，不沿用旧高亮；glossary 旁边有 lexicon 的 `sections.json` 时命中带分节 `section`（术语 / 专名 / 项目） |
| `recut_report.json` | 输入哈希（transcript、旧 cues、glossary，以及分节表 `sections.json`——没有时为 null）、参数、字体、源/新 cue 映射、逐 cue 证据与各项检查 |

报告要分四组读：

| 组别 | 字段与正确解释 |
|---|---|
| 硬合规 | `checks.layout`、`protected_tokens`、`text_integrity`、`gid_integrity`、`word_derived_timing`。成功产物的 `passed=true`、`pass_rate=1.0` 才支持对应 100% 合规；仍要保留字体/估算方法与覆盖数 |
| 切点证据 | 逐 cue 的 `reason`、`boundary_kind`、`silence_evidence`、`source_excerpts`；`alignment.changes` 与 `repairs.duplicate_gids` 解释审核文本和旧重复 gid 的处理 |
| 长静音观察 | `silence_quality.cut_long_silence / cut_boundaries` 与 `long_silence_cut_rate`。这是**输出切点中长静音切点的真实占比**，不是全部长静音召回率，也不是语义准确率；无切点时比率为 null |
| 未自动证明 | `semantic_quality.status=not_automatically_verified`、`pass_rate=null`。文本保真不代表 ASR/语义正确，语义切分与识别质量必须人工审听复核 |

`checks.protected_tokens` 另记 `segmenter`、实际 `jieba_version` 与 `chinese_word_count`；逐 token 的 `kind` 标明 `cn/glossary/phrase/ascii` 来源或组合，并保留 `gids/cue/line/intact`。因此中文原子的 100% 合规必须有这些中文覆盖证据，不能只检查 URL、英文或数字；版本以本次报告为准，不把当前 0.42.1 写成永久协议常量。

`reading_floor` 只描述阅读地板合并与仍未达到地板的 cue，不覆盖硬门。成功报告的 `unsplittable` 应为空；不能把失败旧报告或另一次运行拼进本次统计。

## 下游验收

1. 核对本次 transcript/cues/glossary 输入哈希与报告一致，四件产物来自同一次成功批次。
2. 抽查新 cues 与 SRT 的文本、id、起止和条内行；确认 terms 已按新 id 重算且没有缺 glossary warning。`terms.with_section` 是带分节的命中数：要给合集出术语药丸的项目，它应等于命中数（有命中没分节说明 glossary 旁边缺 `sections.json` 或它旧了，回 lexicon 重出）。
3. 重新装配草稿，并运行带 `--plan` 的 `audit_draft.py`。producer 的 100% 布局/文本/保护原子合规与 draft audit 是两道检查，不相互替代。
4. 人工审听语义、检查切点是否自然；长静音比率、非静音 `cut_overflow` 与人工结论分别记录，不合并成虚构的「识别准确率 100%」。
