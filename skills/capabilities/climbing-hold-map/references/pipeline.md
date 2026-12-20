# 管线与阈值 · sample / detect / map

## 目录

- 选帧（sample）
- 配准与机位分类
- 融合（map，内核 scripts/hold_map.py，产物与 CLI scripts/hold_dense.py）
- 密集检测的作用
- 颜色簇与灯光拆簇
- 触发器
- 在 cuc.gpu 上跑密集检测

## 选帧（sample）

候选帧 = 每 `stride` 帧（默认 15 ≈ 0.5 s）。人框来自姿态账本（有 `subject.json` 时只取主跟踪）。参考帧 = 人框面积占比最小的帧（并列取更早的），通常是 t≈0。关键帧 = 参考帧 + 在「攀爬者站位」上彼此最远的低遮挡帧：每选一帧，下一个取与已选帧最小距离最大者（距离 = 最大人框中心在画面中的归一化位移，空帧算 1.0），并列取更干净者。关键帧 PNG 存全分辨率（GRIP 要在上面 analyze），密集帧存长边 1080 的 PNG 供配准与复核。

## 配准与机位分类

每帧对参考帧做相似变换：先把两帧灰度缩到长边 1080，用 `cv2.findTransformECC`（MOTION_AFFINE，屏蔽人框外扩 3% 与 2% 边框）求仿射，取其最近相似矩阵（最小二乘：p=(a+d)/2、q=(b−c)/2）；ECC 相关系数 <0.5 或失败则退到 ORB + RANSAC `estimateAffinePartial2D`。变换按栅格比例换算回显示像素。分类：最大 `shift_px` ≤3 为 static，≤40 且 |zoom−1|≤2% 为 micro_shift，否则 moving。

已知事实（12-18 三条视频）：A 零位移；B 攀爬段 ~8–20 px 并在片尾人走向相机时 30+ px；C 14–20 s 有 9 px 竖向重瞄——都在 micro_shift 内。

## 融合（map）

1. 每个关键帧跑 GRIP `analyze`（`--max-dim 3200`，与套件一致），会话写在工作目录 `grip/f<帧号>/`，同字节的会话复用（人工 `grip edit` 的改动随之生效）。
2. 每个 GRIP 检出变成一次「观测」：`own_pixels` 画成掩码取轮廓，像素按 (x+0.5)·缩放换到显示坐标，再用该帧的 M 变到参考帧；面积乘 zoom²；颜色取该帧 GRIP 的 Lab 色度与簇信息。
3. 观测按「参考帧先、干净帧先」的顺序凝聚：两框 IoU ≥0.5，或质心距 ≤0.6×较小对角线且面积比在 [0.5, 2]，视为同一点；面积最大的观测给出轮廓与框。
4. 稳定 id：已有 hold_map.json 时按框 IoU ≥0.5 继承原 id、状态与历史（复跑不漂）；新点在现有最大 id 之后，按 20 条横带自上而下、带内从左到右编号。重建用 `--rebuild`。
5. 画面边缘可用 `--mask-left/right/top/bottom` 排除（相邻墙面、地垫、天花板），落在排除区的观测与孤儿丢弃。

## 密集检测的作用（`--detections`）

密集框经 M 变到参考帧后只做三件事：

- **可见性**：把每个点反变换到该帧，与人框重叠 ≥20% 面积即被遮挡；未遮挡计一次 `visible`。
- **命中**：密集框与图上点的 IoU ≥0.4 记一次 `seen`。
- **孤儿**：没有任何点能解释的框，按运行中心距 ≤ eps（max(20 px, 0.5×kept 点对角线中位数)）聚簇，成员数 ≥ max(3, 10% 密集帧数) 且时间跨度 ≥1 s（衣物随人动，岩点不动）才算孤儿。孤儿按出现次数降序，找第一个它无遮挡的关键帧让 GRIP `edit --add`（框外扩 10%）切掩码，切出来的点入图（`source=grip_add`）并把孤儿标 resolved；切不出来或处处被挡的进触发器 `orphan_unresolved`。

