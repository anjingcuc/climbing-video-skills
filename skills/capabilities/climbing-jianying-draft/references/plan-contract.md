# 章节计划契约 · chapter_plan_v1

章节计划（plan）是装配剪映草稿的唯一输入：把源片、讲解段成片与静帧按时间线段排成章节，再配上字幕、气口与叠加图层。形状由 `contracts/chapter_plan_v1.schema.json` 规定；这里写字段的含义与来源、schema 表达不了的跨字段规则，以及旧 plan 怎么转。何时读：写 plan、改 schema、排查 `audit_draft.py --plan` 的报错。

## 目录

1. 顶层字段
2. 源与媒体描述
3. 时间线段与角色
4. 章节
5. 字幕与气口
6. 叠加图层
7. 装配前的校验
8. 旧 plan 怎么转
9. 装配产物

## 1. 顶层字段

| 字段 | 必填 | 说明 |
|---|---|---|
| `schema` | 是 | 固定 `climbing_chapter_plan_v1` |
| `route_id` | 是 | 这条计划的身份标签（线路或合集的 id）；暂存草稿默认用它当草稿名 |
| `series` | 否 | 系列名，给人看的；装配不读 |
| `sources` | 是 | 草稿引用的全部媒体，见第 2 节 |
| `segments` | 是 | 时间线段，按播放顺序，见第 3 节 |
| `chapters` | 是 | 章节，见第 4 节 |
| `captions` | 否 | 每个源一份字幕文件，见第 5 节 |
| `breaths` | 否 | 源片 id → 词级账本，供气口吸附，见第 5 节 |
| `explain_subtitle_y` | 否 | 非读线讲解段字幕的纵向位置（像素偏移，y 向上），默认 88% 线；读线与源片同为 72% 线 |
| `overlays` | 否 | 叠加图层，见第 6 节 |
| `notes` | 否 | 给人看的备注；合集降级原因在 `notes.degradations`；装配不读 |
| `evidence` | 否 | 合集消费的非媒体证据身份：`route/kind/path/sha256`；审计与安装前复核当前字节 |

plan 里没列出的字段一律不许有（schema `additionalProperties: false`）：写错字段名会在校验时被点名，而不是被悄悄忽略。

## 2. 源与媒体描述

`sources[]` 每项是 `id`、`kind`、`media`，可选 `fit`（横屏源填满画布，见本节末）：

- `kind=source`：源片原片，零转码接入。
- `kind=explain`：讲解段成片，已经渲染好的新媒体，同样按路径链接。
- `kind=still`：静帧（标题卡等图片），静音播放。

`media` 就是 climbing-media-prep 的媒体描述，原样内嵌：`path`（绝对路径）、`sha256`、`duration`、`width`、`height`、`fps` 六个字段，不多不少。静帧带的是图片描述：`path`、`sha256`、`width`、`height`（`path` 可以是项目目录里的相对路径）。

装配只信这六个字段，不 ffprobe、不开打媒体：`out: null` 的段用到 `duration`，入出点以它为界。媒体变了（重渲染的讲解段、换过的源片）就重新探测、重写 plan；`audit_draft.py <草稿目录> --plan` 会核对 sha256。

讲解段源指向具体的成片文件（如 `segments/<crux_id>/final.mp4`），不指向目录——目录里「最新的那个 mp4」是哪一份，草稿说不清。

### fit：横屏源填满画布（可选）

横屏源（如 3840×2160）在竖屏画布上默认 contain，上下留黑边。源上加 `fit` 让它填满画布——零转码：缩放与位移写进片段，剪映里照样可改；不重编码、不裁像素。

