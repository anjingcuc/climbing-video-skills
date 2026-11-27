---
name: climbing-gen-angle-explainer
description: 攀岩难点「AI 换机位讲解片」：以真实难点片段为参考，用 libtv CLI 驱动 MAGI-2（mixed2video，9:16 1080p）把同一下动作重新拍成正侧/斜侧/低角/手部或脚部特写等不同机位；主画面是生成镜头，右上 PiP 同步真实机位（骨架/接触/岩点像素锁定），叠加构图锚定的动画 HUD（步骤卡、引线标注、发力/重心示意箭头、原理来源条、机位与「AI 生成 · 示意」标识）；成片按 crux_id 放进 anim3d 下的 final 目录契约路径，交给导演技能导入剪映。Use when 用户要「换个角度看难点」「多机位讲解」「从侧面/低角度看脚挂得高不高」「AI 生成机位」「不要三维但想看别的角度」，或 climbing-crux-explainer-jianying 走第三步的生成式分支 C；输入来自 climbing-video-analysis-director（已确认 crux 实例、analysis_route、route、inferred_anchors）与 climbing-technique-narration（narration_timed、principle）。不负责视频分析、口播/TTS、剪映草稿组装；固定机位实拍叠加走 climbing-pose-overlay-explainer，三维原理动画走 climbing-scene-3d-animation。
---

# AI 换机位讲解片（生成镜头 · PiP 真实机位 · 构图锚定 HUD）

讲解片的第三条分支：一句口播一个**生成镜头**，同一下动作换机位重拍；真实画面退到右上 PiP，
由姿态叠加技能的生成器提供像素锁定的骨架/接触/岩点；主画面 HUD 只做构图锚定的示意。
机位库、shots.json 字段、HUD 区域、prompt 规则与坑见 [references/SHOTS.md](references/SHOTS.md)（写镜头表和调 HUD 时读）。

## 硬边界

1. 生成画面是**示意重构**，不是实拍：常驻「AI 生成机位 · 示意」标识，PiP 真实画面全程同步；口播里的数字只来自姿态数据，不从生成画面推断。
2. 真实层只读复用 `climbing-pose-overlay-explainer` 的 `gen_explainer.py`（`retimed.mp4` + `data.js`）；本技能不重做慢放求解、骨架或接触。
3. 只消费已确认的 `crux_instances/<crux_id>.json`；镜头的参考窗口落在难点窗口内，不另编动作。
4. 参考素材守模型媒体约束（mp4、2–30s、≤200MB）；成片只交 `anim3d/<crux_id>/final/` MP4 + `narration.json` + `meta.json`，不渲染整片、不装草稿（导演技能做）。
5. 每镜先过抽帧校验再进合成；校验不过的镜头不得用"安全位 HUD"掩盖——重出或改构图。

## 输入与目录

拿到后才开工：`crux_instances/<crux_id>.json`、`analysis_route.json`、`route.json`、`inferred_anchors.json`、
`narration_timed.json`（TTS 之后）、principle（含 `citation`）。

```text
<project>/
  anim/<crux_id>/shots.json  beats.json       本技能：镜头表 + 真实层分镜
  anim/<crux_id>/real/                        姿态叠加生成器产物（retimed.mp4、data.js、narration_track.wav）
  anim/<crux_id>/shots/<role>.mp4  fit.json   适配到播放窗口的生成镜头
  anim/<crux_id>/review/                      抽帧与 check_shots.json
  anim/<crux_id>/index.html data.js …         hyperframes 合成
  refs/<crux_id>/                             参考片段 + 关键帧 + refs.json
  gen/<crux_id>/<role>.mp4  gen.json  libtv/  MAGI-2 原片、生成清单、画布绑定
  anim3d/<crux_id>/final/ narration.json meta.json   交付
```

## 工作流

```powershell
$GEN="<本技能>/scripts/run.py"
$PY=<任意 Python 3.9+；check 用 climb 环境>
$CPY="C:\Users\anjing\Miniconda3\envs\climb\python.exe"
$OVERLAY="<project>/anim/<crux_id>"      # 姿态叠加技能的 --out-dir 也指向这里（real 子命令写到 real/）
```

### 1. 镜头表

```powershell
python $GEN plan --crux <work>/crux_instances/<id>.json --analysis <work>/analysis_route.json `
  --cues <project>/narration/<id>/narr/narration_timed.json --out-dir <project>/anim/<id> `
  --principle <project>/knowledge/principles/<tech>.json --appearance "<攀爬者着装>" --series <系列> --crux-label "<线路 · 难点>"
```

读打印的镜头表：每个 cue 的机位、参考窗口、生成时长。**完成**：一句一镜、`moment` 递增、相邻机位不同、参考窗口落在难点窗口内；
按 SHOTS.md §1 对照口播文本确认机位是该句"多看到了什么"（起步挂脚 → 脚部特写/低角）。导演调整用覆盖参数重跑 plan
（`--angle step3=low`、`--moment step2=29.97`、`--min-speed step2=0.07`），不要手改 JSON。

