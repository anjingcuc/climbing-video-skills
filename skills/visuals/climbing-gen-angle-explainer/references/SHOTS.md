# SHOTS · 机位库、镜头表、HUD 区域、生成与校验要点

目录
1. 机位库与角色默认
2. shots.json 字段
3. HUD 区域（1080×1920）与构图锚定
4. MAGI-2 prompt 规则与媒体约束
5. 校验清单与门禁
6. 踩过的坑

## 1. 机位库与角色默认

| angle | 名称 | prompt 机位描述 | 目标岩点落位（画布分数） | 默认用于 |
|---|---|---|---|---|
| `wide` | 全景 | 远处正面拍整面墙，能看到线路位置 | (0.55, 0.40) | principle |
| `side_45` | 斜侧 45° | 侧前方约 45°，镜头与胸口同高 | (0.62, 0.38) | hook / 收尾 |
| `side_90` | 正侧 90° | 与岩壁平行的正侧面，镜头与髋同高，看离墙距离与伸展 | (0.66, 0.36) | step2 / step3 |
| `low` | 低角仰拍 | 垫子高度向上拍，靠近脚部一侧 | (0.60, 0.40) | step1（起步、蹬、换脚） |
| `close_hands` | 手部特写 | 靠近目标岩点，焦点在抓握的手 | (0.55, 0.42) | zoom（抓/扣/握/拉） |
| `close_feet` | 脚部特写 | 靠近脚点，焦点在踩/挂的脚 | (0.55, 0.55) | zoom（脚/蹬/勾/挂/膝/腿） |

`plan_shots.py` 的规则：角色默认 → 技术关键词覆盖（`dyno`：low→side_90→close_hands；`heel_hook`/`knee`：close_feet→side_45；`flag`：side_90→low→side_45）→ `zoom` 按口播文本选特写部位 → 相邻镜头不重复机位（重复时换成互补机位）。

导演覆盖（读打印的镜头表后按需加，都可重复）：
`--principle <json>`（步骤短标题进 HUD、完整步骤句进 prompt）、`--moment role=t`（手放锚点）、
`--min-speed role=v`（锚点挤在一起时放宽该句慢放下限，如 0.07）、`--angle role=angle`（换机位）、
`--tight role`（该镜必须是中景：抽帧里人物只占画面一小块时用）。
锚点之间只有零点几秒源片而句子 3–4 s 时，真实层会出 1 s 以上的定格——把锚点挪到关键接触瞬间并放宽 min_speed（1124 高抬脚：29.40/29.97/30.17 + 0.07× → 零 hold）。

**参考窗口**：`ref = [moment - 2.0, moment + 2.5]`，**夹在难点窗口 ±0.5 s 内**（最短 2.0 s）；无 `moment` 的 hook/principle 用整个难点窗口。
参考片只含真实动作：把教练站垫上的示范或下一个动作框进去，模型会把它当成这一步重拍。
`moment` 把 step 类 cue 均匀铺在 `[t0, t_peak]`，再吸附到 `analysis_route` 里最近的接触变化（容差 12% 窗口），保证随 cue 顺序递增。

## 2. shots.json 字段

```json
{"schema": "climbing_gen_angle_shots_v1", "crux_id": "...", "tech": "heel_hook",
 "window": [t0, t1], "t_peak": 12.4, "appearance": "米白色印花短袖T恤、黑色长裤、攀岩鞋",
 "series": "mellow", "label": "黑色 · 起步挂脚",
 "model": {"model": "MAGI-2", "modeType": "mixed2video", "ratio": "9:16", "resolution": "1080p"},
 "person_centre": [0.5, 0.5],
 "shots": [{"role": "step1", "index": 1, "text": "<口播>", "start": 6.3, "end": 10.1, "cue_dur": 3.8,
            "moment": 12.08, "angle": "close_feet", "angle_name": "脚部特写",
            "ref": [10.08, 14.58], "gen_dur": 5, "prompt": "...",
            "hud": {"callouts": [{"text": "挂高点", "at": [0.55, 0.55]}],
                    "arrows": [{"kind": "motion", "label": "重心上行", "from": [0.5, 0.5], "to": [0.5, 0.38]}]}}],
 "beats": { ... 与姿态叠加技能的 beats.json 同构，驱动真实层 ... }}
```

