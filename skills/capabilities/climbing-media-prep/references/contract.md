# 契约 · 媒体描述与身份记录

两份契约都归 climbing-media-prep 所有：schema 在 `contracts/`，只在这里改；消费者按「技能名 + 契约名」引用，不复制字段。

## 媒体描述 `contracts/media_description.schema.json`

一个媒体文件对外的描述，六个字段固定、不多不少（`additionalProperties: false`）。`probe` 的输出就是它；身份记录里的 `media` 是同一结构；草稿 plan 按源片内嵌它，草稿装配只信 plan、不再探测。

| 字段 | 类型 | 来源与含义 |
|---|---|---|
| `path` | string | 被探测文件的绝对路径。探测的是哪个文件就写哪个：`probe` 写被探测的文件，身份记录里写本地副本。 |
| `sha256` | string | 全部字节的 SHA-256，小写 64 位十六进制。媒体描述的身份键：路径会变、会重名，sha256 不会。 |
| `duration` | number > 0 | 秒。容器时长（ffprobe `format.duration`）；容器不报时取视频流时长。 |
| `width` / `height` | integer ≥ 1 | 像素，**显示尺寸**：手机竖拍是「横着存的码流 + 旋转 90°」，已按旋转对调。 |
| `fps` | number > 0 | 平均帧率 `avg_frame_rate`（帧数 ÷ 时长，不取整）；容器不报（0/0）时取基础帧率 `r_frame_rate`。 |

例外与边界：

- `duration` 是容器时长，可能比视频流略长（音轨尾巴），所以贴近结尾的取帧时间点会「没有解出帧」。
- `fps` 可能不是整数（实测 30.035），那是真实平均帧率；按它换算帧号，别取整成 30。
- 旋转角本身不在媒体描述里（字段固定为六个）；需要时在身份记录之外自己从 ffprobe 取。
- 两样都报不出来（没有时长、没有帧率）的文件，探测直接失败（退出码 3），不出一份 `duration` 或 `fps` 为 0 的描述。

读线交接时，对 `segments/readline/final.mp4` 再执行 `probe` 得到的六字段必须与 `final.meta.json` 的 `media` 完全一致。渲染记录里的 `duration_s` 是该段 `frames/fps`，不替代这里的容器 `duration`；难度入口继续逐字段严格核对，不设时长容差。

## 身份记录 `contracts/identity.schema.json`

一条从源片到本地副本的身份链。项目目录的 `assets/identity.json` 是**身份记录的数组**（一个项目可有多段源片）；同一份本地副本只留一条，重做时替换自己那条、不动别的。

| 字段 | 含义 |
|---|---|
| `source` | 源片的绝对路径（网络盘或本地盘）。只作记录；下游不得拿它去读媒体。 |
| `local_copy` | 本地副本的绝对路径。分析、渲染、草稿只引用它。 |
| `bytes` | 字节数；源片与副本一致。 |
| `source_sha256` / `local_sha256` | 源片、副本全部字节的 SHA-256；两者相等。 |
| `match` | 恒为 `true`：两枚 sha256 相等才写记录。保留它只为兼容旧 `source_manifest.json` 的读法。 |
| `copy_tool` | `robocopy /J`（无缓冲复制）、`python-stream`（流式复制的回退）、`reused`（已有逐字节相同的副本，没再复制）。 |
| `verified_at` | 本次核对通过并写入记录的时刻，ISO 8601 带时区。 |
| `source_mtime` | 源片的修改时间，ISO 8601 带时区；副本保留同一时间。 |
| `media` | 本地副本的媒体描述：`media.path == local_copy`，`media.sha256 == local_sha256`。 |

schema 表达不了、由生产者保证的不变量：

- **身份记录存在即核对通过。** 核对不过时 `copy` 非零退出、不写记录，并删掉这次调用复制出来的副本；复用的既有副本不删。
- `identity.json` 是数组、每条是对象。`copy` 读到不是这样的文件会拒绝改动它（退出码 2），不覆盖、不合并。

## 与旧 `source_manifest.json` 的对应

旧项目根的 `source_manifest.json` 是迁移对照，不是契约夹具。

| 旧字段 | 现在 |
|---|---|
| `source`、`local_copy`、`bytes`、`source_sha256`、`local_sha256`、`match` | 同名，在 `assets/identity.json` 的记录里 |
| `display_width` / `display_height`、`duration` 或 `duration_s`、`fps` | `media.width` / `media.height`、`media.duration`、`media.fps` |
| `copy_tool`、`copied_at`、`robocopy_exit` | `copy_tool`、`verified_at`；退出码不记（robocopy < 8 都算成功） |
| `route_id`、`color`、`line_type`、`grip`、`fixed_camera` | 不属于源片身份，归入口或对应能力技能的文档 |

## 退出码（三个子命令共用）

| 码 | 含义 | 例子 |
|---|---|---|
| 0 | 成功 | |
| 2 | 输入错误 | 参数不合法、文件不存在、时间点越界、`--dest` 不是目录或就是源片自己、现有 `identity.json` 不是身份记录数组 |
| 3 | 工具失败或文件不可用 | ffprobe / ffmpeg / robocopy 失败或找不到、无视频流、没有时长或帧率、文件不完整（截断、解码报错）、时间点后没有帧 |
| 4 | 复制核对失败 | 副本与源片 sha256 不一致；目标同名但内容不同且没加 `--overwrite` |

成功时 stderr 为空、stdout 是 JSON；失败时 stdout 为空，stderr 是一行 `run.py <子命令>: <原因>`。

## stdout

| 子命令 | stdout |
|---|---|
| `probe` | 媒体描述对象 |
| `copy` | 写出的 `identity.json` 全文（数组），与文件逐字一致 |
| `frames` | 数组，每项 `t`、`path`、`width`、`height`；文件名 `<前缀>_<三位序号>_<秒>.png`，如 `frame_000_0.500s.png` |
