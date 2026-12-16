# 原理与口播稿的契约

书源口播交出三种产物，各有一份契约 schema，都在本技能的 `contracts/` 下；字段只在这里定义，别的技能只引用不复制。
原理与口播稿的字段在下面逐个说明；口播时间轴的字段、布局与合成记录见 `references/tts.md`。

## 目录

- [principle：三层与依据](#principle三层与依据)
- [一难点一核心技术主题](#一难点一核心技术主题)
- [技术主题的名称与来源](#技术主题的名称与来源)
- [steps 的镜头元数据：缩放字段的裁决](#steps-的镜头元数据缩放字段的裁决)
- [script：固定顺序的口播稿](#script固定顺序的口播稿)
- [与旧契约的取舍](#与旧契约的取舍)
- [硬上限与版面建议](#硬上限与版面建议)
- [检索结果不是契约](#检索结果不是契约)

| 契约名 | schema | 产物 | 谁写 | 谁读 |
|---|---|---|---|---|
| `principle` | `principle.schema.json` | 项目 `narration/principle.json` | 智能体写草稿，`write_principle.py` 校验后落盘 | 讲解段渲染（HUD 原理来源条、特写）、难点精讲、抱石与难度讲解 |
| `script` | `script.schema.json` | 项目 `narration/script.json` | 只由 `write_principle.py` 从 principle 组装 | `tts.py`（合成）、`timeline.py`（排时间轴）、讲解段渲染 |
| `narration_timed` | `narration_timed.schema.json` | 项目 `narration/narration_timed.json`（教练点评口播在它自己的目录下） | 只由 `timeline.py` 按交付音频的实测时长排布（`review_lines.py` 复用它） | 讲解段渲染、难点精讲、抱石与难度讲解（口播锚点与字幕） |

校验方式：用 `jsonschema`，按仓库内的相对路径拿这几份 schema。契约夹具在 `tests/fixtures/`——合规样例
`principle.valid.json`、`script.valid.json`、`narration_timed.valid.json` 必须通过，反例 `principle.invalid.json`、
`script.invalid.json`、`narration_timed.invalid.json` 必须被拒绝；消费方的测试照此用自己的夹具校验，不调本技能的脚本。

## principle：三层与依据

| 层 | 字段 | 含义 |
|---|---|---|
| 口播文案 | `hook`、`principle`、`steps[].d` | 要念出来的话：开场问句、收尾原理句、每步一句 |
| HUD 文案 | `principle_short`、`citation`、`steps[].t` | 原理来源条上的一句话原理与来源串；步骤短标题不进口播 |
| 书源层 | `citations[]` | 每条 `book`（书 id）+ `page`（PDF 页码）+ `quote`（那一页上的原文），可带 `page_to`（跨页）与 `note` |
| 教练层 | `coach` | `cue` 一句本体感觉提示、`common_error` 常见错误与力学后果、`drill` 一个练习；是演绎，不冒充书源 |
| 兜底 | `basis` | `book`：书源层至少一条引用；`general_biomechanics`：没有合法书源覆盖，`citations` 必须为空、`citation` 固定写「通用生物力学」 |

- `basis` 把「有没有书撑着」写成显式字段。旧写法把「通用生物力学」塞进 `source.book`，兜底与引用混在一个字段里，
  容易顺手编一个页码；现在兜底带页码直接过不了 schema。
- `citation` 不手写：`write_principle.py` 按 `citations` 生成「《书名》p.81」这样的来源串（同一本书的页码合并成
  「p.63、p.80–81」，多本书用「；」隔开），草稿里写了不一样的会被拒绝。书名取书源清单里的 `title_zh`，没有就用 `title`。
- `quote` 要逐字照录、要短。落盘前脚本把它与缓存里那一页（或那几页）的原文比对，忽略大小写、空白、弯引号与连字符写法；
  对不上就不落盘——这是「每条引用能回溯到书页」的机检。
- `page` 是 PDF 页码，从 1 起，与共享缓存和检索结果的页码同一口径；不是印刷页码。要提印刷页码写在 `note` 里。
- 与书源冲突时以书源为准并回查原文；角度、百分比、力量数字只有原文明确给出才写。每条引用只支撑当前核心技术主题与画面中的真实动作，不把一般原理扩成下一动作的教学依据。

## 一难点一核心技术主题

上游难点清单的 `selected.tech` 确定主题 id，`t_peak` 确定本段要解释的关键动作。一个窗口里即使连续发生多个动作，也只选这个峰值动作的一个核心技术主题；其余动作可以留在画面里，但不各讲一遍形成完整 beta。

- **可讲范围**：该主题的真实动作，以及解释它不可缺少的直接力学条件，例如支撑脚是否压稳、髋与重心相对支撑面的位置、当前接触面上的发力方向。这些条件必须服务同一机制，并有姿态、接触或抽帧证据。
- **cue 边界**：step 写同一主题的执行与必要条件；`zoom` 只保留同一机制的一句本体感觉提示；`principle` 收束同一机制。下一动作不在 step、`zoom` 或 `principle` 中展开，也不为了凑满角色新造 `step3` 或 `coach.cue`。没有同一主题内容就省略可选 cue，固定顺序与 2–6 句结构不变。
- **书源边界**：`citations[].note` 指明引文支撑哪一句；书源只支撑这个主题及画面里实际发生的动作。书页讲到的后续动作、相邻技术或通用训练建议，不因出现在同一页就写进本段。
- **验收分工**：写稿后逐句核对「本句解释哪个同一机制、对应哪份真实证据」，再在最终讲解段的 `t_peak` 及相关帧抽帧核对口播与动作。schema 与 `write_principle.py` 校验字段形状、固定角色、引文和页码，**不判断动作语义**；退出码 0 或 schema 通过都不代替写稿复核与成片抽帧。

以下两例假设 `t_peak` 是折膝到位，窗口后半还有出手去下一点。正例的 zoom 与支撑脚描述都服务折膝机制，没有额外内容可写时省略 `step3`。反例新增的 `step3` 和收尾开始教换脚、下一次出手，成为第二教学主题，应在写稿复核时删去或改回本段主题。

### 正例：同一核心机制的必要支撑

```json
{
  "schema": "climbing_narration_script_v1",
  "principle_id": "drop_knee",
  "citation": "《示例书》p.12",
  "cues": [
    {"role": "hook", "text": "为什么折膝能让身体贴住岩壁？"},
    {"role": "step1", "text": "左脚压稳高脚点，给转髋提供支撑", "focus": ["lf"], "zoom": 1.8},
    {"role": "step2", "text": "膝盖向内向下转，髋部贴近岩壁", "focus": ["lf", "hips"], "focus_at": "peak"},
    {"role": "zoom", "text": "膝盖压向脚点，让髋继续贴近岩壁"},
    {"role": "principle", "text": "折膝通过转髋把重心带回支撑脚上方，减少手臂硬拉。"}
  ]
}
```

### 反例：把下一动作扩成第二教学主题

```json
{
  "schema": "climbing_narration_script_v1",
  "principle_id": "drop_knee",
  "citation": "《示例书》p.12",
  "cues": [
    {"role": "hook", "text": "为什么折膝能让身体贴住岩壁？"},
    {"role": "step1", "text": "左脚压稳高脚点，给转髋提供支撑", "focus": ["lf"], "zoom": 1.8},
    {"role": "step2", "text": "膝盖向内向下转，髋部贴近岩壁", "focus": ["lf", "hips"], "focus_at": "peak"},
    {"role": "zoom", "text": "出右手前先锁定，再准备下一次换脚"},
    {"role": "step3", "text": "右手锁定后立刻换高左脚，再出左手", "focus": ["rh", "lf"]},
    {"role": "principle", "text": "折膝后马上换脚上高，再用侧身出手完成下一段动作。"}
  ]
}
```

反例仍可能通过 JSON Schema；这里刻意用它说明契约校验与语义验收的分工，不把它当作机器应拒绝的契约反例。

## 技术主题的名称与来源

`id`、`name_zh` 与可选 `name_en` 是不同用途的元数据，不互相推导：

| 字段或记录 | 依据与边界 |
|---|---|
| `id` | 与上游已确认技术主题一致。项目索引只用于定位该项目产物，不因出现在一个项目就成为全局检索技术 id |
| `name_zh` | 当前 canonical 中文显示名，只能沿书源可回溯用语或明确用户更正写入；当前项目「反肩」的来源是用户更正，不是书源词条 |
| `name_en` | 只有书源或明确用户依据才写；没有依据就省略，不从中文标签自动翻译。本次「反肩」没有英文名称依据，因此省略此字段 |
| `citations[]` | 只证明引文实际支撑的那条原理。某页解释一般力学或另一技术，不等于它鉴定了当前中文名 |
| 上游 `superseded` | 保存被取代名称、当时确认与证据链；当前名称变化不回改历史，复跑沿用旧确认也不算新授权 |

具体边界：`fan_jian` 仅是当前项目索引，不登记成书源术语或全局技术 id；`drop_knee` 是折膝，不是反肩，不建立二者别名、ASR 纠错或中英文映射。检索不到「反肩」只能说明书源没有提供这个名称的依据，不能据此否定用户更正，也不能改用 `drop_knee` 冒充同义词。

schema 与 `write_principle.py` 机检字段形状、引文和页码，**不替名称来源做机检**。写草稿的人必须另核上游 manifest 的用户确认、superseded 链与书源命中；无法回溯的名称或英文名不写入。

## steps 的镜头元数据：缩放字段的裁决

旧技能有两套说法：难点讲解的原理没有缩放字段，口播契约却要求「每条 step 必填 `zoom`」。现在只有这一份：

| 字段 | 规则 |
|---|---|
| `focus` | 特写对准的部位，一个或最多四个：`lh` `rh` `lf` `rf` `hips` `com` `shoulders` |
| `zoom` | **可选**。特写的线性放大倍率，1.0–2.25（1 = 不放大；上限沿用旧三维分支的夹取范围）。缺省由讲解段渲染按它的设计决定 |
| `focus_at` | 可选，目前只有 `peak`（对准这一步的关键帧） |

- 写了 `zoom` 或 `focus_at` 就必须有 `focus`：没有对准部位，倍率和时刻没有意义。
- 这些字段只描述「这一句念到时画面看哪里」，随口播稿原样进 cue；本技能不计算镜头窗口。

## script：固定顺序的口播稿

```json
{"schema": "climbing_narration_script_v1", "principle_id": "drop_knee", "citation": "《攀岩圣经》p.81",
 "cues": [{"role": "hook", "text": "…"}, {"role": "step1", "text": "…", "focus": ["lf"], "zoom": 1.8}, …]}
```

- 顺序固定：`hook` → `step1` → `step2` → `zoom`（可选）→ `step3`（有三步时才有）→ `principle`。不存在的步骤和口令不占位。
- `zoom` 这一句当且仅当 `coach.cue` 存在，念的就是那句口令。
- `role` 唯一；镜头元数据只出现在 step cue 上；`text` 非空单行。
- 没有任何时长字段（`start` `end` `dur` `wav` 都会被拒）：时长一律来自合成后的实测，口播稿不估时。
- 顺序、唯一性与「有 `coach.cue` 才有 `zoom`」这三条 schema 表达不了，由 `write_principle.py` 的组装保证；
  消费方若要自己核，按这三条核 cue 序列。

## 与旧契约的取舍

| 旧写法 | 现在 | 原因 |
|---|---|---|
| 每条 step 必填 `zoom`；另一边没有缩放字段 | `zoom` 可选，范围写进 schema | 结束两套口径；缺省交给渲染 |
| `coach.cue` 不用时写 `null` | 不写这个键 | null 与缺省两义 |
| `source{book, page}` 只容一条，`book` 可写「通用生物力学」 | `citations[]` + `basis` | 多条引用；兜底与引用分开 |
| `citation` 手写 | 脚本按 `citations` 生成 | 来源条与引用不会各说各话 |
| `evidence` 记关节数据 | 删除 | 旧消费方没有代码读它；证据在 `pose/`、`holds/` 与 `crux/` 的契约里 |
| 口播稿是裸数组，原理没有版本号 | 带 `schema` 常量的对象；口播稿带 `principle_id` | 能机检版本，能对回依据的原理 |

## 硬上限与版面建议

schema 里的 `maxLength` 是硬上限（`hook` 40、`principle_short` 30、`principle` 150、`t` 16、`d` 60、
`coach.cue` 40、`quote` 500 字），用来挡住明显写坏的稿，不是排版目标。版面建议沿用旧契约，HUD 与字幕按它设计：
`hook` ≤18 字、`principle_short` ≤22 字、`principle` ≤60 字、`t` ≤8 字、`d` ≤20 字。

## 检索结果不是契约

`retrieve.py` 写出的 `knowledge/retrieval.md`（或 `.json`）是给智能体读的中间产物，字段可以随需要改：
JSON 里每段命中有 `book`、`title`、`page`、`page_to`（含上下文的页段）、`hit_pages`（真正命中的页）、
`chapter`、`keywords`、`score` 与 `text`（每页以 `[p.页码 · 章节]` 开头）。写引用时取 `hit_pages` 里的页码。
