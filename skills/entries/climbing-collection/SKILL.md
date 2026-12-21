---
name: climbing-collection
description: 把一批线路讲解视频剪成竖屏合集的零转码剪映草稿：原生文本轨字幕、关键帧章节进度条，可在剪映里审阅修订。触发：攀岩合集、合集草稿、章节进度条合辑、下个月新线合集。不渲染成片、不做封面。
---

# 合集 · 一批线路讲解视频 → 竖屏合集的剪映草稿

交付形态是**剪映草稿**：几条线路的讲解视频按清单顺序排成章节，口播进原生文本轨，画面顶部一条按章填充的进度条（原生关键帧，可在剪映里拖）。本入口只做阶段选择与拼装：备料、转写、标注、建草稿分别交给能力技能，自己只写合集清单、章节计划与章节卡。

## 前置

- 按名调用的能力技能：climbing-media-prep（本地副本与身份记录）、climbing-transcribe（字幕条、词级账本与术语高亮）、climbing-pose-tracking（姿态账本与生物力学摘要）、climbing-grip-contact（岩点、接触三态与 reveal）、climbing-explain-render（线路图卡、接触进度牌图层集，可选的箭头标注）、climbing-jianying-draft（建、审、装草稿）。线路图卡来自 `readline_still.py route-card`，接触进度牌来自同技能的 `readline_still.py progress-badges`——两者都传 `--reserved-top 110`，让序号牌钳到进度条与章节牌带之下（读线能力自己的默认不留）；术语药丸的词条来自 climbing-transcribe 的 `terms.json`（只取 `section` 为「术语」的命中），躯干位置来自 climbing-pose-tracking 的 `biomech.json`。**图卡、进度牌与术语药丸每条线路必出，只有箭头 / 力量流动标注是可选的**：它来自 climbing-explain-render 的标注引擎（`align_narration.py` → `annotate.py`）与主片 Guard（`climber_occlusion.py main`，派生主片），用户点名要才做。
- 本技能的脚本只要 Python 3.8+、`jsonschema`（校验清单）与 Pillow（出章节卡与术语药丸、校验图卡、进度牌与标注图层）；核对 reveal、进度牌、派生主片、标注、术语高亮与生物力学摘要时按技能名读兄弟技能的 `contracts/`（装在一起即可，或设 `CLIMBING_SKILLS_ROOT`）。字体用 `--font` / `--font-light` 指定，回退环境变量 `CLIMBING_CARD_FONT` / `CLIMBING_CARD_FONT_LIGHT`，都没有时在系统字体目录里找中文黑体。
- 转写引擎与草稿库的位置见运行工作区 AGENTS.md 的依赖表。本技能只写项目目录的 `draft/`：`collection.json`（合集清单）、`plan.json`（章节计划）、`assets/`（章节卡与药丸 PNG）。

## 步骤

脚本在本技能的 `scripts/`：`build_plan.py`（合集清单 → 章节计划，加 `--cards` 时一并出章节卡）；章节卡的出图在 `gen_cards.py`，只重出图时也可以单独运行它。退出码：0 完成；1 清单不合规或与计划对不上（逐条列出，什么都不写）；2 输入读不了（清单、上游产物、字体）。

