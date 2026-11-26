---
name: climbing-scene-3d-animation
description: 把攀岩第一技能的 analysis_route/route/crux 与第二技能的 principle/narration_enriched 转成 GRIP 驱动的 2.5D/轻量 3D scene.json、分资产 GLB 清单和 Three.js 口播对齐难点动画。用于单张岩壁照片的可编辑场景、像素射线到独立三维岩点、CharacterCreator+MakeHuman/MPFB2 人物 GLB、fSpy+Blender 人工相机匹配，以及 preview/final 接触与口播门禁；不宣称单图真实深度，不用 procedural 人物冒充 final。
---

# 攀岩场景与三维难点动画

消费第一技能 `climbing-video-analysis-director` 和第二技能 `climbing-technique-narration` 的已完成产物。共享 `climbing-crux-explainer-jianying` 继续拥有姿态适配、Three.js 模板和混流实现；本技能只增加 scene 几何、GLB 资产包、薄适配器和交付门禁。

这是难点讲解的**可选分支**：用户要三维原理动画、且 GLB 资产与许可齐全时才做；用户要真实画面或说「暂时不做动画版本」时走 `climbing-pose-overlay-explainer`。做双版本时分析、口播、beats.json 只做一份，两条片共用同一张口播时间表。

开始处理 scene/相机/接触点时读 [SCENE-CONTRACT.md](references/SCENE-CONTRACT.md)；准备人物、选择开源工具或核验许可时读 [OPEN-SOURCE-STACK.md](references/OPEN-SOURCE-STACK.md)；制作或修改 GLB 人物、背面朝向、关节接触或岩点形状前，必须按 [AVATAR-AND-HOLDS.md](references/AVATAR-AND-HOLDS.md) 的可检查门槛验收。

## 硬边界

1. 单图只生成声明几何上的 2.5D/轻量 3D。默认 `camera.mode=synthetic_2p5d`；只有人工完成匹配、填入实际参数并提供存在的 fSpy/Blend 文件，才标 `matched`。MoGe 只作粗模，不宣称单图真实深度。
2. 保留每个 GRIP 岩点的 `id/source_pixel`，世界点由针孔射线与声明墙面求交。有限数、旋转矩阵、重复 id、平行/背面交点全部硬校验。
3. 人物优先现成穿衣绑骨 GLB。`procedural` 仅 preview；final 必须 `prebuilt_glb` 文件真实存在、许可逐项核验、接触点人工复核。不得把 preview 改个目录名当 final。
4. 原 `role/text/wav/dur` 和 focus/zoom 元数据来自第二技能。final 不接受字数估时、缺 WAV、假 dur 或部分音频预览。
5. 不复制共享 `gen_anim.py`、`gen_anim3d.py`、`mux_narration.py`。缺失时按适配器报错设置 `CLIMBING_CRUX_SCRIPTS`，不要在本目录重建旧引擎。

## 输入与目录

```text
<work>/
  analysis_route.json       第一技能：真实姿态 + 逐肢 on/off/unknown 证据
  route.json                第一技能：image_size + GRIP holds + candidate_holds
  crux_instances/<crux_id>.json 第一技能：export-crux 已确认实例及 paths
  camera.json               默认合成相机或人工 fSpy/Blender 匹配结果
  avatar.json               用户人体参数与人物资产清单
  scene.json                本技能预览输出；正式推荐 project/scene/<crux_id>/scene.json
<project>/
  knowledge/principles/<tech>.json
  narration/<crux_id>/narr/narration_enriched.json
  character.glb             用户提供的正式人物；墙/岩点 GLB 可独立提供
  anim/<crux_id>/              build-data：data.js/meta/narration/WAV 轨
  anim3d/<crux_id>/            build-three：Three.js + scene.json + scene_assets/
```

`route.json` 的 `holds` 是接触确认几何；不要用 LLM 猜点替换 GRIP。`analysis_route.json` 仍是动作事实源，scene 只补墙面几何，不把 2D COCO 投影说成三维动捕。所有实例路径使用第一技能 export-crux 的 `crux_id/paths`；`tech` 只用于 principle 复用，不能作为 scene/anim/anim3d 目录。

