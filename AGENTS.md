# AGENTS.md · climbing-video-skills 仓库

本仓库是攀岩视频技能族的公开发布仓库，结构参考
[mattpocock/skills](https://github.com/mattpocock/skills)：技能按管线阶段放在
`skills/<分类>/<技能名>/`，每个技能目录以 `SKILL.md` 为入口（frontmatter 含
`name`/`description`），配套脚本与参考文档同目录存放。

日常运行用的**权威源**是本机的 `~/.agents/skills/`（智能体实际加载的位置）；
本仓库是它的发布镜像。

## 维护流程

一条变更按固定顺序走完五步：改 → 测 → 装 → 校验 → 提交。

1. 改：在仓库里改 `skills/entries/<name>/`（入口）或 `skills/capabilities/<name>/`
   （能力），不要直接改安装副本。
2. 测：`python -m unittest discover scripts/tests`（仓库工具自身的测试，标准库
   unittest，不需要 pytest），再跑该技能自己的测试。
3. 装：`python scripts/install.py`（全部）或 `python scripts/install.py --skill <name>`
   （单个）。它把技能镜像到 `~/.agents/skills/<name>/`（排除 `tests/`、`__pycache__/`、
   `.pytest_cache/`、`*.pyc`），并写安装清单 `~/.agents/skills/.climbing-skills-install.json`。
4. 校验：`python scripts/check_skills.py`（套件规则，CI 同款）和
   `python scripts/install.py --check`（安装副本与仓库逐文件哈希一致，漂移即非零退出）。
5. 提交：一条变更一条 commit，message 用 `技能名: 改了什么`。

安装脚本带同名保护：目标目录已存在、又不在安装清单里（旧技能、手工拷贝的目录）时拒绝
覆盖；确认无误再用 `--replace`，它先把该目录完整 zip 到 `--backup-dir`（默认取环境变量
`CLIMBING_SKILLS_BACKUP_DIR`，否则 `~/.agents/skills/.climbing-skills-backup/install/`）再覆盖。
`--check` 只把「已安装但仓库没有的 `climb*` 目录」列为 extra 提示，`--strict` 才算失败。

打包在运行工作区做（`tools/package_climbing_skills.py --repo <仓库路径>`）：先跑第 4 步的
两条命令，再从仓库的 `skills/entries`、`skills/capabilities` 出 `.skill` 包。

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
