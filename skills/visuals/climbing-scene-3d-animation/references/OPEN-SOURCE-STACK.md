# 开源栈、官方入口与降级边界

## 目录

- [推荐组合](#推荐组合)
- [人物与许可](#人物与许可)
- [相机、岩壁与升级](#相机岩壁与升级)
- [展示与共享引擎](#展示与共享引擎)
- [降级矩阵](#降级矩阵)

## 推荐组合

| 模块 | 首选 | 官方入口 | 本技能边界 |
|---|---|---|---|
| 人物生成 | CharacterCreator + MakeHuman/MPFB2 | [CharacterCreator](https://github.com/kblood/CharacterCreator)、[MakeHuman](https://github.com/makehumancommunity/makehuman)、[MPFB2](http://static.makehumancommunity.org/mpfb.html) | 清单和 GLB 路径；本技能不运行人物生成器 |
| 可编辑人体/岩壁 | Blender | [Blender](https://www.blender.org/) | 人工穿衣、绑骨、姿势、墙面和 GLB 导出；pytest 不启动 Blender |
| 单图相机匹配 | fSpy | [fSpy](https://fspy.io/) | 只记录真实文件证据与人工填写的内参/R/C，不解析或伪造求解 |
| 三维展示 | Three.js | [Three.js](https://threejs.org/)、[GLTFLoader 文档](https://threejs.org/docs/#examples/en/loaders/GLTFLoader) | 共享引擎生成口播对齐项目；scene/GLB 分资产交接 |
| 单图粗模辅助 | MoGe | [Microsoft MoGe](https://github.com/microsoft/MoGe) | 只作粗模/构图参考，关键岩点仍走 GRIP 像素与人工墙面 |
| 多视角升级 | Meshroom 或 Photogram3D | [Meshroom](https://github.com/alicevision/meshroom)、[Photogram3D](https://github.com/IuriiKruglov/Photogram3D) | 需要额外多角度素材、清理、减面和线路重对齐 |

实现依据是随任务提供的《攀岩三维动作解说开源方案探索报告》：受控可编辑建模优先，岩点独立，原始二维线路语义与三维坐标并存。目标不是“单图一键恢复完整岩壁”。

## 人物与许可

人物固定从用户参数 `height_cm=165`、`arm_span_cm=162`、`weight_kg=60` 起步。人物应在 MakeHuman/MPFB2 中调整身体，在 Blender 中完成短袖、短裤、鞋、骨骼与蒙皮，经 CharacterCreator 的 GLB/Three.js 路径导出；`rig=makehuman_game_engine_53`。站立身高、轴向、根骨骼、rest pose、clip 名和尺度以实际 GLB 检查为准。

许可分层记录：

- **CharacterCreator 仓库代码：GPL-3.0-or-later。**这是代码许可，不能据此推定所有第三方模型、贴图、衣服或动画都是同一许可。
- **MakeHuman 输出/明确标注的基础资产：CC0 基线。**以当前上游仓库和 `LICENSE-NOTES.md` 为准；只覆盖其明确授权的输出和资产。
- **MakeHuman、MPFB2、Blender、Three.js、MoGe 等各自代码许可**分别查看各仓库，不把 CharacterCreator 的 GPL 标识外推给它们。
- **第三方资产逐项核验。**服装、鞋、头发、皮肤/纹理、装备、岩点模型、动捕/动画逐项记录名称、作者、来源 URL、版本/哈希和许可。CC0 人体基座不会自动覆盖后加资产。
- 默认 `avatar.default.json` 的 `license_verified=false`。只有实际检查当前来源后才改为 `true`；保留审计记录，不用一个总括“开源”替代核验。

## 相机、岩壁与升级

### fSpy + Blender 人工节点

1. 用墙板拼缝、外框等透视线在 fSpy 标定；导入 Blender，把原图作为背景/投影参考。
2. 用已知墙板尺寸或人物身高确定相对尺度；无实测尺寸时明确 `relative_scene_units`。
3. 在 Blender 建低面数主墙、折面/倾仰和局部结构，保存可编辑 `.blend`，按需导出不合并的 `wall.glb`、`holds.glb`。
4. 把实际相机内参和本契约的 R/C 写进 camera.json，提供存在的 fSpy/Blend 文件，再标 `matched`。
5. 从 GRIP `source_pixel` 投射到声明墙面，逐点检查法线和接触点。岩点中心不自动等于抓握/踩踏点。

照片投影适合原机位附近；需要较大运镜时使用干净墙面材质和独立三维岩点，避免纹理拉伸穿帮。

### MoGe 与摄影测量

MoGe 可加速单图粗模，但小岩点、悬挑、遮挡和背面可能错误；不能把其深度直接当真实测量或替代 GRIP 对位。需要自由环绕或真实局部几何时再补拍多视角照片/环绕视频，以 Meshroom/Photogram3D 重建，随后清理、减面、拆分岩点并重新对齐 scene。

## 展示与共享引擎

共享 `climbing-crux-explainer-jianying` 仍是动画事实源：2D COCO 姿态只提供动作指导/墙面投影，GRIP `contact_evidence` 决定接触，口播实测时长决定时间轴。Three.js 模板负责体积教学角色、接触环、CoM/支撑区、focus 特写、开场推进和时间戳纯函数 seek。

本技能新增的是 scene 几何、prebuilt GLB 清单/资产包与交付门禁，**不是另一个 pose/动画/mux 引擎**。如果当前共享模板仍以 procedural 人物承担主视觉，它只能作为 preview 或教学注解层；正式人物主视觉必须接入实际 `character.glb` 并目验骨架、蒙皮、接触和 clip。缺少该集成时保留 preview 标记，不用 prebuilt 文件名掩盖 procedural 渲染。

## 降级矩阵

| 条件 | 允许结果 | 必须保留的限制 |
|---|---|---|
| 只有 route/crux，无相机文件 | 合成 `synthetic_2p5d` 平面 preview | 相对几何，不是真实深度 |
| 有真实 fSpy/Blend 与人工相机参数 | matched 2.5D/轻量 3D | 仍无单图背面/唯一深度 |
| 只有 procedural 人物 | preview | 禁止 final/mux |
| prebuilt GLB 但许可/文件/接触未齐 | preview | 修齐对应门禁后再从 scene 重建 final |
| 无 enriched 口播 | 静音 preview/构图检查 | 禁止 final；不得字数估时冒充实测 |
| MoGe 粗模 | 构图辅助 | 关键岩点人工修正，不宣称真实深度 |
| 多视角摄影测量 | 可升级高保真场景 | 仍需线路重对齐、清理和许可核验 |
