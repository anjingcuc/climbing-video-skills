---
name: climbing-narration
description: 从书源缓存检索 The Climbing Bible 原理，分层撰写口播稿，用 IndexTTS2 以固定音色合成逐 cue WAV 与真实时长，输出 narration_timed.json；也合成教练点评口播。触发：原理口播、书源提炼、逐句 TTS、讲解音频预览、点评口播。
---
# 书源口播 · 检索、撰写与合成

一个技术主题 → 可回溯到书页的 `principle.json`、固定顺序口播稿 `script.json`、逐句交付音频与口播时间轴 `narration_timed.json`；同一套合成也出教练点评口播。

## 前置

- 技术主题来自上游已确认的难点：技术 id 与检索词都从那里来，本技能不重新判动作。
- 书源目录：`--books-dir` 显式给，回退环境变量 `CLIMBING_WORKSPACE`（书源目录 = 工作区下 `climbing-books/`）。
- Python：建缓存与出页图要 `pymupdf`，落盘校验要 `jsonschema`，检索只用标准库，合成要 PATH 里有 ffmpeg；缺模块时脚本会报出模块名。
- 脚本都在本技能 `scripts/` 下：书源三个（`book_pages.py`、`retrieve.py`、`write_principle.py`）共用 `book_cache.py`；合成三个（`tts.py`、`timeline.py`、`review_lines.py`）共用 `narration_common.py`；`tts_engine.py` 只由 `tts.py` 放进 IndexTTS2 的 venv 里跑，不单独调用。
- 合成要 IndexTTS2：引擎仓、venv、音色参考的位置见运行工作区的依赖表，用 `--repo`、`--python`、`--voice-ref` 传给脚本，或先设环境变量 `CLIMBING_INDEXTTS_REPO`、`CLIMBING_PYTHON_TTS`、`CLIMBING_VOICE_REF`。
- 合成吃 GPU：开跑前看一眼显存，别的 GPU 任务在跑就等它结束。

## 步骤

1. 定检索词：取上游的技术 id，`python scripts/retrieve.py --list-tech` 看词表；两卷是英文书，词表不够用时 `--keyword` 补英文同义词。完成判据：至少给了一个 `--tech` 或 `--keyword`。
2. 建共享缓存（每个工作区只做一次）：`python scripts/book_pages.py extract`。完成判据：默认两卷都报 `extracted` 或 `cached`；已缓存时重跑一秒左右、不动文件。
3. 检索：`python scripts/retrieve.py --tech <技术 id> [--keyword 词…] [--include 书 id…] -o <项目>/knowledge/retrieval.md`。完成判据：默认两卷都搜过，每段命中带书 id、页码范围、章节与原文；没有命中也是结果，走通用生物力学兜底。
4. 读命中段，挑出要引用的页。要看图（图解动作、版面上的箭头）时按需出页图：`python scripts/book_pages.py render --book <书 id> --pages <页码> --out <项目>/knowledge/pages`；核对某一页的原文用 `python scripts/book_pages.py page --book <书 id> --pages <页码>`。完成判据：只出了真正要看的那几页。
5. 写原理草稿（一个 JSON 对象，放在项目的 `work/`）：书源层、教练层、兜底分开写，规则见下面的「写作纪律」。完成判据：每条引用的书 id 与页码取自命中段，引文逐字照录。
6. 校验并落盘：`python scripts/write_principle.py <草稿.json> --out-dir <项目>/narration`。完成判据：退出码 0，`principle.json` 与 `script.json` 都已写出，cue 顺序是 hook → step1 → step2 → zoom → step3 → principle。
7. 被拒绝就按报错改草稿再跑第 6 步。引文找不到时用 `page` 翻到那一页核对：改引文去迁就原文，不改页码去迁就引文。完成判据：第 6 步重跑退出 0，引用与原文页码逐项一致。
8. 合成：`python scripts/tts.py <项目>/narration/script.json --out-dir <项目>/narration`。完成判据：退出码 0，`wav/` 下每句都有 `cue_<role>.wav` 与实测时长；文案没改的句子重跑只复用，不碰引擎。
9. 排时间轴：`python scripts/timeline.py <项目>/narration/script.json --out-dir <项目>/narration`。完成判据：`narration_timed.json` 过契约，每句 `dur` 等于 WAV 实测，预览总长等于最后一句的 `end`。
10. 要教练点评口播时：写点评草稿（做得好的、可改进的现状与正确做法、练习），`python scripts/review_lines.py <草稿.json> --out-dir <项目>/narration/review_<crux_id>`。完成判据：`review.json`、逐句 WAV 与 kind 为 review 的 `narration_timed.json` 都已写出。