1. **备料**，每条线路各做一遍：先调 climbing-media-prep 把源片 `copy` 进 `assets/`（已有本地副本的用 `probe` 复核），再调 climbing-transcribe 把本地副本转写进 `subs/<源片id>/`；然后跑图卡与 HUD 的证据链——取一帧空墙帧（全分辨率，不放 `--max-side`），climbing-pose-tracking `extract` → `select` → `biomech`，climbing-grip-contact `holds` → `contacts`，准备带证据帧与 `agent_review` 的 `phases.json` 后跑 `reveal --phases`，最后 climbing-explain-render `readline_still.py route-card` 与 `progress-badges`（同一份 reveal v2，都传 `--reserved-top 110`）。判据：`assets/identity.json` 里每份副本各有一条身份记录；每个字幕目录里有 `cues.json` 与 `transcript.json`；每条线路都有 `holds/<线路id>/reveal.json`（v2）、`route_card.json`、图卡 PNG 与 `progress_badges.json`，三者同批同序。某条线路链路失败（阶段未复核、GRIP 识不出点、reveal 零事件、空墙帧不可用）时这条线路**降级**：不出图卡、牌与药丸，在清单写 `degradation.reason/note`，原因同时进 plan 与 stdout，并在交付时说明；其余线路与合集照出——不暂停等人，不回退全片 v1，也不凭画面手填颜色。
2. **定剪**：读每条线路的字幕条与词级账本，定保留区间、线路颜色与顺序。剪什么、留什么、切点与颜色怎么定，读 references/collection-notes.md 的「定剪」。颜色以口播为准；口播没报色就取 reveal 里首次接触事件最多的颜色簇（先 `--color all` 探、再 `--cluster <id>` 重出正式 reveal）；清单的 `color` 必须等于 reveal 被选中颜色簇的 hex。判据：每条线路都有顺序、颜色与不超过源片时长范围的保留区间。
3. **写清单**：按 `contracts/collection_list.schema.json` 写 `draft/collection.json`——有序的线路（标题、短标、颜色、保留区间，每条必有的线路图卡 `card`、接触进度牌 `hud.progress` 与术语药丸 `hud.pills`，降级的线路除外；可选的箭头标注 `hud.annotations`），用到的源片（本地副本，或带标注线路的派生主片 `media.json`）与字幕目录，可选的钩子与片头标题卡。只要写 `card`，`card.manifest` 就必填并指向 `route_card.json`，不收孤立 PNG。各字段进 plan 的哪里，读 references/collection-notes.md 的「合集清单」；图卡与三方身份核对读同文的「线路图卡」；进度牌读「接触进度牌」；派生主片怎么核对读「派生主片」，标注清单怎么写、怎么切子段读「箭头 / 力量流动标注」；药丸的筛选规则、槽位与子段读「术语药丸」。判据：清单通过自身 schema，引用的副本、字幕目录、图卡清单、reveal v2、进度牌图层集、派生主片、叠加图层计划、抱石标注清单、术语高亮与生物力学摘要均已存在且同批。
4. **出计划与章节卡**：`python scripts/build_plan.py <项目>/draft/collection.json --project <项目> --cards`。判据：退出码 0；`draft/plan.json` 里每个源内嵌的是身份记录里那条媒体描述（派生主片则是它的 `media.json`），`evidence` 记录 reveal 及其当前输入、图卡/进度牌清单、空墙帧与可选 numbering 的 SHA-256，降级原因在 `notes.degradations`；每条未降级的线路章首是一段静帧 `card_<线路id>`，`overlays` 有 `bar-base`、`bar-cum`、`bar-fill`、`bar-chip` 四层（有进度牌的线路另有 `progress-badges` 一轨，有箭头标注的线路另有 `annotations` 一轨在它之下，有术语药丸的线路另有 `term-pills` 一轨在最底下，它们的保留区间切成 `<线路id>_c01_w01`……、`_c01_a01`……或 `_c01_p01`……子段）；`draft/assets/` 里的章节卡与药丸都是 1080×1920；图卡两侧的切点已按词级账本预吸附（`presnap:` 行）；stdout 的 `degraded:`、`pills:` 行分别记下降级与药丸结果，`hooks:` 行（若有）点名压着标注窗的钩子。
5. **建、审、装**：把 `draft/plan.json` 交给 climbing-jianying-draft——先 `audit_draft.py --plan`，再 `build_draft.py`，再 `audit_draft.py <staging> --plan`，最后 `install_draft.py`。判据：三处审计退出码 0；审计摘要里 `KFTypeScaleX` 与 `KFTypePositionX` 的组数都等于线路条数。
6. **交给人**：请用户在剪映里拖查切点、字幕与进度条。封面与发布文案不在本入口，另走 climbing-cover。判据：用户已确认草稿可编辑且切点、字幕、进度条位置正确；GUI 人工打开与全量重算不属于自动机检通过项。

## 契约

- 输入 `draft/collection.json`：合集清单，形状见 `contracts/collection_list.schema.json`（何时读：写清单或改契约）。它是本技能自己产出的清单类产物，按契约约定在本技能里定义，别的技能不读；schema 管不了的规则（引用、切点、用到源尾、重名、派生主片核对、标注上限）由 `build_plan.py` 在写 plan 之前查。
- 消费（按技能名 + 契约名，字段只在生产者那里定义）：climbing-media-prep 的身份记录（`assets/identity.json`，取其中内嵌的媒体描述）与派生主片的媒体描述（`media.json`）；climbing-transcribe 的字幕条 `cues.json`、词级账本 `transcript.json` 与术语高亮 `terms.json`（术语药丸用，只取 `section` 为「术语」的命中）；climbing-explain-render 的线路图卡 PNG 与 `route_card.json`、接触进度牌图层集 `progress_badges.json`、派生主片的遮挡审计 `occlusion_audit.json`、叠加图层计划 `overlay_plan.json` 与抱石标注清单 `annotations.json`（后三者只在有箭头标注时用到，均按生产者契约核对）；climbing-grip-contact 的 reveal v2 与 phases（`holds/`）；climbing-pose-tracking 的生物力学摘要 `biomech.json`（只读每帧的肩、髋与重心位置）。
- 产出 `draft/plan.json`：章节计划，契约是 climbing-jianying-draft 的 `chapter_plan_v1`，本技能不另定义；字段与跨字段规则读该技能的 references/plan-contract.md。`evidence` 供草稿与安装前审计复核；`notes.progress`、`notes.annotations`、`notes.pills` 分别记产物与推导，`notes.degradations` 记单条降级原因，装配不读 notes。
- 产出 `draft/assets/`：章节卡与药丸 PNG，文件名带内容哈希（剪映按路径缓存素材，内容变了文件名就变）。

