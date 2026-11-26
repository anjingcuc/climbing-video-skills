# Scene 契约

## 目录

- [输入与输出](#输入与输出)
- [坐标与射线](#坐标与射线)
- [scene.json 结构](#scenejson-结构)
- [相机匹配证据](#相机匹配证据)
- [资产路径](#资产路径)
- [preview/final 门禁](#previewfinal-门禁)
- [适配器契约](#适配器契约)

## 输入与输出

`build_scene.py` 读取四个 JSON 对象：

| 输入 | 必需内容 | 来源 |
|---|---|---|
| `route.json` | `image_size:[w,h]`、非空 `holds`；岩点含 `id` 与 `x/y`（或 `source_pixel`） | 第一技能 GRIP 全线岩点及接触结果 |
| `crux.json` | 已确认难点的原始对象，原样写入 scene | 第一技能确认后的选择项 |
| `camera.json` | 合成或人工匹配相机；可含 `wall`、`assets` | 本技能默认模板或人工 fSpy/Blender 节点 |
| `avatar.json` | `height_cm/arm_span_cm/weight_kg`、`model_file/model_source` | 用户人物参数与 GLB 清单 |

输出是 UTF-8、有限 JSON 数值的 `scene.json`。脚本不读图片估计深度，不运行 Blender/fSpy，不生成或伪造 GLB。

## 坐标与射线

- 像素 `(u,v)` 是原图零基像素中心；`source_pixel` 永不因舞台适配或三维投影而覆盖。
- 世界为右手系：`+X` 图像右、`+Y` 上、`+Z` 朝向观察者。长度单位只是声明的场景单位；没有实测尺度时不能解释为米。
- 相机光学坐标为 OpenCV 约定：`+X` 右、`+Y` 下、`+Z` 前。
- `R_world_to_camera`（别名 `R`）是世界到相机旋转，`camera_center_world`（别名 `C`）是相机世界中心，**不是平移向量 t**。要求 `R·Rᵀ=I` 且 `det(R)=+1`。
- 默认 `R=diag(1,-1,-1)`、`C=(0,0,5)`；默认墙面为 `Z=0`、法线 `(0,0,1)`。

针孔射线与求交公式：

```text
d_camera = [(u-cx)/fx, (v-cy)/fy, 1]
d_world  = normalize(Rᵀ · d_camera)
ray(t)   = C + t · d_world
t        = dot(P0-C, N) / dot(d_world, N)
hit      = C + t · d_world
```

`fx/fy>0`，`cx/cy` 为有限数。内参省略时使用 `fx=fy=image_width`、`cx=w/2`、`cy=h/2`。法线会归一化。分母接近零、零向量、交点在相机后方、NaN/Infinity、重复 id、非法 R/C 均硬失败，不用“近似点”放行。

岩点世界半径由 `(u+r,v)` 与 `(u,v+r)` 两条邻近视线的墙面交点距离取均值，不假定单图深度。缺省 `r=20px` 只是可重建的几何默认值，原始 `source_radius_px` 会保留。

## scene.json 结构

```text
schema_version
coordinate_system
wall
  kind / plane:{point,normal} / tilt_deg / panels / volumes / editable_source / model_file
   photo:{file, sha256, source_time, note, role, staged?}   实拍空墙帧（可选，仅外观）
  tilt_semantics / front_surface
camera
  mode / intrinsics:{fx,fy,cx,cy}
  R_world_to_camera / camera_center_world
  image_size / match_evidence / depth_status
routes[]
  id / name / color / candidate_holds / holds[]
    id / source_pixel / world_position / normal
    contact_point / contact_point_source / contact_point_reviewed
    surface_contact_point / surface_normal / depth / depth_ratio
    type / type_source / color_hex
    radius / source_radius_px / limbs
    [color,type,shape,route_order,status]
crux
avatar
assets:{wall_glb,holds_glb,character_glb}
delivery:{mode,procedural_character_allowed,requires_prebuilt_glb,requires_enriched_narration}
provenance:{generator,route_geometry_source,inputs,camera_match_evidence}
limitations[]
```

`provenance.inputs` 对 route/crux/camera/avatar 保存绝对路径和 SHA-256。`crux` 与 `avatar` 原样复制，场景构建器不改写上游教学结论。

接触点有三种来源：

- `explicit_pixel`：人工 `contact_pixel` 或二维 `contact_point`，再投到墙面；
- `explicit_world`：人工三维 `contact_point`；
- `surface_fallback_requires_review`：没有人工接触点时与 `world_position` 相同（或仅加显式 `contact_offset_m`）。这不是自动抓握识别，final 拒绝未复核回退。

`contact_point` 是墙面/输入接触基准，`surface_contact_point = contact_point + normal × depth` 是教学渲染的岩点外表面。`depth` 由声明或推断的岩点类型和投影半径确定；`depth_ratio > 1.5` 硬失败。显式 `type` 可为 `foothold/jib/crimp/sloper/jug/pinch/rail/undercling/volume/handhold`；未提供时只用 bbox 长宽比或接触肢类做 `*_inferred` 视觉推断，并保留 `type_source`，不得写成真实抓握识别。

`wall.tilt_deg` 缺省 0°，正值表示仰角、负值表示正倾角，范围 [-60,60]。它是人工声明，不从单图推断。若 wall.plane 显式给 normal，以 normal 为准；仅给 tilt 时平面法线为 `(0,-sin(tilt),cos(tilt))`。渲染器与 scene 共用墙面局部正面 `Z=0`：岩点底面贴墙、外表面沿法线凸出。

**实拍墙面照片（`camera.json → wall.photo`，2026-11-25）**：`{"file": "<相对 camera.json 的 jpg/png/webp>", "source_time": 0.5, "note": "..."}`。
取源片里**没有攀岩者的一帧**（本例 0.5 s 空墙帧，缩放到 1080×1920）。构建器解析为绝对路径并记 SHA-256，
`build-three` 复制为 `scene_assets/wall_photo.<ext>`，Three.js 用全部带 `source_pixel` 的岩点拟合「源像素 → 舞台」的相似变换
（`fitSourceToStage`，中位数抗单个坏点），把照片贴在声明墙面 `Z≈0` 的平面上——每个 GRIP 岩点正好落在自己的像素上，
真实岩点颜色/胶带/体积/垫子因此出现在三维场景里，侧视运镜看到的仍是平面照片（2.5D，不宣称深度）。
画面越过手机画幅边缘时左右镜像延伸、上下拉伸边缘行（`wrapS=MirroredRepeat, wrapT=ClampToEdge`）。
照片加载成功后参数化墙板/拼缝/落垫自动隐藏；失败则保留参数化墙并在 `window.__CLIMBING_SCENE_PHOTO__.error` 留痕，final 的浏览器门禁会拦下。

`limbs` 保留上游 `limbs`，单值 `limb` 会转成长度一数组；未提供时为空数组，不猜左右肢。

## 相机匹配证据

默认且缺省 `camera.mode` 均为 `synthetic_2p5d`。只有同时满足下列条件才可写 `matched`：

1. 人已在 fSpy/Blender 完成相机匹配，并把实际内参与 R/C 写入 camera.json；
2. `fspy_file` 或 `blender_file` 指向存在的文件；相对路径以 camera.json 所在目录解析；
3. 构建器能读取该文件并记录 SHA-256。

仅写 `"mode":"matched"`、只填不存在的文件名、或用 MoGe 输出都会失败/不足以标 matched。即使 matched，单图仍不能声明真实深度或可自由环绕的背面。

## 资产路径

`wall.glb`、`holds.glb`、`character.glb` 是三个可独立替换、加载和审计的资产引用，不烘焙成一个大 GLB。输入 scene 中的相对路径以 scene.json 所在目录解析。`wall_glb/holds_glb` 可为 `null`：2.5D 平面和独立参数化岩点无需假装已有网格；若提供则由 `build-three` 复制。

`build-three` 将实际存在的资产复制为：

```text
<anim3d>/
  scene.json
  scene_assets/wall.glb
  scene_assets/holds.glb
  scene_assets/character.glb
  index.html / data.js / ...       # 共享 gen_anim3d.py 产物
  animation_delivery.json
```

复制后 scene 使用上述相对路径，人物 `avatar.model_file` 同步更新。GLB 的角色朝向、尺度、骨骼映射和动画 clip 必须在 Blender/Three.js 中人工目验；`scene.json` 不是骨骼重定向器，也不会把 2D 姿态谎称三维动捕。

## preview/final 门禁

| 项目 | preview | final |
|---|---|---|
| `delivery.mode` | `preview` | 必须为 `final`，各子命令必须同模 |
| 人物 | prebuilt 优先；允许明确 `model_source=procedural` | 仅 `model_source=prebuilt_glb` |
| GLB 文件 | 可缺席并显示提示 | `character.glb` 必须真实存在 |
| 许可 | 可保留待核验状态 | `license_verified=true`，且清单逐项有来源 |
| 接触点 | 可保留回退待复核标记 | 全部 `contact_point_reviewed=true` |
| 口播 | 可用估算时间检查构图 | 必须第二技能 enriched：真实 WAV、正 `dur` |
| Three.js 人物 | procedural/注解层可用 | 实际 GLTFLoader 加载 scene/character GLB，并声明渲染标记 |
| mux | `run.py mux` 拒绝 | final 数据/Three/scene/GLB 渲染链完整后才调共享 mux |

不得手改 `animation_delivery.json` 把 preview 升为 final。修改人物、接触或相机后，从 `scene` 重建；修改姿态/口播后，从 `build-data` 重建。共享模板仍承担真实姿态投影、教学注解、居中推进与口播分镜；外部 GLB 的加载/骨骼对位需要实际 Three.js 集成与抽帧验收，不能仅凭清单宣称已经完成真实三维动作重建。

`build-three --mode final` 和 `mux` 还会检查实际 `index.html` 同时包含 `GLTFLoader`、`scene.json` 与 `window.__CLIMBING_PREBUILT_GLB__`，并检查 `scene_assets/character.glb` 存在。该标记只能在 GLB 主角色确实替代 procedural 主视觉后由模板设置；当前未接 GLB 的共享模板会清晰失败，只允许 preview。

## 适配器契约

`run.py` 只实现本地 scene 构建、参数检查、子进程调用、资产复制和交付链门禁。以下实现只从 `climbing-crux-explainer-jianying/scripts` 执行：

- `gen_anim.py`：真实姿态、GRIP `c/h`、focus/zoom、真实口播时长驱动；
- `gen_anim3d.py`：Three.js/HyperFrames 项目与居中推进/精细教学模型；
- `mux_narration.py`：音轨混流、逐 cue 和 ffprobe 时长门。

默认共享目录可用 `--shared-scripts` 或 `CLIMBING_CRUX_SCRIPTS` 覆盖。脚本缺失时报出完整缺失路径，不在新技能中生成替代实现。`build-data` 固定加 `--no-html`，避免生成旧 2D 页面；`build-three` 才是 Three.js 项目入口。
