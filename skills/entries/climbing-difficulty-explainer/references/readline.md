# 读线段交接

何时读：编排难度讲解的默认首章，或把读线段接入 `draft/difficulty.json` 时。真实灰度保色、激光叠加与编码实现归 climbing-explain-render；本入口不持有渲染脚本或其输出契约。

**路径边界**：只有读线把非 reveal 岩点转为灰度，R 中岩点保持源片本色。真实难点 explainer/boulder 是另一路径：必须传当前线路 `--reveal`，但原片颜色不变，R 只限制叠加；不得把读线的 `gray`、meta 或 audit 当成 crux 要求。R/E 与箭头规则见 climbing-crux-breakdown 的 references/direction.md。

## 调用与产物

1. 按名调用 climbing-explain-render 的读线段渲染；`readline.py` 的参数、reveal 规则和失败边界见该技能的 references/readline.md。
2. 输入契约是 climbing-grip-contact 的 `holds` / `reveal` 与 climbing-media-prep 的 `media_description`；入口只传当前线路产物，不重新判颜色、姿态或接触。
3. 输出为 `segments/readline/final.mp4`、`final.meta.json` 与 `final.audit.json`；后两者分别符合 climbing-explain-render 的 `readline_meta`、`readline_audit`。
4. 用 climbing-media-prep 的 `probe` 探测读线 MP4，保存为 `work/readline.media.json`，再把该媒体描述、读线字幕和入出点写入 `draft/difficulty.json`。
5. `scripts/build_plan.py` 继续生成 `draft/plan.json` 与蓝图 HUD；读线源、首章和首段使用保留 id `readline`，读线段默认排在开头。

判据：`readline_audit.passed=true`，编码帧数与 fps 已实测，读线媒体描述六字段齐全，章节计划只引用已写出的读线段。
