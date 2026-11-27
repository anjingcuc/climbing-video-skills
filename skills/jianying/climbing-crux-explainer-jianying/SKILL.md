---
name: climbing-crux-explainer-jianying
description: 攀岩难点讲解总编排：组合 climbing-video-analysis-director、climbing-technique-narration 与第三步——默认 climbing-pose-overlay-explainer（真实攀爬分段慢放 + 骨架/接触/岩点/箭头叠加 + 可选的教练点评段）；climbing-scene-3d-animation（Three.js）与 climbing-gen-angle-explainer（MAGI-2 换机位）是有幻觉风险的可选分支，用户明确要求才做——把固定机位攀爬视频做成克隆音色口播的零转码剪映草稿。Use when 用户要「攀岩难点讲解」「真实攀爬加慢动作/骨架叠加」「难点讲解剪映草稿」「讲解之后加教练点评/纠错」「保姆级精讲」；只做单一阶段时直接调用对应子技能；纯合集→climbing-collection-jianying。
---

# 攀岩难点讲解 · 子技能组合入口

本技能只编排，不复制子技能的流程、算法或阈值。

```text
源视频 + 线路颜色 + 可选用户难点
  → climbing-video-analysis-director      route / analysis_route(v2) / confirmed crux_manifest
  → climbing-technique-narration          principle / 逐 cue WAV / narration_timed
  → 第三步三选一（每个难点）：
      A  climbing-scene-3d-animation       Three.js final MP4 + narration        （可选分支）
      B  climbing-pose-overlay-explainer   真实攀爬分段慢放 + 姿态叠加 MP4 + narration
         └ 可选：教练点评段（做得好的 + 可以改进的，现状 + 正确做法，逐条带书源）
      C  climbing-gen-angle-explainer      MAGI-2 换机位生成镜头 + PiP 真实机位 + 构图锚定 HUD MP4 + narration
  → climbing-video-analysis-director      plan / staging / 新剪映草稿
  → climbing-cover-xhs
```

选 A、B 还是 C：**默认走 B**（用户 2026-11-27：三维与视频生成都有幻觉，"老老实实用真实影像叠加"，暂时不做 3D 动画和视频生成）。
用户要三维原理动画、且 GLB 资产与许可齐全 → A；用户要「换个角度看难点」、嫌三维人物假但仍想看固定机位看不到的细节 → C——
两者都是**可选分支，未经用户明确要求不做**。B 是完整交付路径，不是 A 的 preview；用户说「暂时不做动画版本」时只做 B。
C 的主画面是**示意重构**（常驻「AI 生成机位 · 示意」标识，右上 PiP 同步真实机位），口播里的数字仍只来自姿态数据。
两条都要（双版本）时，**分析、口播、beats.json 只做一份**，各建一个项目目录（如 `crux-<片>-2d` / `-3d` / `-gen`：`anim3d/<crux_id>/` 路径每个项目只能指一条成片），
共用同一组 cue WAV 与同一张分段慢放表（B 的 `gen_explainer`、A 的 `build-data --flow-beats` 与 C 的 `real` 子命令读同一个 `flow_retime.py`）。

用户要「讲解之后加一段教练点评」时，点评段属于 B（同一个生成器的 `kind: "review"`），在草稿里接在难点回放之后；A、C 没有点评段。

## 硬边界

- 必需：固定机位视频、线路颜色；可选：用户指定难点及时间窗。
- 源视频只以绝对路径+入出点进剪映，源片零转码；只交草稿和封面，不渲染整片。
- 三态接触、dyno、书源、口播、场景/叠加规则的事实源在对应子技能；此处不重复定义。
- A 的正式动画必须经 `gen_anim3d` 加载有许可记录的 GLB；procedural 角色只能标 preview。
- B 的成片只用真实关键点与 GRIP 几何，不合成身体；机位 locked-off，口播走原生字幕。
- C 的生成镜头是示意重构：每镜先过 `check_shots.py`（人体检出、HUD 遮挡）再进合成，成片常驻「AI 生成机位 · 示意」标识且 PiP 真实画面全程同步；参考素材守 MAGI-2 媒体约束，meta 记录每镜 prompt/URL 可追溯。
- 口播里的发力归因必须有运动学证据（哪条腿先伸直、伸展比怎么变），不能只按「哪只脚还在墙上」推断。

## 执行顺序

1. **分析、定位并确认难点**：`climbing-video-analysis-director`。接触链跑
   `grip-route → contact-v2 → tech-moves → tech-holds → mine-cruxes → refine-tech`，
   并用 `qa-strip` 抽帧核对难点窗口的岩点框与接触圈。
   **定位真实难点**：用户点名的动作先用运动学扫全片（重心上行速度峰、双脚同时 off 的片段）加教练同期口播定位，
   并分清「线路上的实攀」和「教练在垫上的示范」——dyno_1124 第一版把垫上讲解当成了难点，整条链白做一遍。
   完成：上游姿态门禁通过；route 同时有候选/确认点；analysis_route 过 contact-v2 且逐肢 on/off/unknown；
   crux_manifest 已确认，每个 selected ID 已 `export-crux`。未确认难点不进入后续。
