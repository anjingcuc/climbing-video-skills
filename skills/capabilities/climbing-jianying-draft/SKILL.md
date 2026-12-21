---
name: climbing-jianying-draft
description: 把章节计划装配成零转码剪映草稿：原生文本轨字幕、关键帧、staging、安装与核验。触发：剪映草稿、安装草稿、staging、草稿核验。被抱石/难度讲解与合集复用。
---

# 剪映草稿装配 · 章节计划 → 零转码剪映草稿

唯一装配路径是一份 plan、一个 writer、一份审计。入口把各自的 `draft/plan.json` 交到这里；本技能不探测、不转写、不渲染、不转码，也不在 writer 里重拆字幕。

## 前置

- 输入是合规的 `chapter_plan_v1`。媒体描述来自 `climbing-media-prep`，字幕条与词级账本来自 `climbing-transcribe`，讲解段成片来自 `climbing-explain-render`；本技能只消费这些产物。
- 横屏源要在竖屏画布上填满而不留黑边，由入口在源上加 `fit`（缩放与位移写进片段，零转码，剪映里可改）；竖屏源不写。算式与锚点见 `references/plan-contract.md`。
- Python 3.8+、`jsonschema` 与 `jieba`。有 Pillow 且新青年体文件可读时按真实字体测宽，否则保守估算；脚本只读 JSON，不开打媒体。
- 草稿库由 `--drafts-root` 或 `CLIMBING_JIANYING_DRAFTS` 给出。可选 `CLIMBING_SUBTITLE_FONT` 让字体声明与测量共用新青年体；本机位置见运行工作区依赖表。
- 只写项目 `draft/staging/` 与 `draft/install.json`。草稿名必须未被使用；剪映在运行时安装器自己关掉它（先正常关闭，3 s 没退再强制结束，装完不重开），不要为此问用户——`--no-close-jianying` 可关掉这一步。

## 步骤

脚本位于本技能 `scripts/`：`audit_draft.py` 审，`build_draft.py` 建，`install_draft.py` 装；`jianying_writer.py` 只被它们共用，不单独运行。

1. **校验 plan**（媒体未齐可加 `--skip-media`）：
   `python scripts/audit_draft.py --plan <项目>/draft/plan.json`
   完成判据：退出码 0；不合规时逐条带位置，未通过不进入装配。合集 plan 的 `evidence` 也在此核对当前 SHA-256。
2. **建成暂存草稿**：
   `python scripts/build_draft.py --plan <项目>/draft/plan.json [--name 草稿名]`
   完成判据：退出码 0 且输出 `audit: 通过`；staging 有三份剪映 JSON 与 `timeline.json`，plan 不合规时不写目标。
3. **独立审计 staging 与媒体哈希**：
   `python scripts/audit_draft.py <项目>/draft/staging --plan <项目>/draft/plan.json`
   完成判据：退出码 0。除轨道、关键帧、媒体、证据和底框外，每条字幕至多 2 行、文本保真、保护原子不跨行；完整口径见 `references/draft-gates.md`。
4. **安装到新草稿名**：
   `python scripts/install_draft.py <项目>/draft/staging --name <草稿名> --drafts-root <草稿库> --plan <项目>/draft/plan.json`
   完成判据：退出码 0，草稿库三份 JSON 与首页索引均更新，`draft/install.json` 记录位置（关过剪映的话另有 `jianying` 报告）。预演加 `--dry-run`（只报告剪映在不在运行，不关）；媒体或证据 SHA 变化等安装前审计不过就不写入。
5. **交给人核验**：用户在剪映打开草稿，拖查切点与气口、字幕缺句/语义、讲解段位置和关键帧，再由用户导出。完成判据：用户确认可打开、可编辑且内容正确；自动审计不替代人工审看，也不证明 ASR 语义或长静音准确率。

修订或重装换一个新草稿名再走 2–4。剪映打开过的草稿归用户，不覆盖。

## 字幕责任边界

- producer 负责拆条；writer 只在既有字幕条内部折行防溢出，不改字幕条数量、起止或除布局换行外的字符。
- 单条最多 2 行。普通长文折到三行以上、URL/邮箱/连续英文或数字等保护原子跨行，draft audit 均拒绝；原子自身超宽时 writer 明确失败，不按字硬切。
- 这些门只支持布局、文本与保护原子合规结论。语义/ASR 正确率另行审听，长静音指标由 producer 按有效切点证据另报；不得由草稿 PASS 推导。

## 契约

- `contracts/chapter_plan_v1.schema.json` 是唯一章节计划 schema，输入为 `<项目>/draft/plan.json`。
- 输出为 staging 三份剪映 JSON、`timeline.json` 与安装后的 `draft/install.json`；字段索引见 references，不在入口复述。

## 分支

- 写 plan、迁移旧 plan 或排查 plan 报错：读 `references/plan-contract.md`。
- 装配或验收字幕，查两行、保护原子、文本保真与共享测量：读 `references/draft-gates.md`。
- 动 writer/装配，查气口、坐标、进度条、零转码、草稿库或实机故障：读 `references/jianying-notes.md`。

## 核对

- [ ] plan、build、staging 与安装前审计均退出码 0，build 输出 `audit: 通过`。
- [ ] 媒体使用绝对路径且 sha256 相符，合集 evidence 的当前哈希也相符；项目与草稿库没有媒体副本；footage 铺满，叠加图层同轨不重叠；声明了 `fit` 的源，其片段的缩放与位移经审计复算。
- [ ] Subtitles 是原生文本轨；每条至多 2 行，逐行/底框不超宽，文本保真且保护原子完整。
- [ ] 无 `KFTypeAlpha`，进度条使用可编辑原生关键帧；安装记录完整。
- [ ] 用户已在剪映拖查；布局合规与语义/长静音评估分别记录，没有笼统写成「准确率 100%」。

## 排错

- `plan 不合规，未装配`：按位置修 plan；`schema:` 开头的是形状错误。
- 字幕超过 2 行或原子跨行：回 producer recut 后重新装配；不用 writer 拆条或硬切。
- 文件不存在、哈希不符、旧 `words.json`、草稿已打开或草稿库问题：按 `references/jianying-notes.md` 与 `references/plan-contract.md` 的对应表处理。
