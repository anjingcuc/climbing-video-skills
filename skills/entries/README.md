# skills/entries · 入口技能

本目录组放**入口技能**：面向用户能直接说出的一种交付物、负责把它编排出来的技能——抱石讲解、难度讲解、合集、封面、姿态分析成片、字幕动效。入口只做阶段选择与拼装；引擎与事实源都在能力技能里（[`skills/capabilities/`](../capabilities/README.md)），入口按技能名调用它们。

- 一个技能一个目录 `skills/entries/<name>/`，入口是 `SKILL.md`，它的 `name` 等于目录名。
- 命名 `climbing-<交付物>`，如 `climbing-boulder-explainer`、`climbing-collection`。
- 入口默认只引用能力技能 `contracts/` 里的 schema，不重定义字段；入口自己产出、被外部消费的清单类产物（如封面清单、合集清单）可以在自己的 `contracts/` 里定义一份 schema。约定见[能力技能的契约约定](../capabilities/README.md#契约约定)。
- 每个 `SKILL.md` 开头写明自己交的是哪种交付形态：剪映草稿、渲染成片，还是封面图。

用词以仓库根的 [GLOSSARY.md](../../GLOSSARY.md) 为准（入口技能、能力技能、交付形态、讲解段、难点精讲段）。

`skills/analysis/`、`narration/`、`visuals/`、`jianying/`、`covers/` 是按管线阶段分类的旧镜像，迁移结束前原样保留；新技能只进本目录组与 `skills/capabilities/`。
