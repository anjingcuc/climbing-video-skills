---
name: climbing-video-analysis-director
description: 固定机位攀岩/抱石视频的基础姿态与字幕分析编排、GRIP 全线岩点和逐肢三态接触、技术候选几何复核、用户难点确认、导演剪辑计划、剪映 staging/安装与核验。Use when 用户要「攀岩难点拆解导演」「GRIP 岩点接触复核」「crux 候选确认后出剪映草稿」「攀岩分析到剪辑计划」；输入需有源视频和线路颜色，可选用户指定难点。不适用：移动机位、纯姿态叠加成片（→ climbing-pose-analysis）、纯合集（→ climbing-collection-jianying）；本技能不负责口播原理撰写/TTS，也不生成 Three.js 动画，只衔接后续技能已完成的 anim3d final 与 narration。
---

# 攀岩视频分析与导演编排

把固定机位源片推进到**已核验的剪映草稿**。共享引擎完成确定性计算，本技能负责顺序、用户确认和契约门禁；不复制上游算法。

开始分析前读 [references/ANALYSIS-CONTRACT.md](references/ANALYSIS-CONTRACT.md)；选择难点和写 `plan.json` 前读 [references/DIRECTION.md](references/DIRECTION.md)。

## 硬边界

1. 只接固定机位单线路视频；源片以**原绝对路径 + 入出点**进剪映，源片零转码、不生成代理片或预切片段。
2. GRIP 全线岩点与逐肢接触先于技术命名。漏点、遮挡、低置信度是 `unknown`，不是 `off`。
3. `dyno` 必须在逐帧 `contact_evidence` 中有双脚同时明确 `off >= 0.20s`；旧 `contacts=false`、分数或口播均不能替代。
   用户指定的 dyno 同样要在 manifest 的 `selected[].refine` 里记下逐帧重算的 `both_off_frames / both_feet_off_s`。
   门禁通过只说明窗口里有腾空，不说明是双脚起跳：逐帧显示单脚起跳、扣点后才荡出双脚时，照实写进
   `evidence.naming_boundary`，口播不得说「双脚蹬墙跳起」（dyno_2400：右腿蹬直 → 左腿站直 → 扣点后双脚 off 0.33 s）。
4. 用户指定难点优先于候选分数；进入 `plan.json` 前必须完成用户对 1–3 个难点的确认。
   用户点名的是动作名时（「起步的 dyno」），先定位再确认：用运动学扫全片（重心上行速度峰、双脚同时 off 的片段）
   加教练同期口播找时间窗，并分清「线路上的实攀」和「教练在垫上的讲解示范」；两处都像时把各自的时间窗和证据摆给用户选，
   等不到答复就取完攀段里的那一下，并在 manifest 的 `superseded` 里写明被舍弃的另一个。
5. 口播原理/TTS 和 Three.js 制作交给后续技能。`plan.json` 对后续动画技能的引用只允许 `anim3d/<crux_id>/final/` 及其 MP4、同项目 `narration.json`。
6. `build-draft` 只写 staging；安装是独立显式步骤。已被剪映接管的草稿不得覆盖，换新草稿名。

## 输入与交付

**必需输入**：源视频路径、线路颜色（颜色名或 GRIP cluster id）。**可选输入**：用户指定难点的技术名/时间窗/描述、字幕词典、GRIP session、已完成的动画成品。

推荐目录：

```text
<project>/
  assets/或原始视频位置     源片，不转码
  plan.json                导演计划
  draft_assets/            标题卡
  anim3d/<crux_id>/final/  后续技能完成的动画 MP4
  anim3d/<crux_id>/narration.json
<work>/
  words.json / caps.json / captions.srt
  pose.json / analysis.json
  route.json / analysis_route.json
  tech_route.json / crux_candidates.json / crux_candidates_refined.json
  crux_manifest.json
  draft-timeline.json / draft-test/
```

`route.json` 必须同时含全线颜色 `candidate_holds` 与接触确认 `holds`；`analysis_route.json` 必须逐帧携带四肢 `on/off/unknown` 证据。字段与 manifest 格式见分析契约。

