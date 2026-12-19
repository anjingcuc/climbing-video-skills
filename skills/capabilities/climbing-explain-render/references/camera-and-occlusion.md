# 追踪机位与攀岩者防遮挡

本页记录横向大跨度难点的平滑追踪机位，以及主片/难点段共用的攀岩者防遮挡（Climber Occlusion Guard）。

## 1. 追踪机位（`camera=auto|static|track`）

- 竖屏 9:16 讲解段的视口宽度为 `ww = wh × 9/16`。
  - 动作紧凑或纵向攀爬（场景水平跨度 `Sw ≤ 0.96 × ww`）：保持 locked-off 静态机位。
  - 横向跑跳、横移或大摆荡（`Sw > 0.96 × ww`）：`camera=auto`（`style=boulder` 默认）切到水平平滑追踪机位，按高斯平滑重心轨迹输出逐帧 `boulder.cam_dx`，同步平移影像、岩点与箭头，标签按视口坐标避让。
- 可在 `beats.json` 写 `"camera": "static" | "track" | "auto"`，或命令行显式传 `--camera`。
- 横屏原片转 9:16 主片时，先脱旋生成解析平滑的 9:16 母带，再以 `scale=1`、零关键帧接入剪映。不要只对带旋转元数据的横屏原片写 `KFTypePositionX`，否则纵向位置与横移方向会不一致。

## 2. 双层 Climber Occlusion Guard

墙面与屏幕 UI 不共用一种合成方式：

1. **墙面层**：岩点高亮、force/facing/motion 箭头、张力线和细重心轨迹属于岩壁空间。`climber_occlusion.py` 用 YOLO-seg（`retina_masks=True`）加固定机位空墙帧的 CIE-LAB 边界精细化生成人物 alpha，墙面层乘以 `(1 - alpha_climber)` 后烘焙到人物身后。
2. **HUD 层**：技术卡、支撑药丸、原理条、图例和箭头文字标签属于屏幕空间，保留为剪映可编辑 PNG，不随墙面层烘焙。`annotate.py` 先用姿态矩形避让标签和 HUD；主片 Guard 再按每个标注窗口的人物掩码实测重叠，超过阈值就失败，不能靠把 HUD 藏到人物身后来通过。
3. **facing 净空侧偏移**：静态标注中的 pull/push/opposed 开口法向箭头被躯干/手臂遮挡时，沿箭头法向在 ±24/44/62/82 px 候选中只接受零遮挡净空侧，方向向量不变；找不到零遮挡候选即收起并写 warning，不采用较少遮挡候选。普通 force 不使用 facing 的人工开口字段。

权重由 `--seg-weights` 或 `CLIMBING_YOLO_SEG_WEIGHTS` 指定，不写个人路径。用 `CLIMBING_PYTHON_POSE` 的 CUDA 解释器运行；`--seg-device` 默认 `0`，仅显式传 `cpu` 才允许 CPU 路径，CUDA 不可用会在分割前失败。审计 `runtime` 记录解释器、Torch、CUDA 和实际设备，不能仅凭命令猜测运行环境。

## 3. 主片公共命令与派生身份

先用本技能的 `annotate.py`（见 [annotation-engine.md](annotation-engine.md)）生成含 `wall_image`、`hud_image` 和兼容 `image` 的 overlay_plan，再执行：

```bash
python scripts/climber_occlusion.py main \
  --video <项目内本地副本.mp4> \
  --overlay-plan <draft/overlay_plan.json> \
  --wall-frame <空墙参考帧.png> \
  --seg-weights <yolo11x-seg.pt> \
  --output <项目>/derived/main
```

输入保留源片帧率和尺寸；派生片的帧数由管输入的视频流决定，音轨原样复制，不按最短流截断，音轨比画面早几毫秒结束也不会丢末帧。没有活动标注且不是审计样本的帧直接保留原画面，不做无效人物分割，`runtime.inactive_passthrough_frames` 记录数量；活动帧与样本仍实测，完整编码、解码和像素审计不省略。旧计划只有 `image` 时，旧入口仍能读取，但 `main` 会拒绝，必须先重新生成双层计划，避免把 HUD 一起烘焙。成功输出：