## 1. 准备现成人物 GLB

复制 [avatar.default.json](assets/avatar.default.json) 到项目，保持用户 `height_cm=165`、`arm_span_cm=162`、`weight_kg=60`，除非用户明确改参数。固定清单为 `model_file=character.glb`、`generator=CharacterCreator+MakeHuman/MPFB2`、`rig=makehuman_game_engine_53`。

本机已有验证过的基础资产缓存，见 [avatar.asset-cache.json](assets/avatar.asset-cache.json)：基础 53 骨骼 GLB、关节 sidecar、短袖、短裤、鞋、短发和许可文件。它是生成起点，不是已完成 165/162/60 匹配和动作重定向的正式人物；复制到项目后仍需完成下述定制与导出。

优先在 Blender 中定型，不在 Three.js 运行时修模。已验证的便携版 Blender 位于 `D:\workspace\climbing-videos\tools\blender-4.5.16\blender-4.5.16-windows-x64\blender.exe`。执行：

```powershell
& <blender.exe> --background --python <本技能>/scripts/blender_prepare_climber.py -- `
  --input-dir <charactercreator-cc0资产目录> --out-dir <work>/blender_climber
```

脚本烘焙并删除全部 morph，同时把男性形态同步到 53 骨骼；去掉辅助头部透明片、固化暖肤色与服装颜色，生成有厚度的贴合黑发，并按面位置/法线区分攀岩鞋橡胶鞋底、鞋尖、后跟和鞋面。后腰镁粉袋与腰带是独立网格、刚性绑定 `pelvis`，不增加第二套骨架。身体/衣服/鞋/头发/装备统一到一个 53 骨骼 Armature。

脚本先对全部网格和骨骼做等比身高校准，再保持肩线、左右对称地校准双臂骨骼链和蒙皮；输出可编辑 `climber.blend`、`climber.glb`、`climber.joints.json`、`climber_manifest.json` 和背面/后 3/4 预览。GLB 回读目标：Body 赤足高 1.650m±3mm、骨架链臂展估算 1.620m±10mm、1 skin/53 joints/0 morph。臂展不含指尖软组织，60kg 仅是记录参数；许可仍须独立核验。人物用全系列统一的标准模型（165 cm / 162 cm、蓝色 T 恤 + 卡其短裤），不随攀爬者着装变化——观众靠岩壁、岩点和动作把它和实拍对上号，不靠衣服。

项目 `avatar.blender.manifest` 指向实际 manifest，`provenance.avatar_asset_pack.base_body_joints`（经 avatar.asset_pack 传入 scene）必须指向新版 `climber.joints.json`，不能让旧 sidecar 污染新骨长。需要重新调整体型时进入 MakeHuman/MPFB2；manifest 的实测值优先于预设名称。

许可分开记账：CharacterCreator 代码 `GPL-3.0-or-later`；MakeHuman 输出及明确标 CC0 的基础资产按当前上游说明核验；衣服、鞋、头发、纹理、装备、动画逐项记录作者/URL/许可。默认 `license_verified=false`，实际核验后才改 `true`。

**完成**：真实 `climber.glb`、匹配的新版 sidecar 与 avatar.json 可解析；`.blend` 可编辑，manifest 记录实测身高/骨架链臂展、1 个 53 骨骼 Armature、0 morph、贴合黑发、攀岩鞋分区、后腰装备、背面根节点和许可记录。只有 procedural 或未清理的旧资产时继续 preview。

## 2. 完成 fSpy/Blender 人工节点或明确使用合成平面

- 快速 preview：复制 [camera.default.json](assets/camera.default.json)，按 `image_size` 调整内参。默认相机与 `Z=0` 平面只提供确定性的相对几何。
- **让三维场景像真实岩馆**（用户 2026-11-25：符合真实的攀岩场景）：在 `camera.json` 的 `wall.photo` 里放一张源片的**无人空墙帧**
  （本例 `scene/wall_photo.jpg`，0.5 s，1080×1920）。它只提供外观：Three.js 用全部岩点把照片贴到声明墙面上，
  真实岩点颜色、胶带、黑色 volume、垫子都来自原片，正面视角与原片一致；侧视仍是平面照片，不宣称深度。
  没有照片时才用参数化墙板。墙面倾角没有实测就保持 0°，并写进 `additional_limitations`。
- 人工匹配：在 fSpy 标定透视并导入 Blender；用墙板/已知尺寸建立低面数可编辑岩壁，保存 `.blend`，按需导出独立 `wall.glb` 和 `holds.glb`。把实际内参、世界到相机 `R`、相机世界中心 `C` 写进 camera.json，再提供真实 `fspy_file`/`blender_file` 并设 `mode=matched`。
- 需要自由环绕或真实局部几何时，补拍多视角素材后升级 Meshroom/Photogram3D；清理、减面、拆岩点并重新对齐 route。不要用 MoGe 小岩点猜测替代人工复核。

**完成**：相机模式与证据一致，墙面/尺度/可编辑源明确；原照片视角外允许运镜的范围已记录。

## 3. 生成 scene.json

```powershell
$PY="C:\Users\anjing\miniconda3\envs\climb\python.exe"
$RUN="C:\Users\anjing\.agents\skills\climbing-scene-3d-animation\scripts\run.py"

