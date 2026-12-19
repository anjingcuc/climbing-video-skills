---
name: climbing-boulder-explainer
description: 把教练口播的抱石线路视频剪成零转码剪映草稿：口播对齐、岩点/箭头标注、可选难点精讲段。触发：抱石讲解、抱石口播剪辑、V 线路讲解草稿。难度线路走 climbing-difficulty-explainer。
---

# 抱石讲解 · 教练原声与证据 → 零转码剪映草稿

交付形态是**剪映草稿**：教练原声、原生字幕与可编辑叠加图层，可插用户确认的难点精讲段。入口只做阶段选择与拼装，不渲染整片。

## 前置

- 使用项目内本地副本，按名编排 media-prep、transcribe、pose-tracking、grip-contact、explain-render（标注引擎与 Guard）与 jianying-draft；可选 narration、crux-breakdown。
- 写清单或拼装前读 [references/boulder-style.md](references/boulder-style.md)；标注引擎归 climbing-explain-render，按技能名调用，不保留副本；视觉归其 boulder 样式。
- 引擎、tokens、字体与草稿库使用显式参数或运行工作区环境；脚本参数以其 `--help` 为准。

## 步骤

1. **源片**：调 media-prep 核对 identity，后续只用 local_copy；双源片以实攀为主片。判据：身份记录 match=true。
2. **转写**：调 transcribe 出 transcript/cues/subtitles/terms。判据：词时间单调，口播术语已抽查。
3. **姿态**：调 pose-tracking 完成 extract → select → biomech 与检查。判据：主跟踪是攀岩者；motion 与重心流动有本片 biomech。
4. **接触**：调 grip-contact 完成 holds → contacts → check。主片静态 PNG 不必 reveal；可选难点段须另跑当前线路 reveal 与检查。判据：契约通过，unknown 不当 on 或 off。
5. **口播对齐**：按 climbing-explain-render 的 annotations 契约声明「口播句 → 岩点 id → 方向」，调该技能的 `align_narration.py` 解析 cue/contact 锚点；需要书源时调 narration。判据：动作项有解析后的 t0/t1 与 _anchor，无手写表演时间。
6. **主片标注与 Guard**：调 climbing-explain-render 的 `annotate.py` 生成含 `wall_image` / `hud_image` 的 overlay_plan 与兼容 `image`；需要人物防遮挡时，调该技能的 `climber_occlusion.py main` 只烘焙墙面层，取得派生 `media.json`、HUD-only 计划与实测审计。判据：双层齐全或旧单层，image 不补缺层；端点、facing 证据、像素与图例可复核。
7. **可选难点精讲**：调 crux-breakdown 完成候选、复核与**用户确认**，再出 narration 和段计划；explain-render 以 boulder 样式渲染并显式传 `--reveal <项目>/holds/reveal.json`，随后执行 crux Guard。原片保色，R 限制叠加，E 服务证据与取景。判据：`segments/<crux_id>/` ready、meta.style=boulder、occlusion_audit 完整通过且匹配 final，旁线无显色或 hold 锚定箭头。
8. **章节计划**：按 boulder_draft 契约写 `draft/boulder.json`，用 `scripts/build_plan.py` 生成 chapter_plan_v1。判据：标注只落 main，ready 媒体原样接入；读取失败 2，语义冲突 1。
9. **装配与验收**：交 jianying-draft 依次 audit plan → build → audit staging → install。判据：审计与零转码检查通过，用户在剪映拖查字幕、切点和标注。

## 契约

- 本入口持有 boulder_draft；抱石标注清单由本入口声明，annotations 与 overlay_plan 契约归 climbing-explain-render，字段和时间/坐标口径见该技能的 references/annotation-engine.md。
- 输出 plan 复用 jianying-draft 的 chapter_plan_v1；其它输入只认生产者契约，失败不写目标。

## 分支

- 写清单的规划、力/流动/接触的取舍与原理条排版：读 references/boulder-style.md 的「写清单的规划规则」；横屏 9:16 追踪与攀岩者零遮挡见该文「追踪与防遮挡」。
- 主片静态 PNG 与难点逐帧渲染的分工及 P0 边界：读该文「草稿拼装」和 crux-breakdown 的 direction。
- 封面与三平台文案另调 climbing-cover。

## 核对

- 技能测试通过；动作标注有口播或接触锚点，主片箭头从真实岩点轮廓出发，unknown 不冒充接触。
- 难点原片保色，R 外无显色或 hold 锚定箭头，motion 有姿态证据；主片分层计划只把 HUD 交给可编辑叠加轨，Guard 派生媒体有独立描述与实测遮挡审计。
- plan、staging、安装审计全过，无 KFTypeAlpha；用户已拖查。

## 排错

- cue、稳定接触、标签遮挡与 citation 是标注引擎的门禁，见 climbing-explain-render 的 annotation-engine 排错；书源、ready 段或身份问题按 boulder-style 回到对应步骤。不改证据或生成后的 plan 凑门禁。
