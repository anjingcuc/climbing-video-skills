---
name: climbing-cover
description: 用 libtv 图生图把攀岩照片或难点视频取帧做成小红书封面（描边突出攀岩者与线路岩点），文字由本地中文排版叠加，并起草小红书/抖音/视频号文案。触发：攀岩封面、视频封面图、封面重做、发布文案。不负责发布。
---

# 封面 · 照片或难点取帧 → 3:4 封面图 + 三平台文案

交付形态：**封面图**（3:4，文字逐字可验），附三平台文案。模型只出不含文字的底图，主文案、副标题由本地排版叠上去。

## 前置

- 能力技能 **climbing-media-prep**：没有照片时取帧（它的 `frames`）。源片一律先由它 `copy` 出项目 `assets/` 的本地副本，取帧也只对本地副本。
- libtv CLI 已登录（位置见运行工作区 AGENTS.md 依赖表）；4K 图生图是**计费调用**，失败不自动重试。
- Python 3.8+ 与 Pillow（`cover_manifest.py check` 另需 `jsonschema`）；出底图那步要 pwsh。脚本参数一律显式给出，本技能不需要环境变量。
- 项目目录按运行工作区的项目目录契约：本技能只写 `work/cover/`（源图、底图、画布、封面清单、排版报告）与 `dist/`（成图、文案）。

## 步骤

1. **定源图**（3:4）：
   `python scripts/crop.py <帧或照片> --out <项目目录>/work/cover/source.png [--center x,y] [--height <比例或像素>] [--width <像素>]`
   完成判据：退出码 0；stdout 的 `crop` 框记下来（原样进封面清单的 `source.crop`）；打开源图，攀岩者完整在框里且够大（人高约占画面一半）。整帧直接喂图生图会被迫裁切、把人推到边缘，所以先裁。
2. **定文案**：焦点词（关键技术动作，2–5 字）、引导语（一行技术要点，可省）、副标题（地点 + 月份 + 等级 + 颜色）、系列名（可省）。用户没给时起草备选并标推荐。完成判据：用户选定了文案。
3. **出底图**（计费）：按 references/prompt-template.md 组装提示词，让用户看过源图、文案与完整提示词后再跑
   `pwsh scripts/make-cover.ps1 -Image <源图> -Prompt "<完整提示词>" -OutDir <项目目录>/work/cover/canvas -Name "<焦点词>"`
   已有同源图、同提示词的底图 → 加 `-Plate <已有底图>` 复用，不调 libtv；要保留原表情 / 原动作 → 跳过这一步，源图就是底图。
   完成判据：stdout JSON `ok=true`；`plates[0].file` 是 3:4 且不含任何文字的图，作为 `work/cover/plate.png`。
4. **本地排版**：
   `python scripts/compose.py --plate <底图> --out <项目目录>/dist/<名>.png --focus <焦点词> [--lead <引导语>] [--subtitle <副标题>] [--series <系列名>] [--accent <线路色>] [--title-y <0–1>]`
   完成判据：退出码 0；成图 3:4（默认 2448×3264）；同名的 `.layout.json` 里每段文字与要写的逐字一致。打开成图看一眼：文字没遮住攀岩者的头、手、腿和脚下踩的岩点，遮了就调 `--title-y` 重排。
5. **三平台文案**：按 references/copy.md 给小红书 / 抖音 / 视频号各写一版，主题词就是焦点词；只说片子里量得出来的动作，每条记下出处。
   完成判据：三版都有了，每个平台的标题或正文里都有焦点词。
6. **封面清单**：写 `<项目目录>/work/cover/cover_manifest.json`（字段见下），跑 `cover_manifest.py check --project`，再 `render` 出 `dist/文案-三平台.md`。
   完成判据：check 退出码 0；`dist/` 里有成图与 `文案-三平台.md`。

## 契约

封面清单（项目 `work/cover/cover_manifest.json`）记录一次封面交付：所用帧或照片、底图、成图、封面文字、三平台文案与有出处的动作说法。路径一律相对项目目录。schema 是 `contracts/cover_manifest.schema.json`（何时读：写清单或改契约时）。

- 校验：`python scripts/cover_manifest.py check <项目目录>/work/cover/cover_manifest.json --project <项目目录>`
  查契约、清单规则与文件：焦点词出现在每个平台的文案里；动作说法有出处且出现在文案里；底图与成图 3:4；路径都在项目内；文件在且尺寸与清单一致。完成判据：退出码 0。
- 出文案：`python scripts/cover_manifest.py render <同上> --out <项目目录>/dist/文案-三平台.md`
  清单过了检查才写，顺序小红书 → 抖音 → 视频号。完成判据：退出码 0 且文件存在。

## 分支

- 没有照片、只有一条攀岩视频（取哪一帧、怎么裁、出图前确认、目检事实）：读 references/crux-cover.md
- 组装出底图的提示词，或出图后在同一画布迭代：读 references/prompt-template.md
- 定版式、配色、字体层级，或用户点名要别的版本（源图直排、爆款大字报风、灰调杂志风）：读 references/design-system.md
- 起草焦点词备选、副标题，或写三平台文案：读 references/copy.md

## 核对

- [ ] 成图 3:4；文字逐字与定稿一致（看图与 `.layout.json`），没有方框缺字，不遮攀岩者。
- [ ] 底图里没有模型自加的文字与标注；攀岩者动作与岩点位置未被改动。
- [ ] 付费调用前用户已确认源图、文案与完整提示词；只出了一次图（迭代在同一画布）。
- [ ] 封面清单过 `cover_manifest.py check --project`。

## 排错

- `出底图失败` / `下载失败`：脚本不会重试——先看画布目录的 `failed.json` 与 `run.log`；`run.log` 里出现过 `status=2` 说明图已生成，按 URL 手动下载，别重跑。
- `校验失败：图片生成节点须为图生图模式` → 建节点漏了 `-s modeType=image2image`（脚本已固定带上；手敲命令时注意）。
- `文字放不进安全边距`：文案太长或 `--title-y` 把标题块顶到了底部文字上——缩短文案，或把 `--title-y` 挪到留白处。
- `字体 … 画不出「…」`：字体没有这个字形，换一个带中文字形的 `--font`。
- `cover_manifest.py` 退出码：2 清单读不到或不是 JSON；3 不合规（stdout 的 `violations` 逐条列出）；4 缺 `jsonschema` 或 Pillow。以 `schema:` 开头的违规先修：字段不齐时后面的规则不查。
