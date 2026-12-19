# AGENTS.md · climbing-video-skills 仓库

本仓是攀岩视频技能体系的权威源。技能源码、契约、测试与决策记录在这里修改；`~/.agents/skills/<name>/` 是安装脚本生成的副本，依据见 [ADR 0003](docs/adr/0003-single-repo-as-source-of-truth.md)。

用词以 [GLOSSARY.md](GLOSSARY.md) 为准；修改领域模型或决策时先读 `docs/agents/domain.md` 与相关 ADR。

## 工作边界

- `skills/entries/<name>/`：一种用户可直接请求的交付物一个入口。
- `skills/capabilities/<name>/`：一种可复用能力一个技能，拥有自己的引擎与事实源。
- `SKILL.md` 提供触发与步骤；`references/` 承载按需分支；`contracts/` 持有生产者 schema；`tests/` 留在本仓。
- 两层职责与契约归属分别见 [entries/README](skills/entries/README.md) 与 [capabilities/README](skills/capabilities/README.md)。

安装与打包只读这两个目录组。入口按技能名调用能力技能，产物字段以生产者的契约为准。

## 修改与验收

在本仓修改技能或工具，完成后运行：

```powershell
python scripts/finish_skill.py --skill <name>
```

该入口执行技能测试、仓库工具测试、安装、严格漂移检查与套件校验；省略 `--skill` 时处理全部技能。安装器同名保护与 `--replace` 备份参数见 `python scripts/install.py --help`。

提交时一条变更一条 commit，message 用 `技能名: 改了什么`。打包在运行工作区执行：

```powershell
python tools\package_climbing_skills.py --repo <仓库路径>
```

## 领域与运行

- `GLOSSARY.md` 统一人和智能体的领域语言；工作区 `DICT.md` 统一机器听写的热词与纠错映射。新增术语或改名先明确归属。
- 工作区 `AGENTS.md` 是本机引擎与环境变量的事实源；`runs/README.md` 是项目目录与交付物的唯一约定。
- 写票、技能或决策时只读相关术语与 ADR；发现输出与已接受 ADR 冲突，明确提出并重新讨论。

## 发布纪律

- 密钥、书源 PDF 与提取内容、模型权重、视频和运行产物留在各自受控位置，不进入公开仓。
- 外部引擎通过显式参数或工作区环境配置；技能内不写个人机器绝对路径。
- Issue、triage 与领域文档的入口在 `docs/agents/`，需要对应流程时读取。
