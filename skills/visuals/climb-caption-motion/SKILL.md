---
name: climb-caption-motion
description: 为固定机位运动教学视频（攀岩/抱石/跑酷/健身动作拆解）生成设计系统驱动的字幕与动效叠加层，输出 9:16 成片。管线：探测(probe)→帧分析(analyze)→方案落盘(plan)→生成器构建(build)→抽帧核对(verify)→1080p 预览→4K 映射(render)。触发：「攀岩视频 字幕 动效」「岩点标注」「教学视频 步骤角标/考点红词/圈注」。输入需要：视频文件 + 带时间码字幕（SRT/txt)+ 设计方案（视觉系统）——三者缺一不可启动；无设计方案时先按 references/design-system.md 提取一份再进管线。不适用：横屏 talking-head 卡片包装（→ talking-head-recut)、纯字幕（→ embedded-captions)、跟拍/移动机位素材（本管线依赖固定机位坐标恒定）。
---

# Climb Caption Motion · 运动教学视频字幕动效管线

把一支**固定机位**的运动教学视频（原画不动）叠加上一套**设计系统驱动**的字幕与动效：
四级字幕（S1 主字幕 / S2 考点红词 / S3 术语标签 / S4 步骤角标）+ 六个动效配方（M1 弹入 / M2 锤击 / M3 笔触圈注 / M4 贴纸 / M5 画面呼吸 / M6 笔触转场），经 HyperFrames 渲染为 9:16 成片。

**为什么有效**：固定机位 → 岩点/器械坐标全程恒定 → 一次帧分析产出「位置图谱」，所有动效落位可计算、可复算、可 ×2 映射到 4K。

## 启动前检查（缺一不可）

| 输入 | 要求 |
|---|---|
| 视频 | 固定机位（岩点不随时间移动）。竖屏 9:16 最佳；4K 源先按 1080×1920 处理 |
| 字幕 | SRT/txt，每条带精确时间码。有则不跑 ASR，直接解析 |
| 设计方案 | 视觉系统文档（色彩 tokens、字级表、字幕级别、动效配方、安全区）。无 → 先读 `references/design-system.md` 从封面/参考图提取一份，落盘后再启动 |

## 管线（7 阶段，关键节点全部落盘）

工作目录 `videos/<项目名>/`，每阶段产出检查点文件，失败可断点续做。

### S0 Intake · 建目录与解析

- `videos/<名>/metadata.json` ← `ffprobe`（宽/高/fps/duration）
- `captions.json` ← 解析 SRT 为 `[{idx,start,end,text}]`（脚本 10 行）
- `PLAN.md` 骨架：结构图（片头/拆解段/复盘段/第二趟/收尾）先画出来

### S1 Probe · 重编码 + 抽帧

```bash
# 1080p 中间片（效率关键；4K 源 ×0.5，坐标系即设计基准）
ffmpeg -y -i SRC -vf scale=1080:1920 -c:v libx264 -crf 18 -g 30 -keyint_min 30 \
  -pix_fmt yuv420p -movflags +faststart -c:a aac public/input-video.mp4
# 按字幕关键时刻抽 ~25-30 帧到 frames/（每个考点句取 1 帧）
```

- `-g 30 -keyint_min 30`（=fps）是渲染器 seek 不冻帧的硬要求，**不可省**
- 落盘：`public/input-video.mp4`、`frames/f-*.jpg`

### S2 Analyze · 并行帧分析（多模态代理）

把帧分 3 批 × ~9 帧，发**并行**多模态代理（`run_in_background=true`），每批要求严格输出契约：

```
FRAME <名> / climber_bbox: x0,y0,x1,y1(归一化) / left_hand: x,y+所握岩点(颜色形状)
right_hand / left_foot / right_foot 同上 / empty_zones: 2-3个无人物无线路点的矩形(可放字)
notes: 特殊点(交叉脚/跪膝/手指向)
```

- 先自校 2-3 帧确认**机位是否固定**（岩点跨帧坐标重合）——不固定则本管线不适用
- 归并产出两个图谱写入 PLAN.md：**岩点图集**（每个被讨论点的恒定坐标）+ **人物 bbox 时间线**（每时段人物占据区域 → 字幕/动效避让依据）
- 落盘：PLAN.md §位置图谱

### S3 Plan · 方案落盘（门禁：不完整不构建）

PLAN.md 必须含四张表（模板 `assets/PLAN-template.md`）：

