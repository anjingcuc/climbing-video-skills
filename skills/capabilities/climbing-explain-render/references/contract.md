# 讲解段契约

## 输入

- `climbing-pose-tracking / biomech`：`frames[i].kpts/com/limbs`，`fps/n_frames/torso_px`；显示像素坐标。
- `climbing-grip-contact / holds`：`width/height/holds[]`，每点的 bbox 与 contours；最大轮廓进入 SVG。
- `climbing-grip-contact / contacts`：JSONL 首行 meta、之后每帧一行；按帧号接到 biomech，on/off/unknown 原样保留，unknown 绝不当 off。
- `climbing-narration / narration_timed`：对象而不是裸 cue 数组；本生成器消费 `cues[]`，kind=principle 时还读 `principle_id/citation`。同目录 `narration_preview.wav` 是成片音轨。
- crux 原始对象提供 id、技术名、源窗口与相关岩点 id；它不是草稿 plan。

消费方测试只用生产者的契约夹具与 schema，路径相对仓库根；不运行生产者的 CLI、GPU 或 GRIP。

## beats.json

`contracts/beats.schema.json` 的常量是 `climbing_explain_beats_v1`。生成器把缺省值规范化后写回段目录：

- `crux_id` 只允许安全的小写 id；`style=explainer|boulder`；默认 kind=explainer。
- `timing=flow`；`window` 是一遍连续播放的源范围，`window_limits` 允许首尾借片。
- `speed.min/max` 是默认速度夹取，单拍可用 `min_speed/max_speed` 覆盖。
- `beats.<role>.moment` 是原片秒，`at` 默认 0.6；label/sub/focus 控制 HUD，holds 控制 boulder 岩点高亮。
- `arrows[]`：force/torque 写 from/to，motion 写 motion；`not_before` 可让 boulder 力箭头等待稳定接触。
- `style=analysis` 时必须有 `analysis` 扩展位：`panels` 六键、`debounce.on_s/off_s`、至少一条 `arrow_track`；箭头轨规范化为 cue 内的输出秒，并派生基座 `arrows[]`。字段含义见 [analysis.md](analysis.md)。
- `tiles` 缺省取 tokens 的 top-right；hidden 只用于不需要支撑瓦片的画面。bottom-left 不是合法契约值。
- review 角色沿用 narration_timed 的 r0/gN/fN/r9；good/fix/info 各拍需要 label/source，fix 还需要 correct。

schema 管字段形状，`flow_retime.py` 另管跨拍承诺：moment 必须递增并落在 window 内，cue 不重叠。

## 段目录

交付位置固定为 `segments/<crux_id>/`：

- `final.mp4`：真实画面、叠加层与口播的 ready 成片。
- `beats.json`：本次实际使用的规范化分镜。
- `meta.json`：通过 `contracts/segment.schema.json` 的 `climbing_explain_segment_v1`。
- `retimed.mp4/index.html/data.js/narration_track.wav/gsap.min.js/meta.draft.json` 等是合成工作文件；它们不构成 ready 段，也不进章节计划。

`--skip-ffmpeg` 只准备合成并写 meta.draft.json，绝不写 meta.json 冒充 ready。

## meta.json

- 默认真实叠加是 `branch=real`、`style=explainer|boulder`；分析样式是 `branch=analysis`、`style=analysis`；两者都为 `timing=flow`，分支与样式必须匹配。
- `video` 固定六字段 `path/sha256/duration/width/height/fps`；path 只能是 final.mp4，1080×1920。
- `beats=beats.json`；`tokens` 记录 tokens schema 与实际 tiles；`hyperframes.version` 是 check/render 实际共用版本。
- `source_time_monotonic=true` 是生成器核实过的承诺，不是作者手写的声明；发现回退会拒绝写 meta。
- `n_frames` 是计划输出帧数，`segments[]` 记录输出区间、源区间、play/hold 与名义速度。
- `citation` 来自 principle 或 review 的来源，不允许伪造书页；通用生物力学保持无页码。

最终化会先跑 HyperFrames check/render，再探测 final、核对时长、算 sha256，最后同时校验 beats 与 meta；任一失败都不存在 ready meta。

## 三维子契约

- beats 只新增 `style=three`；声明几何不塞进 beats。`contracts/scene.schema.json` 负责 scene.json，`contracts/glb_manifest.schema.json` 负责 wall/holds/character、关节 sidecar、附件与许可的逐文件清单。
- ready meta 为 `branch/style=three`，`three={scene,glb_manifest,camera_mode,verification,prebuilt_glb}`；后两类文件名固定，prebuilt_glb 必须为 true。字段含义与门禁读 [3d.md](3d.md)。
- 三维 ready 目录另有 `scene.json / glb_manifest.json / verification.json`；data.js、index.html、scene_assets、renders、work 与 animation_delivery.json 都是工作文件。preview 不能写 ready meta。
- 三维最终化还须验证 scene 与 GLB 清单、逐资产哈希、真实浏览器 verification 和 flow 单调性；旧 `CLIMBING_CRUX_SCRIPTS` 不再是任何脚本或文档的运行依赖。