## CLI 与共享引擎

```bash
PY=<climb环境的python>
RUN=<本技能>/scripts/run.py
$PY $RUN --help
```

五个核心子命令是 `grip-route`、`mine-cruxes`、`refine-tech`、`build-draft`、`title-card`。另提供 `contact-v2`、`tech-holds`、`qa-strip`，以及 `transcribe`、`caption`（caption_fix）、`caption-llm`、`extract-pose`、`biomech`、`tech-moves`、`validate`、`install-draft`。

子命令后的参数**原样转发**，外部引擎退出码原样返回；`run.py <子命令> --help` 查看的是原引擎帮助。缺引擎时按错误提示安装对应技能或设置：

| 环境变量 | 默认目录 |
|---|---|
| `CLIMBING_DIRECTOR_CRUX_SCRIPTS` | `~/.agents/skills/climbing-crux-explainer-jianying/scripts` |
| `CLIMBING_DIRECTOR_POSE_SCRIPTS` | `~/.agents/skills/climbing-pose-analysis/scripts` |
| `CLIMBING_DIRECTOR_JIANYING_SCRIPTS` | `~/.agents/skills/climbing-collection-jianying/scripts` |
| `CLIMBING_DIRECTOR_PYTHON` | 当前 `run.py` 的解释器 |

共享实现只保留在原技能中；本目录只有适配器和本地契约检查。真实构建另需共享 `build_draft.py` 的既有依赖（ffprobe、course-compose 的 writer）。

## 可检查工作流

### 1. 登记输入并跑基础分析

记录源片绝对路径、显示宽高/旋转、线路颜色和可选用户难点。无法确认固定机位或线路颜色时先问，不猜测。

按上游环境要求运行：

```bash
$PY $RUN transcribe <video> -o <work>/words.json --dict DICT.md
$PY $RUN caption <work>/words.json -o <work>/captions.srt --json <work>/caps.json --dict DICT.md
$PY $RUN extract-pose <video> -o <work>/pose.json --model <model.pt>
$PY $RUN validate pose <work>/pose.json --min-detect 0.75
$PY $RUN biomech <work>/pose.json <work>/analysis.json
$PY $RUN validate analysis <work>/analysis.json --min-com 0.85
```

无口播可跳过 transcribe/caption，但后续不得为该源片虚构气口。可选 `caption-llm` 只改文本，不改时间轴。**完成**：两道上游 validate 通过，所需字幕/姿态/analysis 文件齐全。

### 2. 建立 GRIP 线路和三态接触

在无人或线路清晰帧完成 GRIP `analyze`，用 `edit --select <颜色组>` 固定选择并取得 `session/state.json`。GRIP 颜色只是候选，实际线路由接触确认；接触匹配允许使用其他颜色岩点，开放脚点不能被颜色过滤掉。

```bash
$PY $RUN grip-route <work>/analysis.json --grip-session <session/state.json> \
  --pose <work>/pose.json --route <颜色|cluster id|all> --out <work>/route.json \
  --analysis-out <work>/analysis_route_v1.json
$PY $RUN contact-v2 <work>/analysis_route_v1.json --fh <显示高> \
  --out <work>/analysis_route.json --anchors <work>/inferred_anchors.json \
  --report <work>/contact_v2_report.json [--review <work>/contact_review.json]
$PY $RUN check-contract route <work>/route.json
$PY $RUN validate analysis <work>/analysis_route.json --min-com 0.85
$PY $RUN check-contract analysis <work>/analysis_route.json
$PY $RUN qa-strip <work>/analysis_route.json <work>/route.json <源片> \
  --times <难点附近秒,逗号分隔> --out <work>/review/qa_<id>.jpg --anchors <work>/inferred_anchors.json
```

`contact-v2` 接在 grip-route 之后：垫子不是岩点，站立时双脚会被判 off 而触发 dyno 门；GRIP 漏检的小脚点、
掠过伪接触、跟踪跳到墙饰同样制造假 off。它只消除假 off（地面锚点 / 驻留推断脚点 / 掠过清理 / 离群保护），
unknown 保持 unknown。看报告里 `both_feet_off_frames before→after`，逐个核对推断脚点。

