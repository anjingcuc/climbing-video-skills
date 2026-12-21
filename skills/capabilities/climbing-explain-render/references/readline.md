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
- 接受 `climbing_reveal_v2` 时，在解码前核对内嵌媒体与 `--media` 完全一致、当前媒体/holds/contacts/phases SHA 与 reveal identity 一致，并核已声明 contact_reviews/supplements 的当前字节及其媒体/上游身份。`phase_scope/reference` 必须与当前 phases 快照一致；每个事件的 `geometry_type/x/y/bbox` 与当前 holds 一致，center 的 `center_radius/center_radius_source` 也逐项一致。同尺寸不同媒体、旧上游、缺输入或事件几何篡改都退出 2，不留 MP4/meta/audit；这些检查与静帧共用本技能内的几何门，不 import 其它技能脚本。legacy v1 只保留旧读线兼容，不用于新合集图卡。
- 省略 `--events` 保留旧输入兼容：沿用历史 reveal 展示时序与 `legacy_reveal` source/evidence，但 `mode=numbered` 且不画激光，不再把接触时刻伪装成激光事件。新读线应显式传事件契约；空 `events` 表示零可用激光事件，使用 `contact_order` 来源并记录 `no_usable_laser_events`，与省略参数不同。
- `--media` 的文件由智能体从 `assets/identity.json` 所选中记录的 `media` 原样提取。读线渲染后，再由 climbing-media-prep `probe` 生成 `work/readline.media.json`，供难度讲解清单引用。
- `--start/--end` 是源片本地秒。完整 reveal 的集合、编号与接触事实在整条源片上校验；只有展示 `display_t` 必须落在渲染窗内，后续首次接触不再迫使读线多渲染 127 秒。numbered 回退只使用窗内首次接触，窗内没有接触时必须显式失败或提供实测展示事件；缺漏只统计本窗口 reveal。`--width` 是正偶数，高度按显示比例取偶数。输出只含这一段，不是整部成片。
- 默认按 holds/reveal/events/media、start/end/width 和引擎版本复用 `final.cache.json`，同时核验 MP4/meta/audit 字节及 ready 契约；`--no-resume` 强制重算。复用不是跳过源片身份或编码像素门。
- 脚本重新核对源片 sha256、显示尺寸与 fps。退出码 0 成功；2 输入、契约、解码、编码或 ffprobe 失败。缺点、重复点、交集外事件、非法或不连续接触编号、越界时刻、非有限坐标和乱序展示事件都在解码前拒绝，失败不写新的 MP4、meta 或 audit。

## 接触事实与展示事件

1. climbing-grip-contact 已产出 reveal v2：参考遍有效接触经颜色或 approved 补点归属确认。本入口不重判，不把 unknown 改成 off；事件集合、首触定义与校验只读。
2. `reveal_hold_ids` 非空；每个 reveal 事件 hold_id 必须在集合内、在 holds 中存在，不能重复，order 从 1 连续，时间按首次接触不减。展示事件是另一份输入，不回写 reveal。
3. **pixels/bbox reveal 岩点从首帧保色**；region/center 只显示固定圈注，内部灰底。未确认候选、其它颜色真实触点与旁线始终灰度。
4. 顺序牌只读 `contact_order`，所以部分激光可以出现 02 而没有 01，激光顺序与接触编号也可以相反。高亮、轮廓、扩散环只由 `display_t` 触发。
5. `mode=laser` 时，激光只沿实测展示事件移动：首事件前 0.25 s 出现，相邻事件坐标之间线性移动，末事件后 0.65 s 消失。部分覆盖只保留实测事件，不为缺漏岩点补造轨迹或时刻；每个缺漏点以 `no_laser_event` 进入 meta/audit 的 `missing_events`。
6. 显式事件契约的 `events=[]` 时回退为 `mode=numbered`：按 reveal 的接触编号顺序生成全部高亮槽，`display_t` 取对应接触时刻，来源标为 `contact_order`，不画激光。meta/audit 的 `fallback_reason=no_usable_laser_events` 记录原因，生成事件的 evidence 同时保留 reveal order 与接触时刻。
7. pixels 用 contours，bbox 保留旧矩形 mask；region 画虚线区域，center 画固定半径点圈，均不整框保色或随腕踝漂移。

旧的 hue/Lab 拆簇、姿态清洗与源片身份分别归 climbing-grip-contact、climbing-pose-tracking、climbing-media-prep；本能力不新增通用激光点 CV 检测器，只消费可追溯事件与零事件回退。章节草稿装配归 climbing-jianying-draft。

## 输出与审计

- `final.mp4`：灰底、精确几何保色或弱几何圈注，以及激光或编号高亮。底图为中性灰，不加 tint；黑位提升到 24，避免通道舍入差放大 HSV 饱和度。视频 `-frames:v=<ceil帧数>` 保末帧，音轨/容器 `-t=<frames/fps>` 截止。
- `final.meta.json`（`climbing_readline_meta_v1`）：`media` 由 ffprobe 读取临时编码 MP4，`format.duration` 优先、视频流回退，path 改为正式输出；`duration_s=frames/fps` 只记录帧窗。另含 source、入出点、`frames/fps/size`、R/基线、`mode`、展示/缺漏事件与回退原因。
- `final.audit.json`（`climbing_readline_audit_v1`）：记录 `mode/missing_events/fallback_reason` 与 `passed=true`；门含基线等于 reveal、事件在交集、编码帧数/fps、旁线灰度、保色几何源色。含 region/center 时另加 `weak_geometry_kept_grey_interior`；`off_route_hold_ids` 留作复核。

这些颜色门都重新解码输出与源片，抽首帧和首个展示事件后约 0.70 s 帧：pixels/bbox 用腐蚀 GRIP mask，region/center 用腐蚀确认边界，并排除激光与持续序号牌。旁线和弱几何内部平均 HSV 饱和度 ≤36；保色 reveal 相对源片的中位逐通道误差 ≤28。audit 记录 `sample_frames/method/results`。缺事件后帧、审计区域被覆盖或超阈值均退出 2，不发布新产物。

frames/fps 重新解码实测，duration_s 不用容器时长代替。难度清单引用 media-prep 对 final.mp4 再 probe 的六字段，与 meta.media 精确一致；mode 写入 `readline.mode`，numbered 不标 `laser_readline`。

## 静态编号产物

线路图卡与接触进度牌图层集由 `scripts/readline_still.py` 产出，与本段共用 `grey_lut`、`hold_asset`、`restore_colour`、`highlight` 与 `draw_badge`，牌上默认写 reveal 的 `order`；只有同时传 `--numbering` 与显式 `--label line` 时才写沿线编号显示标签，事件 order 不变。输入门、两个契约与失败规则读 [readline-still.md](readline-still.md)。
