# skills/capabilities · 能力技能

本目录组放**能力技能**：可被多个入口复用的一种独立能力，有自己唯一的引擎与事实源——源片准备、姿态与生物力学、视频岩点图、岩点与接触、转写与纠错、书源口播、讲解段渲染、剪映草稿装配、难点精讲。一个能力技能 = 一个引擎 + 一个事实源 + 一份契约；同一种能力只留这一份（`holds.json` 由 climbing-hold-map 从多帧融合产出，climbing-grip-contact 的单帧 `holds` 是它的回退路线，契约同名同 schema）。

- 一个技能一个目录 `skills/capabilities/<name>/`，入口是 `SKILL.md`，它的 `name` 等于目录名。
- 命名 `climbing-<能力>`，如 `climbing-pose-tracking`、`climbing-jianying-draft`。
- 能力技能都是 model-invoked skill（带 description，常驻模型的技能目录）：入口按技能名调用；技能之间不引用脚本路径，也不设技能目录类的环境变量（[ADR 0002](../../docs/adr/0002-capabilities-as-model-invoked-skills.md)，其 2026-12-19 修订：环境变量可指只读的契约根，只用来查 schema，不指脚本）。
- 用词以仓库根的 [GLOSSARY.md](../../GLOSSARY.md) 为准（能力技能、难点精讲段、接触三态）。

## 契约约定

能力技能之间、能力技能与入口技能之间靠契约衔接。契约是一种产物对外的字段级承诺，一份契约对应一份 JSON Schema。

1. **schema 放在生产者技能里**：`skills/<目录组>/<name>/contracts/<契约名>.schema.json`。生产者指唯一有权写出这种产物的技能——通常是能力技能；入口自己产出的清单类产物（封面清单、合集清单）同理。一种产物只有一个契约名，也就是文件名的主干。
2. **别的技能只引用，不复制**：消费者的 `SKILL.md` 与 references 用「技能名 + 契约名」指过去；字段只在生产者的 schema 里定义，要改就改那一份。
3. **schema 文件名写进本技能的 `SKILL.md`**：「契约」一节列出 `contracts/<契约名>.schema.json` 并写明何时读，否则套件校验会把它判成孤儿文件。字段的含义、来源与例外写在 `SKILL.md` 点名的 reference（如 `references/contract.md`）里。
4. **消费者的测试只用契约夹具校验，不调真实生产者**。契约夹具是一份符合契约的样例加一份必须被拒绝的反例。校验一律用生产者的 schema，按仓库内的相对路径引用它：合规样例通过、反例失败，这条衔接就算测过。生产者把自己的那套放在 `tests/`，消费者需要别的样例时放自己的 `tests/`。消费者的测试不跑生产者的 CLI，也就不需要引擎、GPU 或模型权重。
5. **`tests/` 不进安装副本，也不进包**，这类测试只在仓库里跑。
6. 改 schema 的那一次变更里同时更新夹具，并跑完生产者与全部消费者的测试。

旧项目的真实产物是旧格式，放在运行工作区 `climbing-videos/runs/skill-refactor-1207/fixtures/`（清单与 sha256 见其中的 `MANIFEST.md`）；它们用来做迁移对照，不是契约夹具。