`--route all` 用于 spray wall / 胶带分线、岩点多色混排的墙面：全部颜色都是候选（`color="all"`、`cluster=-1`），
以接触确认决定哪些点进线路；每个岩点带 GRIP 颜色簇的 `color_hex`，三维场景据此还原真实岩点颜色。单色线路照旧写颜色名。

自动规则消不掉的**假 on**（大岩点 bbox 进入半径内的悬停脚、近墙处抬起却被 0.90×画高判成落地的脚）用 `--review`：
`contact_review.json` 每条 `{limb, t0, t1, status, [hold_id], [to_hold_id], frames_checked(≥2 帧), note}`，
按帧抽图核对后写入；它在所有自动锚点之后生效、不会被改回，每条改动留在逐帧证据的 `reviewed` 字段与报告里。
`unknown→off` 被拒绝——那是给 dyno 门禁伪造腾空证据。manifest 的 `evidence.pose_note` 要写明用了哪份复核。

抽帧核对难点附近的岩点框与接触圈（`qa-strip` 输出条带图）。**完成**：候选/确认岩点、contact_summary 和逐肢三态证据齐全；空确认线路停线复核。

源片在映射网络盘（如 Synology `Z:\`）上时：长时间读取它的作业（姿态提取、慢放渲染）运行期间不要再用别的进程打开它——
`Path.resolve()` / `os.stat` 在网络盘上会因文件锁抛 PermissionError（`[WinError 33]`），而 ffprobe/ffmpeg/.NET 的共享读取不受影响。
`extract_pose.py` 已在开头解析路径并对瞬态锁重试；契约检查改用不打开文件的 `GetFileAttributesW` / `WNetGetUniversalName` 兜底。
`build-draft` 用 `os.path.abspath` 保留盘符，不把 `Z:\` 改写成 UNC 路径；契约检查两边都归一后比较，不受影响。
渲染进程偶发卡在第一条读源片的 ffmpeg 上（十几分钟零输出）：直接结束该进程重跑即可，不要等。

### 3. 挖掘并几何复核候选

```bash
$PY $RUN tech-moves <work>/analysis_route.json <work>/tech_route_moves.json
$PY $RUN tech-holds <work>/analysis_route.json <work>/tech_route_moves.json <work>/route.json \
  --out <work>/tech_route.json --report <work>/tech_holds_report.json
$PY $RUN mine-cruxes <work>/analysis_route.json <work>/tech_route.json \
  --captions <work>/caps.json -o <work>/crux_candidates.json
$PY $RUN refine-tech <work>/analysis_route.json <work>/crux_candidates.json \
  -o <work>/crux_candidates_refined.json
```

`tech-moves` 只看骨架，不检测侧拉/反扣/勾脚（需抓握方向），站在垫子上的帧也会当成攀爬；`tech-holds` 用 GRIP 岩点几何补上 `rail_hang`（竖点侧挂）、`leg_hook`（腿侧伸勾点）、`barndoor_lean`（松手后髋向另一只手移），并把踩着点的 flagging、双手在点的甩脚重判。读它的 relabel 列表，逐条看 `orig_tech`。

将用户指定窗口加入同一复核输入；保留其用户来源，不靠加分冒充优先。逐项检查 `refine`，重判保留 `orig_tech`。2D 不能区分的细部位用可证据化名称（如「勾脚」），并做帧级视觉核查。**完成**：每个候选都有时间窗、几何数字和视觉结论；dyno 通过正向腾空门。

### 4. 让用户确认难点并冻结 manifest

向用户列出 1–3 个建议项及用户指定项：技术名、`t0/t1/t_peak`、证据、是否重判。用户指定项排在前面；低分不得将其淘汰。用户已明确难点时只澄清有歧义的窗口/命名，不重复推销候选。

按分析契约写 `<work>/crux_manifest.json`，记录 `user_directed`、有序 `selected` 和 `confirmation`。未确认不得进入导演计划。
`user_directed` 只列当前仍然有效的指令：被用户更正过的旧指令从里面移走，改记到 `superseded`（附原因）——
留在 `user_directed` 里而没有对应 `selected` 会被契约判为「用户指定难点未全部纳入」。

```bash
$PY $RUN check-contract crux <work>/crux_manifest.json \
  --analysis <work>/analysis_route.json
