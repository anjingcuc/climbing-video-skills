---
name: climbing-pose-overlay-explainer
description: 攀岩难点「姿态叠加讲解片」与「教练点评片」：把已确认难点的真实攀爬按口播锚点做一遍连续的分段慢放（源时间只进不退、不回放，原片不够时才在该句所说的那一下定格），locked-off 机位居中取景整位攀爬者与相关岩点，叠加骨架/接触圈/GRIP 岩点轮廓/醒目的发力与运动箭头/步骤 HUD，底部显示原理来源，渲染成剪映草稿可直接引用的成片；同一条流水线还能出「做得好的 + 可以改进的（现状 + 正确做法）」教练点评片。Use when the user wants a crux explainer built from real footage rather than 3D animation, or a coach review of the climber's own move —「慢动作讲解」「分段慢放」「真实攀爬加骨架叠加」「不要 3D 动画/不做动画」「姿态叠加讲解片」「教练点评/纠错」— or when climbing-crux-explainer-jianying takes its real-footage branch. Inputs come from climbing-video-analysis-director (confirmed crux instance, analysis_route, route) and climbing-technique-narration (narration_timed); the JianYing draft itself stays with the director.
---

# 姿态叠加讲解片（真实攀爬 · 口播锚点分段慢放 · locked-off 机位）

口播是时间轴，原片跟着口播走；机位整段锁死。每个难点产出：
`anim/<crux_id>/{beats.json, retimed.mp4, data.js, index.html, meta.json, narration.json}`
→ 渲染后放到 `anim3d/<crux_id>/final/`，交给导演技能组装草稿。用户要点评时再出一条
`anim/review_<crux_id>/`（见 4b）。

分镜契约、flow 时间轴、取景公式、视觉规范、难点定位与坑见 [references/BEATS.md](references/BEATS.md)（写 beats 和调 HUD 时读）。

## 输入门禁

拿到后才开工：`crux_instances/<crux_id>.json`（已确认）、`analysis_route.json`（过 contact-v2）、
`route.json`、`inferred_anchors.json`、`narration_timed.json`（TTS 之后，含真实 dur）、principle（含每步的 `zoom`）。

**先确认难点是线路上的真实动作**：用户说「起步的 dyno」时，可能是教练在垫子上的讲解示范，也可能是完攀里的那一下。
用运动学扫全片（重心上行速度峰、双脚同时 off 的片段）加上教练同期口播去定位，再向用户复述时间窗；
dyno_1124 第一版取了垫上示范，被用户更正（做法见 BEATS.md §7）。

hyperframes 用自带 `scripts/hf_run.py`（固定 0.8.6，直接调用 npx 缓存二进制，隐藏控制台）；共享的 pose 技能 `hf.py` 会被其他分支换版，check 与 render 必须同一版本。

## 1. 写分镜 beats.json

每个 cue 角色一个 beat：`moment`（该句口播所说的那一下在原片的秒数）、`at`（落在本句的百分比，默认 0.6）、
`focus`、≤14 字 `label`、至少一条箭头、可选放大镜。`moment` 必须随 cue 顺序递增——后一句指更早的一下就是回放，生成器直接报错。

**动作分解要跟着运动学走，不能凭「哪只脚还在墙上」猜**：谁先发力看膝角和「髋-踝距离 / 腿长」的伸展比随时间怎么变。
dyno_2400 的这一把是「右腿先蹬直（膝 3°→173°）→ 左腿再站直（0.30→0.99）」的两段发力，第一版口播写成「左脚一蹬」是错的。
动作有两段时把第二段放进 `zoom`（口令）句，一句一段，锚点各归各。

两句锚点之间的源片是固定的：句子越长只能放得越慢。片长不够时缩短句子或拆句，别让求解器定格——
`hold` 超过零点几秒就说明口播和动作对不上。`min_speed` 可到 0.10×（讲解片实测无撕裂；点评片 0.06–0.07× 也能用，画面略软）。

完成：`gen_explainer.py --skip-ffmpeg` 打印的分段计划里（每段 `out / src / 速度 / hold / cut` 与锚点落点），
`hold` 只出现在原片确实填不满的句子上，`cut` 只出现在死时间上；每个 `moment` 用抽帧确认确实是那一下。

## 2. 生成重定时素材与合成

```bash
python scripts/gen_explainer.py --video <源片> --analysis analysis_route.json --route route.json \
  --anchors inferred_anchors.json --cues narration_timed.json --beats beats.json \
  --crux crux_instances/<crux_id>.json --principle <project>/knowledge/principles/<tech>.json \
  --out-dir <project>/anim/<crux_id> --series <系列> --crux-label "<线路 · 难点>"
python scripts/hf_run.py --cwd <project>/anim/<crux_id> -- check
```

- `--principle` 把原理来源（书名、年份、页码）写进成片底部：真实影像版和三维版一样，讲到原理时都要让观众看到这句话出自哪里。
- 箭头是观众理解重心移动和发力的主要手段，必须醒目：模板已做深色描边、加粗线和 30px 标签；宽画幅再给 `"arrow_scale": 1.3`。
  每一步至少一条：发力用 `force`（接触点 → 髋/肩），重心位移用 `motion: "hips"`。
