# 难度讲解清单与工程蓝图章节 HUD

何时读：写 `draft/difficulty.json`，运行或修改 `scripts/build_plan.py` / `scripts/blueprint_hud.py`，调整章节 HUD、进度分宽或字体时。

## 难度讲解清单

`difficulty_direction_v1` 是入口自己的编排输入，不是第二份 chapter_plan。它只保存「哪份产物、按什么顺序」；build_plan.py 把引用换成内嵌媒体描述，并复用 climbing-jianying-draft 的 schema 校验最终 plan。

| 字段 | 内容 |
|---|---|
| `route_id` / `series` | 线路身份与给人看的系列名 |
| `source` | 原始源片 id、本地副本路径或 Guard 派生 `media.json`、本片 `cues.json` 与 `transcript.json`；本地副本必须在 `assets/identity.json` 有核对通过的记录，派生媒体由 build_plan 核对描述与实际 SHA-256 |
| `readline` | **必填首章**：读线媒体描述、字幕、入出点、可选 mode / speed / title / short |
| `explains` | 可选难点精讲段：id、final.mp4 的媒体描述 JSON、段自带字幕 |
| `overlay_plan` | 可选：climbing-explain-render 的抱石标注双层计划或 Guard 输出计划；main 只叠 `hud_image`。含源尾 duration 的切片按 0.4 s 规则合并并记 notes，末段 `out=null` 不变；章节与进度分宽不变 |
| `chapters` | 读线之后的章节与时间线段；`main/replay/hook` 只引用 source，`explain/review` 只引用 explains 中的段 |
| `explain_subtitle_y` | 可选非读线讲解段字幕线偏移，原样交给章节计划；读线口播与源片统一在 72% 线 |

读线与讲解段的媒体描述 JSON 来自 climbing-media-prep `probe`；源片本地副本直接取身份记录内嵌的 `media`，Guard 派生源片则取主片 Guard 已实测的六字段 `media.json` 并由本入口复核字节。`readline.mode` 缺省读 final meta；laser/numbered 分别对应 `laser_readline` / `numbered_readline` 和“激光读线”/“编号读线”，显式 mode 或模式标题冲突即拒绝。`out:null` 用到该源尾；speed 缺省 1。id `readline` 保留给读线源、首章与首段，其它条目不得占用。未使用讲解段、重复 id、未知引用、越界窗口与短于 0.4 s 的段都会拒绝。

```bash
python scripts/build_plan.py <项目>/draft/difficulty.json \
  --project <项目> [--out <项目>/draft/plan.json] [--font <中文字体>]
```

退出码：0 写出；1 清单或计划不合规；2 输入、上游产物、字体或输出读不了。失败不写新 plan 或 HUD。脚本不探测媒体、不 import 别的技能，也不建 / 装草稿；引用 Guard `media.json` 时只按既有媒体描述核对实际文件字节。

## 主片双层 Guard 交接

有岩点、箭头或技术卡的主片，先按 climbing-explain-render 的抱石标注清单声明，用该技能的 `align_narration.py` 与 `annotate.py`（给 `--hud-offset-y 96` 让出章节条）生成含 `wall_image` / `hud_image` 的 overlay_plan，再调用其 `climber_occlusion.py main`。难度入口只消费生产者产物，不复制分割、合成或遮挡审计规则：

1. `source.media = <Guard输出>/media.json`，让 main/hook/replay 使用只烘焙墙面层的派生主片；字幕仍来自原源片同一时间轴。
2. `overlay_plan = <Guard输出>/overlay_plan.json`，其兼容 `image` 与装配选取的 `hud_image` 相同，因此墙面不会重复叠加，HUD 与蓝图进度条保持可编辑。
3. 旧项目只有 `image` 时仍可装配旧静态图；不要把它交给 main Guard 整体烘焙。新分层计划即使未经 Guard，装配也只读 HUD，墙面必须通过 Guard 派生主片进入画面。
4. 派生审计必须通过 `occlusion_audit` 完整 schema。`explains` 只引用 `segments/<id>/final.mp4`，ready meta 及 mode=crux、segment=id 的匹配审计通过才装配；readline 独立核验 final meta/audit。
5. boulder 精讲渲染必须传 `--hud-top 96`（本页 `BAND_H`）。meta 的 `screen_reserved` 必须覆盖 `[0,0,1080,96]`；装配再检查 Guard 的技术卡、药丸、原理条和标签矩形，与章节条相交即拒绝。旧产物缺少这一声明时按报错参数重渲染并重跑 Guard，不手工编辑 meta 放行。`plan.notes.screen_layout` 保留核对结果。

## 四层无网格 HUD

所有 PNG 都是 **1080×1920 RGBA 全画布透明图**，放 `draft/assets/`，由 `draft/plan.json` 的 `overlays` 引用，顺序自底向上：

| 图层 | 铺设 | 内容 |
|---|---|---|
| `boulder-annotations` | 可选 `segment=<实攀片段>` | 分层计划的 `hud_image`：技术卡、原理条、图例与箭头文字标签；墙面岩点和箭头已在 Guard 派生主片中，旧单 `image` 项目除外 |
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
