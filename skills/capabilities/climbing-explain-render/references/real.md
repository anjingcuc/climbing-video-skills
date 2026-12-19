# 真实叠加 · flow、机位、样式与核对

## 连续分段慢放

`flow_retime.py` 是唯一求解器，`gen_explainer.py` 负责素材、逐帧数据与最终化；没有跨技能 import。

边界依次是 window 起点、各拍 moment、window 终点。每段速度为源时长/口播时长并夹在 min/max 内：

- 源时间只进不退；后一句指更早的一下直接拒绝。死时间只允许向前剪掉，不快进、不回放。
- 原片填不满时先在 window_limits 首尾借片；仍不够才在该段结束所对应的 narrated moment 定格。
- 句间空隙继续向前，不插入额外定格。唯一额外套用是片尾 1 s 结束定格。
- 慢放用逐段 setpts + mci，逐输出帧姿态线性插值；接触取最近源帧。不要把整段先过采样到 300 fps。

`--duration 3` 只用于短冒烟：主口播截到 2 s、再加 1 s 片尾；生产段省略它。

## Locked-off 机位

一个难点只有一个相机。场景 = 所有使用源帧的肩—踝身体框 ∪ 相关岩点框；面部关键点不入框，骨长离群点剔除异常远端。

窗口为 9:16，场景 margin 1.30，至少三个身位高；中心由身体均值 0.6 与场景中心 0.4 合成，再夹进画幅。落点画布 `(54%,47%)`，整段不推不拉、不随 focus 改相机。素材只裁这个固定窗口外加 24 px，并按画布分辨率渲染。

## 线路叠加白名单 R 与证据集合 E

`style=explainer|boulder` 的 real 分支必须传 `--reveal <holds/reveal.json>`。生成器按 climbing-grip-contact 的 reveal schema 校验，并要求 `reveal_hold_ids` 非空、reveal/holds/contacts 显示尺寸一致、R 中 id 都在 holds 中；缺失或校验失败在解码前退出 2，不写 ready meta。

- **R 是线路叠加白名单，E 只是证据/取景。** `R=reveal_hold_ids`；`E=crux.evidence.route_hold_ids`。`E-R` 合法，真实旁线接触也可保留在接触账本中，但不得产生岩点叠加。
- explainer 的 `D.holds/hold_geo` 只含 `(E ∪ 使用帧 on contacts) ∩ R`；`route` 只由 R 决定，不输出非线路 id 或“·非橙”标签。`anc_geo` 仅在其 id 属于 R 时绘制，推断锚点不会借接触证据进入画面。
- R 中而 E 中没有的目标点可以在 boulder 高亮；这不把全部识别岩点提升为线路，也不要求它进入 explainer 的 `D.holds`。
- 两种 real 的 `beats.<role>.holds`、`from/to hold:N`、`not_before.hold` 都必须属于 R；模板是否消费该字段不放宽门禁。`holds-extra` 只补几何，不能扩大 R，推断 `inf_*` 不开放 force。
- `--check-only` 在真实渲染前执行同一 reveal 输入门禁、两种 real 的静态门禁和 boulder 动态门禁；JSON 形状、退出码与无输出承诺见 [contract.md](contract.md)。

两种 real 样式都保留原片颜色，绝不套用 readline 灰度。`meta.draft.json.reveal_gate` 只声明已执行的输入/叠加门禁：`source_colour=code_path_no_greyscale`、`encoded_pixel_audit=not_run`；它不是 final.mp4 的独立像素证明，最终仍须抽帧人检。

## explainer（默认）

画骨架、关节、接触圈、岩点真实轮廓、重心与 2.5 s 轨迹、明确 on 接触构成的支撑区、力/运动/旋转趋势箭头、步骤卡、速度药丸、支撑瓦片与原理来源条。

- on 绿、off 红、unknown 不画接触圈，也不进入支撑区；地面/推断点保留各自语义。
- force 琥珀实线、motion 青色虚线、torque 红色弧线；不从二维证据虚构力矩数值。
- 每个动作步骤至少一条箭头；站稳的句子不要写几乎零位移的 hips motion。
- 默认 tiles=top-right。原理条在 principle 句淡入并保留，88% 字幕带留空。

## boulder

沿用完全相同的 flow、frames/camera/holds。`boulder_style.py` 预先计算并门禁，模板只画：

- 不画骨架、关节、接触圈、支撑三角和重心轨迹；画岩点高亮、force/motion 箭头、深底标签、技术卡、N 点支撑药丸和原理条。
- from 为肢体的 force 必须从亮起时实际接触岩点的轮廓边缘出发，且该接触 id 必须属于 R；旁线接触即使有几何也拒绝，稳定接触不足 0.1 s、离点或没有轮廓同样拒绝。可靠 R 接触上的 force 允许，箭头离点即收起。所有违反都在渲染前按具体 JSON 路径失败。
- motion 不受 R 限制：它是本句开始到当前的真实位移，小于阈值自动收起，不借白名单推断运动。
- `label_placement.py` 是本技能的本地模块，讲解段渲染与静态标注引擎共用：标签避开人物、所说明岩点、顶部面板、字幕带与其它标签；人物移入后才重放。
- `boulder_audit.json` 有 errors 时在 ffmpeg 前失败，不出 index.html/data.js。通用生物力学不要求虚构页码。
- 难度讲解的 boulder 精讲必须传 `--hud-top 96`，让顶部技术卡与章节条分离；独立讲解段默认 `0`。ready meta 的 `screen_reserved` 记录实际保留区，不能只靠各阶段各自避让。`zoom` 近景卡采用最宽 360 px 的左侧多行排版，为抬手等大幅动作留出净空；人物遮挡仍由最终逐帧掩码实测，不靠固定位置放行。
- 源片、flow 时间映射、crop、scale 与生成器版本未变时，默认复用哈希有效的 `retimed.cache.json`；`--no-resume` 强制重算。HUD-only 变更仍须重跑 HF 与 crux Guard，不能把旧画面审计套到新画面。

## 口播与路径

narration_preview.wav 来自口播契约同目录，WAV 实测时间轴不再估时。字体用 --font 或 CLIMBING_BOLD_FONT；浏览器与 HyperFrames 路径只走显式参数/env。源片必须是项目内本地副本，不在渲染时读网络盘。

## 抽帧清单

- 整个攀岩者、相关岩点都在固定窗口内，四周有留白；骨架贴身，接触圈与三态一致。
- 箭头、标签、步骤 HUD、瓦片和原理来源条真的画出来；check 通过不能代替看图。
- 瓦片不压原理条，标签不压人/岩点，88% 字幕线没有被烧录字幕占用。
- final.mp4 有视频与音频，帧率/时长/sha256 与 meta 一致。

## 排错

- hold 很长：口播与动作对不上；先改 moment/句子/窗口，不接受连续卡顿。
- 箭头全没但 check 过：看 snapshot 和成片段帧，排查 draw() 异常；不要只信 page_error。
- boulder 报稳定接触：把箭头移到接触建立后，或加 not_before；不要改 contacts 凑门禁。
- ffmpeg 内存暴涨：确认按画布分辨率缩放、没有整段高倍过采样，串行运行重任务。
