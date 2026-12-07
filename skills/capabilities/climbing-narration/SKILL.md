---
name: climbing-narration
description: 从共享书源缓存检索 The Climbing Bible 两卷的原理，写出可回溯到书页的 principle.json 与固定顺序口播稿 script.json。触发：原理口播、书源提炼、书页检索、口播稿撰写、技术的原理依据。语音合成、视频分析与渲染不在此。
---
# 书源口播（上）· 书源检索与原理

技术主题 → 可回溯到书页的 `principle.json` 与固定顺序口播稿 `script.json`。

## 前置

- 书源目录：`--books-dir` 显式给，回退环境变量 `CLIMBING_WORKSPACE`（书源目录 = 工作区下 `climbing-books/`）。
- 建缓存要用装了 `pymupdf` 的 Python。各脚本共用的一份清单与缓存读写逻辑在 `scripts/book_cache.py`。

## 步骤

1. 建共享缓存（每个工作区只做一次）：`python scripts/book_pages.py extract`；已有缓存只报告 `cached`，完成判据是默认两卷都在缓存里。
2. 检索：`python scripts/retrieve.py --tech <技术 id> [--keyword 词…] [--include 书 id…] -o <项目>/knowledge/retrieval.md`；默认只搜两卷，每段命中带书 id、页码与原文。完成判据：默认两卷都搜过（没有命中也是结果，走通用生物力学兜底）。
3. 要看某一页的图（图解动作、版面上的箭头）时按需出页图：`python scripts/book_pages.py render --book <书 id> --pages <页码> --out <项目>/knowledge/pages`；`page` 子命令从缓存读原文。
4. 校验并落盘：`python scripts/write_principle.py <草稿.json> --out-dir <项目>/narration`。完成判据：退出码 0；每条引用都已对照缓存页核过原文，`script.json` 的 cue 顺序是 hook → step1 → step2 → zoom → step3 → principle。

## 契约

- `contracts/principle.schema.json`（契约名 `principle`，产物 `narration/principle.json`）与 `contracts/script.schema.json`（契约名 `script`，产物 `narration/script.json`）。写原理草稿前、消费方核对字段时读 `references/knowledge-schema.md`。
- 书源清单与版权：登记一本书、改默认范围、查一本书能不能引、看缓存长什么样时读 `references/books.md`；机器读的同一份是 `scripts/book_catalog.json`。
