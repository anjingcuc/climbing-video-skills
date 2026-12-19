---
name: climbing-cover
description: 用 libtv 图生图把攀岩照片或难点视频取帧直接做成 3:4 小红书封面（描边突出攀岩者与线路岩点并由 libtv 整版排版），严禁本地自画封面，并起草小红书/抖音/视频号文案。触发：攀岩封面、视频封面图、封面重做、发布文案。不负责发布。
---

# 封面 · libtv 整版成图 + 三平台文案

交付 3:4 封面图与三平台完整文案。画面和文字排版一律由 `libtv` 图生图整版完成；本地 Pillow/SVG/HTML 只在用户明确要求的兼容分支使用。

## 前置

- 没有照片时由 climbing-media-prep 取帧；视频只用项目内本地副本。
- `libtv` CLI 已登录，真实生成前确认费用；失败不自动重试。
- 项目只写 `work/cover/` 与 `dist/`。脚本参数见 `--help`，引擎位置由显式参数或工作区环境给出。

## 步骤

1. **裁源图**：`python scripts/crop.py <照片或帧> --out <项目>/work/cover/source.png [--center x,y] [--height <比例或像素>]`。判据：3:4，攀岩者完整且有文案净空；裁剪框写入清单。
2. **生成完整提示词**：确认主文案与线路信息。用户指定文案优先；没给时起草并标推荐。简约风必须让主文案跟随线路颜色、缩略图醒目、角落线路信息清晰，文案围绕人物而不遮挡。执行 `python scripts/cover_prompt.py --color <线路颜色> --focus <主文案> --subtitle <线路信息> --out <项目>/work/cover/prompt.txt`，按需加 `--lead` 与 `--series`。判据：提示词文件包含全部指定文字与四项约束。
3. **libtv 整版出图**：`pwsh scripts/make-cover.ps1 -Image <项目>/work/cover/source.png -PromptFile <项目>/work/cover/prompt.txt -OutDir <项目>/work/cover/canvas -Name <焦点词> -Libtv <libtv路径>`。同源图同提示词加 `-Plate <已有成图>` 复用；改字或构图在同一画布同一节点迭代。判据：`ok=true`，成图存入 `work/cover/plate.png` 与 `dist/封面-<焦点词>.png`。
4. **逐字与净空验收**：打开成图，核对所有汉字、英文、数字、标点、人物动作和岩点。执行 `python scripts/crop.py <成图> --out <项目>/work/cover/thumbnail.png --width 360`，实际查看 360×480 预览，确认主文案醒目、角落线路信息清楚，人物头手脚、绳索与主要岩点无遮挡。判据：逐项看图通过；问题回第 3 步同画布迭代。
5. **文案与清单**：按 [references/copy.md](references/copy.md) 写三平台文案和有出处的动作说法，按 schema 写 `work/cover/cover_manifest.json`。`plate` 记录 `canvas_url` 与实际完整 `prompt`（复用也必填），默认 `cover.layout="libtv-simple-v1"`。跑 `cover_manifest.py check <清单> --project <项目>`，再 `render <清单> --out <项目>/dist/文案-三平台.md --project <项目>`。判据：两命令通过，封面与三平台文案齐全。

## 契约

- `contracts/cover_manifest.schema.json` 定义清单。`cover_prompt.py` 生成并校验简约风提示词；`cover_manifest.py` 校验文件、文案、出处与提示词。
- 视觉字形、人物与岩点净空由实际看图验收，不能由清单通过替代。

## 分支

- 难点视频取帧读 [references/crux-cover.md](references/crux-cover.md)；同画布迭代与显式兼容分支读 [references/prompt-template.md](references/prompt-template.md)。
- 构图与视觉验收读 [references/design-system.md](references/design-system.md)；文案证据与平台结构读 references/copy。

## 核对

- [ ] libtv 整版成图及来源、画布、提示词齐全；360×480 目检通过。
- [ ] 三平台文案完整、主题一致、动作有出处；`check` 与 `render` 通过。

## 排错

- 登录过期先重新登录；生成或下载失败先查 `failed.json`、`run.log` 与节点状态，避免重复计费。
- 错字、偏位、遮挡在同一画布迭代；清单退出码与字段错误按 `cover_manifest.py --help` 和校验输出处理。
