# AGENTS.md · climbing-video-skills 仓库

本仓库是攀岩视频技能体系的**权威源**（GitHub `anjingcuc/climbing-video-skills`）：技能的源码、契约 schema、测试与决策记录都只在这里改、在这里提交。智能体实际加载的 `~/.agents/skills/<name>/` 是安装脚本生成的**安装副本**，只读；`~/.dsh/skills/` 下不放本体系的技能。旧口径「`~/.agents/skills` 是权威源、本仓库是发布镜像」已反转，理由见 [ADR 0003](docs/adr/0003-single-repo-as-source-of-truth.md)。

用词以仓库根的 [GLOSSARY.md](GLOSSARY.md) 为准；要改技能模型或写决策记录时，先读 `docs/agents/domain.md`。

## 布局

```
skills/
  entries/<name>/         入口技能：一种交付物一个目录
  capabilities/<name>/    能力技能：一种可复用能力一个目录
    SKILL.md              入口：frontmatter（name、description）+ 正文
    references/           参考文档，只一层；每个文件都在 SKILL.md 里点名并写明何时读
    scripts/              本技能自己的引擎入口
    tests/                测试与契约夹具；不进安装副本，也不进包
    contracts/            产出契约的技能有：契约 <契约名>.schema.json，一契约一份（能力技能，以及产出清单类产物的入口）
  analysis/ narration/ visuals/ jianying/ covers/    旧镜像，迁移结束前原样保留
scripts/install.py        两个目录组 → 智能体技能目录的安装副本；--check 做哈希比对
scripts/check_skills.py   套件级校验
docs/adr/                 架构决策记录
GLOSSARY.md               术语表
```

安装与打包只读 `skills/entries/` 与 `skills/capabilities/`。两个目录组的细则与契约约定见 [skills/entries/README.md](skills/entries/README.md)、[skills/capabilities/README.md](skills/capabilities/README.md)。

## 维护流程

在仓库里改；每条变更按下面的顺序走完再开始下一条：

1. **改技能**：改 `skills/entries/<name>/` 或 `skills/capabilities/<name>/`。
2. **测试**：跑该技能的 `tests/`，全过；改了 `scripts/` 下的工具，再跑 `python -m unittest discover scripts/tests`（仓库工具自身的测试，标准库 unittest，不需要 pytest）。
3. **安装**：`python scripts/install.py`（只装一个用 `--skill <name>`），再跑 `python scripts/install.py --check`，退出码 0 即安装副本与仓库零漂移。安装副本排除 `tests/` 与缓存，安装清单写在 `~/.agents/skills/.climbing-skills-install.json`。
4. **校验**：`python scripts/check_skills.py`，退出码 0。它查技能的写法：name 等于目录名、description 不超过 150 字、`SKILL.md` 不超过 120 行、references 只一层且被点名、无孤儿文件、无缓存、无个人机器绝对路径；规则以脚本为准。
5. **提交**：一条变更一条 commit，message 用 `技能名: 改了什么`。

安装脚本带同名保护：目标目录已存在、又不在安装清单里（旧技能、手工拷贝的目录）时拒绝覆盖；确认无误再用 `--replace`，它先把该目录完整 zip 到 `--backup-dir`（默认取环境变量 `CLIMBING_SKILLS_BACKUP_DIR`，否则 `~/.agents/skills/.climbing-skills-backup/install/`）再覆盖。`--check` 只把「已安装但仓库没有的 `climb*` 目录」列为 extra 提示，`--strict` 才算失败。其余参数见 `python scripts/install.py --help`。

打包在运行工作区做（`tools/package_climbing_skills.py --repo <仓库路径>`）：先跑第 3 步的 `install.py --check` 与第 4 步的 `check_skills.py`，再从仓库的 `skills/entries`、`skills/capabilities` 出 `.skill` 包。

## 分类归属

新增技能先定层，再定名：

- 用户能直接说出的一种交付物 → 入口技能，放 `skills/entries/`，命名 `climbing-<交付物>`。
- 被多个入口复用的一种独立能力，有自己的引擎与事实源 → 能力技能，放 `skills/capabilities/`，命名 `climbing-<能力>`。

`SKILL.md` 的 `name` 等于目录名，旧名不保留别名。为什么只有这两层、能力技能为什么必须可被模型直接调用，见 [ADR 0001](docs/adr/0001-two-layer-skill-model.md) 与 [ADR 0002](docs/adr/0002-capabilities-as-model-invoked-skills.md)。

## 术语表与攀岩词典

两份文档各管一件事，不互替：

| | 仓库根 `GLOSSARY.md`（术语表） | 运行工作区 `climbing-videos/DICT.md`（攀岩词典） |
|---|---|---|
| 统一谁 | 人的语言：技能名、两个层、交付形态、难点、接触三态…… | 机器的听写：热词、错听到规范词的映射 |
| 谁读 | 写票、写文档、写 `SKILL.md` 的人与智能体 | 转写与纠错能力技能：解析成 glossary 与 corrections，注入转写引擎 |
| 怎么维护 | 新术语随手加；票文与文档里的词以它为准 | 通用词进词典；单视频专属词留在项目内的 fixes 文件 |

要用而表里没有的词，先补进表再用。

## 运行工作区

技能每次运行的项目目录、引擎位置与环境变量不写在仓库里：事实源是运行工作区 `climbing-videos/` 的 `AGENTS.md`（依赖表）与 `runs/README.md`（项目目录契约）。技能里的脚本接受显式参数，并回退到环境变量。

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
