---
name: climbing-explain-render
description: 为已确认难点或难度读线渲染讲解段：真实影像慢放叠加、分析样式与激光读线；明确要求时可选三维或换机位。触发：慢动作讲解、姿态分析、激光读线、三维动画、讲解段渲染。
---

# 讲解段渲染 · 基座与真实叠加

真实本地副本 + 姿态/接触/口播契约 → `segments/<crux_id>/{final.mp4,meta.json,beats.json}`。

## 前置

- `climbing-pose-tracking` 的 `biomech.json`、`climbing-grip-contact` 的 `holds.json` 与 `contacts.jsonl`、`climbing-narration` 的 `narration_timed.json`；上游各自 `check` 已通过。
- 已确认 crux 原始对象（含 `id/tech/t0/t1/evidence.route_hold_ids`）；源片是项目内本地副本。
- 口播同目录有 `narration_preview.wav`；`--principle` 可覆盖短句，默认引用取 narration_timed 的 citation。分析样式另需 `climbing-pose-tracking` 的 `techniques.json`。
- base Python 有 numpy/jsonschema；ffmpeg、ffprobe、node 在 PATH。HyperFrames 版本用 `--version` 或 `HF_VERSION`，浏览器/二进制用 `HYPERFRAMES_BROWSER_PATH` / `HYPERFRAMES_BIN`。
- boulder 文字测量字体用 `--font`，缺省回退 `CLIMBING_BOLD_FONT`；没有字体时用确定性的字宽估算。
- 三维分支另需用户明确要求、已复核接触点、prebuilt GLB 与许可；Blender 用 `CLIMBING_BLENDER`，人物资产包用显式参数或 `CLIMBING_CHARACTER_ASSETS`。
- 换机位分支另需用户明确要求与 libtv ≥ 1.2.0（`--libtv` 或 `CLIMBING_LIBTV`）；`plan / refs / generate` 都支持 `--dry-run`，先 dry-run 再计费。

## 步骤

1. 写 beats。需要字段与门禁时读 [references/contract.md](references/contract.md)；改颜色、字号、瓦片或原理条位置时读 [references/design-tokens.md](references/design-tokens.md)。
   `moment` 随 cue 递增；默认 `timing=flow`、`tiles=top-right`。每个动作步骤至少一条有证据的 force/motion 箭头。判据：beats 过本技能契约，窗口、样式、口播锚点与箭头证据齐全。
2. 生成并渲染（默认 explainer；boulder 把两个 style 值都换成 boulder）：

   ```bash
   python scripts/gen_explainer.py --video <本地副本> --biomech <biomech.json> \
     --holds <holds.json> --contacts <contacts.jsonl> --cues <narration_timed.json> \
     --beats <beats.json> --crux <crux.json> --out-dir <项目>/segments/<crux_id> \
     --style explainer --render
   ```

   真实叠加算法、两种样式与抽帧清单读 [references/real.md](references/real.md)。只排计划用 `--skip-ffmpeg`（只出 `meta.draft.json`，不是交付契约）。
   分析样式改用 `scripts/gen_overlay.py`，其余参数相同并加 `--tech <techniques.json>`；它自动选择 analysis，不需要 `--style`。面板配置、箭头轨与事件消抖读 [references/analysis.md](references/analysis.md)。判据：check 与 render 同版本退出 0，`final.mp4/meta.json/beats.json` 写出且 meta 过 segment 契约。
3. 启动器与版本坑读 [references/hyperframes.md](references/hyperframes.md)。同一版本先 check 后 render；`--render` 已按此顺序执行并校验最终契约。判据：HyperFrames check 为 0 error，渲染日志没有页面异常。
4. 抽帧：`python scripts/hf.py --cwd <项目>/segments/<crux_id> -- snapshot --at 0.5,1.5,2.5 -o <项目>/segments/<crux_id>/snapshots`。
   看骨架/触点/轮廓/箭头/HUD/原理条确实出现，人物与相关岩点完整，瓦片不压来源条。判据：关键时刻快照逐项目检通过，不能用 check 代替看图。
5. 交接：只把 ready 的 `segments/<crux_id>/` 交给章节计划；`retimed.mp4`、data.js、index.html 等是可复现的合成工作文件，不单独当讲解段。判据：交接目录含 final、meta、beats，媒体 sha256 与实测时长一致。

## 契约

- 输入只读上述三个能力的契约，不 import 它们的脚本，不调用真实生产者做消费方测试。
- `contracts/beats.schema.json`：分镜与真实叠加输入；`analysis` 扩展位装面板配置、消抖参数与箭头轨，生成后规范化写回 `beats.json`。
- `contracts/segment.schema.json`：ready 的 `meta.json`；分析样式为 `branch/style=analysis`；三维为 `branch/style=three`，并在 `three` 扩展位绑定场景、GLB 清单与浏览器证据；`video` 是 final.mp4 的六字段媒体描述，且源时间单调承诺为 true。
- 三维另立 `contracts/scene.schema.json`（声明几何与相机证据）和 `contracts/glb_manifest.schema.json`（分资产及许可清单）；beats 仅新增 `style=three`，不复制这些字段。
- 换机位另立 `contracts/shots.schema.json`（每 cue 一镜与机位）和 `contracts/refs.schema.json`（参考关键帧/片段计划）；换机位 beats 新增 `style=gen`，segment 的 `gen` 扩展位绑定机位、参考与计划证据。
- 读线段另立 `contracts/readline_meta.schema.json` 与 `contracts/readline_audit.schema.json`，记录编码后实测媒体、reveal 基线与审计；入口不得复制这些定义。
- 契约字段、文件布局与例外见 [references/contract.md](references/contract.md)。

## 分支

- 默认真实叠加：本文件与 `references/real.md`。
- 分析样式（票 11）：读 `references/analysis.md`；入口 `scripts/gen_overlay.py`，模板 `assets/overlay_template.html`，字幕 helper `scripts/gen_tutorial.py`。
- Three.js 三维（票 12）：只在用户明确要求时走；场景、分资产 GLB、相机匹配、口播门禁与四条命令读 [references/3d.md](references/3d.md)，入口 `scripts/run.py`。
- 换机位分支（票 13）：只在用户明确要求时走；四步为 `python scripts/run.py gen plan|refs|generate|composite …`，步骤与参数读 [references/gen.md](references/gen.md)；分派由 `scripts/run.py` 直接完成。
- 难度读线段：入口为 `scripts/readline.py`，灰度保色、激光顺序与实测审计读 [references/readline.md](references/readline.md)；输出契约是本技能的 `readline_meta` 与 `readline_audit`。

## 核对

- tests 全过；`check_skills.py` 过；安装 `--check` 零漂移；打包成功。
- check/render 同版本；final.mp4 可播放、1080×1920、30 fps，时长与 meta 一致，sha256 可复核。
- 源时间只进不退；非片尾定格只落在该句 moment；无跨技能脚本/资产硬引用。

## 排错

- flow、取景、箭头证据与音频问题查 `references/real.md`；分析面板与消抖查 `references/analysis.md`；三维场景/GLB/口播门查 `references/3d.md`；换机位机位计划、libtv 与 PiP 合成查 `references/gen.md`；浏览器启动、版本与合成检查问题查 `references/hyperframes.md`。