& $PY $RUN scene --route <work>/route.json --crux <work>/crux_instances/<crux_id>.json `
  --camera <work>/camera.json --avatar <project>/avatar.json `
  --out <project>/scene/<crux_id>/scene.json --mode preview
```

逐点检查 `source_pixel/world_position/normal/contact_point/radius/limbs`。没有人工接触点时是 `surface_fallback_requires_review`；在 GRIP/Blender 中指定二维 `contact_pixel` 或三维 `contact_point`，或将复核后的 `contact_point_reviewed=true` 写回 route 对应 hold，再重建 scene。

final 场景需资产相对 scene.json 可解析。若 `character.glb` 实际在 avatar.json 旁，final 时把 scene.json 输出到同一目录，或使用正确的相对路径。正式重建：

```powershell
& $PY $RUN scene --route <work>/route.json --crux <work>/crux_instances/<crux_id>.json `
  --camera <work>/camera.json --avatar <work>/avatar.json `
  --out <project>/scene/<crux_id>/scene.json --mode final
```

**完成**：scene 记录 `wall/camera/routes/crux/avatar/assets/provenance/limitations`；输入哈希齐全，无伪造 matched，final 的 GLB/许可/接触门已过。

### 三维视觉与接触口径

- `wall.tilt_deg` 为人工声明：正值仰角、负值正倾角；缺省 0°。无实测不得自动猜倾角。岩点 `type` 优先人工标注；`bbox_inferred/contact_limb_inferred` 仅作视觉塑形，不能据此宣称已识别抓握方式。
- scene 增加 `depth/surface_contact_point/surface_normal/color_hex/type_source`。Three.js 使用同一墙面局部正面 `Z=0`，岩点背面贴墙并向外凸出，接触环落在声明的接触面，禁止墙、点、人三套 Z 基准。
- 无 `wall.glb` 时使用带砂砾、板缝、T-nut、镁粉痕和落垫的参数化岩壁；有实际 GLB 时按 scene 映射加载。`holds.glb` 的节点须命名为 `GRIP_Hold_<id>` 或 `hold_<id>` 才替换对应岩点，加载失败必须显式报错。
- 人物 wrist/ankle 保留真实 COCO 投影，抓握点位于岩点表面，二者不混为同一解剖点。固定骨长双段 IK 使用全片肢体投影 P85 确定统一 UNIT，接触残差逐帧保留；手指闭合是接触驱动的教学预设，不是手指动捕。
- 相机为低畸变透视，开场推进、focus 跟随；动态类动作（dyno / deadpoint / 摆荡）在起跳句锚点前 0.3 s 转到 46° 侧视并略微抬高，扣点锚点后 1.0 s 转回正面——
  飞行段的重心弧线和岩点凸出由此有了纵深；其他技术在关键帧定格转 34° 侧视展示倾角/贴墙距离/支撑区。侧视里身体离墙的距离来自姿态重定向的声明深度，不是实测值。所有运镜与姿态仍为时间戳纯函数。

## 4. 生成口播对齐数据

先做静音 preview 可使用首遍估算时间检查构图：

```powershell
& $PY $RUN build-data <work>/analysis_route.json --route <work>/route.json `
  --crux <work>/crux_instances/<crux_id>.json --principle <project>/knowledge/principles/<tech>.json `
  --scene <project>/scene/<crux_id>/scene.json --out-dir <project>/anim/<crux_id> --mode preview