## 写作纪律

- 书源层（`citations`）：引文逐字照录、要短；`note` 写明它支撑原理里的哪一句。页码是 PDF 页码，与检索结果同一口径。
- 教练层（`coach`）：以通用生物力学与书源原理为依据的演绎，不冒充书源；与书源冲突时以书源为准并回查原文。
- 角度、百分比、力量或研究结论，只有原文明确给出才写；没有证据就不写数字，不以「教练经验」包装数字。
- 两卷都没有覆盖：`basis` 写 `general_biomechanics`，`citations` 留空，不虚构书页。
- 术语与攀岩词典、字幕高亮词表保持一致；证据为 `unknown` 的接触不讲成「离地/腾空」。
- `citation`（来源串）不手写，由脚本按引用生成；`zoom` 只在明确要特写时才写。

## 合成纪律

- 语速只有一个默认 1.15，音色只有一枚参考音（从固定的音色参考截一次、之后复用）；用户不提就不改，也不逐句换参考。
- 同一句不重复合成：改了文案才重合成那一句，只改语速只是把原始录音重新拉伸。
- 点评只说片子里量得出来的事：每条要改的都先说现状、再说正确做法，做对的也要说清对在哪。
- 改了口播稿就先重跑第 8 步再排时间轴；时间轴不认没重新合成的文案。

## 契约

- `contracts/principle.schema.json`（契约名 `principle`，产物 `narration/principle.json`）、`contracts/script.schema.json`（契约名 `script`，产物 `narration/script.json`）、`contracts/narration_timed.schema.json`（契约名 `narration_timed`，产物 `narration/narration_timed.json`）。写草稿前、消费方核对字段时读 `references/knowledge-schema.md`。
- 书源清单与版权：登记一本书、改默认范围、查一本书能不能引、看缓存长什么样时读 `references/books.md`；机器读的同一份是 `scripts/book_catalog.json`。
- 合成记录、时间轴的布局、运行时参数、点评草稿的字段与踩过的坑，要合成或要消费时间轴时读 `references/tts.md`。

## 分支

- 要引默认两卷之外的书：先在 `references/books.md` 查它的 license。公版书与伤病管理用 `--include` 加；`unregistered` 的书会被拒绝，先补登记。
- 换了书的版本或提取算法变了：`python scripts/book_pages.py extract --force` 重建缓存；页图与缓存对不上时脚本会拒绝出图。
- 只想重听整段：听口播目录下的 `narration_preview.wav`，它只用于审听，不进成片。

## 核对

- [ ] `write_principle.py` 退出码 0：每条引用都对照缓存页核过原文
- [ ] `basis` 与引用一致：`book` 至少一条引用，`general_biomechanics` 没有书页
- [ ] `script.json` 没有任何时长字段，role 唯一，顺序固定
- [ ] `tts.py` 退出码 0：每句的交付音频都在，时长是实测的
- [ ] `narration_timed.json` 过契约：`dur` 与 WAV 实测一致，首句 0.30 s 起、句间 0.45 s，预览总长等于最后一句的 `end`
- [ ] 点评口播：做得好的与可改进的都至少一条，每条可改进的都有现状与正确做法
- [ ] 页文本与页图只留在运行工作区，没有进公开仓
- [ ] 下游要字段时读契约，不复述；改 schema 的同一刻更新 `tests/fixtures/`

## 排错

- `extract` 报 `uncatalogued` 或 `unregistered`：这份 PDF 不在书源清单里或没有登记，见 `references/books.md`。
- 退出码 2 是参数、草稿或登记的问题；退出码 3 是缓存没建或要的书不在缓存里，先跑 `book_pages.py extract`。
- 引文报「找不到」：多半是改写过或跨了页；跨页加 `page_to`，改写过就回到原文。
- 排时间轴时退出码 3 并点名某一句：口播稿改过没重新合成，或缺交付音频——重跑 `tts.py`。
- 报找不到 venv、引擎仓或音色参考：按报错点名的参数或环境变量补上；引擎子进程失败时，原因在它透出来的日志里。