- 难点横跨整面墙（窗口被撑满整幅、左下角全是动作）时在 beats 里加 `"tiles": "top-right"`。

完成：`retimed.mp4` 帧数 = 日志里的 frames（= 时间轴帧数），整条时间轴源时间只进不退；check 0 error；`data.js` 里有 `principle.citation`。
源片在映射网络盘上时，渲染期间不要再用其他进程打开它。

## 3. 抽帧目检每个节拍

`snapshot --at <每个 cue 的中点>`：整位攀岩者与相关岩点都在画面内且四周留白、机位全程相同、骨架贴身、
**箭头、标签和 HUD 真的画出来了**、接触圈与真实触点一致（悬停/抬脚被误判成接触时用 contact-v2 的 `--review` 记录抽帧复核，不改数据凑数）、
画面里没有口播未提到的岩点编号、底部 88% 线空白、速度药丸与计划一致。

「真的画出来了」必须看图：`draw()` 在 GSAP 回调里中途抛错时，hyperframes 的 check 仍然 0 error，只是那一帧之后的叠加层全部不画
（dyno_2400 有一版箭头全没了就是这样漏过去的）。任一不满足 → 改 `SCENE_MARGIN`（唯一取景旋钮）、`moment`/`at`、箭头或 beats，回到第 2 步。

## 4. 渲染与交接

```bash
python scripts/hf_run.py --cwd <project>/anim/<crux_id> -- render
```

把 renders 里最新的 MP4 复制到 `anim3d/<crux_id>/final/`，`narration.json`、`meta.json` 到 `anim3d/<crux_id>/`。
完成：ffprobe 有视频+音频流，时长 = `meta.duration_s`；`silencedetect` 的静音段落在句间或句内停顿；
从成片抽一帧骨架仍贴身、箭头在。完整口播走剪映原生字幕，默认 88% 线；仅当 HUD 另有预留时在导演计划里覆盖 `anim_subtitle_y`。

## 4b. 教练点评段（慢动作讲解之后）

用户要「讲解之后加一段专业教练的点评和纠错」时，另起一个 `<project>/anim/review_<crux_id>/`，用同一个生成器：

- **口播结构**（用户 2026-11-26：不能只说「三点」，要分得清哪个对哪个错）：开场「做得好的有一点，可以改进的有两点」→
  「做得比较好的是……」→「第一个可以改进的，是……：你现在……，正确的做法是……」→「第二个可以改进的，是……：你现在……，正确的做法是……」→ 练习。
  每条要改的都要**先指出现在错在哪、再说正确的怎么做**；做对的那条也要说清对在哪。
- 口播稿角色自定（`r0` 开场、`p1…pN` 每条点评、`r9` 练习），直接写 `script.json`（不走讲解片那条固定顺序的 `narration-script`），
  照常走口播技能的 `tts`（复用同一个 `ref.wav`）和 `audio-preview`。
- `beats.json` 写 `"kind": "review"`、`"timing": "window"`（每条点评重看自己那一下，允许回看）、`"tiles": "hidden"`；
  做得好的 `tone: "good"`、`kicker: "做得好"`；要改的 `tone: "fix"`、`kicker: "可以改进 N"`，`label` 写现状、`correct` 写正确做法；
  每条点评都要有 `source`（书名、年份、页码）。缺 `source`、`label` 或要改的缺 `correct`，生成器直接报错。
- **点评只说片子里量得出来的事**：右腿有没有蹬直（膝角、髋-踝伸展比）、哪只脚什么时候离墙、扣点在不在最高点、荡出多久、摆幅多大——
  数字来自姿态数据并写进 principle 的 `evidence`；由画面推出来的教练判断（「甩腿会加大摆幅」）不是测出来的力，措辞别写成测量结论，也不要凭印象编毛病。
- 句子长就要把 `src` 窗口放长：`src` 长度 ≈ 句长 × `min_speed`，整句都在播；一条 13–15 秒的点评要 1 秒左右的源片。
  书里只有类别没有原理的引用（如训练大纲的「动态、跳跃」）不能当原理引用；教练在片里说的原话标成「教练同期原话」。
- 完成标准同讲解片：check 0 error、抽帧看清单逐条点亮且「正确做法」那行是绿色、底部参考条跟着当前点评走、成片时长 = meta。

成片放 `anim3d/review_<crux_id>/final/`，在导演计划里作为第二个 `kind: "anim"` 源、`role: "review"` 接在 replay 之后。

## 与三维分支共用的时间表

分段慢放的求解器只有一份实现（共享引擎 `flow_retime.py`）。同一个 `beats.json` 交给
`climbing-scene-3d-animation` 的 `build-data --flow-beats`，三维动画的时间轴就与真实影像逐帧一致：
两条讲解片的同一句话说的是同一下。三维版是可选分支，做不做由用户决定。