2. **原理与完整口播**：对每个已确认难点调用 `climbing-technique-narration`。完成：
   principle 可回溯或明确通用力学；script/enriched 的 role/text 完全一致；每句 WAV/dur 齐全；
   `narration_timed.json` 已生成（B 的时间轴）。口播的动作分解与第一技能的关节数据一致。
3. **第三步（A 或 B，每个难点）**
   - A `climbing-scene-3d-animation`：完成 scene/资产许可齐全、正式 Three.js MP4 带完整口播、
     时长与 meta 一致、开场/特写/结尾抽帧通过、关节级穿模门禁通过。
   - B `climbing-pose-overlay-explainer`：完成 beats.json、`retimed.mp4` 帧数 = 时间轴、
     hyperframes check 0 error、每个节拍整位攀岩者与相关岩点在画面内、**抽帧里箭头/标签/HUD 真的画出来了**、
     成片带音轨且静音段落在句间、底部有原理来源。用户要点评时再出点评段（check 0 error、清单逐条点亮、每条要改的有「正确做法」）。
   - C `climbing-gen-angle-explainer`：完成 shots.json（一句一镜、相邻机位不同）、`real/retimed.mp4`（PiP 来源）、
      每镜 `gen/<id>/<role>.mp4` 抽帧目检机位/动作/外观、`check_shots.json` 全部 pass、hyperframes check 0 error、
      抽帧里 PiP 骨架贴身且步骤卡/引线/箭头/机位标识真的画出来了、成片带音轨且时长 = meta，交付到 `anim3d/<crux_id>/final/`。
      单镜生成实测 10–15 分钟：`gen --jobs 3` 并行，先 `--only` 出一镜看效果再放全量。
4. **导演组装**：回到 `climbing-video-analysis-director`，只引用 `anim3d/<crux_id>/final/`
   和其 narration（点评段引用 `anim3d/review_<crux_id>/final/`）。完成：plan/staging 契约通过、`gaps=OK`、媒体齐全；
   安装一律使用新草稿名，上一版草稿保留。
   A、B、C 的完整口播都走剪映原生字幕轨，默认 88% 线；HUD 预留不同才设置 `plan.anim_subtitle_y`。
5. **封面**：走 `climbing-cover-xhs` 的「从难点视频取帧」分支：在每个难点 `t_peak` 抽帧并预裁 3:4 →
   起草主文案备选（对句/悬念/单点口令）→ 用户选定主文案与源图后再生成 → 核对模型自加的标注与该帧
   接触事实一致。完成：用户接受某一版，输出 3:4 封面。

## 共享项目布局

```text
<project>/
  knowledge/principles/      口播技能（principle 的 evidence 里记关节数据等发力证据）
  narration/<crux_id>/       口播技能：script、逐 cue WAV、enriched、timed、preview
  narration/review_<crux_id>/  教练点评稿的逐 cue WAV 与时间轴
  scene/<crux_id>/           A：scene/camera/routes/avatar/assets
  anim/<crux_id>/            A：姿态与口播时间轴数据；B：beats.json + 重定时素材 + hyperframes 合成；
                             C：shots.json/beats.json + real/（PiP 真实层）+ shots/（适配后的生成镜头）+ 合成
  anim/review_<crux_id>/     B：教练点评片的 beats.json + 重定时素材 + 合成
  refs/<crux_id>/  gen/<crux_id>/   C：MAGI-2 参考片段/关键帧、生成原片、gen.json、libtv 画布绑定
  anim3d/<crux_id>/          final MP4 + narration.json + meta.json（A、B、C 同一契约路径）
  anim3d/review_<crux_id>/   教练点评片 final + narration.json + meta.json
  plan.json  draft_assets/  covers/
<work>/
  pose/analysis/route/analysis_route/tech_route/caps/crux_manifest/crux_instances
```

## 兼容与失败处理

本目录 `scripts/` 是子技能适配器共享的已验证实现（grip_route、contact_v2、tech_holds、
mine_cruxes、refine_tech、flow_retime、gen_anim、build_draft 等）；**工作流事实源在子技能，不在旧文档**。

任一子技能契约失败就停在该阶段：缺 GLB/许可、缺口播、Three.js 检查失败、重定时帧数不符、
C 的镜头未过抽帧校验都不得用 preview 或半成品冒充 final。已有项目和旧草稿保留；更新安装新草稿名。

发飞书时成片超过约 25 MB 会被拒收：交付用 CRF 27 的压缩副本（约 3–7 MB），原片留在项目目录。