1. **结构图**：片头/拆解/复盘/二趟/收尾的时间窗与处理策略
2. **预算台账**：S2 红词 ≤6、同屏红 ≤2、M3 圈一圈一目标、M5 ≤2、S3 术语首现才贴
3. **逐句决策表**：每条字幕 → S1/S2/S3/S4 + 行内红词 + 动效 + 断行（单行 ≤13 字 ≤2 行；剔除 ASR 错词与语气词）
4. **元素落位表**：每个动效元素的 (x,y) + 时间窗 + 与 bbox 时间线的避让复核

红词遴选：只给「这一秒必须记住的动作名词」（反提/倒重心/反肩/pinch 级），宁少勿滥。

### S4 Build · 生成器产出合成

**不写一次性 HTML——写生成器 `build.mjs`**（模板 `assets/build-template.mjs`，架构见 `references/generator.md`）：

- 全部几何以 1080×1920 书写，统一乘系数 `K`；`--k=2` 直接出 4K 版，**单源双分辨率**
- 数据表驱动：`EDIT`（逐句文本/红词/断行）、`S2`（4 次锤击）、`CIRCLES`（圈心/半径/时间窗）、`STEPS`（角标步骤）——改内容不改结构
- clip 显隐由框架按 `data-start/duration` 门控；GSAP **只做动画，绝不碰 visibility**
- 字幕用 SVG `<text paint-order:stroke>`（白字墨黑描边），红词用 `<tspan fill>` 行内标红
- **不挂 `<audio>` 元素**（大视频源会让渲染器 seek 挂起）——音轨渲染后 ffmpeg 回挂
- 校验：`npx hyperframes check public` 必须 0 error
- 落盘：`build.mjs`、`public/index.html`

### S5 Verify · 抽帧核对（渲染预览 → 抽成片帧 = 绝对真值）

快照工具在大视频上不可靠（见 `references/pitfalls.md`）。**最可靠核对路径：先渲染 1080p 预览，再从成片 mp4 抽帧**：

```bash
# 渲染一律带 GPU 参数（有独显时数倍提速；实测 RTX 3090 渲 482s/1080p 仅 ~11min）
npx hyperframes render public -o output-1080.mp4 --fps 30 --gpu --browser-gpu
ffmpeg -i output-1080.mp4 -i public/input-video.mp4 -map 0:v -map 1:a -c:v copy -c:a aac -shortest output-1080-audio.mp4
# 每个关键时刻抽 1 帧（~20 帧），逐帧过验收清单
```

验收清单（`references/verification.md` 全文）：不遮挡人与关键岩点 / 红词预算 / 安全区（底≥240px 右≥160px 顶≥140px）/ 术语无错别字 / 角标编号连续与片头预告一致 / 只用规定动效。

常见必修问题：圈落到人身上（改到目标可见的时间窗）、S2 语境行与 S1 重复（删）、文字出右避让区（收进）、圈与文字块几何错位（按块重算 transform）。

### S6 Render · 1080p → 审核 → 4K

1. 1080p 成片交付审核（可附 Studio 预览链接供拖动微调）
2. **用户调整落盘**：Studio 里的拖动只在内存，必须读实时 DOM 提取坐标差，**写回 build.mjs 数据表**再重建（详见 `references/pitfalls.md`）
3. 4K：原片按 2160×3840 重编码 → `node build.mjs --k=2` → 新目录渲染 → 回挂音轨 → 抽帧复核 ×2 位置与矢量清晰度
4. 最终交付：`成片-4k.mp4` + PLAN.md 补验收记录

## 关键纪律

- **固定机位是地基**：岩点坐标恒定才有位置图谱；机位一动，本管线不适用
- **方案先于构建**：PLAN.md 不完整不写 build.mjs；数据表即单一事实源
- **预算即审美**：红 = 稀缺考点；同屏红 ≤2；一圈一目标；能用 S1 行内红就不用 S2
- **渲染成片帧是唯一真值**：快照/缩略图 API 都可能 seek 漂移，验收只信成片抽帧
- **一切参数化**：坐标全部进数据表 ×K，禁止散写魔法数——4K 与返工都靠它

## 参考文件

- `references/design-system.md` — 四级字幕/六动效/预算/安全区完整规范（无设计方案时照此提取）
- `references/generator.md` — build.mjs 架构、数据表契约、M1-M6 的 GSAP 精确实现、K 因子
- `references/verification.md` — 核对 playbook、验收清单、常见问题与修法
- `references/pitfalls.md` — 音频挂起/快照漂移/Studio 内存编辑/中文字体等硬教训
- `assets/build-template.mjs` — 可直接改数据表使用的生成器模板
- `assets/PLAN-template.md` — PLAN.md 四张表模板
