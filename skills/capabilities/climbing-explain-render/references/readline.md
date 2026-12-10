# 读线段规则

何时读：在 climbing-explain-render 内运行或修改 `scripts/readline.py`，审读线段的 reveal、meta、audit，或排查旁线显色时。难度入口只按技能名调用本能力并消费这里的契约。

## 输入与边界

```bash
python scripts/readline.py \
  --holds <项目>/holds/holds.json \
  --reveal <项目>/holds/reveal.json \
  --media <项目>/work/source.media.json \
  --out <项目>/segments/readline/final.mp4 \
  [--start 0] --end <读线结束秒> [--width 1080] [--ffmpeg ffmpeg]
```

- `holds` 与 `reveal` 是 climbing-grip-contact 的当前线路产物；`media` 是 climbing-media-prep 的六字段媒体描述。脚本按生产者的 schema 校验，不 import 这些技能。
- `--media` 的文件由智能体从 `assets/identity.json` 所选中记录的 `media` 原样提取。读线渲染后，再由 climbing-media-prep `probe` 生成 `work/readline.media.json`，供难度讲解清单引用。
- `--start/--end` 是源片本地秒；每个事件的 `t` 都必须落在窗口内。`--width` 是正偶数，高度按显示比例取偶数。输出只含这一段，不是整部成片。
- 脚本重新核对源片 sha256、显示尺寸与 fps。退出码 0 成功；2 输入、契约、解码或编码失败。失败不写新的 MP4、meta 或 audit。

## reveal 与激光

1. climbing-grip-contact 已计算线路集合：颜色候选 ∩ 接触确认。入口不重新判颜色、姿态或接触，也不把 `unknown` 改成 `off`。
2. `reveal_hold_ids` 非空；每个事件 hold_id 必须在集合内、在 holds 中存在，不能重复，order 从 1 连续，时间按首次接触不减。任何交集外事件都在解码前拒绝。
3. **全部 reveal 岩点从第一帧保持源片本色**，不是等激光扫到才显色。未确认候选、其它颜色真实触点与所有旁线始终灰度。
4. 激光只沿给定事件顺序跟随：首事件前 0.25 s 出现，相邻事件中心之间线性移动，末事件后 0.65 s 消失。事件触发的是该岩点的提亮、轮廓、扩散环与顺序牌，不给其它岩点建立颜色 mask。
5. 轮廓优先用 holds 的像素 contours；`outline_source=bbox` 才退回矩形 mask。渲染不改写 holds / reveal / contacts。

旧的 hue/Lab 拆簇、姿态清洗与源片身份分别归 climbing-grip-contact、climbing-pose-tracking、climbing-media-prep；旧的激光轨迹检测不再作为事实源，激光时序直接消费 reveal 事件。章节草稿装配归 climbing-jianying-draft。

## 输出与审计

- `final.mp4`：灰度背景、线路本色与激光事件的读线段。灰度底图使用中性灰（BGR 三通道相同），不再叠加偏色 tint；黑位从 0 提升到 24，避免接近黑色时少量通道舍入差被 HSV 相对饱和度放大。这样既保留编码噪声预算，也不通过删除真实深色旁线来过门。
- `final.meta.json`（`climbing_readline_meta_v1`）：源媒体描述、读线媒体描述、入出点、实际编码 `frames/fps/duration_s/size`、reveal 集合、基线集合与事件顺序。`reveal_hold_ids` 与 `baseline_hold_ids` 都对应输入的完整 reveal 集合；事件另列。
- `final.audit.json`（`climbing_readline_audit_v1`）：`passed=true` 以及五门——基线等于 reveal、事件全在交集、编码帧数/fps 实测、旁线保持灰度、reveal 保持源色；`off_route_hold_ids` 留作复核清单。

`off_route_kept_grey` 与 `reveal_kept_source_colour` 是真实像素检查，不是代码路径声明：重新解码输出 MP4 和源片，抽取首帧与首个事件后约 0.70 s 的帧，在腐蚀后的 GRIP mask 内测量，并排除当前激光圆盘。旁线平均 HSV 饱和度须 ≤36；reveal 相对源片的中位逐通道绝对误差须 ≤28。两项都在 audit 记录 `sample_frames`（帧号与源片秒）、`method`（抽样和阈值）及逐点 `results`。事件后帧不存在、mask 被叠加物覆盖或阈值失败均退出 2，不写新的 MP4/meta/audit。

meta 的帧数、fps、时长从编码后的文件重新读取，不能把预期帧数冒充实测。难度讲解清单引用的是随后由 climbing-media-prep 探测出的媒体描述，不直接拿预期时长装 plan。
