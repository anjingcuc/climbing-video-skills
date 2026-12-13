# 追踪机位与攀岩者防遮挡

本页只记录两个已验证工程能力的第一性原理边界与用法：横向大跨度难点的**平滑追踪机位**，以及岩点高亮与 HUD 的**攀岩者零遮挡（Climber Occlusion Guard）**。

## 1. 追踪机位（`camera=auto|static|track`）

- **第一性原理判据**：竖屏 9:16 讲解段的视口宽度为 `ww = wh × 9/16`。
  - 动作紧凑或纵向攀爬（场景水平跨度 `Sw ≤ 0.96 × ww`）：保持 **locked-off 静态机位**，给观众稳定的空间参照。
  - 横向跑跳、横移或大摆荡（`Sw > 0.96 × ww`）：缩远成宽画幅会把人物压小并留下大面积黑边；`camera=auto`（`style=boulder` 默认）自动切到**水平平滑追踪机位**，保持满高 9:16 人物比例，在宽裁剪上按高斯平滑重心轨迹输出逐帧水平平移 `boulder.cam_dx`，同步平移 `<video>`、`#g-hl` 与 `#g-ar`，标签按视口坐标实时避让。
- 可在 `beats.json` 写 `"camera": "static" | "track" | "auto"`，或命令行显式传 `--camera`。
- **横屏原片转 9:16 主片追踪**：优先先脱旋生成解析平滑（C² smoothstep / 三脚架分区）的 9:16 母带，以 `scale=1`、零关键帧接入剪映；切勿直接对带 `-180°` 旋转元数据的横屏原片单写 `KFTypePositionX` 而不配套 `KFTypePositionY` 与 `uniform_scale.value`，否则剪映会触发纵向跳变与横移反向。

## 2. 攀岩者防遮挡（Climber Occlusion Guard）

两类叠加物分属不同深度层，用不同工程机制消除遮挡：

1. **墙面叠加层（岩点高亮、力/拉向箭头、张力虚线、细重心轨迹）→ 深度合成到攀岩者身后**：
   - `scripts/climber_occlusion.py` 用 `YOLO-seg`（`retina_masks=True`，权重由 `--seg-weights` 或环境变量 `CLIMBING_YOLO_SEG_WEIGHTS` 指定）+ 固定机位空墙参考帧 CIE-LAB 边界精细化（抑墙面投影、保黑裤跨黑点内部）生成 30 fps 羽化前景遮罩 `alpha_climber`，墙面图层乘以 `(1 - alpha_climber)`。
   - **净空侧偏移（Clear-Side Arrow Offset）**：抓握拉力箭头若被躯干/手臂遮挡超过 35%，沿垂直法向微移至手臂旁净空墙面，保持精确物理拉力方向且 100% 可见。
2. **屏幕 HUD 与标签层（技术卡、支撑药丸、原理条、图例、箭头标签）→ 碰撞求解零重叠**：
   - 原理条（`boulder_style.py`）：大字 `.pr-t` 必须写**原理正文**（`principle_short`），小字 `.pr-c` 写「核心原理 · 出处页码」；若原理条在顶部压到攀岩者头部，自动迁至字幕带上方空墙槽位。
   - 图例与标签按窗口全帧膨胀联合掩码求解 `overlap_px == 0` 槽位，输出 `occlusion_audit.json` 机检门禁。

## 3. 难点段执行命令

先完成 `gen_explainer.py --style boulder --reveal ... --principle <principle.json> --render`，再对 ready 段目录执行前景防遮挡（自动兼容静态与 `cam_dx` 追踪机位并刷新 `meta.json` 哈希）：

```bash
python scripts/climber_occlusion.py crux \
  --segment <项目>/segments/<crux_id> \
  --wall-frame <空墙参考帧.png> \
  --seg-weights <yolo11x-seg.pt>
```