```json
{"id": "v01", "kind": "source", "media": {...}, "fit": {"mode": "fill", "anchor": [960, 540]}}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `fit.mode` | 是 | 目前只有 `fill`。不写 `fit` 即 contain（恒等变换，与从前逐字节一致） |
| `fit.anchor` | 否 | 锚点，源片的**显示像素** `[x, y]`（已应用旋转，原点在左上）；装配把它放到画布中心。不写取画面中心 |

算式（画布 1080×1920；源宽高取自 `media.width/height`）：

- contain 倍率 `k = min(1080/源宽, 1920/源高)`，片段 contain 后是 `源宽·k × 源高·k`
- 填充倍率 `s = max(1080/(源宽·k), 1920/(源高·k))`——两轴都盖住画布的那个倍率，写在片段的 `scale.x/y` 与 `uniform_scale.value`
- 位移以片段自己的中心为基准：锚点离源片中心多远，片段就往反方向挪多远。剪映单位是半画布、y 向上为正：
  `transform.x = (源宽/2 − 锚点x)·k·s / 540`，`transform.y = −(源高/2 − 锚点y)·k·s / 960`

例：源 3840×2160、锚点 (1920, 1080) → `k = 0.28125`、`s = 1920/607.5 ≈ 3.160494`、`transform = (0, 0)`；锚点 (960, 540)（中心左上）→ `transform ≈ (1.580247, −0.5)`。

锚点严格落位，不夹紧：横屏源只有横向有余量，锚点的纵向若偏离画面中心，上下会露黑边——想要盖满就把锚点的 y 写在画面中心（1080）。锚点怎么取是入口的事：ADR 0007 定「线路岩点外接框中心，没有岩点数据时取画面中心」。竖屏源写 `fill` 得到的是 `s = 1`、位移 0，与不写一样。`audit_draft.py <草稿目录> --plan` 对每个声明了 `fit` 的源的片段独立复算 `scale`、`transform` 与 `uniform_scale.value`，不符即拒绝。

## 3. 时间线段与角色

`segments[]` 按播放顺序首尾相接，成全片唯一的 footage 轨：`id`、`src`（引用 `sources` 的 id）、`in`、`out`、`speed`、`role`。

- `in`：入点，源片上的秒，不小于 0。
- `out`：出点，必须大于 `in`；`null` 表示用到源尾。静帧没有「源尾」，必须写明 `out`，且 `in` 为 0。
- 每段在源片上至少 0.4 s（12 帧）；出点最多比媒体时长多一帧。
- `speed`：播放倍速，默认 1。只用于词级证据确认的静默区间（读线结束到起步前、登顶后的下降），有解说的区间保持 1；不得用变速掩盖听不清的段落。

`role` 是小写字母、数字、下划线组成的名字，大多可以自由取（如 `laser_readline`、`real_climb_explain`）。保留角色有装配语义：

| 角色 | 只能引用 | 语义 |
|---|---|---|
| `hook`、`main`、`replay` | 源片 `source` | `hook` 与 `replay` 的窗口在气口吸附时只向外扩，不吃掉动作 |
| `review` | 讲解段 `explain` | 教练点评段：必须紧跟在 `replay` 之后，之后回到 `main` 或结束，不再回放 |
| `explain` | 讲解段 `explain` | 讲解段的通用角色名 |
| `title` | 静帧 `still` | 静帧标题卡，静音 |

不强制开头是钩子，也不强制每个讲解段后面都接回放：读线段、合集的开场讲解段都允许直接接主体。

## 4. 章节

`chapters[]` 每项是 `id`、`title`、`short`（可省，默认同 `title`）、`segment_ids`。`segment_ids` 按播放顺序连续覆盖全部时间线段，各一次、不重不漏。章在成片上的窗口是它第一段的开头到最后一段的结尾，跟着气口吸附之后的实际切点走——查成片上的章节时间看 `draft/staging/timeline.json` 的 `chapters`。

## 5. 字幕与气口

`captions[]` 每项是 `src`、`file`。`file` 是 JSON：顶层数组（climbing-transcribe 的 `cues.json`），或带 `cues` 数组的对象；每项有 `start`、`end`、`text`，单位秒，是该源自己的本地时间。装配把它映射到成片时间并裁到所在段的边界；与段的交集不足 0.3 s 的丢弃，所以切点附近要抽看有没有缺句。

- 讲解段源必须自带字幕：讲解段的口播要进原生字幕轨。
- 有字幕的源片必须给 `breaths`：没有词级时间轴，切点就无法按气口吸附。
- 静帧没有时间轴，不能挂字幕。

`breaths` 是「源片 id → 词级账本路径」。只认 climbing-transcribe 的 `transcript.json`（顶层 `words` 数组，每项带 `start`、`end`）；旧转写引擎的嵌套 `words.json` 已退役，装配会报错指路。

字幕线：源片与读线口播放在 72% 线；其它讲解段口播放在 `explain_subtitle_y`，默认 38.4（88% 线）。换算：字幕行中心 ≈ 1728 − Y（距画布顶的像素）。讲解段的 HUD 在底部预留了别的字幕带才改它，例如字幕要放 1790 px 处就写 −62。

字幕条由 climbing-transcribe 拆好再交给 plan；writer 只在条内折行，不用多行弥补长 cue。单条最多 2 行、保护原子与文本保真由草稿 audit 验收，完整门禁见 `references/draft-gates.md`。plan 形状合规不等于这些视觉门已通过。

## 6. 叠加图层

`overlays[]` 每项是一条静帧轨：`name`（轨名，互不相同，不占用 `footage` 与 `Subtitles`）和 `clips[]`。每个片段：

- `id`：与时间线段共用一个 id 空间，不能重名。
- `image`：图片描述 `path`、`sha256`、`width`、`height`。必须是全画布 1080×1920 的透明 PNG：它靠恒等变换落位，别的尺寸会被 contain 缩放。
- `segment`、`chapter` 或 `span: "all"` 三选一：分别铺满该时间线段、该章在成片上的窗口或整条时间线。按时间线段铺设适合实攀标注窗，章节与进度条仍按原章节计算。
- `sweep_left`（可选）：进度条填充。图层从这一左缘（画布像素）起，随本章播放横向铺满，写成剪映原生关键帧；只对按章铺设的片段有意义。

图层轨叠在 footage 之上、字幕之下，按数组顺序自底向上。同一轨上的片段不能重叠；可以是稀疏的（只在部分章节出现）。PNG 画成什么样——章节进度条、蓝图 HUD、章节卡——由入口自己生成，本技能只负责把它铺进草稿。

## 7. 装配前的校验

`audit_draft.py --plan` 与 `build_draft.py` 的开头跑同一套校验：先按 schema 查形状，形状不对只报形状错误；形状对了再查 schema 表达不了的规则。

- id 唯一：`sources`、`segments`、`chapters` 各自内部；叠加图层片段与时间线段不重名。
- `segments[].src`、`captions[].src`、`breaths` 的键都已在 `sources` 声明；没有被任何时间线段引用的源不要留。
- 保留角色引用的 `kind` 对得上；`review` 的前后位置。
- 入出点落在媒体时长内，最短 12 帧，静帧写明长度。
- 章节按顺序覆盖全部时间线段。
- 讲解段有字幕；有字幕的源片有词级账本。
- 叠加图层是全画布图片，`segment` / `chapter` 引用存在，`sweep_left` 在画布内且属于按章铺设的片段。
- `fit` 只能是 `mode=fill`，`anchor` 是两个数的源像素（schema 查形状；写入值由草稿审计复算）。
- `explain_subtitle_y` 把字幕行留在画布内。
- 媒体、字幕、词账本文件存在（`--skip-media` 跳过；给了草稿目录时再核对 sha256）。
- `evidence[].route` 必须指向已声明章节；文件检查开启时逐项核对证据存在与当前 sha256。变化后不得继续用旧 plan 装配或安装，先重跑合集 build_plan。

## 8. 旧 plan 怎么转

旧项目的 plan（`chapter_plan_v1` 的旧写法、crux plan、director plan）不再被支持。转成这份契约四步：

1. 每个源补 `media`：用 climbing-media-prep 的探测取媒体描述；写成目录的源（`anim3d/<id>/final`）落到目录里那个成片文件。
2. `kind: anim` 改 `explain`；`anim_subtitle_y` 改 `explain_subtitle_y`。
3. 删掉 `source_sha256`、`source_manifest`、`source_manifest_sha256`——源片身份已经内嵌在媒体描述里；修订记录之类的挪进 `notes`。
4. 没有 `chapters` 的（director plan）按时间线段补上章节；标题卡的 `png` / `dur` 改成一个静帧源加一段时间线段（`role: title`）。`hook_anim` 这类角色名不在保留之列，留着不影响装配。

两份真实旧 plan（抱石、难度各一）去掉个人路径后放在本技能的 `tests/fixtures/`，转换后的结果在 `tests/test_plan_contract.py` 里过 schema。

## 9. 装配产物

- `draft/staging/`：`draft_content.json`、`draft_info.json`、`draft_meta_info.json`（装进草稿库的三份）和 `timeline.json`——装配结果：`fps`、画布、`duration_frames`、`files`、`video`（各轨与片段，片段带 `role`、`kind` 和成片上的帧区间）、`texts`、`chapters`（成片窗口 `start` / `end` / `start_s` / `end_s`）、`breath_snaps`（气口吸附记录）、`plan`、`draft_name`。
- `draft/install.json`：安装记录——`draft_name`、`drafts_root`、`draft_dir`、`staging`、`plan`、`installed_at`、`tracks`（轨摘要）、`audit`。
