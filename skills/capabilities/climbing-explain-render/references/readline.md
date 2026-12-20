# 读线规则：读线段与静态编号产物

何时读：在 climbing-explain-render 内运行或修改 `scripts/readline.py` 或 `scripts/readline_still.py`，编写 `climbing_readline_events_v1`，审读线段的 reveal、meta、audit，为合集出线路图卡或接触进度牌图层，或排查旁线显色时。难度入口只按技能名调用本能力并消费这里的契约。

## 输入与边界

```bash
python scripts/readline.py \
  --holds <项目>/holds/holds.json \
  --reveal <项目>/holds/reveal.json \
  [--events <项目>/holds/readline_events.json] \
  --media <项目>/work/source.media.json \
  --out <项目>/segments/readline/final.mp4 \
  [--start 0] --end <读线结束秒> [--width 1080] [--ffmpeg ffmpeg] [--ffprobe ffprobe]
```

- `holds` 与 `reveal` 是 climbing-grip-contact 的当前线路产物；读线视频兼容 v1/v2，静帧只收 v2。`media` 是 climbing-media-prep 的六字段媒体描述。脚本按生产者 schema 校验，不 import 这些技能，也不改写 holds / reveal / contacts。
- `--events` 是本技能的 `climbing_readline_events_v1`。每条实测事件包含 `hold_id/contact_order/display_t/x/y/source/evidence`；`contact_order` 复制对应 reveal 事件的 `order`，`display_t` 只描述展示时刻，`source/evidence` 记录观测来源与帧号或清单一类可追溯引用。事件按 `display_t` 不减排列，岩点不能重复，`contact_order` 必须与 reveal 一致。
- 省略 `--events` 保留旧输入兼容：沿用历史 reveal 展示时序与 `legacy_reveal` source/evidence，但 `mode=numbered` 且不画激光，不再把接触时刻伪装成激光事件。新读线应显式传事件契约；空 `events` 表示零可用激光事件，使用 `contact_order` 来源并记录 `no_usable_laser_events`，与省略参数不同。
- `--media` 的文件由智能体从 `assets/identity.json` 所选中记录的 `media` 原样提取。读线渲染后，再由 climbing-media-prep `probe` 生成 `work/readline.media.json`，供难度讲解清单引用。
- `--start/--end` 是源片本地秒。完整 reveal 的集合、编号与接触事实在整条源片上校验；只有展示 `display_t` 必须落在渲染窗内，后续首次接触不再迫使读线多渲染 127 秒。numbered 回退只使用窗内首次接触，窗内没有接触时必须显式失败或提供实测展示事件；缺漏只统计本窗口 reveal。`--width` 是正偶数，高度按显示比例取偶数。输出只含这一段，不是整部成片。
- 默认按 holds/reveal/events/media、start/end/width 和引擎版本复用 `final.cache.json`，同时核验 MP4/meta/audit 字节及 ready 契约；`--no-resume` 强制重算。复用不是跳过源片身份或编码像素门。
- 脚本重新核对源片 sha256、显示尺寸与 fps。退出码 0 成功；2 输入、契约、解码、编码或 ffprobe 失败。缺点、重复点、交集外事件、非法或不连续接触编号、越界时刻、非有限坐标和乱序展示事件都在解码前拒绝，失败不写新的 MP4、meta 或 audit。

## 接触事实与展示事件

