# 换机位分支（可选，需用户明确要求）

以真实难点片段为参考，用 libtv CLI 驱动 MAGI-2（mixed2video，9:16 1080p）重拍同一下动作：正侧/斜侧/低角/手部或脚部特写。主画面是生成镜头，右上 PiP 同步真实机位（骨架/接触/岩点），叠加构图锚定 HUD、机位与「AI 生成 · 示意」标识。

**计费边界**：先 dry-run 再生成；`--jobs 2`；崩溃重跑复用已完成镜头。真实长渲染与 libtv 计费不在单元测试里。

## 四步

所有命令经 `scripts/run.py gen <step> …`，由 `run.py` 直接分派到本技能内对应步骤。产物在 `segments/<crux_id>/`。

1. `plan`：crux、biomech、contacts、narration_timed、principle → `shots.json`；`--dry-run` 只写计划，不调任何外部工具。
2. `refs`：源片 + shots → `<段目录>/refs.json`（文件在段目录根）；`--dry-run` 只写计划，不调 ffmpeg、不写媒体。
3. `generate`：`--shots <段目录>/shots.json --refs <段目录>`（**refs 给目录**，内部读 `refs.json`）→ 生成镜头；`--dry-run` 只写 `plan.json`（计划对象，暂无独立 schema），不查版本、不建画布、不上传、不生成。
4. `composite`：shots + 真实 PiP → 生成讲解段。

## 契约

- `shots.schema.json`：`climbing_gen_angle_shots_v1`，每 cue 一镜，含机位、时刻、参考窗口与 HUD。
- `refs.schema.json`：`climbing_gen_angle_refs_v1`，`mode=dry-run` 时全部为 planned；`mode=rendered` 时必须带真实媒体 sha256。
- `segment.schema.json`：branch/style=gen，`gen` 扩展位绑定 shots、refs、PiP 与真实层证据；`beats.schema.json` 的 style 增加 gen。
