---
name: climbing-cover
description: 用 libtv 图生图把攀岩照片或难点视频取帧做成小红书封面（描边突出攀岩者与线路岩点），文字由本地中文排版叠加，并起草小红书/抖音/视频号文案。触发：攀岩封面、视频封面图、封面重做、发布文案。不负责发布。
---

# 封面 · 照片或难点取帧 → 3:4 封面图 + 三平台文案

交付形态：**封面图**（3:4，文字逐字可验），附三平台文案。模型只出不含文字的底图，主文案、副标题由本地排版叠上去。

## 契约

封面清单（项目 `work/cover/cover_manifest.json`）记录一次封面交付：所用帧或照片、底图、成图、封面文字、三平台文案与有出处的动作说法。路径一律相对项目目录。schema 是 `contracts/cover_manifest.schema.json`（何时读：写清单或改契约时）。

- 校验：`python scripts/cover_manifest.py check <项目目录>/work/cover/cover_manifest.json --project <项目目录>`
  查契约、清单规则与文件：焦点词出现在每个平台的文案里；动作说法有出处且出现在文案里；底图与成图 3:4；路径都在项目内；文件在且尺寸与清单一致。完成判据：退出码 0。
- 出文案：`python scripts/cover_manifest.py render <同上> --out <项目目录>/dist/文案-三平台.md`
  清单过了检查才写，顺序小红书 → 抖音 → 视频号。完成判据：退出码 0 且文件存在。

## 排错

- `cover_manifest.py` 退出码：2 清单读不到或不是 JSON；3 不合规（stdout 的 `violations` 逐条列出）；4 缺 `jsonschema` 或 Pillow。
- 以 `schema:` 开头的违规先修：字段不齐时后面的规则不查。