1. climbing-grip-contact 已计算线路集合：颜色候选 ∩ 接触确认；v2 只取已复核真实攀爬区间。入口不重判颜色、姿态、阶段或接触，也不把 `unknown` 改成 `off`。正式 reveal 的事件集合、首次有效接触定义和校验保持只读兼容。
2. `reveal_hold_ids` 非空；每个 reveal 事件 hold_id 必须在集合内、在 holds 中存在，不能重复，order 从 1 连续，时间按首次接触不减。展示事件是另一份输入，不回写 reveal。
3. **全部 reveal 岩点从第一帧保持源片本色**，不是等展示事件扫到才显色。未确认候选、其它颜色真实触点与所有旁线始终灰度。
4. 顺序牌只读 `contact_order`，所以部分激光可以出现 02 而没有 01，激光顺序与接触编号也可以相反。高亮、轮廓、扩散环只由 `display_t` 触发。
5. `mode=laser` 时，激光只沿实测展示事件移动：首事件前 0.25 s 出现，相邻事件坐标之间线性移动，末事件后 0.65 s 消失。部分覆盖只保留实测事件，不为缺漏岩点补造轨迹或时刻；每个缺漏点以 `no_laser_event` 进入 meta/audit 的 `missing_events`。
6. 显式事件契约的 `events=[]` 时回退为 `mode=numbered`：按 reveal 的接触编号顺序生成全部高亮槽，`display_t` 取对应接触时刻，来源标为 `contact_order`，不画激光。meta/audit 的 `fallback_reason=no_usable_laser_events` 记录原因，生成事件的 evidence 同时保留 reveal order 与接触时刻。
7. 轮廓优先用 holds 的像素 contours；`outline_source=bbox` 才退回矩形 mask。

旧的 hue/Lab 拆簇、姿态清洗与源片身份分别归 climbing-grip-contact、climbing-pose-tracking、climbing-media-prep；本能力不新增通用激光点 CV 检测器，只消费可追溯事件与零事件回退。章节草稿装配归 climbing-jianying-draft。

## 输出与审计

- `final.mp4`：灰度背景、线路本色与激光或编号高亮的读线段。灰度底图使用中性灰（BGR 三通道相同），不叠加偏色 tint；黑位从 0 提升到 24，避免接近黑色时少量通道舍入差被 HSV 相对饱和度放大。视频 `-frames:v=<ceil帧数>` 保末帧，音轨/容器 `-t=<frames/fps>` 截止，禁用 `-t=<end-start>`。
- `final.meta.json`（`climbing_readline_meta_v1`）：`media` 由 ffprobe 读取临时编码 MP4，`format.duration` 优先、视频流回退，path 改为正式输出；`duration_s=frames/fps` 只记录帧窗。另含 source、入出点、`frames/fps/size`、R/基线、`mode`、展示/缺漏事件与回退原因。
- `final.audit.json`（`climbing_readline_audit_v1`）：显式记录同一 `mode/missing_events/fallback_reason`，以及 `passed=true` 和五门——基线等于 reveal、事件全在交集、编码帧数/fps 实测、旁线保持灰度、reveal 保持源色；`off_route_hold_ids` 留作复核清单。

`off_route_kept_grey` 与 `reveal_kept_source_colour` 是真实像素检查，不是代码路径声明：重新解码输出 MP4 和源片，抽取首帧与首个展示事件后约 0.70 s 的帧，在腐蚀后的 GRIP mask 内测量；laser 模式排除当前激光圆盘；两种模式都排除持续显示的序号牌，避免把有意标注误判为旁线保色或 reveal 变色。旁线平均 HSV 饱和度须 ≤36；reveal 相对源片的中位逐通道绝对误差须 ≤28。两项都在 audit 记录 `sample_frames`（帧号与源片秒）、`method`（抽样和阈值）及逐点 `results`。事件后帧不存在、mask 被叠加物覆盖或阈值失败均退出 2，不写新的 MP4/meta/audit。

frames/fps 重新解码实测，duration_s 不用容器时长代替。难度清单引用 media-prep 对 final.mp4 再 probe 的六字段，与 meta.media 精确一致；mode 写入 `readline.mode`，numbered 不标 `laser_readline`。

## 静态编号产物

线路图卡与接触进度牌图层集由 `scripts/readline_still.py` 产出，与本段共用 `grey_lut`、`hold_asset`、`restore_colour`、`highlight` 与 `draw_badge`，牌上默认写 reveal 的 `order`，传 `--numbering` 时写沿线编号的线路号；输入门、两个契约与失败规则读 [readline-still.md](readline-still.md)。
