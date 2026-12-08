---
name: climbing-boulder-explainer
description: 把教练口播的抱石线路视频剪成零转码剪映草稿：口播对齐、岩点/箭头标注、可选难点精讲段。触发：抱石讲解、抱石口播剪辑、V 线路讲解草稿。难度线路走 climbing-difficulty-explainer。
---

# 抱石讲解 · 教练原声与证据 → 零转码剪映草稿

交付形态是**剪映草稿**：教练原声为主，原生字幕、可编辑岩点/箭头叠加图层与书源原理来源条，可插难点精讲段。入口只做阶段选择与拼装，不渲染整片；编排由智能体完成，脚本不 import 其它技能。

## 前置

- 按名调用：climbing-media-prep（源片）、climbing-transcribe（转写）、climbing-pose-tracking（姿态）、climbing-grip-contact（岩点与接触）、climbing-jianying-draft（装配）。需要书源原理时调 climbing-narration；需要难点精讲段时调 climbing-crux-breakdown 与 climbing-explain-render。
- 抱石箭头视觉只有一个来源：climbing-explain-render 的 **boulder 样式**；本入口静态草稿的标注规则见 references/boulder-style.md。写标注、改几何、加力量流动或原理条前必读它。
- 本入口脚本需要 Python 3.8+、jsonschema；annotate.py 另需 Pillow，并用显式 `--tokens` 读取 climbing-explain-render 的 `assets/tokens.json`（外部设计资产，不是脚本依赖）。字体用 `--font`，回退环境变量 `CLIMBING_BOLD_FONT`；其它引擎路径见运行工作区 AGENTS.md，均用各能力的显式参数或环境变量。
- 只写项目目录的 `draft/`：annotations.json、annotations.aligned.json、overlay_plan.json、assets/、boulder.json、plan.json；上游产物各归其能力目录。

## 步骤

1. **源片准备**：调 climbing-media-prep `copy` 进 `assets/`。判据：identity.json 每条 `match=true`，后续只用 local_copy。两条源片时以实攀那条为主片；垫上无墙分解只留口播与字幕，不画墙上箭头。
2. **转写**：调 climbing-transcribe 产出 subs/transcript.json、cues.json、subtitles.srt、terms.json。判据：词时间单调，口播术语已抽查。
3. **姿态**：调 climbing-pose-tracking `extract → select → biomech`，再跑三项 check。判据：主跟踪是攀岩者，biomech.json 通过门禁。motion 箭头或重心流动需要它，不能拿旧 pose.json 代替。
4. **岩点接触**：调 climbing-grip-contact `holds → contacts → check`。抱石不必 reveal。判据：holds.json 与 contacts.jsonl 通过门禁；unknown 不当 on 或 off。
5. **口播对齐**：按 contracts/annotations.schema.json 写 draft/annotations.json；先用源片帧与接触日志核对「口播句 → 岩点 id → 方向」。动作标注声明 cue 或 contact，不手写表演时间。需要书源依据时调 climbing-narration 检索并写原理，把 principle_short 与 citation 放进 flow.principle；教练原声不需要 TTS。运行：
   `python <本技能>/scripts/align_narration.py <项目>/draft/annotations.json --transcript <项目>/subs/transcript.json --contacts <项目>/holds/contacts.jsonl --output <项目>/draft/annotations.aligned.json`
   判据：退出码 0；每条动作标注有解析后的 t0/t1 与 _anchor，没有 manual。
6. **标注**：运行 `python <本技能>/scripts/annotate.py <项目>/draft/annotations.aligned.json --holds <项目>/holds/holds.json --biomech <项目>/pose/biomech.json --contacts <项目>/holds/contacts.jsonl --output <项目>/draft/overlay_plan.json --assets-dir <项目>/draft/assets --tokens <climbing-explain-render 的 tokens.json> [--font 字库]`。label_placement.py 是它共用的本地标签几何。判据：overlay_plan 过契约；每个标注窗口是一张 1080×1920 PNG；箭头端点、接触证据与图例可复核。
7. **可选难点精讲段**：调 climbing-crux-breakdown 完成候选、几何复核与**用户确认**，再书源口播、段计划；调 climbing-explain-render 以 boulder 样式渲染。判据：segments/<id>/ 有 ready 的 final.mp4、meta.json、beats.json；meta.style=boulder。没有用户确认不得插入。
8. **章节计划**：按 contracts/boulder_draft.schema.json 写 draft/boulder.json（源片、原始章节、overlay_plan、可选 explains），运行 `python <本技能>/scripts/build_plan.py <项目>/draft/boulder.json --project <项目>`。判据：写出 draft/plan.json（chapter_plan_v1）；标注只落 main，不在 hook 重放；讲解段 meta 的媒体描述被原样接入。
9. **草稿装配**：把 plan 交给 climbing-jianying-draft：audit_draft.py --plan → build_draft.py → audit_draft.py staging --plan → install_draft.py。判据：三处审计退出码 0，暂存与安装后都零转码；请用户在剪映拖查。

## 契约

- 输入 `draft/annotations.json`：抱石标注清单，`contracts/annotations.schema.json`；对齐后的 annotations.aligned.json 仍用同一契约。
- 中间 `draft/overlay_plan.json`：叠加图层计划，`contracts/overlay_plan.schema.json`；记录标注窗口、PNG 与箭头端点。
- 输入 `draft/boulder.json`：抱石草稿清单，`contracts/boulder_draft.schema.json`。
- 输出 `draft/plan.json`：章节计划，字段只由 climbing-jianying-draft 的 chapter_plan_v1 定义。
- 消费其它契约：media-prep / identity；transcribe / transcript、cues；pose-tracking / biomech；grip-contact / holds、contacts；explain-render / segment。字段时间与坐标口径见 references/boulder-style.md。
- 退出码：align_narration.py、annotate.py 为 0/2；build_plan.py 为 0/1（不合规）/2（读不了）。失败均不写目标 JSON。

## 分支

- 力、张力、重心流动、接触药丸、原理条的证据与画法：读 references/boulder-style.md 的「标注规则」。
- 标注窗口为什么拆章、静态 PNG 与讲解段逐帧 boulder 的分工：读 references/boulder-style.md 的「草稿拼装」。
- 封面与三平台文案不在本入口，另调 climbing-cover；焦点词与草稿主题一致。

## 核对

- [ ] `PYTHONDONTWRITEBYTECODE=1 python -B -m unittest discover -s skills/entries/climbing-boulder-explainer/tests` 全过
- [ ] 所有动作标注有口播或接触锚点；箭头从真实岩点轮廓出发，未知不冒充接触
- [ ] 没有骨架、支撑三角或整片转码；流动带有图例，原理有页码或写「通用生物力学」
- [ ] plan、staging、安装三处审计全过；无 KFTypeAlpha；用户已拖查字幕、切点与标注

## 排错

- cue 找不到、接触不稳定、标签遮挡、原理页码、ready 段或身份记录缺失：按 references/boulder-style.md 的「排错」回到对应步骤，不改证据凑门禁。