```

正式版使用第二技能已经审听的 enriched，不重新估时、改词或漏句：

```powershell
& $PY $RUN build-data <work>/analysis_route.json --route <work>/route_3d.json `
  --crux <work>/crux_instances/<crux_id>.json --principle <project>/knowledge/principles/<tech>.json `
  --narration <project>/narration/<crux_id>/narr/narration_enriched.json `
  --scene <project>/scene/<crux_id>/scene.json --out-dir <project>/anim/<crux_id> --mode final `
  --flow-beats <project>/anim/beats.json
```

**时间轴与真实影像分支共用一张表（2026-11-25）**：把姿态叠加分支的 `beats.json`（每个 cue 的 `moment`）用 `--flow-beats` 传进来，
三维动画就按共享 `flow_retime.py` 的口播锚点分段慢放走：每句口播所说的那一下落在该句 60 % 处，源帧只进不退、
不在一帧上冻结整句、死时间才跳掉。旧模型（起点→关键帧慢放、关键帧冻结半句、再慢放到终点）会让「右臂后抡」这句话
对着已扣住点的定格画面讲；`meta.timings.mode=flow`、`timings.flow` 是逐输出帧的源帧位置，模板的 `timeToFrame` 直接读它。
不带 `--flow-beats` 仍走旧模型。三维没有帧率下限（默认下限 0.05×）。侧视运镜由数据给：`timings.orbit = [入, 出, 方位角°]`（见「三维视觉与接触口径」），
标题停留到 hook 句结束（`timings.title_until`）。

`route_3d.json`：final 要求每个入场景的岩点都有复核过的接触点。接触点不是猜的——`scripts/contact_pixels_from_pose.py --analysis --route --frame <空墙帧>
--t0 --t1 --out route_3d.json --review-out qa_contact_pixels.jpg` 取 contact-v2 判定该肢体 `on` 的帧里腕/踝端点的中位数，
并画出「岩点框 + 接触十字」的核对图；逐个目检后才算复核（`contact_point_reviewed=true` 由脚本按证据写入）。
场景只收难点窗口内真实用到的点，其余 GRIP 候选点作低透明度上下文。

scene 与 data 的 mode 必须同属一条 final 链；preview 后续显式降级可以，但不能晋级为 final。共享脚本缺失时按报错传 `--shared-scripts <目录>`（放在子命令参数中）。

**完成**：`data.js` 的 GRIP `c/h` 和姿态来自上游，cue 顺序/文本/WAV/实测 dur 完整；每个 focus cue 有且仅有一个对应 shot，时间轴由真实音频驱动。

## 5. 构建 Three.js，验收后渲染与 mux

```powershell
& $PY $RUN build-three --data <project>/anim/<crux_id>/data.js `
  --scene <project>/scene/<crux_id>/scene.json --out-dir <project>/anim3d/<crux_id> --mode final
```

该步骤调用共享 `gen_anim3d.py`，另写 `scene.json`、`scene_assets/` 和 `animation_delivery.json`。wall/holds/character 保持分资产。当前共享模板已接入 `GLTFLoader + scene_runtime.js + glb_runtime.js`：真实加载基础人物和头发/T恤/短裤/鞋的独立 Armature，并同步做 COCO17 二维方向→骨骼四元数重定向；成功后才隐藏程序化人物并设 `window.__CLIMBING_PREBUILT_GLB__=true`。这只证明现成人物已实际渲染，不等于恢复真实深度或完成全接触点 final 复核；final 仍须通过完整资产、许可、口播、接触和媒体门。