## 分支

- 要片头钩子或标题卡，或一条线路跨几份源片，或图卡怎么出、怎么校验：读 references/collection-notes.md 的「合集清单」「线路图卡」。
- 接触进度牌怎么铺，或进度条颜色要与岩点颜色对上：读 references/collection-notes.md 的「接触进度牌」「定剪」。
- 要在关键动作处画箭头 / 力量流动（派生主片、抱石标注清单、子段与标注轨）：读 references/collection-notes.md 的「派生主片」「箭头 / 力量流动标注」；标注怎么写读 climbing-explain-render 的 references/annotation-engine.md。
- 要给线路铺术语药丸（三份产物、筛选规则、槽位回退与子段）：读 references/collection-notes.md 的「术语药丸」；分节与术语高亮怎么出读 climbing-transcribe 的 references/contract.md。
- 进度条各层怎么分工、按什么分宽：读 references/collection-notes.md 的「进度条」。
- 章节卡的版式、文字与字体，或交付前想先合成几帧看看：读 references/collection-notes.md 的「章节卡」「交付前看一眼」。
- 切点怎么吸附、图卡两侧为什么由合集预吸附：读 references/collection-notes.md 的「定剪」。
- 切点吸附后字幕缺句、草稿打不开、首页看不到草稿：读 climbing-jianying-draft 的 references/jianying-notes.md 的「排错」。

## 核对

- [ ] 清单过了自己的 schema；线路的顺序就是成片的顺序
- [ ] `audit_draft.py --plan` 退出码 0：章节按序覆盖全部时间线段，每个有字幕的源都给了词级账本
- [ ] 字幕全部来自各线路自己的 `cues.json`，没有手写字幕，没有渲染成片
- [ ] 进度条是原生关键帧：`KFTypeScaleX`、`KFTypePositionX` 各有「线路条数」组，全草稿没有 `KFTypeAlpha`
- [ ] 每条线路都有线路图卡、接触进度牌与术语药丸；没有的线路是第 1 步链路失败后的降级，清单、plan 与 stdout 已记录原因，交付时说明
- [ ] 有进度牌的线路：子段都不短于 0.4 s，线路章不拆，`progress-badges` 的片段各自绑定子段，钩子没有牌，进度条颜色等于 reveal 的簇 hex
- [ ] 有箭头标注的线路：源是派生主片（媒体描述、遮挡审计与 SHA 核对通过），只有箭头 / 力量流动 / 岩点高亮、不超过 6 条、每条按清单声明的窗口不短于 1.2 s（引擎采样切出的小窗仍算一条），`annotations` 的片段各自绑定子段，钩子没有标注
- [ ] 有术语药丸的线路：只取术语节的首次、不超过 8 枚、每枚不短于 1.2 s，`term-pills` 的片段各自绑定子段、钩子没有药丸；stdout 的 `pills:` 行里丢掉的都是保留区间外、超出 8 枚、够不到 1.2 s 或槽位被占的，`notes.pills` 记着槽位与占用比例；抽看药丸没有压住攀岩者
- [ ] stdout 没有 `hooks:` 行，或有：钩子压着标注窗的那几秒预告带着箭头播出，是定剪接受的
- [ ] 用户已在剪映里拖查过切点、字幕与进度条

## 排错

