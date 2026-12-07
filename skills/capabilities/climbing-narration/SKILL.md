---
name: climbing-narration
description: 从共享书源缓存检索 The Climbing Bible 两卷的原理，写出可回溯到书页的 principle.json 与固定顺序口播稿 script.json。触发：原理口播、书源提炼、书页检索、口播稿撰写、技术的原理依据。语音合成、视频分析与渲染不在此。
---
# 书源口播 · 书源检索与原理

一个技术主题 → 可回溯到书页的 `principle.json` 与固定顺序口播稿 `script.json`。
本页是上半张票，只做到「写出来」；合成语音与时间轴由下半张票加进本技能。

## 前置

- 技术主题来自上游已确认的难点：技术 id 与检索词都从那里来，本技能不重新判动作。
- 书源目录：`--books-dir` 显式给，回退环境变量 `CLIMBING_WORKSPACE`（书源目录 = 工作区下 `climbing-books/`）。
- Python：建缓存与出页图要 `pymupdf`，落盘校验要 `jsonschema`，检索只用标准库；缺模块时脚本会报出模块名。
- 三个脚本都在本技能 `scripts/` 下；它们共用的一份清单与缓存读写逻辑是 `scripts/book_cache.py`。

## 步骤

1. 定检索词：取上游的技术 id，`python scripts/retrieve.py --list-tech` 看词表；两卷是英文书，词表不够用时 `--keyword` 补英文同义词。完成判据：至少给了一个 `--tech` 或 `--keyword`。
2. 建共享缓存（每个工作区只做一次）：`python scripts/book_pages.py extract`。完成判据：默认两卷都报 `extracted` 或 `cached`；已缓存时重跑一秒左右、不动文件。
3. 检索：`python scripts/retrieve.py --tech <技术 id> [--keyword 词…] [--include 书 id…] -o <项目>/knowledge/retrieval.md`。完成判据：默认两卷都搜过，每段命中带书 id、页码范围、章节与原文；没有命中也是结果，走通用生物力学兜底。
4. 读命中段，挑出要引用的页。要看图（图解动作、版面上的箭头）时按需出页图：`python scripts/book_pages.py render --book <书 id> --pages <页码> --out <项目>/knowledge/pages`；核对某一页的原文用 `python scripts/book_pages.py page --book <书 id> --pages <页码>`。完成判据：只出了真正要看的那几页。
5. 写原理草稿（一个 JSON 对象，放在项目的 `work/`）：书源层、教练层、兜底分开写，规则见下面的「写作纪律」。完成判据：每条引用的书 id 与页码取自命中段，引文逐字照录。
6. 校验并落盘：`python scripts/write_principle.py <草稿.json> --out-dir <项目>/narration`。完成判据：退出码 0，`principle.json` 与 `script.json` 都已写出，cue 顺序是 hook → step1 → step2 → zoom → step3 → principle。
7. 被拒绝就按报错改草稿再跑第 6 步。引文找不到时用 `page` 翻到那一页核对：改引文去迁就原文，不改页码去迁就引文。

## 写作纪律

- 书源层（`citations`）：引文逐字照录、要短；`note` 写明它支撑原理里的哪一句。页码是 PDF 页码，与检索结果同一口径。
- 教练层（`coach`）：以通用生物力学与书源原理为依据的演绎，不冒充书源；与书源冲突时以书源为准并回查原文。
- 角度、百分比、力量或研究结论，只有原文明确给出才写；没有证据就不写数字，不以「教练经验」包装数字。
- 两卷都没有覆盖：`basis` 写 `general_biomechanics`，`citations` 留空，不虚构书页。
- 术语与攀岩词典、字幕高亮词表保持一致；证据为 `unknown` 的接触不讲成「离地/腾空」。
- `citation`（来源串）不手写，由脚本按引用生成；`zoom` 只在明确要特写时才写。

## 契约

- `contracts/principle.schema.json`（契约名 `principle`，产物 `narration/principle.json`）与 `contracts/script.schema.json`（契约名 `script`，产物 `narration/script.json`）。写草稿前、消费方核对字段时读 `references/knowledge-schema.md`。
- 书源清单与版权：登记一本书、改默认范围、查一本书能不能引、看缓存长什么样时读 `references/books.md`；机器读的同一份是 `scripts/book_catalog.json`。

## 分支

- 要引默认两卷之外的书：先在 `references/books.md` 查它的 license。公版书与伤病管理用 `--include` 加；`unregistered` 的书会被拒绝，先补登记。
- 换了书的版本或提取算法变了：`python scripts/book_pages.py extract --force` 重建缓存；页图与缓存对不上时脚本会拒绝出图。

## 核对

- [ ] `write_principle.py` 退出码 0：每条引用都对照缓存页核过原文
- [ ] `basis` 与引用一致：`book` 至少一条引用，`general_biomechanics` 没有书页
- [ ] `script.json` 没有任何时长字段，role 唯一，顺序固定
- [ ] 页文本与页图只留在运行工作区，没有进公开仓
- [ ] 下游要字段时读契约，不复述；改 schema 的同一刻更新 `tests/fixtures/`

## 排错

- `extract` 报 `uncatalogued` 或 `unregistered`：这份 PDF 不在书源清单里或没有登记，见 `references/books.md`。
- 退出码 2 是参数、草稿或登记的问题；退出码 3 是缓存没建或要的书不在缓存里，先跑 `book_pages.py extract`。
- 引文报「找不到」：多半是改写过或跨了页；跨页加 `page_to`，改写过就回到原文。