# 对每个 selected ID 导出唯一实例；tech 相同也不会覆盖
$PY $RUN export-crux <work>/crux_manifest.json --crux-id <crux_id> \
  -o <work>/crux_instances/<crux_id>.json
```

**完成**：每个用户 directive 都有对应 `origin=user` 选择，确认 ID 顺序一致；所有 dyno 都用 analysis 逐帧重算通过。实例文件的 `crux_id` 是后续 narration/scene/anim/anim3d 的唯一目录名，`paths` 是唯一路径映射；`tech` 只用于原理库复用。

### 5. 衔接后续动画成品

将 manifest、`crux_instances/<crux_id>.json`、route、analysis_route 和真实姿态交给后续口播/Three.js 技能；本技能到此不制作原理、TTS 或动画。收到并核验下列文件后才完成计划：

```text
anim3d/<crux_id>/final/           内含最终 MP4
anim3d/<crux_id>/narration.json   与最终音轨/时长一致的字幕
anim3d/review_<crux_id>/final/    可选：教练点评段（用户要「讲解之后加点评」时）
anim3d/review_<crux_id>/narration.json
```

`plan.json` 不引用中间 HTML、逐句 WAV、alignment、草稿动画或旧 `anim/` 产物。

### 6. 生成标题卡与导演计划

```bash
$PY $RUN title-card <project> --series <系列> --main <主标题> \
  --sub <副标题> --out draft_assets/title_card_v1.png
$PY $RUN check-contract plan <project>/plan.json \
  --analysis <work>/analysis_route.json --check-media
```

按导演契约组合 `hook → hook_anim → [title] → main → anim → replay → main…`；有教练点评段时在 replay 之后接 `role: "review"` 的点评段，再回 main。
标题内容改变就换 PNG 文件名。两条动画分支的完整口播都走剪映原生字幕轨，默认落在 88% 线；成片 HUD 有不同预留时在 plan 显式设置 `anim_subtitle_y`（像素偏移）。
`--analysis` 核对 plan 源片与 `analysis.meta.video` 是同一片；`--check-media` 只查存在性（源片在网络盘被别的程序锁住时，用不打开文件的方式核对存在性与盘符映射，不会因此误报缺失）。
逐条审阅 builder 打印的 `breath:` 调整：replay 的入点不能吸到动画前观众已看过的画面之前（否则一个词会听两遍）。
**完成**：结构、final/narration 白名单、气口 words、源片身份和素材存在性全过。

### 7. 构建 staging、显式安装、核验

```bash
$PY $RUN build-draft <project> <work> <新草稿名>
$PY $RUN check-contract staging <work>/draft-test --check-media
```

确认 builder 输出 `gaps=OK`，clip 数与 plan 段数一致，并逐条审阅 `breath:` 调整。需要安装时才执行：

```bash
$PY $RUN install-draft <work>/draft-test <新草稿名>
$PY $RUN check-contract staging <剪映草稿库/新草稿名> --check-media
```

最后请用户在剪映拖查切点、动画位置、字幕和标题卡；用户改过的草稿归用户所有。**完成**：导演契约 G1–G8 全过；只交草稿，不渲染整片。

## 失败处理与回归

- 缺引擎：按报错设置对应 scripts 环境变量；不要在本目录重建同名实现。
- 契约失败：修复上游数据或计划后重跑；不得把 `unknown` 改成 `off` 来放行 dyno。
- final/narration 未齐：停在后续技能交接，不构造可安装草稿。
- 修改本目录脚本后运行 `$PY -m pytest tests -q`。测试只用 mock/临时 JSON，不跑视频分析、渲染或剪映安装。
