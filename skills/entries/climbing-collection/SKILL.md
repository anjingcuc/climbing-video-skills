---
name: climbing-collection
description: 把一批线路讲解视频剪成竖屏合集的零转码剪映草稿：原生文本轨字幕、关键帧章节进度条，可在剪映里审阅修订。触发：攀岩合集、合集草稿、章节进度条合辑、下个月新线合集。不渲染成片、不做封面。
---

# 合集 · 一批线路讲解视频 → 竖屏合集的剪映草稿

交付形态是**剪映草稿**：几条线路的讲解视频按清单顺序排成章节，口播进原生文本轨，画面顶部一条按章填充的进度条（原生关键帧，可在剪映里拖）。本入口只做阶段选择与拼装：备料、转写、建草稿分别交给三个能力技能，自己只写合集清单、章节计划与章节卡。

## 前置

- 按名调用的能力技能：climbing-media-prep（本地副本与身份记录）、climbing-transcribe（字幕条与词级账本）、climbing-jianying-draft（建、审、装草稿）；线路图卡（可选）来自 climbing-explain-render 的 `readline_still.py route-card`，接触进度牌（可选）来自同技能的 `readline_still.py progress-badges`，它的事实源 reveal 来自 climbing-grip-contact。
- 本技能的脚本只要 Python 3.8+、`jsonschema`（校验清单）与 Pillow（出章节卡、校验图卡与进度牌）；核对 reveal 与进度牌时按技能名读兄弟技能的 `contracts/`（装在一起即可，或设 `CLIMBING_SKILLS_ROOT`）。字体用 `--font` / `--font-light` 指定，回退环境变量 `CLIMBING_CARD_FONT` / `CLIMBING_CARD_FONT_LIGHT`，都没有时在系统字体目录里找中文黑体。
- 转写引擎与草稿库的位置见运行工作区 AGENTS.md 的依赖表。本技能只写项目目录的 `draft/`：`collection.json`（合集清单）、`plan.json`（章节计划）、`assets/`（章节卡 PNG）。

## 步骤

脚本在本技能的 `scripts/`：`build_plan.py`（合集清单 → 章节计划，加 `--cards` 时一并出章节卡）；章节卡的出图在 `gen_cards.py`，只重出图时也可以单独运行它。退出码：0 完成；1 清单不合规或与计划对不上（逐条列出，什么都不写）；2 输入读不了（清单、上游产物、字体）。

1. **备料**，每条线路各做一遍：先调 climbing-media-prep 把源片 `copy` 进 `assets/`（已有本地副本的用 `probe` 复核），再调 climbing-transcribe 把本地副本转写进 `subs/<源片id>/`。判据：`assets/identity.json` 里每份副本各有一条身份记录；每个字幕目录里有 `cues.json` 与 `transcript.json`。
2. **定剪**：读每条线路的字幕条与词级账本，定保留区间、线路颜色与顺序。剪什么、留什么、切点与颜色怎么定，读 references/collection-notes.md 的「定剪」（有进度牌的线路，颜色必须等于 reveal 被选中颜色簇的 hex）。判据：每条线路都有顺序、颜色与不超过源片时长范围的保留区间。
3. **写清单**：按 `contracts/collection_list.schema.json` 写 `draft/collection.json`——有序的线路（标题、短标、颜色、保留区间，可选的线路图卡 `card` 与接触进度牌 `hud.progress`），用到的源片副本与字幕目录，可选的钩子与片头标题卡。各字段进 plan 的哪里，读 references/collection-notes.md 的「合集清单」；图卡从哪来、怎么校验，读同文的「线路图卡」；进度牌从哪来、怎么切子段，读同文的「接触进度牌」。判据：清单通过自身 schema，引用的副本、字幕目录、图卡、reveal 与进度牌图层集均已存在。
4. **出计划与章节卡**：`python scripts/build_plan.py <项目>/draft/collection.json --project <项目> --cards`。判据：退出码 0；`draft/plan.json` 里每个源内嵌的是身份记录里那条媒体描述，声明了 `card` 的线路章首是一段静帧 `card_<线路id>`，`overlays` 有 `bar-base`、`bar-cum`、`bar-fill`、`bar-chip` 四层（有进度牌的线路另有 `progress-badges` 一轨在最底下，它的保留区间切成 `<线路id>_c01_w01`……子段）；`draft/assets/` 里的章节卡都是 1080×1920；图卡两侧的切点已按词级账本预吸附（`presnap:` 行）。
5. **建、审、装**：把 `draft/plan.json` 交给 climbing-jianying-draft——先 `audit_draft.py --plan`，再 `build_draft.py`，再 `audit_draft.py <staging> --plan`，最后 `install_draft.py`。判据：三处审计退出码 0；审计摘要里 `KFTypeScaleX` 与 `KFTypePositionX` 的组数都等于线路条数。
6. **交给人**：请用户在剪映里拖查切点、字幕与进度条。封面与发布文案不在本入口，另走 climbing-cover。判据：用户已确认草稿可编辑且切点、字幕、进度条位置正确；GUI 人工打开与全量重算不属于自动机检通过项。

