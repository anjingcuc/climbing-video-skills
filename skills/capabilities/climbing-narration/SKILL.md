---
name: climbing-narration
description: 从书源缓存检索 The Climbing Bible 原理，分层撰写口播稿，用 IndexTTS2 以固定音色合成逐 cue WAV 与真实时长，输出 narration_timed.json；也合成教练点评口播。触发：原理口播、书源提炼、逐句 TTS、讲解音频预览、点评口播。
---
# 书源口播 · 检索、撰写与合成

一个已确认技术主题 → `principle.json`、固定顺序的 `script.json`、逐句交付音频与 `narration_timed.json`；教练点评复用同一合成与时间轴路径。

## 前置

- 技术 id、当前中文显示名与确认链来自上游难点清单，本技能不重新判动作。名称、项目索引、英文名、书源与 superseded 的边界先读 `references/knowledge-schema.md` 的「技术主题的名称与来源」。
- 书源目录由 `--books-dir` 或 `CLIMBING_WORKSPACE` 下的 `climbing-books/` 给出；只提取、检索清单内且 license 有依据的书。
- 建缓存/页图要 `pymupdf`，契约校验要 `jsonschema`，合成要 ffmpeg、IndexTTS2 与可用 GPU。引擎仓、venv 和固定音色参考用显式参数或对应环境变量给出，位置见运行工作区依赖表。

## 步骤

1. **定名与检索词**：取上游已确认 id，`python scripts/retrieve.py --list-tech` 查现有检索词，必要时用 `--keyword` 补有依据的词。完成判据：当前显示名可追溯；用户更正没有被冒充成书源词条或英文同义词。
2. **准备共享缓存**：`python scripts/book_pages.py extract`。完成判据：目标书均为 `extracted` 或 `cached`，且 PDF 身份与登记一致；已有有效缓存时不重提。
3. **检索并读原文**：`python scripts/retrieve.py --tech <技术 id> [--keyword 词…] [--include 书 id…] -o <项目>/knowledge/retrieval.md`。需要核对版面时用 `book_pages.py page` 读页、用 `render` 只出所需页图。完成判据：每个候选引用都能回到书 id、PDF 页码与原文；无命中也是结果，不虚构书页。
4. **写原理草稿**：只围绕当前难点 `t_peak` 的一个核心技术主题，分开书源层、教练层与通用生物力学兜底，引文逐字短引，数字只有原文明确给出才写。所有 step、`zoom` 与 `principle` 只讲该主题及直接力学条件，不把下一动作扩成第二主题；没有同一机制内容时省略可选 cue。完成判据：每条 `note` 指明支撑的原理句；引用只支撑该主题与画面中的真实动作，不声称一般原理鉴定了动作名称；`unknown` 接触不写成离地或腾空。正反例与人工语义验收见 `references/knowledge-schema.md`。
5. **校验落盘**：`python scripts/write_principle.py <草稿.json> --out-dir <项目>/narration`。被拒绝就按原文与报错修正草稿。完成判据：退出码 0，`principle.json` 与 `script.json` 同时写出，cue 顺序为 hook → step1 → step2 → zoom → step3 → principle（不存在的可选项不占位），总数仍为 2–6 句；再按核心技术主题逐句人工复核，脚本退出 0 不代替语义验收。
6. **合成**：`python scripts/tts.py <项目>/narration/script.json --out-dir <项目>/narration`。完成判据：退出码 0，每句有交付 WAV 与实测时长；默认语速 1.15、同一参考音，文案未变的句子复用，不重合成。
7. **排时间轴**：`python scripts/timeline.py <项目>/narration/script.json --out-dir <项目>/narration`。完成判据：`narration_timed.json` 过契约，逐句 `dur` 等于 WAV 实测，布局与预览总长规则见 `references/tts.md`。
8. **可选教练点评**：写 `good/improve/drill` 草稿，运行 `python scripts/review_lines.py <草稿.json> --out-dir <项目>/narration/review_<crux_id>`。完成判据：`review.json`、逐句 WAV 与 kind=review 的时间轴齐；每条改进都有现状与正确做法，只说片子里量得出来的事。

## 契约

三份 schema 是 `contracts/principle.schema.json`、`contracts/script.schema.json`、`contracts/narration_timed.schema.json`。写草稿或消费产物前读 `references/knowledge-schema.md`，字段只以它们与该 reference 为准。

## 分支

- 登记书源、改默认检索范围、核对版权或缓存身份：读 `references/books.md`；机器读清单是 `scripts/book_catalog.json`，两处同步修改。
- 合成或消费时间轴，查合成参数、参考音、takes、布局、点评结构与排错：读 `references/tts.md`。
- 只想重听整段：播放口播目录的 `narration_preview.wav`；它只供审听，不进成片。

## 核对

- [ ] 名称来源与当前确认链一致；旧称留在 superseded，没有自创动作、英文技术名或书源归属。
- [ ] `write_principle.py` 退出码 0；引用逐字对过缓存页，`basis` 与 citations 一致，且只支撑当前主题与真实动作。
- [ ] 逐句复核 step/zoom/principle 都服务 `t_peak` 的同一核心技术主题及直接力学条件；下一动作未展开，无同主题内容的可选 cue 已省略。
- [ ] `script.json` 不含时长字段，role 唯一且顺序合规，2–6 句；最终讲解段抽帧确认口播与 `t_peak` 真实动作一致。
- [ ] `tts.py` 与 `timeline.py` 退出码 0；逐句时长为实测，时间轴过契约。
- [ ] 页文本与页图只留运行工作区，没有进入公开仓；改 schema 时同步更新契约夹具。

## 排错

- `uncatalogued` / `unregistered`：该书没有可用登记或版权依据，按 `references/books.md` 处理。
- 引文找不到：回缓存页逐字核对；跨页用 `page_to`，不改页码迁就引文。
- 时间轴指出文案过期或缺音频：先重跑 `tts.py`；运行时路径、缓存与引擎失败按 `references/tts.md` 的退出码和排错表处理。