- `gen_dur = clamp(ceil(cue_dur + 0.5), 4, 30)`；生成片比播放窗口长就裁（以 60% 处对齐），短就 `minterpolate` 慢放补足。
- `hud.arrows` 的 `from/to`、`hud.callouts[].at` 都是**画布分数**（0–1），只在生成画面上示意：方向取自真实数据（重心升/降），不假装是生成画面的测量。
- `beats` 整段原样交给姿态叠加技能的 `gen_explainer.py`，PiP 的分段慢放、骨架、接触圈、岩点轮廓全部来自它，不在本技能重做。

## 3. HUD 区域（1080×1920）与构图锚定

```text
┌──────────────────────────────────┐
│ [系列·线路]            [原片时间·速度] │ 28–100
│ [步骤卡 ……………………]  ┌──────────┐  │ 108
│                      │  PiP 真实 │  │   288×512，右上
│                      │  机位同步 │  │
│                      └──────────┘  │ 620
│                      [左][右][左][右]│ 680 支撑瓦片（真实接触）
│      主画面：生成镜头（人物居中，留白）  │
│ [原理·来源 ……………………………………]       │ 1522–1650
│ [机位 X · AI 生成 · 示意]  [图例]   │ bottom 92
│ [kicker]                         │ bottom 50
│ [进度条]                    字幕 88% │ bottom 26
└──────────────────────────────────┘
```

生成画面**无法像素锁定**（投影与原机位无关），所以 HUD 分两层：PiP 里是像素锁定的真实骨架/接触/岩点；主画面上只有构图锚定的示意（步骤卡、引线标注、箭头、角标、来源条）。
`check_shots.py` 用 YOLO 在生成帧上找人体框，统计它被**关键 HUD**（PiP、步骤卡、支撑瓦片）遮挡的比例（<25% 通过；特写本来就会占满画面）；底部的原理来源条与字幕带是系列通用的半透明栏，照实报告但不计入。
人体框落不进中央留白区或被 PiP 盖住关键部位时，优先改 prompt 的构图句（`--tight`）重出，其次调 `callouts[].at`。

## 4. MAGI-2 prompt 规则与媒体约束

prompt 结构（`plan_shots.py` 自动拼，可在 shots.json 里改）：
`参考映射（同一位攀爬者/同一面墙/同一组岩点，按参考视频的动作与节奏重拍）→ 机位 → 动作（cue label）→ 构图（竖屏 9:16，人物居中留白；目标岩点位置）→ 风格与排除项（写实纪录、固定机位、无抖动、无变速；无文字/箭头/叠加/边框）`。

- 模型 schema（`libtv model magi-2`）：仅 `1080p`；比例含 `9:16`；`duration` 4–30 整数；`mixed2video` 参考图 ≤10、参考视频 ≤5 段（单段 2–30s，总 ≤30s，单文件 ≤200MB，mp4/mov）。
- 计费按秒，**参考视频时长计入**：参考片段只裁难点相位（见 1），不要上传整条源片。
- `--run` 是同步等待，脚本不再轮询。**单镜实测 10–15 分钟**（官方"预估 2 分钟"不含排队），`gen --jobs 2~3` 并行；
  `libtv_gen.py` 每镜 `count=1` 先出，幂等（`gen/<id>/gen.json`），不满意 `gen --only <role> --force`（重出会新建带哈希后缀的节点，不覆盖旧节点）。