### 2. 真实层（PiP 来源）

```powershell
python $GEN real --video <源片> --analysis <work>/analysis_route.json --route <work>/route.json `
  --anchors <work>/inferred_anchors.json --cues <…>/narration_timed.json --beats <project>/anim/<id>/beats.json `
  --crux <work>/crux_instances/<id>.json --principle <project>/knowledge/principles/<tech>.json `
  --out-dir <project>/anim/<id>/real --series <系列> --crux-label "<线路 · 难点>"
```

读分段计划：`hold` 只出现在原片填不满的句子上。**完成**：`real/retimed.mp4` 帧数 = 日志 frames，`real/data.js` 有 `principle.citation`。
源片在网络盘时，此步运行期间不要用其他进程打开它。

### 3. 参考素材

```powershell
python $GEN refs --shots <project>/anim/<id>/shots.json --video <源片> --out-dir <project>/refs/<id>
```

**完成**：`refs.json` 每条 clip 2–30s、≤200MB；`key_peak.jpg`/`key_start.jpg` 存在。

### 4. 生成（libtv · MAGI-2）

```powershell
python $GEN gen --shots <project>/anim/<id>/shots.json --refs <project>/refs/<id> --out-dir <project>/gen/<id> --jobs 2
```

同步等待，单镜 10–15 分钟，`--jobs` 并行；幂等，已有结果跳过。先 `--only <第一个 step 角色>` 出一镜，抽帧确认机位/动作/外观再放全量。
**完成**：`gen.json` 里每个角色都有 `url/duration_s`；`review/` 目检机位确实换了、动作阶段对、人物服装未漂移。不满意：用 plan 覆盖参数改 `angle`/`prompt`/`ref`，`gen --only <role> --force`。

### 5. 适配与校验

```powershell
python $GEN fit --shots <project>/anim/<id>/shots.json --gen <project>/gen/<id> --out-dir <project>/anim/<id>/shots
& $CPY $GEN check --shots <project>/anim/<id>/shots.json --fit-dir <project>/anim/<id>/shots --out <project>/anim/<id>/review `
  --model <工作区>/tools/weights/yolo11x-pose.pt
```

**完成**：`fit.json` 每镜时长 = 播放窗口；`check_shots.json` 全部 `pass`（人体 ≥2/3 帧、关键 HUD 遮挡 <25%）。看 `review/gen_*.jpg`。

### 6. 合成与渲染

```powershell
python $GEN composite --shots <project>/anim/<id>/shots.json --out-dir <project>/anim/<id>
python $GEN hf --cwd <project>/anim/<id> -- check
python $GEN hf --cwd <project>/anim/<id> -- snapshot --at <每个 cue 中点>
python $GEN hf --cwd <project>/anim/<id> -- render
```

抽帧逐项点亮：PiP 骨架贴身、接触圈与真实触点一致；步骤卡、引线标注、箭头、机位标识、来源条**真的画出来了**；底部 88% 线空白。
`snapshot --at` 每次会清空上一帧，拍完一帧先拷到 `review/` 再拍下一帧。
任一不满足 → 用 plan 覆盖参数改 `hud`/机位/构图或回到第 4 步重出该镜。**完成**：check 0 error 且抽帧清单全亮。

### 7. 交付

```powershell
python $GEN finalize --anim <project>/anim/<id> --out <project>/anim3d/<id>
```

门禁：全部镜头校验通过、成片有音轨、时长 = `meta.duration_s`。然后把 `anim3d/<id>/` 交给 `climbing-video-analysis-director`（plan → build-draft → install-draft，新草稿名）。
`meta.kind=gen_angle_explainer`，`meta.shots[].angle`、`meta.generation`（prompt、URL）与 `meta.canvas_url` 可追溯。

## 环境与失败处理

| 变量/依赖 | 说明 |
|---|---|
| `CLIMBING_OVERLAY_SCRIPTS` | 姿态叠加技能 scripts 目录（真实层生成器） |
| `CLIMBING_CRUX_SCRIPTS` | 共享 `flow_retime.py` 所在目录（由真实层读取） |
| `CLIMBING_GEN_PYTHON` | `check` 用的解释器（需 ultralytics；默认当前） |
| `libtv` CLI | 已 `libtv login`；画布建在 `gen/<id>/libtv/`，链接写在 `gen.json.canvas.url` |

- libtv 报错/超时：读 stderr 末尾；同镜重跑即可（已成功的镜不重做）。
- 生成片与口播动作阶段对不上：改该镜 `ref` 窗口（围绕 `moment`）或 `gen_dur`，重出。
- 人物服装/墙面漂移严重：补一张更清楚的关键帧（`refs/<id>/key_*.jpg`）并在 prompt 里写明服装。
- 修改本目录脚本后运行 `python -m pytest tests -q`（只测纯逻辑，不跑模型、ffmpeg、libtv）。
