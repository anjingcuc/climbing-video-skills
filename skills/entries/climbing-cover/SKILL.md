---
name: climbing-cover
description: 用 libtv 图生图把攀岩照片或难点视频取帧直接做成 3:4 小红书封面（描边突出攀岩者与线路岩点并由 libtv 整版排版），严禁本地自画封面，并起草小红书/抖音/视频号文案。触发：攀岩封面、视频封面图、封面重做、发布文案。不负责发布。
---

# 封面 · 照片或难点取帧 → libtv 3:4 封面图 + 三平台文案

交付形态：**封面图**（3:4，**一律由 `libtv` 图生图整版生成**）与三平台完整社媒文案。**硬规则：用 `libtv` 出图，严禁智能体自己用 Pillow/SVG/HTML 临时脚本手画封面或本地压字替代 `libtv`。**

## 前置

- 能力技能 **climbing-media-prep**：没有照片时取帧（它的 `frames`）。源片一律先由它 `copy` 出项目 `assets/` 的本地副本，取帧只对本地副本。
- `libtv` CLI 已登录（`libtv status` 确认未过期，位置见运行工作区 AGENTS.md 依赖表）；4K 图生图是**计费调用**，失败不自动重试。
- Python 3.8+、Pillow 与 `jsonschema`（裁剪与清单校验），出图步要 `pwsh`。脚本参数显式给出，不依赖环境变量。
- 项目目录按运行工作区契约：本技能只写 `work/cover/`（源图、提示词、画布、封面清单）与 `dist/`（成图、文案）。

## 步骤

1. **定源图**（3:4）：
   `python scripts/crop.py <帧或照片> --out <项目目录>/work/cover/source.png [--center x,y] [--height <比例或像素>]`
   完成判据：退出码 0；stdout 的 `crop` 框记进封面清单 `source.crop`；目检源图，攀岩者完整在框内且留出干净文案区。
2. **定文案与版式要求**：焦点词（关键技术动作，2–5 字）、引导语/首行文案（含特殊语义如删除线或强调色）、副标题（地点+月份+区域+等级+颜色，无空格）、系列名与风格（默认简约风）。用户没给时起草备选并标推荐。完成判据：用户确认文案与构图方向。
3. **组装提示词并用 `libtv` 整版出图**（计费，唯一默认路径）：按 [references/prompt-template.md](references/prompt-template.md) 组装含完整主文案、分行大小层级、正体黑体字形与描边要求的提示词，确认后执行：
   `pwsh scripts/make-cover.ps1 -Image <源图> -Prompt "<完整提示词>" -OutDir <项目目录>/work/cover/canvas -Name "<焦点词>" -Libtv <libtv路径>`
   已有同源图、同提示词成图时加 `-Plate <已有图>` 复用，不重复计费；微调或改错字在**同一画布同一节点**迭代（`libtv node "封面" --prompt ... --run`）。
   完成判据：stdout JSON `ok=true`；成图 3:4，存为 `work/cover/plate.png` 并复制至 `dist/封面-<焦点词>.png`。
4. **逐字目检与事实核对**：打开 `dist/封面-<焦点词>.png` 逐字检查主文案、副标题、系列名、删除线/强调色、无错别字或缺笔画、不遮挡攀岩者头与手脚、攀岩者动作与岩点未被篡改。完成判据：目检全部通过；有错字或遮挡则在原画布迭代，绝不改用本地 Pillow 重画替代。
5. **三平台完整文案**：按 [references/copy.md](references/copy.md) 给小红书 / 抖音 / 视频号各写一版**完整社媒文案**（非一句话敷衍），主题词即焦点词，动作说法全部有证据出处。完成判据：三版齐全，每平台均含焦点词与完整结构。
6. **封面清单与导出**：写 `<项目目录>/work/cover/cover_manifest.json`（`plate.origin="libtv"`，记录 `canvas_url`、`prompt`、`cover.layout="libtv-simple-v1"`），跑 `cover_manifest.py check --project`，再 `render` 出 `dist/文案-三平台.md`。完成判据：check 与 render 均退出码 0，`dist/` 成图与文案齐备。

## 契约

- 清单 schema：`contracts/cover_manifest.schema.json`，路径均相对项目目录。
- `python scripts/cover_manifest.py check <清单> --project <项目目录>`：校验 schema、三平台焦点词、动作出处、3:4 尺寸与文件存在。
- `python scripts/cover_manifest.py render <清单> --out <项目目录>/dist/文案-三平台.md --project <项目目录>`：固定顺序输出小红书 → 抖音 → 视频号。

## 分支

- 从视频取帧与预裁：读 [references/crux-cover.md](references/crux-cover.md)。
- 组装 `libtv` 简约风 / 爆款风提示词、防错字写法与同画布迭代读回：读 [references/prompt-template.md](references/prompt-template.md)。
- 视觉规范、配色与（仅用户显式要求本地压字时才用的）`scripts/compose.py` 边界：读 [references/design-system.md](references/design-system.md)。
- 焦点词与三平台完整社媒文案规则：读 [references/copy.md](references/copy.md)。

## 核对

- [ ] 封面由 `libtv` 整版生成（非本地自画），3:4 比例，`plate.origin="libtv"` 且含 `canvas_url` 与 `prompt`。
- [ ] 已逐字目检成图：汉字/标点/删除线/强调色 100% 准确，无错字变形，攀岩者动作与岩点未被改动且未被文字遮挡。
- [ ] 三平台均为完整社媒文案且含焦点词与有出处动作说法；`cover_manifest.py check --project` 退出码 0。

## 排错

- `project.log` 报 `10001: 用户未授权`：登录态已过期（约 30 天）→ 请用户运行 `libtv login web` 重新登录后再执行 `make-cover.ps1`。
- `出底图失败` / `下载失败`：脚本不自动重试；先查 `failed.json` 与 `run.log`，若已有 `status=2` 则在画布目录 `libtv node "封面"` 读 `data.url` 手动下载。
- 成图出现个别错字或偏位：在 `work/cover/canvas` 原画布用 `libtv node "封面" --prompt "<拆解该字笔画或微调位置的完整提示词>" --run` 迭代，不新建画布，也不退回本地手画。
- `cover_manifest.py` 退出码 2/3/4：分别对应输入错误、校验违规（看 `violations`）与缺 `jsonschema`/Pillow。
