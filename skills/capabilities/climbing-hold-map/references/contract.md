# 契约 · 岩点图产物

写消费代码或改 schema 时读这份，并同步 `contracts/` 与测试夹具。坐标一律是参考帧的显示像素、原点左上、y 向下；时间一律源片秒。

## 目录

- holds.json（第二个生产者）
- hold_map.json
- motion.jsonl
- detections.jsonl
- numbering.json
- review_task.json 与 review_decision.json

## holds.json（第二个生产者）

与 climbing-grip-contact 的 `holds` 契约（`climbing_holds_v1`）一字不差，下游 contacts / reveal / 渲染不区分来源。区别只在 `source`：`image` 是参考帧 PNG（全分辨率，`image_sha256` 与之相符，线路图卡据此核对底图）；`session` 指向 hold-map 工作目录而不是单个 GRIP 会话，各关键帧的 GRIP 会话在其 `grip/` 下；`size.analysis` 与 `grip_params` 来自参考帧的 GRIP 会话；`n_excluded` 是图上 `state=removed` 的点数。`clusters[].name` 在复核合并两簇后形如 `品红 magenta / 红 red ②`，reveal 的 `--color` 任一词都能命中。`holds[].id` 是图的稳定 id，不是 GRIP 的检出序号。

## hold_map.json（`climbing_hold_map_v1`）

融合图的审计底账。`holds[]` 收录-ever 出现过的每个点：`state` kept（进 holds.json）/ erased（判定不是岩点）/ removed（是岩点但不入线，或单帧检出且密集检测从未命中的自动降级）；id 只增不重排。`observations[]` 是每个 GRIP 检出（帧号、该帧 GRIP id、参考像素面积、来源 grip 或 grip_add）。`seen` / `visible` 来自密集检测：可见帧数里被检出的次数；没有密集检测时都是 0。`ab` 是多次观测的 Lab 色度中位数；`contours` 取面积最大那次观测并反变换到参考帧。`clusters[]` 的 id 与参考帧 GRIP 簇一致，其它帧的点按色度就近并入（≤ `params.color_tol_ab`），否则新建；`merged_from` 记复核合并进来的簇。`orphans[]` 是密集检测反复出现但没有任何 GRIP 点能解释的框：能在一个无遮挡关键帧上让 GRIP 切出来的标 `resolved` 并指向新点，其余进触发器。`coverage` 是 6×10 网格的 kept 点数、空格与每兆像素密度。`triggers[]` 见 pipeline.md。`history[]` 是建图与每次复核的记录（`by` pipeline / agent / human，`review_id`）。

已知例外：被 GRIP 在同一帧检成两个相互重叠的框时，两次观测并入同一个点，`observations` 会多于关键帧数。

## motion.jsonl（`climbing_camera_motion_v1`）

首行 meta，其后每个采样帧一行。`M` 是该帧显示像素到参考帧的 2×3 相似变换；`shift_px` 是四角位移中位数，`zoom` 是尺度。`ok=false` 的帧没有变换，消费者取两侧最近 ok 帧插值。`camera.kind`：static ≤3 px；micro_shift ≤40 px 且 |zoom−1|≤2%；moving 超出——文件仍写出供审计，但 sample 退出 2，map 拒绝。`person_boxes` 是该帧全部人框（有 subject 时只取主跟踪）。

## detections.jsonl（`climbing_hold_detections_v1`）

首行 meta（权重 sha256、imgsz、conf、device、stride），其后每个检测帧一行：`boxes` 为 `[x0,y0,x1,y1,conf]` 的岩点框，`person_boxes` 为人框，都是本帧显示像素。只用于可见性与召回统计，永远不给掩码或颜色。

## numbering.json（`climbing_hold_numbering_v1`）

`route_hold_ids` 是被编号的岩点集合；`entries[]` 每点一条：`line_no` 沿线号，`alt` 同号备选（左 a 右 b，单独为空），`label` 是牌上画的文字（等于 `line_no`），`s` 是沿线路线的弧长参数（0 起步、1 远端），`lateral` 是到线路线的带符号距离（正 = 攀爬者右侧），`kind` 由接触肢体推得（hand / foot / both / unknown），`contact_order` 与 `t` 来自 reveal，未接触为 null 且列入 `untouched_hold_ids`。`axis` 是线路线（起步质心 → 平滑折线 → 远端），`params.tie` 是同号的弧长容差。

## review_task.json 与 review_decision.json

`climbing_review_task_v1` 是复核包的机器半：瓦片（`id` 形如 `r1c2`、参考像素 `bbox`、落在其中的点）、点与簇清单、触发器、要回答的问题、输出去向。`review_decision.json`（`climbing_hold_review_v1`）必须引用同一 `review_id` 与 review_task.json 的 sha256，否则 apply 退出 2。`decisions.add[].bbox` 是**瓦片内** 0–1 归一化框；`cluster` 为 null 时由 GRIP 的颜色规则归簇。`no_change=true` 时六个决策列表必须为空。apply 把每条改变写进 hold_map 的 `history`，并输出更新后的 holds.json。
