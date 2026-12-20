---
name: climbing-explain-render
description: 为已确认难点或难度读线渲染讲解段：真实影像慢放叠加、分析样式与激光/编号读线；明确要求时可选三维或换机位。触发：慢动作讲解、姿态分析、激光读线、编号读线、线路图卡、接触进度牌、三维动画、讲解段渲染。
---

# 讲解段渲染 · 基座与真实叠加

真实本地副本 + 姿态/接触/口播契约 → `segments/<crux_id>/{final.mp4,meta.json,beats.json}`。

## 前置

- 上游 check 已过：`biomech.json`，`holds.json/contacts.jsonl/reveal.json`，`narration_timed.json`；crux 含 `id/tech/t0/t1/evidence.route_hold_ids`，口播同目录有 `narration_preview.wav`，源片是项目内本地副本。分析另需 `techniques.json`。
- base Python 有 numpy/jsonschema，ffmpeg、ffprobe、node 在 PATH；HyperFrames 与字体配置见对应 reference。三维/换机位只在用户明确要求时启用，各自许可与 dry-run 门禁见分支 reference。

## 步骤

1. 写 beats；字段与门禁读 [references/contract.md](references/contract.md)，设计值读 [references/design-tokens.md](references/design-tokens.md)。real 的 `R=reveal_hold_ids` 是线路叠加白名单，`E=crux.evidence.route_hold_ids` 只作证据/取景；`explainer|boulder` 必须传 `--reveal`。
   判据：beats 过契约，moment 随 cue 递增，窗口、口播锚点与箭头证据齐全。
2. 生成真实段；`boulder` 把两个 style 值换成 boulder：

   ```bash
   python scripts/gen_explainer.py --video <本地副本> --biomech <biomech.json> \
     --holds <holds.json> --reveal <holds/reveal.json> --contacts <contacts.jsonl> \
     --cues <narration_timed.json> --beats <beats.json> --crux <crux.json> \
     --out-dir <项目>/segments/<crux_id> --style explainer --render
   ```
   算法与白名单细节读 [references/real.md](references/real.md)。预检把 `--render` 换成 `--check-only`：只出门禁 JSON，不解码、不写段目录；`--skip-ffmpeg` 只出 draft。启动器读 [references/hyperframes.md](references/hyperframes.md)。
   判据：预检成功；check/render 同版本且无页面异常；final/meta/beats 写出且 meta 过 segment 契约。
3. 抽帧：`python scripts/hf.py --cwd <项目>/segments/<crux_id> -- snapshot --at 0.5,1.5,2.5 -o <项目>/segments/<crux_id>/snapshots`。
   判据：逐项目检人物、R 内岩点、骨架/触点/箭头/HUD/来源条，确认无旁线叠加或遮挡；check 不能代替看图。
4. 只交接 ready 段目录。判据：final/meta/beats 齐，媒体六字段正确、源时间单调；crux 审计匹配 final，动态 HUD 实测非空。

## 契约与分支

- `contracts/beats.schema.json` 与 `contracts/segment.schema.json` 定义分镜和 ready meta；字段、R/E 与布局见 [references/contract.md](references/contract.md)。输入只读生产者契约，不 import 其脚本，消费方测试只用夹具。
- 三维有 `contracts/scene.schema.json`、`contracts/glb_manifest.schema.json`；换机位有 `contracts/shots.schema.json`、`contracts/refs.schema.json`。
- 读线有 `contracts/readline_events.schema.json`、`contracts/readline_meta.schema.json`、`contracts/readline_audit.schema.json`；线路图卡与接触进度牌图层集有 `contracts/route_card.schema.json`、`contracts/progress_badges.schema.json`；入口不得复制定义。
- 抱石标注引擎（annotations、overlay_plan 契约，`annotate.py`）读 `references/annotation-engine.md`。
- `contracts/occlusion_audit.schema.json` 定义 Guard 审计；真实叠加读 `references/real.md`；追踪、公共 `climber_occlusion.py main|crux`、双层 HUD 与像素审计读 [references/camera-and-occlusion.md](references/camera-and-occlusion.md)；分析用 `scripts/gen_overlay.py`，面板/箭头轨读 [references/analysis.md](references/analysis.md)。
- 三维入口 `scripts/run.py`，门禁读 [references/3d.md](references/3d.md)；换机位四步 `scripts/run.py gen plan|refs|generate|composite …` 读 [references/gen.md](references/gen.md)。
- 读线/静帧入口为 `scripts/readline.py` / `readline_still.py`；图卡与进度牌只收同一 reveal v2（含 `phase_id`），拒绝 legacy v1；牌默认写接触顺序，`--numbering` 时写 climbing-hold-map 线路号。灰度、激光、像素审计与静帧规则读 [references/readline.md](references/readline.md) / [references/readline-still.md](references/readline-still.md)。

## 核对
- tests 与 `check_skills.py` 全过；安装 `--check` 零漂移；打包成功。无跨技能脚本/资产硬引用；非片尾定格只落在该句 moment。
## 排错
- reveal/force/取景/音频查 `references/real.md` 与 `references/contract.md`；分析、三维、换机位查各自 reference；浏览器/版本/合成查 `references/hyperframes.md`；读线灰度与像素抽帧查 `references/readline.md`，静帧产物拒绝查 `references/readline-still.md`。
