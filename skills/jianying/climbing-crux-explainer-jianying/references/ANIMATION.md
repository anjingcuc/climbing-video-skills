# 动画规范与模板契约（anim_template.html / gen_anim.py）

## 目录
- [引擎决策](#引擎决策2026-11-22-threejs-重置)
- [配音](#配音indextts2-音色克隆2026-11-21-用户指定)
- [动画结构](#一段动画的结构10801920-竖屏先渲染画面再-mux-口播)
- [视觉规范](#视觉规范简约示意风用户已定勿回退)
- [hyperframes 契约](#hyperframes-契约模板必须满足改模板后必跑-check)
- [生成与渲染命令](#生成与渲染命令)
- [已知坑](#已知坑)

技术路线依据 `技术报告/LLM攀岩动画教学方案评估.md` 的核心结论：
**混合架构——动作真实性交给姿态数据（视觉动捕），注解/节奏/代码交给程序**。
不 LLM 盲写 3D、不上 Blender。

## 引擎决策（2026-11-22 Three.js 重置）

- **唯一交付引擎：Three.js WebGL + hyperframes**：参数化或独立 GLB 岩壁、真实轮廓的分类型立体岩点、体积角色、
  接触环、CoM 轨迹、支撑区、力臂和分镜相机同场景渲染；GSAP seek 驱动，
  所有状态由时间戳重算。接触匹配使用逐帧 `c/h`，墙面正面、岩点底面与表面接触使用统一 Z 基准。
- **数据边界**：2D COCO 姿态只驱动角色的墙面投影；接触面 Z 来自 scene 声明几何，
  骨盆/膝肘分层是教学估算。不得宣称这是三维动捕/真实深度重建；若需真实空间深度，另接 3D 姿态数据源。
- **legacy 禁交付**：旧 SVG 贴片/绑骨小人只供旧项目复现；新难点必须经
  gen_anim3d.py。纯公式推导可另用 Manim 番外，不进本主线。

## 配音（IndexTTS2 音色克隆，2026-11-21 用户指定）

动画讲解由克隆用户音色的 TTS 旁白驱动（参考音频 `anjing.m4a` 截取的
`narr/ref.wav`，全系列固定同一参考+参数，音色一致）：

```
gen_anim.py（出 narration.json 文本清单）
  → gen_narration.py <narration.json> --repo <index-tts> --make-ref anjing.m4a
      （IndexTTS venv 运行；逐条克隆合成 + 实测时长 → narration_enriched.json）
  → gen_anim.py --narration narration_enriched.json
      （时长重算：intro/outro/replay 拉伸适配真实音频，replay 减速下限 0.15x，
        残差进 hold 冻结——绝不语速凑时长，course-voice 纪律；每条 step 的
        focus+zoom 生成 shots，镜头起止直接绑定该条真实音频 cue）
  → hf.py render → mux_narration.py <anim_dir>
      （旁白音轨铺到 cue 起点 → mux 进渲染成品 → final/*_vo.mp4）
```

- 旁白文案=narration cues（hook/步骤/原理），与原生字幕轨同文——观众
  听得到、剪映里改得了；
- 无 TTS 时首遍可按字数估时长（4.7 字/s）检查构图，但只是预览；
  缺任一 cue 的 WAV/实测时长，第二遍直接失败，预览不得进 final/草稿。

## 一段动画的结构（1080×1920 竖屏；先渲染画面，再 mux 口播）

`narration_track.wav` 由 mux_narration.py 后接进 final；因此 hyperframes check 对
“音频文件未挂 <audio>”的提示是预期 warning，最终门禁看 final MP4 是否带音轨。

```
intro 1.4s   标题区（难点拆解 pill + 技术名 + 英文名）+ 骨架冻结在窗口起点
replay       真实骨架慢速重放（默认 0.45x）：
             dA 段(起点→关键帧) → hold 冻结(力臂最大时刻 ~1.4s) → dB 段(→终点)
             力学图层全程跟随：CoM+轨迹/重力垂线/支撑三角/力臂括注
steps        分步卡片依次浮现于底部区（≤3 步，每步占 replay 的 1/n 窗口）
outro 2.8s   原理卡（principle_short）+ 引用行 + 「看完动画，回到实战」
```

## 视觉规范（简约示意风，用户已定，勿回退）

- 岩馆质感岩壁 + 线路原色立体岩点；墙面倾角须人工声明，岩点类型须区分 explicit 与 inferred。
  角色使用穿衣绑骨 GLB、固定骨长 IK、接触驱动半扣手指、攀岩鞋分区与后腰镁粉袋；
  软阴影帮助判断贴墙距离，关键帧定格平滑转侧视。骨段用中心五点加权滤波，属于时间戳纯函数；
- **不保留实拍远近/大小**：按当前真实骨架范围把人物放大到中央教学区，开场
  从 1.30x 宽视角推进；眼耳点不参与身体取景，防止单点异常把人物缩成远景。
  全景跟随当前身体，特写只保护相关肢体链；远处或线路顶部难点同样放大解析；
- `gen_anim --holds work/route.json` 消费 GRIP 几何；接触环落在当前帧 `c/h`
  确认的真实肢端/岩点，h 几何缺失时只标肢端，不虚构另一个岩点；
- 部位缩放由口播驱动：step 的 `focus` 支持 lh/rh/lf/rf/hips/com/shoulders，
  `zoom` 控制倍率；生成 `shots[{t0,dur,tx,ty,scale,role}]`，正常镜头逐帧跟踪
  当前姿态的 focus；`focus_at:"peak"` 把 tx/ty 设为关键帧回退目标（仅当当前
  部位缺失时使用）。相机位置由时间戳纯函数计算；shot 可借用 cue 后的
  0.45s 间隔，当前回拉在 cue.end+0.43s 完成，下一 cue 开始前结束；
- CoM 琥珀 `#ffb454` + 轨迹 + 向下重力虚线；支撑三角青 `#3ce0ff`
  （fill 0.08 / stroke 0.55）；力臂括注橙 `#ff9a5c`，hold 期间加粗并出
  「▲ 力臂最大时刻」标签；
- 文本分层纪律：动画内**只烘焙**结构性短文案（技术名/步骤短标题 ≤8 字/
  principle_short ≤22 字/引用行）；**完整讲解句走 narration.json →
  剪映原生字幕轨**（用户后期可改字）。字幕默认在 88% 线，HUD 另有预留时才用
  `plan.anim_subtitle_y` 覆盖；不得把完整句烘焙成长段卡片。
- 底部固定「动作来自真实攀爬骨骼数据 · 时间戳确定渲染 · 完整讲解见原生字幕」。

## 时间重映射（gen_anim 计算，模板执行）

两种时间轴，由 `meta.timings.mode` 区分，模板只读数据：

- **flow（推荐，2026-11-25）**：`gen_anim.py --flow-beats <beats.json>`（需 `--narration`）。cue 时间与 `audio-preview`
  完全一致（0.30 s 起始、0.45 s 句间），姿态跟随共享 `flow_retime.py` 的口播锚点分段慢放表：
  `timings.flow[k]` = 第 k 个输出帧应显示的源帧位置（相对 `wa`，浮点），`timeToFrame(t)` 在表中线性插值。
  源帧只进不退、不在一帧上冻结整句；`timings.orbit=[t0,t1]` 是定格侧视环绕跟随的句（最后一个口播锚点所在句），
  `timings.title_until` 是标题卡停留到的 hook 句结束，`timings.outro` = 最后一句结束（其后的 tail 定格显示原理卡），
  `timings.pieces/anchors/window` 是求解器报告，便于与真实影像分支逐项对照。两条讲解片的同一句话因此说同一一下。
- **侧视运镜**：`timings.orbit = [入, 出, 方位角°]`。动态类动作（tech/name_zh 命中 dyno|deadpoint|swing|lunge）从起跳句锚点前 0.3 s
  转到扣点锚点后 1.0 s，方位角 46° 并略微抬高相机，看清重心弧线与岩点凸出；其他技术保持 34°。相机位置始终是时间的纯函数。
- **legacy**：`timeToFrame(t)`：intro 冻结在 wa → 线性慢放 dA=(kf-wa)/fps/speed → hold 冻结 kf → 线性慢放 dB → outro 冻结 wb。
  关键帧 kf = 难点窗口内**力臂最大**的帧（crux.json 可用 `t_peak` 覆盖）。

hook 切片（导演的 hook_anim）在 flow 下以最后一个口播锚点为中心：前 1.4 s、后 1.2 s。

## 场景外观（2026-11-25）

- **实拍墙面**：scene 的 `wall.photo`（源片无人空墙帧）经 `scene_assets/wall_photo.jpg` 加载，
  `fitSourceToStage` 用全部带 `source_pixel` 的岩点拟合源像素→舞台的相似变换，把照片贴在声明墙面 `Z≈0` 上，
  每个 GRIP 岩点落在自己的像素上；加载成功后参数化墙板/拼缝/落垫隐藏，`window.__CLIMBING_SCENE_PHOTO__`
  记录 `{requested, loaded, error, fitSamples}`。左右镜像延伸、上下拉伸边缘行。它只是外观，不改变 2.5D 的边界。
- **岩点**：每个岩点按 GRIP 颜色簇的 `color_hex` 上色；难点附近的所有 GRIP 候选点作低透明度上下文（上限 40）。
- **人物**：Blender 里按真实攀爬者配色（`--tshirt-color/--shorts-color`）。
- **动作叙事层**（`tech`/`name_zh` 命中 dyno|deadpoint|swing|动态|摆荡|跳跃）：重心弧线、蓄力/送髋/最高点三个标记与投影标签、
  重力箭头、上冲阶段的重心速度箭头、三个关键瞬间的骨架残影；`window.__CLIMBING_DYNAMICS__` 给出所用帧下标。
  蓄力标签在点的下方；标签容器 `data-layout-allow-occlusion`。

## hyperframes 契约（模板必须满足，改模板后必跑 check）

- 根节点 `<div data-composition-id="main" data-start="0"
  data-duration="{{DURATION}}" data-width="1080" data-height="1920"
  data-fps="30">`；`window.__timelines["main"] = tl` 注册 GSAP 主时间轴；
- 主时间轴 = `tl.to(proxy, {t: dur, ease:"none", onUpdate: draw})`，
  渲染器靠 seek 驱动，**所有视觉状态必须是 t 的纯函数**（禁止依赖真实时钟）；
- 每个淡出后跟 `tl.set(..., {opacity:0})` 硬杀（非线性 seek 不留残影）；
- gsap 从技能 `assets/gsap.min.js` 本地拷贝（离线可用；CDN 兜底仅在
  assets 丢失时启用）。

## 生成与渲染命令

```powershell
$PY="C:\Users\anjing\miniconda3\envs\climb\python.exe"
$TTS="D:\workspace\AI-video-cut\.venv-tts\Scripts\python.exe"
$SK="C:\Users\anjing\.agents\skills\climbing-crux-explainer-jianying\scripts"
$PA="C:\Users\anjing\.agents\skills\climbing-pose-analysis\scripts"
$A="work/analysis_route.json"
$C="work/crux_<tech>.json"
$P="knowledge/principles/<tech>.json"
$D="anim/<tech>"

# 1) 专业文案/GRIP/姿态 -> 口播清单（估算时长只用于首遍预览）
$PY $SK/gen_anim.py $A --crux $C --principle $P --holds work/route.json `
  --out-dir $D --speed 0.45 --pad 0.8
# 2) 固定参考音，逐条生成真实 WAV + 实测时长
$TTS $SK/gen_narration.py $D/narration.json --repo <index-tts> `
  --make-ref D:\workspace\anjing.m4a --out-dir $D/narr
# 3) 完整命令重复同一输入，只用真实 narration 重排时间轴
$PY $SK/gen_anim.py $A --crux $C --principle $P --holds work/route.json `
  --out-dir $D --sprite sprite2/rig --speed 0.45 --pad 0.8 `
  --narration $D/narr/narration_enriched.json
# 4) 转为真正 Three.js 项目；逐帧 h=肢体→岩点，复制口播/meta/字幕
$D3="anim3d/<tech>"
$PY $SK/gen_anim3d.py --data $D/data.js --out-dir $D3
# 5) 机检 + 每个 shot 的中点抽帧（逗号分隔）+ 高质量渲染 + 旁白混流
$PY $PA/hf.py --cwd $D3 -- check
$PY $PA/hf.py --cwd $D3 -- snapshot --at <shot1_mid,shot2_mid,...>
$PY $PA/hf.py --cwd $D3 -- render --quality high --gpu
$PY $SK/mux_narration.py $D3
```

完成判据：check 0 error；第二遍 role/文本/WAV/实测时长逐 cue 完整；
每个 focus cue 恰好一个有效 shot；逐 shot 抽帧确认姿势、岩点、缩放和回拉；
mux 脚本验证 final 有音轨、所有 cue 在总时长内、ffprobe 时长与
meta.json `duration_s` 相差 ≤0.2s。旁白条数 = hook+步骤+可选 zoom+原理。

## 已知坑

- hyperframes 首次运行要下载 chrome-headless-shell（~200MB）；安装器经代理
  仍可能只解出残档（症状：`Waiting for another hyperframes process` /
  `Extraction failed` / 启动报 `0xC0000035`）。**手工修复**：经代理下
  `https://storage.googleapis.com/chrome-for-testing-public/<版本>/win64/chrome-headless-shell-win64.zip`
  删残目录后 Expand-Archive 到 `~/.cache/hyperframes/chrome/chrome-headless-shell/
  win64-<版本>/`；check/snapshot 可用 `HYPERFRAMES_BROWSER_PATH` 指本机 Chrome
  顶替，但 **render 需要 headless-shell**（drawElementImage 路径）；
- 环境下载一律走代理 `http://192.168.33.1:7890`（HTTPS_PROXY/HTTP_PROXY/
  NODE_USE_ENV_PROXY=1）或国内镜像（PyPI 清华、HF→ModelScope）；
- **data.js 必须在 index.html 里显式 `<script src="data.js">`**（漏掉 =
  `window.__ANIM_DATA` undefined → 内联脚本整段死 → check 报
  「Timeline did not advance under seek」）；
- 模板必须带 hyperframes 组合根（`data-composition-id/main/data-width/
  data-height/data-fps/data-duration`），缺了 lint 三连报；
- 文本对比度 ≥4.5:1（check 卡 WCAG AA，深底灰字别用 #6d7f92 这种临界值）；
- 改 3D 模板后重新运行 gen_anim3d；改数据/口播则先重跑 gen_anim，再转 3D；
  勿手改生成的 index.html。
- data.js 里坐标已是画布坐标（Python 端完成 STAGE 适配），模板勿再变换。