## 契约

- 输入 `draft/collection.json`：合集清单，形状见 `contracts/collection_list.schema.json`（何时读：写清单或改契约）。它是本技能自己产出的清单类产物，按契约约定在本技能里定义，别的技能不读；schema 管不了的规则（引用、切点、用到源尾、重名）由 `build_plan.py` 在写 plan 之前查。
- 消费（按技能名 + 契约名，字段只在生产者那里定义）：climbing-media-prep 的身份记录（`assets/identity.json`，取其中内嵌的媒体描述）；climbing-transcribe 的字幕条 `cues.json` 与词级账本 `transcript.json`；climbing-explain-render 的线路图卡 PNG（可选，1080×1920）；climbing-grip-contact 的 reveal（`holds/reveal.json`）与 climbing-explain-render 的接触进度牌图层集 `progress_badges.json`（可选，两者按生产者契约核对）。
- 产出 `draft/plan.json`：章节计划，契约是 climbing-jianying-draft 的 `chapter_plan_v1`，本技能不另定义；字段与跨字段规则读该技能的 references/plan-contract.md。`notes.progress` 记下每条有进度牌的线路推导出的颜色与产物，装配不读。
- 产出 `draft/assets/`：章节卡 PNG，文件名带内容哈希（剪映按路径缓存素材，内容变了文件名就变）。

## 分支

- 要片头钩子或标题卡，或一条线路跨几份源片，或要给线路放图卡：读 references/collection-notes.md 的「合集清单」「线路图卡」。
- 要给线路铺接触进度牌，或进度条颜色要与岩点颜色对上：读 references/collection-notes.md 的「接触进度牌」「定剪」。
- 进度条各层怎么分工、按什么分宽：读 references/collection-notes.md 的「进度条」。
- 章节卡的版式、文字与字体，或交付前想先合成几帧看看：读 references/collection-notes.md 的「章节卡」「交付前看一眼」。
- 切点怎么吸附、图卡两侧为什么由合集预吸附：读 references/collection-notes.md 的「定剪」。
- 切点吸附后字幕缺句、草稿打不开、首页看不到草稿：读 climbing-jianying-draft 的 references/jianying-notes.md 的「排错」。

## 核对

- [ ] 清单过了自己的 schema；线路的顺序就是成片的顺序
- [ ] `audit_draft.py --plan` 退出码 0：章节按序覆盖全部时间线段，每个有字幕的源都给了词级账本
- [ ] 字幕全部来自各线路自己的 `cues.json`，没有手写字幕，没有渲染成片
- [ ] 进度条是原生关键帧：`KFTypeScaleX`、`KFTypePositionX` 各有「线路条数」组，全草稿没有 `KFTypeAlpha`
- [ ] 有进度牌的线路：子段都不短于 0.4 s，`progress-badges` 的片段各自绑定子段，钩子没有牌，进度条颜色等于 reveal 的簇 hex
- [ ] 用户已在剪映里拖查过切点、字幕与进度条

## 排错

- `合集清单不合规，未写计划`：按逐条提示改清单；`schema:` 开头的是形状错误，带 JSON 路径。
- `…没有身份记录`：副本没经 climbing-media-prep 核对 → 回第 1 步的 `copy`。
- `…里没有 cues.json`：那份源片还没转写 → 回 climbing-transcribe。
- `…图卡 … 不存在` / `…必须是全画布 1080×1920 的 PNG`：图卡没出或尺寸格式不对 → 用 climbing-explain-render 的 `readline_still.py route-card` 重出这条线路的图卡。
- `…hud.progress: reveal … 不存在` / `…不符合 climbing_reveal_v1`：reveal 没出或不是契约形状 → 回 climbing-grip-contact 出这条线路的 reveal。
- `…progress_badges 与 reveal 对不上` / `…progress_badges 的 media 是 …` / `…sha256 与 progress_badges 记录的不符`：图层集不是这份 reveal、这份媒体或这张图出的 → 用同一份 reveal 与线路源片的媒体描述重跑 `readline_still.py progress-badges`。
- `….color: … 与 reveal 被选中颜色簇的 … 不一致`：清单的颜色不是簇的 hex → 把 `color` 改成提示里的那个值。
- `找不到 climbing-… 的契约 …`：兄弟技能的 `contracts/` 没在一起 → 攀岩技能装在一起，或设 `CLIMBING_SKILLS_ROOT` 指到直接含 `<生产者>/contracts` 的目录。
- `切点未吸附：…词级账本里没有词`：那份源片没有可用词界，切点按计划位置 → 在剪映里抽看有没有切断半句。
- `找不到中文字体`：用 `--font` 指到一个中文字体文件。
