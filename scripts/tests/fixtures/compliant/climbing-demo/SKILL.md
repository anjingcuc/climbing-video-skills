---
name: climbing-demo
description: 校验测试用的合规夹具技能：覆盖references、scripts与tests的布局，不做任何实际工作。
---

# climbing-demo

合规夹具：`check_skills.py` 对它必须零违规；随附的每个文件都在 SKILL.md 或脚本文本里被点名。

## 步骤

1. 细节看 references/NOTES.md（何时读：需要布局示例时）。
2. 长文档看 references/LONG.md（何时读：需要「长文件顶部目录」示例时）。
3. 运行 `python scripts/run.py`，它读取 scripts/data/table.json。

## 核对

- `python scripts/check_skills.py` 对本夹具零违规。
- tests/test_run.py 不随安装副本分发，只留在仓库里。
