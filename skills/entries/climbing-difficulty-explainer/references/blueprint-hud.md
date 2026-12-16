# 难度讲解清单与工程蓝图章节 HUD

何时读：写 `draft/difficulty.json`，运行或修改 `scripts/build_plan.py` / `scripts/blueprint_hud.py`，调整章节 HUD、进度分宽或字体时。

## 难度讲解清单

`difficulty_direction_v1` 是入口自己的编排输入，不是第二份 chapter_plan。它只保存「哪份产物、按什么顺序」；build_plan.py 把引用换成内嵌媒体描述，并复用 climbing-jianying-draft 的 schema 校验最终 plan。

| 字段 | 内容 |
|---|---|
| `route_id` / `series` | 线路身份与给人看的系列名 |
| `source` | 原始源片 id、本地副本路径、本片 `cues.json` 与 `transcript.json`；副本必须在 `assets/identity.json` 有核对通过的记录 |
| `readline` | **必填首章**：读线媒体描述 JSON、字幕 JSON（无口播用空数组）、入出点、`mode=laser|numbered`、可选 speed / title / short |
| `explains` | 可选难点精讲段：id、final.mp4 的媒体描述 JSON、段自带字幕 |
| `overlay_plan` | 可选：climbing-boulder-explainer 的已对齐标注叠加计划；只切分并标注 source 的 main 段，原章节与进度分宽不变；不足 0.4 s 的标注切片自动合并并记入 plan notes |
| `chapters` | 读线之后的章节与时间线段；`main/replay/hook` 只引用 source，`explain/review` 只引用 explains 中的段 |
| `explain_subtitle_y` | 可选讲解段字幕线偏移，原样交给章节计划 |

读线、源片、讲解段的媒体描述 JSON 都是 climbing-media-prep `probe` 的 stdout 落盘；源片本身例外：直接取身份记录内嵌的 `media`，不重复探测。`readline.mode` 必须复制读线 meta 的实际模式：laser 对应 `laser_readline` 与默认标题“激光读线”，numbered 对应 `numbered_readline` 与“编号读线”；旧清单省略 mode 时按 laser 兼容。`out:null` 用到该源尾；speed 缺省 1。id `readline` 保留给读线源、首章与首段，其它条目不得占用。未使用讲解段、重复 id、未知引用、越界窗口与短于 0.4 s 的段都会拒绝。

```bash
python scripts/build_plan.py <项目>/draft/difficulty.json \
  --project <项目> [--out <项目>/draft/plan.json] [--font <中文字体>]
```

退出码：0 写出；1 清单或计划不合规；2 输入、上游产物、字体或输出读不了。失败不写新 plan 或 HUD。脚本不探测媒体、不 import 别的技能，也不建 / 装草稿。

## 四层无网格 HUD

所有 PNG 都是 **1080×1920 RGBA 全画布透明图**，放 `draft/assets/`，由 `draft/plan.json` 的 `overlays` 引用，顺序自底向上：

| 图层 | 铺设 | 内容 |
|---|---|---|
| `boulder-annotations` | 可选 `segment=<实攀片段>` | 抱石样式的岩点高亮、同步发力/运动箭头、技术卡与原理条；不拆分原章节 |
| `hud-base` | `span=all` | 顶部半透明深蓝带、一条细线、两个定位十字、各章未播进度轨与系列名 |
| `hud-cum` | 第二章起按章 | 当前章之前已经完成的进度轨 |
| `hud-fill` | 每章 | 当前章进度轨；带 `sweep_left`，由草稿装配写原生 ScaleX / PositionX 关键帧 |
| `hud-chip` | 每章 | 当前章序号、标题 / 短标与琥珀色小标记 |

本实现是**无网格**：没有密网格、密集刻度墙，也没有全片烘焙 HUD 视频。PNG 中央与底部保持透明，给攀岩者、岩点、激光与原生字幕留空间。关键帧由 climbing-jianying-draft 生成，禁止 `KFTypeAlpha`。

## 分宽与文件名

- 章时长 = 章内各段 `(out − in) / speed` 之和；`out:null` 取该源媒体描述的 duration。
- 进度轨左缘 48 px、右缘 1032 px，按各章计划时长累计分配，最后一段钉在右缘；相邻章共界，不留缝、不回退。
- 每张 PNG 的文件名带自身内容 sha256 前 8 位。内容变了路径就变，避免剪映按旧路径缓存；旧 PNG 不主动删除，已经装出的草稿仍可引用。
- 字体顺序：`--font` → `CLIMBING_BLUEPRINT_FONT` → 系统常见中文黑体。找不到或文件不可读时退出 2，不拿缺字方框冒充中文 HUD。