- **libtv 必须 ≥ 1.2.0**：1.1.3 给 MAGI-2 传参考视频时请求里缺时长字段，服务端一律拒绝（`每段参考视频需要提供至少 2 秒的时长`），
  且 `--run` 9 秒就返回连接成功的 JSON（`url: []`）。脚本启动时检查版本。结果 URL 在终态 JSON 的 `reactFlowNode.data.url`（`sd-gen-save-img/…` 路径），
  不是输入参考的 URL——下载后先核对字节数不等于参考片。
- 外观锁定靠参考图（`key_peak.jpg`/`key_start.jpg`）+ prompt 的服装描述；墙面/岩点外观允许差异，由 PiP 对照。

## 5. 校验清单与门禁

- `plan`：每个 cue 一个 shot；`moment` 随 cue 递增；相邻机位不同；`ref` 在 2–30s。
- `real`：姿态叠加技能的分段计划无多余 `hold`/`cut`（见其 SKILL.md）。
- `gen`：每镜 `gen/<id>/<role>.mp4` 存在，`ffprobe` 时长 ≥ 4s；`review/gen_*.jpg` 目检机位/动作/漂移。
- `check`：人体在 ≥2/3 帧检出，关键 HUD（PiP/步骤卡/瓦片）遮挡 <25%；否则重出（`--tight`）或改 HUD 落位。
- `composite` + `hf check`：0 error；`snapshot --at <每个 cue 中点>` 看 PiP 骨架贴身、步骤卡/引线/箭头/机位标识**真的画出来了**（GSAP 回调抛错时 check 仍可能 0 error，必须看图）。
- `finalize`：成片有视频+音频流，时长 = `meta.duration_s`（±0.2s），所有镜头校验通过；交付 `anim3d/<id>/final/<id>_gen_angle.mp4` + `narration.json` + `meta.json`。

## 6. 踩过的坑

- **libtv 1.1.3 → 1.2.0**：旧版给 MAGI-2 传参考视频缺时长字段，服务端一律拒绝且 `--run` 9 秒就返回空 `url`；`libtv_gen.py` 启动即检查版本。
- **`node create … --run` 的终态 JSON 可能早于画布写回**（没有输出 URL），并发时退出码还可能非零：脚本以**解析到的成片 URL** 判成功，拿不到就回查节点；崩溃后重跑会复用画布上已完成的同名节点，不重复计费。
- **并发 `--run` 的写回竞争**：`--jobs 2` 稳；3 路以上偶发写回失败，脚本会回查节点补取。
- **参考窗口必须夹在难点窗口内**：clamp 的 min/max 写反会把教练站垫上的示范框进参考片，模型会把它当这一步重拍（1124 第一版 step1 参考 19.83s 起，含 2 s 示范）。
- **"四周留白"会让模型拍成大远景**：人物只占画面 15% 时步骤卡/引线都落不到人身上。中景镜头用 `--tight <role>`（"身体高度约占画面一半"）。
- **hyperframes 渲染器靠 `id` 发现媒体元素**：`<video>` 没有 id 会被冻结（check 报 `media_missing_id`）；模板里的系统字体要有 `@font-face { src: local() }`，否则 check 报错。
- **`snapshot --at` 每次清空上一帧**：看完一帧先拷出来再拍下一帧。
- github.com 直连不通时，YOLO 权重等模型下载走 git 同一代理（`HTTP(S)_PROXY`），权重固定放工作区 `tools/weights/`，别落在项目目录。
- torch ≥2.6 下 whisperx 自带 pyannote VAD 加载失败（`weights_only`），转写前设 `TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD=1`。
- 源片在映射网络盘（Synology `Z:\`）时，长作业（姿态提取、参考片段转码、PiP 慢放渲染）期间不要用别的进程打开它（`[WinError 33]` 文件锁）。
- hyperframes 固定 0.8.6（`hf_run.py`），check 与 render 必须同一版本；不要用共享 `hf.py`（别的分支会换版）。
- PowerShell 变量不分大小写：脚本里 `$P`（路径）会被循环里的 `$p`（百分比）覆盖。