用上游 `hf.py` 执行 `check`、开场/每个 shot 中点/结尾 `snapshot`，通过后才 `render`。HyperFrames 版本、0x800700e8、降级重试和原始预览 frame 路径统一按 `climbing-pose-analysis/references/RENDER-RUNTIME.md`，不要在旧命令里写死 0.8.6。Blender 单骨架项目另用 `scripts/verify_clean_glb.py --url <raw-composition-preview> --out <project>/anim3d/<crux_id>/verification.json` 核验 1 个 Armature、53 骨骼、0 morph、固定骨长双段 IK、自然脚踝、背面、每个岩点都保留 GRIP 轮廓（`withContour=total=岩点数`、无 fallback）和非线性 seek；采样时刻按片长比例取（不再写死上一条片的秒数）。声明了 `wall.photo` 时照片必须已加载（`scenePhoto.loaded`），否则 `ok=false`。必须 `ok=true`，并逐帧审查 `segmentLengthErrorPct/ikResidualPx/contactReachability`，不得用拉长四肢换取接触可达。
**不穿模**（用户 2026-11-25）：同一脚本逐帧扫描 15 对关节的最近距离（手-手、手-头、手-对侧手臂、膝-膝、脚-脚、肘/膝-躯干，阈值与理由见 AVATAR-AND-HOLDS.md）和贴墙净空，
任一不满足则 `ok=false`、`mux` 拒绝；两只手合握同一个岩点时模板沿真实端点连线把接触点分开，不再叠成一个点。
新片第一次先用 `--penetration-report-only` 量一遍再开闸门。这是关节级近似，不是网格级碰撞检测：网格表面的轻微相交仍靠抽帧目检，报告里照实写。`verification.json` 必须包含逐帧 `depthModel/grip` 与 `sceneGeometry/sceneAssets`；`mux` 会硬检查该真实浏览器证据，缺文件、控制台错误、非确定性 seek 或墙面非 `Z=0` 都拒绝混流。目验：

- 人物位于中央教学区，开场从宽视角推进，远处/顶部难点不缩成远景；
- 使用精细穿衣 GLB 时检查蒙皮、头手脚、正反面和服装；procedural 仅作 preview/注解层；
- 当前接触严格来自 GRIP 逐帧 `c/h`，手脚贴合 `contact_point`，无滑步/穿插；
- 每个 focus shot 与对应口播 cue 对齐，完整句保留在原生字幕/音轨，不烘焙成长段卡片；
- final 有实际 GLB 主视觉、完整音轨和实测总时长，所有 cue 在片内且互不重叠。

最后混流：

```powershell
& $PY $RUN mux <project>/anim3d/<crux_id>
```

**人物是全系列统一的标准模型**（用户 2026-11-25）：身高 165 cm、臂展 162 cm、蓝色 T 恤 + 卡其短裤，不随攀爬者着装变化。
标准 GLB 烘焙一次放在 `work/avatar_standard/`（`blender_prepare_climber.py` 默认配色），各项目的 `avatar.json` 都指向它；
只有用户明确要求「和攀爬者穿一样」时才用 `--tshirt-color/--shorts-color` 另烘一份。

`mux` 只接受本适配器完整 final 链，再调用共享 `mux_narration.py` 验证音轨与 `meta.json` 时长。不要在本次单元测试或数据构建中启动 Blender、fSpy、TTS、浏览器或渲染。

**完成**：check 0 error、所有 shot 抽帧通过、GLB/接触/口播门通过，final MP4 带音轨且时长误差 ≤0.2s；否则退回对应阶段重建。

## 回归

```powershell
& $PY -m pytest C:\Users\anjing\.agents\skills\climbing-scene-3d-animation\tests -q
```

测试只使用合成相机、临时 JSON/空 GLB 占位和 mock 共享脚本，不运行 Blender、fSpy、Three.js、TTS 或渲染。真实项目仍需另行完成上述视觉与媒体验收。
