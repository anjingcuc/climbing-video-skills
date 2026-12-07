# AGENTS.md · climbing-video-skills 仓库

本仓库是攀岩视频技能族的公开发布仓库，结构参考
[mattpocock/skills](https://github.com/mattpocock/skills)：技能按管线阶段放在
`skills/<分类>/<技能名>/`，每个技能目录以 `SKILL.md` 为入口（frontmatter 含
`name`/`description`），配套脚本与参考文档同目录存放。

日常运行用的**权威源**是本机的 `~/.agents/skills/`（智能体实际加载的位置）；
本仓库是它的发布镜像。

## 维护流程

1. 改技能：先改 `~/.agents/skills/<name>/`，跑该技能的测试（`pytest`），确认可用。
2. 同步进仓库：把整个技能目录复制到对应的 `skills/<分类>/<name>/`
   （排除 `__pycache__/`、`.pytest_cache/`、`*.pyc`）。
3. 本地校验：`python scripts/check_skills.py`（CI 同款，frontmatter 与目录名一致性）。
4. 提交推送：一条变更一条 commit，message 用 `技能名: 改了什么`。

## 分类归属

新增技能时按管线阶段归入：`analysis`（看懂视频）→ `narration`（讲出来）→
`visuals`（画出来）→ `jianying`（组装）→ `covers`（封面）。跨阶段的总编排技能
（如 crux-explainer）归 `jianying`。

## 发布纪律

- 不入库：任何密钥/凭据、书源 PDF 及其提取内容（版权）、模型权重等大文件、
  视频与成片等运行产物。
- 技能内引用的外部依赖（GRIP、IndexTTS2、Blender、剪映、libtv）保持路径可配置，
  不把个人机器路径写成唯一选项。
- `SKILL.md` 的 `name` 必须等于目录名，`description` 必须含触发词与适用边界。

## Agent skills

### Issue tracker

Issues live in this repo's GitHub Issues (`anjingcuc/climbing-video-skills`), via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-role vocabulary (`needs-triage` / `needs-info` / `ready-for-agent` / `ready-for-human` / `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` at the repo root, ADRs under `docs/adr/`. See `docs/agents/domain.md`.