**GRIP 切不出掩码的孤儿**：在参考帧上无遮挡的，用密集框作几何（无轮廓，`outline_source=bbox`），颜色从参考帧框内中位 Lab 采样、按 GRIP 的命名口径归簇（`source=dense`）；若图上已有一个 GRIP 只切出碎片的点（removed，或单次观测且密集检测从未命中）与它包容重叠，就把那个点**提升**为密集框（history 记 restore）；若与已有点是同一点（融合规则，或一个框 80% 落在另一个框内且面积比 ≤4），只把孤儿标 resolved 不新建。参考帧上被挡住的孤儿保持未解决。

**同色包容并入**：GRIP 在不同关键帧会把一个造型切成不同子块，两个同色（同 kind 且 Colored 时色度距 ≤20）观测如果一个框 80% 落在另一个框内，并入同一个点（面积大的观测给几何），不新建——异色的 screw-on 仍各自成点。

**单帧降级**：只有一个 GRIP 观测、且在 ≥10 个可见帧里密集检测从未命中的点，自动置为 removed（history 记 by pipeline，可复核 restore）——这是去掉衣物误检与胶带碎片的主要手段；没有密集检测时不降级，只触发 seen_once。

## 颜色簇与灯光拆簇

以参考帧的 GRIP 簇为基底（id 不变）。其它帧的点取其观测的簇信息（Lab 色度、kind），在同 kind 簇里找色度最近的：Colored 距离 ≤20 并入，否则新建簇（名字沿用那帧 GRIP 的命名）；黑/白/灰按 kind 归类。复核 `reassign` 与 `merge_clusters` 的结果以 `cluster` 字段持久化，复跑时继承。簇的 `n_holds` / `area_frac` 只数 kept 点。

已知事实：12-18 的品红线被 GRIP 拆成「品红 + 红 red ②」、白 V3 被拆成「白 + 灰」——这正是触发器要交给视觉智能体裁决的场景，本技能不自动并。

## 触发器（`triggers[]`）

| kind | 判据 | 交给复核的问题 |
|---|---|---|
| low_density | 可用点 < 40 | 是否整面墙没识别出来（参考帧错、特写） |
| coverage_gap | 6×10 网格里零点且 ≥2 个邻格各 ≥3 点 | 空格里是否漏点 |
| cluster_split_suspect | 两 Colored 簇色度距 <14，或同色名且色相角差 <15°；White 与 Gray 簇成对（阴影里的白点读成灰） | 是否同一种颜色被灯光拆开 |
| seen_once | 只有一个观测，且（无密集检测或 seen ≤1） | 是衣物/污渍还是被挡住的真点 |
| low_consistency | ≥15 个可见帧里 seen/visible <0.1 且观测 ≥2（最多列 30 个） | 是否真点 |
| orphan_unresolved | 孤儿在参考帧上被挡，GRIP 与颜色采样都看不了 | 那里是否有漏点（瓦片复核） |
| dense_hold | 以密集框为几何的点 | 确认是真岩点（灰点灰墙、碎片） |

## 在 cuc.gpu 上跑密集检测

`scripts/hold_detect_gpu.py` 只依赖 ultralytics 与 OpenCV，可在任何 GPU 机单独运行。远端流程：scp 本地副本与权重 → 在 GPU 机的 venv 里运行 → scp 回 `detections.jsonl`。权重是 GRIP 仓库 `models/chalkgpt_holds_best.pt`（ChalkGPT YOLO11s）与 COCO `yolo11n.pt`；`--imgsz 2560` 让密集检测的尺度接近 GRIP 的滑窗（2160×3840 竖屏 → 1440×2560）。L40 上 100 帧约 1–2 分钟，4K HEVC 解码另计。
