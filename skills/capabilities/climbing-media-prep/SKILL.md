---
name: climbing-media-prep
description: 攀岩视频进入任何管线前的准备：ffprobe 探测、网络盘源片的本地字节副本与 sha256 核对、封面取帧。触发：源片探测、复制到项目 assets、探测时长分辨率、取帧。
---

# 源片准备 · 源片 → 媒体描述、本地副本与身份记录、取帧

攀岩管线开跑前的第一步。所有入口和能力都只对一条规则负责：**分析、渲染、草稿只引项目 `assets/` 里的本地副本**，没有技能原地读网络盘。

## 前置

- 本技能不依赖别的技能。需要 Python 3.8+，以及 PATH 上的 `ffprobe`、`ffmpeg`（取帧用）；不在 PATH 上时用 `--ffprobe` / `--ffmpeg` 显式指定。
- 项目目录按运行工作区的项目目录契约；本技能只写 `assets/`（副本与 `identity.json`）和调用方指定的取帧目录。
- 不需要环境变量：源片与目标目录一律用参数显式给出。

## 步骤

下文的 `run.py` 指本技能的 `scripts/run.py`。三个子命令都把结果以 JSON 写到 stdout；失败时 stderr 写 `run.py <子命令>: <原因>` 并非零退出。

1. **复制并核对**（任何管线的第一步，源片在本地盘上也不例外）：
   `python scripts/run.py copy <源片> --dest <项目目录>/assets`
   - 完成判据：退出码 0；`assets/` 里有与源片同名的副本和 `identity.json`（身份记录的数组，内含副本的媒体描述）。
   - Windows 上默认 `robocopy /J`（无缓冲复制），没有 robocopy 时自动退到流式复制；其它机器可加 `--copy-tool python`。
   - 源片在映射盘 / 网络盘上：加 `--decode`，对刚复制的副本整段解码后再出身份记录。
   - 已有逐字节相同的副本则复用（不重写文件，记录写 `reused`）；目标同名但内容不同会拒绝（退出码 4），确认可丢弃再加 `--overwrite`。
2. **只探测**（不需要副本的时候，如复核既有文件、给草稿补媒体描述）：
   `python scripts/run.py probe <视频>`
   - 完成判据：退出码 0，stdout 是媒体描述（六个字段固定）。
   - 探测即完整性检查：ffprobe 的返回码与 stderr、读到的视频包数对索引声明。截断的文件非零退出，原因在 stderr。
   - 默认只数包，看不出包里的坏字节；要确认能完整解码时加 `--decode`（慢，见 references/pitfalls.md）。
3. **取帧**（封面、证据图、人工复核）：
   `python scripts/run.py frames <视频> --at <秒> [<秒>…] --out-dir <目录> [--prefix <前缀>] [--max-side <像素>]`
   - 完成判据：退出码 0；每个时间点一张 PNG（显示方向），文件名 `<前缀>_<序号>_<时间>s.png`，stdout 列出每张的 `t`、`path`、`width`、`height`。
   - 时间点越界退出码 2；4K 竖屏一帧 PNG 有十几 MB，只做预览时用 `--max-side` 缩长边。
4. **交接**：下游一律引用 `identity.json` 里的 `local_copy`（即其 `media.path`）；草稿 plan 按源片直接内嵌那条 `media`。不要重新探测，不要引用源片路径。完成判据：下游输入中的媒体路径与 sha256 均来自身份记录，且没有回指原始源片。

## 契约

两份 schema 在 `contracts/`，字段含义、来源与例外写在 references/contract.md（何时读：写消费 `identity.json` 或媒体描述的代码时；要改 schema 时）。

- `contracts/media_description.schema.json`——媒体描述：`path, sha256, duration, width, height, fps`，六个字段固定、不多不少。`probe` 的输出；草稿 plan 按源片内嵌它。
- `contracts/identity.schema.json`——身份记录：源片到本地副本的身份链（源、副本、字节数、两枚 sha256、`match`、复制工具、核对时刻、源片修改时间、副本的媒体描述）。`assets/identity.json` 是它的数组；**记录存在即代表核对通过**。

退出码：0 成功；2 输入错误（参数、文件不存在、时间点越界、目标是源片自己或不是目录、现有 `identity.json` 不是身份记录数组）；3 工具失败或文件不可用（ffprobe / ffmpeg / robocopy 失败、无视频流、文件不完整、时间点后没有帧）；4 复制核对失败（sha256 不一致、拒绝覆盖同名目标）。

## 分支

- 源片在映射盘 / 网络盘上：动手前先读 references/pitfalls.md 的「映射盘」一节。
- ffprobe 的组合选项、截断文件退出码为 0、宽高与旋转：读 references/pitfalls.md 的「ffprobe」一节。
- 一个项目有多段源片：对每段各跑一次 `copy`，`identity.json` 自动追加，重做只替换自己那条。

## 核对

- [ ] `copy` 退出码 0，记录的 `source_sha256 == local_sha256`，`match` 为 true。
- [ ] 记录过得了 `contracts/identity.schema.json`，内嵌的 `media` 过得了 `contracts/media_description.schema.json`。
- [ ] 之后每一步引用的都是 `local_copy`，没有任何产物写着源片（尤其网络盘）路径。
- [ ] 失败没有留半成品：`copy` 非零退出后，`assets/` 里没有这次调用复制出的副本，也没有新写的 `identity.json`。

## 排错

- `ffprobe 退出码 …`、`partial file`、`moov atom not found`、`视频不完整`：文件被截断或读坏了 → 回源片重新复制，别在坏副本上分析；详见 references/pitfalls.md。
- `找不到或无法运行 ffprobe`：不在 PATH 上 → 用 `--ffprobe` 指到可执行文件。
- `robocopy 退出码 ≥ 8`：目标不可写或路径过长 → 看 stderr 里的 robocopy 摘要。
- `时间点 … 没有解出帧`：时间点落在最后一帧之后 → 取稍早一点。
