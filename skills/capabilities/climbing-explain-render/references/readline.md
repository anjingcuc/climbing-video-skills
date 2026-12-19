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

- `holds` 与 `reveal` 是 climbing-grip-contact 的当前线路产物；`media` 是 climbing-media-prep 的六字段媒体描述。脚本按生产者的 schema 校验，不 import 这些技能，也不改写 holds / reveal / contacts。
- `--events` 是本技能的 `climbing_readline_events_v1`。每条实测事件包含 `hold_id/contact_order/display_t/x/y/source/evidence`；`contact_order` 复制对应 reveal 事件的 `order`，`display_t` 只描述展示时刻，`source/evidence` 记录观测来源与帧号或清单一类可追溯引用。事件按 `display_t` 不减排列，岩点不能重复，`contact_order` 必须与 reveal 一致。
- 省略 `--events` 保留旧输入兼容：沿用历史 reveal 展示时序与 `legacy_reveal` source/evidence，但 `mode=numbered` 且不画激光，不再把接触时刻伪装成激光事件。新读线应显式传事件契约；空 `events` 表示零可用激光事件，使用 `contact_order` 来源并记录 `no_usable_laser_events`，与省略参数不同。
- `--media` 的文件由智能体从 `assets/identity.json` 所选中记录的 `media` 原样提取。读线渲染后，再由 climbing-media-prep `probe` 生成 `work/readline.media.json`，供难度讲解清单引用。
- `--start/--end` 是源片本地秒。完整 reveal 的集合、编号与接触事实在整条源片上校验；只有展示 `display_t` 必须落在渲染窗内，后续首次接触不再迫使读线多渲染 127 秒。numbered 回退只使用窗内首次接触，窗内没有接触时必须显式失败或提供实测展示事件；缺漏只统计本窗口 reveal。`--width` 是正偶数，高度按显示比例取偶数。输出只含这一段，不是整部成片。
- 默认按 holds/reveal/events/media、start/end/width 和引擎版本复用 `final.cache.json`，同时核验 MP4/meta/audit 字节及 ready 契约；`--no-resume` 强制重算。复用不是跳过源片身份或编码像素门。
- 脚本重新核对源片 sha256、显示尺寸与 fps。退出码 0 成功；2 输入、契约、解码、编码或 ffprobe 失败。缺点、重复点、交集外事件、非法或不连续接触编号、越界时刻、非有限坐标和乱序展示事件都在解码前拒绝，失败不写新的 MP4、meta 或 audit。

## 接触事实与展示事件

1. climbing-grip-contact 已计算线路集合：颜色候选 ∩ 接触确认。入口不重新判颜色、姿态或接触，也不把 `unknown` 改成 `off`。正式 reveal 的事件集合、首次有效接触定义和校验保持只读兼容。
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

## 静态编号产物：线路图卡与接触进度牌图层集

两者都是读线能力的静帧产物，由 `scripts/readline_still.py` 的两个子命令产出，同一组输入、同一个序号牌函数（`readline.draw_badge`，与读线视频共用）、同一个顶部保留区钳位；编号只来自 reveal 的 `order`，手脚同等、一物一号，不为合集另立规则。合集入口只声明与引用，不复制实现。

```bash
python scripts/readline_still.py route-card \
  --holds <项目>/holds/holds.json --reveal <项目>/holds/reveal.json \
  --frame <项目>/work/frames/<空墙帧>.png --media <项目>/work/source.media.json \
  --out-dir <项目>/cards/route [--reserved-top 110]
python scripts/readline_still.py progress-badges …（同一组参数）--out-dir <项目>/hud/badges
```

- `holds`、`reveal` 与 `media` 同读线段：按生产者 schema 校验，不 import 也不改写；整条媒体就是窗口，所以 reveal 的交集非空、事件在集合内、order 从 1 连续、按首次接触排序这些门原样生效。
- `--frame` 是 holds.json 分析所用的那张空墙帧（climbing-media-prep `frames` 不带 `--max-side`，全分辨率）：sha256 必须等于 `holds.source.image_sha256`，宽高必须等于 holds 与媒体的显示尺寸。换一张“看起来一样”的帧会被拒绝——要用 holds 记录的那份字节，旁线坐标才对得上。
- 画布固定 1080×1920（合集画布，也是读线 `--width 1080` 在 9:16 帧上的输出）：空墙帧按读线同样的 INTER_AREA 缩放，岩点外接框与序号牌按同一比例映射。非 9:16 的帧（横屏源）拒绝并提示，横屏裁窗归合集的填充变换。
- `--reserved-top`：画布顶部保留区的高度（像素，从 y=0 起），默认 110（合集进度条与章节牌带）。序号牌顶边钳到保留区之下，画布底部仍留 4 px；岩点本身落在带内只报告、不拒绝。
- PNG 文件名带内容哈希前 8 位（剪映按路径缓存素材，内容变了换名字），清单文件名固定。退出码 0 成功，stdout 打印清单 JSON；2 输入、契约或尺寸门失败，失败不写任何产物。

**线路图卡**：`route_card_<sha8>.png` + `route_card.json`（`climbing_route_card_v1`）。底图是空墙帧过读线同一个 `grey_lut` 的中性灰，每个 reveal 岩点用同一 soft mask 恢复源片本色，再套读线段扩散环结束后的状态（高亮、浅青轮廓、序号牌 `%02d`），除序号牌外没有文字。`events` 与 reveal 一一对应：`order`、`hold_id`、画布像素的 `bbox` 与 `badge`；`card` 与 `source_frame` 记路径、sha256 与尺寸，`media` 原样照抄。`holds_in_reserved` 列出外接框或序号牌与保留区相交的事件（`parts` 为 `bbox` / `badge`），同时向 stderr 打一行警告；合集据此决定是否调整自己的 HUD。

**接触进度牌图层集**：每个 reveal 事件一张 `badge_<order>_<sha8>.png`（1080×1920 全透明，只有该事件的序号牌不透明，位置与图卡上的同一枚牌逐像素相同）+ `progress_badges.json`（`climbing_progress_badges_v1`）。`window=[t_i, t_{i+1})`，最后一个到媒体时长；`t`、`t_end` 照抄 reveal 的接触事实，不决定窗口。图层不描轮廓、不画岩点，合集按窗口把牌铺在叠加轨上，只在下一个新岩点被触摸时换牌。

拒绝路径（退出 2，不留产物）：缺输入文件、空墙帧不可解码、空墙帧与 holds/媒体尺寸不一致、非 9:16、不是 holds 的分析帧、reveal 交集为空或没有事件、媒体尺寸与 holds 或 reveal 不一致、`--reserved-top` 放不下一枚牌、任一契约不符。