| 产物 | 用途 |
|---|---|
| `main.mp4` | 只烘焙墙面层的派生主片 |
| `media.json` | 六字段媒体描述，路径、时长、宽高、fps 来自实际编码文件，SHA-256 来自最终字节 |
| `overlay_plan.json` | 保留 `wall_image` / `hud_image`，兼容字段 `image` 指向 `hud_image`，供现有装配只叠加 HUD |
| `occlusion_audit.json` | `derived_from` / `derivative` 路径与 SHA-256、构造证据、编码像素、逐窗 HUD、抽帧位置及完整解码记录 |
| `snapshots/` | 首/中/尾帧与各标注窗口中点的源帧、构造帧、编码帧、人物核心掩码和墙面掩码 |

审计分两部分：`construction` 逐帧比较构造图与源片，并记录每窗 HUD 重叠；`encoded` 重新解码整片，在抽帧的人物核心（alpha ≥ 0.99）与墙面掩码交集内，比较编码帧和源帧。最大通道差默认阈值 24，可用 `--pixel-threshold` 调整；像素阈值不是固定零值声明，所有计数都可由保存的帧与掩码独立重算。

默认墙面和 HUD 重叠硬门均为 0，可分别用 `--max-wall-on-climber-px`、`--max-hud-on-climber-px` 显式调整。退出码：0 通过并交出派生主片；2 输入或编解码失败；3 审计失败，只保留审计与证据，不写 `main.mp4` / `media.json` / `overlay_plan.json`。

入口按 `occlusion_audit.schema.json` 核验 main 审计与媒体 SHA-256；媒体描述按 JSON 内容识别。缺失、失败或哈希不匹配均拒绝，只装配 `hud_image`。入口读取失败退出 2。main 输入 `clips=[]` 时没有可测 HUD，`hud_status=measured` 与空 `hud_windows` 合法；该例外不适用于 crux。

## 4. 难点段执行命令

先完成 `gen_explainer.py --style boulder --reveal ... --principle <principle.json> --render`，再对段目录执行前景防遮挡（兼容静态与 `cam_dx` 追踪机位；审计通过才刷新 `final.mp4` 与 `meta.json` 哈希）：

```bash
python scripts/climber_occlusion.py crux \
  --segment <项目>/segments/<crux_id> \
  --wall-frame <空墙参考帧.png> \
  --seg-weights <yolo11x-seg.pt>
```

`retimed`、空墙、权重、相机/裁切、合成输入与引擎版本一致且 Guard 已过时，默认用 `guard.cache.json` 复用 ready 产物并重新校验媒体、meta、audit；`--no-resume` 强制重算。HUD 或布局变化会使输入身份失效，必须重新合成与审计。完整审计结构见 `occlusion_audit.schema.json`；crux 逐窗实测技术卡、支撑/速度药丸、原理条和箭头标签 `home/moves`。技术卡审计矩形取实际 `y=14→0→-8` 的保守并集，原理条取 `y=16→0` 的并集，不能只测静止位。缺少、无法解析或未产生 boulder HUD 窗时写 `construction.hud_status=unknown` 与缺失原因，且 `passed=false`；crux 的 `hud_status=measured` 必须至少有一个实际窗口，伪造空窗同时被契约与入口拒绝。crux 输出使用标准 H.264 `High` / `yuv420p`，并显式限制帧数与时长，避免 High 4:4:4 Predictive 在剪映预览中呈灰影及音轨截少末帧。`wall_overlay_on_climber_px` 是编码抽帧实测最大值，证据图在 `occlusion_snapshots/`。退出码 0 发布；2 输入或编解码失败；3 审计失败并保留原 final/meta。入口装配前还核验 ready meta、final 实际字节和匹配 crux 审计。
