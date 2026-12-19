# 字幕动效契约与命令

本入口只定义自己的时间码字幕条与字幕动效清单；本地副本、身份记录、媒体描述归 `climbing-media-prep`，渲染启动器归 `climbing-explain-render`，不要复制它们的 schema 或引擎。

## 项目内位置

一次运行只用一个项目目录。本入口的中间产物固定在 `work/caption-motion/`：

- `design.md`：用户给出的设计方案；格式不限，但必须包含色彩 tokens、字级、字幕级别、动效配方与安全区。
- `captions.json`：`run.py prepare` 解析出的字幕条数组。
- `manifest.json`：本次字幕动效的输入与后续产物指针。
- `PLAN.md`：帧分析后的实施方案，四张表不全不构建。
- `build.mjs`、`public/`：参数化生成器与 HyperFrames 合成。
- `frames/`、`verify/`：帧分析输入与从预览成片抽出的核对帧。

本地副本与 `identity.json` 在 `assets/`，输入字幕在 `subs/`，交付 MP4 在 `dist/`。不要另建项目根目录或 `videos/` 目录。

## captions

`contracts/captions.schema.json` 约束一个非空数组；每条只有 `idx, start, end, text`。`idx` 从 1 开始，时间为秒，`text` 保留字幕内换行。`prepare` 还检查时间码顺序、结束晚于开始，并把末条超出视频的结束时间截到身份记录的媒体时长。

## 字幕动效清单

`contracts/caption_motion.schema.json` 的常量是 `climbing_caption_motion_manifest_v1`：

- `video / subtitles / design / captions / plan / generator / composition` 都是相对项目目录的 POSIX 路径，不接受绝对路径、反斜杠或 `..`。
- `duration / fps` 来自匹配本地副本的身份记录内嵌媒体描述；`caption_count` 必须等于字幕条数。
- `plan / generator / composition` 是后续阶段的固定指针，存在性由相应门禁检查，不要求 `prepare` 时已经生成。

## 公开命令

下文的 `run.py` 指本技能 `scripts/run.py`：

1. `python run.py prepare --project <项目> --video <项目/assets/本地副本> --subtitles <项目/subs/字幕> --design <项目/work/caption-motion/design.md>`
   检查三个前置与身份记录，解析 SRT 或同形带时间码 txt，写 `captions.json` 与 `manifest.json`，stdout 返回清单。
2. `python run.py check --project <项目> --stage plan`
   校验两份契约、三个前置、字幕条数与 PLAN 四表；stdout 的 `stage` 为 `plan`。
3. `python run.py render --cwd <项目/work/caption-motion> --composition public --output <项目/dist/preview.mp4> --fps 30`
   配置 `CLIMBING_HF_LAUNCHER` 时，本入口把 `render public -o <成片> --fps 30 --gpu --browser-gpu` 交给共享启动器，由它统一锁定版本并路由本地或远程节点；也可用 `--hf-launcher` 显式指定。未配置启动器时，`--hyperframes-bin` / `HYPERFRAMES_BIN` 指向本地 `hyperframes.mjs`，Node.js 用 `--node` 或 PATH。`--software` 去掉两个 GPU 参数；`--hf-version` 固定共享启动器版本。节点配置与项目节点锁见 `climbing-explain-render/references/hyperframes.md`。

退出码统一为：0 成功；2 缺前置、输入或启动器；3 字幕、JSON、契约或方案不合规；4 渲染器启动失败、非零退出或成功退出却没有成片。
