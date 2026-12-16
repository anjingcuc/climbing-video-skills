# 读线段交接

何时读：编排难度讲解的默认首章，或把读线段接入 `draft/difficulty.json` 时。真实灰度保色、展示事件、激光/编号叠加与编码实现归 climbing-explain-render；本入口不持有渲染脚本或其输出契约。

**路径边界**：只有读线把非 reveal 岩点转为灰度，R 中岩点保持源片本色。真实难点 explainer/boulder 是另一路径：必须传当前线路 `--reveal`，但原片颜色不变，R 只限制叠加；不得把读线的 `gray`、meta 或 audit 当成 crux 要求。R/E 与箭头规则见 climbing-crux-breakdown 的 references/direction.md。

## 调用与产物

1. 按名调用 climbing-explain-render 的读线段渲染；`readline.py` 的参数、展示事件契约、reveal 只读边界和失败规则见该技能的 references/readline.md。
2. 固定输入是 climbing-grip-contact 的 `holds` / `reveal` 与 climbing-media-prep 的 `media_description`；另传 climbing-explain-render 的 `climbing_readline_events_v1`。入口只传当前线路产物，不重新判颜色、姿态或接触，也不把 reveal 接触时刻改写成激光时刻。
3. 有实测激光时传对应事件，允许与接触编号顺序不同；部分覆盖不补造事件。零可用激光事件传空 `events`，由生产者回退为 numbered。省略 `--events` 仅为旧项目兼容。
4. 输出为 `segments/readline/final.mp4`、`final.meta.json` 与 `final.audit.json`；后两者分别符合 climbing-explain-render 的 `readline_meta`、`readline_audit`。从 meta/audit 核对 `mode`、缺漏原因与回退原因。
5. 用 climbing-media-prep 的 `probe` 探测读线 MP4，保存为 `work/readline.media.json`，再把该媒体描述、读线字幕与入出点写入 `draft/difficulty.json` 的 `readline`。`mode` 可省略，由入口读取 `final.meta.json`；显式填写时必须与 meta 相同。
6. `build_plan.py` 核验 final meta/audit 后生成计划；读线保留 id `readline` 并排首章。laser/numbered 分别产生 `laser_readline` / `numbered_readline` 和“激光读线”/“编号读线”。清单 mode 或模式标题与 meta 冲突、缺 meta/audit 均拒绝。

判据：`readline_audit.passed=true`，编码帧数与 fps 已实测，读线媒体描述六字段齐全，章节角色与读线 meta 的模式一致，计划只引用已写出的读线段。