- `合集清单不合规，未写计划`：按逐条提示改清单；`schema:` 开头的是形状错误，带 JSON 路径。
- `…没有身份记录`：副本没经 climbing-media-prep 核对 → 回第 1 步的 `copy`。
- `…里没有 cues.json`：那份源片还没转写 → 回 climbing-transcribe。
- 姿态 / GRIP / 接触 / reveal / 图卡某一步失败：这条线路降级，清单不写它的 `card`、`hud.progress`、`hud.pills`，失败的那一步与原因记进 `work/notes/` 并在交付时说明；其余线路照出，不暂停整个合集，也不凭画面手填颜色。
- `…图卡 … 不存在` / `…必须是全画布 1080×1920 的 PNG`：图卡没出或尺寸格式不对 → 用 climbing-explain-render 的 `readline_still.py route-card` 重出这条线路的图卡。
- `…hud.progress: reveal … 不存在` / `…不符合 climbing_reveal_v2` / `legacy climbing_reveal_v1`：reveal 没出、是旧口径或不是契约形状 → 回 climbing-grip-contact 用已复核 phases 出这条线路的 reveal v2；不得退回全片 contacts。
- `…图卡与进度牌的 reveal 身份不一致或已失效` / `…事件顺序不一致` / `…必须引用 route_card.json` / `evidence[…]…旧章节计划已失效`：图卡、进度牌、reveal 或当前上游不是同批 → 用同一份 v2、holds、空墙帧与媒体描述重出两者，重写 plan 与 staging，并在 `card.manifest` 引用清单。
- `…progress_badges 与 reveal 对不上` / `…progress_badges 的 media 是 …` / `…sha256 与 progress_badges 记录的不符`：图层集不是这份 reveal、这份媒体或这张图出的 → 用同一份 reveal 与线路源片的媒体描述重跑 `readline_still.py progress-badges`。
- `….color: … 与 reveal 被选中颜色簇的 … 不一致`：清单的颜色不是簇的 hex → 把 `color` 改成提示里的那个值。
- 口播没报色的线路 `no colour cluster matches` / `no line chosen`：reveal 没法按色名选簇 → 先 `--color all` 出一份探测 reveal，取 events 里首次接触事件最多的簇（并列取先触碰的），再用 `--cluster <id>` 重出正式 reveal，清单的颜色抄它的 `color_hex`。
- `…派生主片 … 的 sha256 与媒体描述 … 不一致` / `…遮挡审计 … 的 mode 是 …` / `…未通过` / `…没有完整解码记录` / `…video_sha256 … 不一致`：派生主片、媒体描述与审计不是同一次 Guard 出的 → 重跑 `climber_occlusion.py main`，让三者一起出。
- `…hud.annotations: 这条线路的 cuts 取自 …，是本地副本不是派生主片`：带标注的线路还在用本地副本 → 先对这份源跑主片 Guard，`media` 改指它的 `media.json`。
- `…hud.annotations: 标注 … 是技术卡 / 原理条`：抱石标注清单里写了合集不收的标注 → 从清单里删掉它，重出叠加图层计划。
- `…hud.annotations: 这条线路有 N 条标注 …，超过 6 条` / `…标注 … 的窗口 … 只有 … s，不足 1.2 s`：标注太多或太短 → 挑关键动作留下、拉长起止，重出计划。
- `…hud.annotations: …route_id 是 …，不是这条线路的 id` / `…src 是 …，不是这条线路 cuts 所用的源` / `…画的标注 … 在抱石标注清单里找不到`：清单、计划与合集清单说的不是同一条线路、同一份源 → 抱石标注清单的 `route_id`、`src` 写合集里的 id，用同一份清单重跑 `annotate.py`。
- `hooks: hook_01（…）压着 … 的标注窗 …`：钩子取自派生主片、窗口压着标注窗，预告会带着箭头播出（只是提示，plan 照出）→ 要干净的钩子就换一个不压标注窗的窗口。
- `…hud.pills: 术语高亮 / 字幕条 / 生物力学摘要 … 不存在`：三份产物缺一份 → 回 climbing-transcribe 转写这份源片（lexicon → run → recut 同批出 terms.json 与 cues.json），用 climbing-pose-tracking 的 biomech.py 出它的 biomech.json。
- `…hud.pills: … 不符合 climbing-transcribe 的 terms / cues 契约` / `不符合 climbing_biomech_v1`：产物不是契约形状 → 重出那份产物。
- `…hud.pills: cues … 不是这条线路任一刀所用源片的字幕目录` / `术语高亮 … 与字幕条 … 不在同一字幕目录` / `命中「…」指回 cue …，cues.json 里没有这一条` / `时间 … 落在它所指的 cue … 之外`：术语高亮、字幕条与线路的源片对不上或不是同一次 recut 出的 → `cues` 写 cuts 所用源片的字幕目录，重跑 climbing-transcribe 的 recut 让 terms.json 与 cues.json 同批。
- `pills: … 「…」… 够不到 1.2 s，不铺它` / `两个槽位都被躯干占着`：前一枚与下一枚相隔不到 1.2 s、或保留区间在它之后不到 1.2 s 就结束，是口播与定剪的实情，这枚不铺（同一术语只出首次，后一处也不补）；槽位被占同理。要它出药丸，就在定剪时给那个词之后留够 1.2 s。
- `出术语药丸需要 Pillow` / `找不到中文字体`：装 Pillow，或用 `--font` 指到一个中文字体文件。
- `找不到 climbing-… 的契约 …`：兄弟技能的 `contracts/` 没在一起 → 攀岩技能装在一起，或设 `CLIMBING_SKILLS_ROOT` 指到直接含 `<生产者>/contracts` 的目录。
- `切点未吸附：…词级账本里没有词`：那份源片没有可用词界，切点按计划位置 → 在剪映里抽看有没有切断半句。
- `找不到中文字体`：用 `--font` 指到一个中文字体文件。
