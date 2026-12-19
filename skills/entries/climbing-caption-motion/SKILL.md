---
name: climbing-caption-motion
description: 为固定机位运动教学视频生成设计系统驱动的字幕与动效叠加层，输出 9:16 成片。需视频、带时间码字幕、设计方案三者齐备。触发：字幕动效、步骤角标、考点红词、圈注。跟拍素材不适用。
---

# 字幕动效 · 固定机位视频 → 9:16 渲染成片

保留原画，叠加四级字幕（S1 主字幕 / S2 考点红词 / S3 术语标签 / S4 步骤角标）与 M1–M6 动效。固定机位让目标坐标恒定，一次帧分析即可复算 1080p 与 4K 落位。

## 前置

三个输入**缺一不可起跑**；缺任何一个，`scripts/run.py prepare` 都以退出码 2 停线：

| 输入 | 起跑条件 |
|---|---|
| 视频 | 固定机位；先调用 `climbing-media-prep` 的 `copy` 得到本地副本与身份记录，后续只引用该副本 |
| 带时间码字幕 | SRT 或同形 txt，每条有精确起止；已有字幕时不再跑 ASR |
| 设计方案 | 已落盘的色彩 tokens、字级、字幕级别、动效配方与安全区；没有就先按 `references/design-system.md` 提取并落盘 |

渲染可用 `--hyperframes-bin` / `HYPERFRAMES_BIN` 直接调用本地 CLI，也可用 `--hf-launcher` / `CLIMBING_HF_LAUNCHER` 委托 `climbing-explain-render` 的共享启动器；多节点渲染必须走共享启动器。需要 Python + jsonschema、Node、ffmpeg；节点连接信息只放 `climbing-explain-render/references/hyperframes.md` 所述本地环境文件，字体等路径均由运行时给出。

本入口只做固定机位的原画叠加；需要改剪横屏画面、仅压字幕或处理移动机位时，选用直接适配该交付物的流程，不进本管线。

## 步骤

下文 `<工作>` 是项目内 `work/caption-motion/`，`<工作>/PLAN.md` 是唯一方案事实源。

### S0 Intake · 前置与解析

完成判据：三类输入经 prepare 解析且字幕计数一致。

1. `python scripts/run.py prepare --project <项目> --video <本地副本> --subtitles <字幕> --design <设计方案>`。
2. 完成判据：生成 `<工作>/captions.json` 与 `manifest.json`，stdout 清单的 `caption_count` 与字幕一致。

### S1 Probe · 中间片与取帧

完成判据：设计基准中间片与关键时刻帧集都已落盘。

1. 4K 源先缩到设计基准：`ffmpeg -y -i <本地副本> -vf scale=1080:1920 -c:v libx264 -crf 18 -g <fps> -keyint_min <fps> -pix_fmt yuv420p -movflags +faststart -c:a aac <工作>/public/input-video.mp4`；GOP 参数不可省。判据：中间片为 1080×1920，GOP 与源 fps 一致。
2. 调用 `climbing-media-prep` 的 `frames`，按字幕关键时刻取约 25–30 帧到 `<工作>/frames/`。判据：每个计划分析的关键时刻都有对应帧且可打开。

### S2 Analyze · 帧分析

完成判据：人物、目标与空白区坐标经目视复核并回填 PLAN。

1. 分批并行读帧，记录人物 bbox、四肢与目标点、空白区；先自校 2–3 帧，岩点跨帧不重合就停线。判据：自校帧的坐标重合，跨帧矛盾已停线处理。
2. 把岩点/目标图集与人物 bbox 时间线回填 PLAN；关键圈注目标必须目视复核。判据：PLAN 的坐标时间线完整，关键目标有目视结论。

### S3 Plan · 方案落盘门禁

完成判据：PLAN 四表齐全且 plan 阶段门禁退出 0。

1. 复制 `assets/PLAN-template.md` 为 `<工作>/PLAN.md`，补齐结构图、预算台账、逐句决策表、元素落位表。判据：四表无空项，逐句都有字幕级别与动效决策。
2. `python scripts/run.py check --project <项目> --stage plan` 通过才构建；红词全片 ≤6、同屏红 ≤2、一圈一目标、M5 ≤2。判据：plan 检查退出 0，所有预算均有台账。

### S4 Build · 生成器构建

完成判据：生成器产出 public/index.html 且 HyperFrames check 为 0 error。

1. 复制 `assets/build-template.mjs` 为 `<工作>/build.mjs`，只改数据表，不写一次性 HTML；全部几何以 1080×1920 书写并乘 K。判据：生成器只含可复用模板与数据表，几何均走 K 映射。
2. `node build.mjs` 生成 `public/index.html`；在 `<工作>` 下用共享启动器 `python <hf.py> --cwd <工作> -- check public`（或 `node <hyperframes.mjs> check public`）做到 0 error。clip 显隐归框架，GSAP 不碰 visibility，不挂 audio。判据：index.html 已生成且 check 为 0 error。

### S5 Verify · 预览与成片抽帧

完成判据：预览成片已按关键时刻抽帧并逐项核对。

1. `python scripts/run.py render --cwd <工作> --composition public --output <项目>/dist/preview-1080.mp4 --fps 30`；已配置共享启动器时直接路由，未配置时补 `--hyperframes-bin <hyperframes.mjs>`。判据：预览 MP4 完整写出且时长覆盖全部字幕。
2. 从预览 MP4 抽关键时刻到 `<工作>/verify/`，按 `references/verification.md` 逐项核对；快照不是验收真值，修数据表后重渲重抽。判据：抽帧清单逐项有结论，修订后已重渲重抽。

### S6 Render · 审核与 4K

完成判据：1080p 审核通过后重建 4K，最终成片与音轨复核通过。

1. 1080p 审核通过并固化用户调整后才进 4K；原片重编码为 2160×3840，`node build.mjs --k=2` 单源重建。判据：用户调整已固化，4K 中间片与单源 index.html 重建完成。
2. 再经同一 `render` 接口输出 `dist/final-4k.mp4`，按 `references/pitfalls.md` 回挂音轨并抽帧复核 ×2 位置与矢量清晰度。判据：final-4k 可完整解码，音轨在位，抽帧确认 ×2 落位与清晰度。

## 契约

- `contracts/captions.schema.json`：S0 字幕条数组；`contracts/caption_motion.schema.json`：字幕动效清单，路径均相对项目目录。
- 字段、命令 stdout 与退出码见 `references/contract.md`；媒体描述与身份记录只用 `climbing-media-prep` 的契约，不在此复制定义。

## 分支

- 提取或审查设计方案时读 `references/design-system.md`；搭生成器与 K 映射时读 `references/generator.md`。
- 验收、Studio 调整固化与 4K 复核读 `references/verification.md`；音频、字体、seek 与 lint 问题读 `references/pitfalls.md`。

## 核对

- [ ] 三前置与身份记录齐全，所有产物都在项目目录固定子目录。
- [ ] PLAN 四表通过门禁，生成器数据表与方案一致，HyperFrames check 0 error。
- [ ] 字幕不遮人物与目标，安全区、红词预算、步骤编号、M1–M6 配方全过。
- [ ] 预览与最终成片都从成片抽帧验收；最终 MP4 与音轨可播放。

## 排错

- 退出码 2 先补齐所指前置；3 按 `references/contract.md` 修字幕、清单或 PLAN；4 查启动器日志。
- 渲染挂起、冻帧、字体回退、快照漂移按 `references/pitfalls.md` 处理，不靠重试掩盖。
