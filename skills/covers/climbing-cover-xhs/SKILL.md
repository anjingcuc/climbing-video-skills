---
name: climbing-cover-xhs
description: 用 libtv CLI（Lib Image 2.5 Pro 图生图，极致画质 max + 4K，3:4 竖版）把攀岩照片做成小红书封面：描边突出攀岩者与所爬颜色线路的岩点，叠加主文案、系列标题、副标题。当用户提供攀岩照片和主文案，或只有已分析的难点视频要取帧做封面（无照片、主文案待起草），要求生成、重做或迭代小红书封面、攀岩封面、视频封面图时使用。不负责发布笔记或视频本身。
---

# 小红书攀岩封面（libtv 图生图）

## 输入

- 一张攀岩照片（用户 `@` 的文件路径）；没有照片时按下方「从难点视频取帧」分支拿源图
- 主文案（必填）、线路颜色（必填）；主文案缺失时先起草备选让用户选
- 线路等级 / 时间 / 地点（选填）、系列名称与副标题（选填）

## 从难点视频取帧（无照片时）

按 [references/crux-cover.md](references/crux-cover.md) 执行：

1. 在已确认难点的 `t_peak` 抽全分辨率帧，并按难点场景预裁 3:4（全幅直接喂会被迫裁切）。完成：两个难点各一张候选源图。
2. 起草 4 个左右主文案备选（对句 / 悬念 / 单点口令），只用分析里有证据的动作词。完成：每个 ≤12 字并标出推荐项。
3. 用 `ask_user_question` 让用户选定主文案与源图，复述组装后的提示词——4K 付费调用前必须确认。
4. 运行、交付（同下文步骤 2–3），再按 crux-cover.md §4 目检模型自加的标注是否与该帧事实一致；不一致就迭代。

## 步骤

1. 按 [references/prompt-template.md](references/prompt-template.md) 组装完整提示词，占位符全部替换、缺项按裁剪规则处理；组装结果先复述给用户确认。完成标准：提示词与模板逐字一致，仅占位符不同。
2. 在用户工作目录同步运行（阻塞约 1–2 分钟，直接等进程退出读 stdout，勿加轮询/超时）：

   ```
   pwsh <本skill目录>/scripts/make-cover.ps1 -Image <原图> -Prompt "<完整提示词>" -Name "<主文案>"
   ```

   完成标准：stdout JSON `ok=true` 且 `covers[].file` 指向已存在的本地文件。

3. 校验并交付：`covers[].ratio` 应为 0.75±0.03（偏离时转告脚本警告）；把封面文件用 present 展示给用户，并附 canvas 链接。完成标准：用户拿到可打开的封面图文件。

4. 迭代：进入输出 JSON 的 `canvasDir`（画布绑定所在目录），对同一节点改提示词重跑，再从终态 JSON 的 `data.url` 下载新图并展示：

   ```
   libtv node "封面" --prompt "<调整后的完整提示词>" --run
   ```

   完成标准：用户明确接受某一版。`--run` 的 stdout 在 JSON 后若带其他文本导致解析失败，生成其实已完成（`run.log` 里 `status=2`）：别重跑，执行 `libtv node "封面"`（无写参）读节点 `data.url` 再下载。

## 固定配置（用户未要求勿改）

| 参数 | 值 | 说明 |
| --- | --- | --- |
| `model` | `Lib Image 2.5 Pro` | `-s model` 只认展示名，不认 modelKey |
| `modeType` | `image2image` | 必须显式设置，否则参考图连线被校验拒绝 |
| `ratio` | `3:4` | 输出硬要求 |
| `quality` | `max` | 极致画质 |
| `resolution` | `4K` | |

## 排障

- `校验失败：图片生成节点须为图生图模式…当前为 text2image` → 建节点漏了 `-s modeType=image2image`。
- 终态 `status≠2` 或无 `data.url` → 看输出目录 `failed.json` / `run.log` / `create.log` 后重试。
- 下载超时 → 脚本已内置 3 次重试；仍失败时手动 `Invoke-WebRequest` 终态 JSON 里的 `data.url`。
- 未登录 → `libtv account info` 检查，引导用户 `libtv login web`。
