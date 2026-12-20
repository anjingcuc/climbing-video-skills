# 读线静态编号产物：线路图卡与接触进度牌图层集

何时读：为合集出线路图卡或接触进度牌图层（`scripts/readline_still.py`），审读它们的清单，或被尺寸门、分析帧门拒绝时。难度读线段本身读 [readline.md](readline.md)；合集入口只按技能名调用本能力并引用这里的契约，不复制实现。

## 产物与共用渲染

两者都是读线能力的静帧产物：同一组输入、同一个序号牌函数（`readline.draw_badge`，与读线视频共用）、同一个顶部保留区钳位；编号与 `phase_id` 只来自同一 reveal v2（首次有效接触、手脚同等、一物一号），不为合集另立规则。legacy v1 只能审阅，不能生成这些新产物。

```bash
python scripts/readline_still.py route-card \
  --holds <项目>/holds/holds.json --reveal <项目>/holds/reveal.json \
  --frame <项目>/work/frames/<空墙帧>.png --media <项目>/work/source.media.json \
  --out-dir <项目>/cards/route [--reserved-top 110]
python scripts/readline_still.py progress-badges …（同一组参数）--out-dir <项目>/hud/badges
```

- `holds`、`reveal` 与 `media` 同读线段：按生产者 schema 校验，不 import 也不改写；reveal 内嵌媒体描述必须与 `--media` 一致，`identity.holds_sha256` 必须等于当前 holds 字节。整条媒体就是窗口，所以 reveal 的交集非空、事件在集合内、order 从 1 连续、按首次接触排序这些门原样生效。
- `--frame` 是 holds.json 分析所用的那张空墙帧（climbing-media-prep `frames` 不带 `--max-side`，全分辨率）：sha256 必须等于 `holds.source.image_sha256`，宽高必须等于 holds 与媒体的显示尺寸。换一张“看起来一样”的帧会被拒绝——要用 holds 记录的那份字节，岩点坐标才对得上。
- 画布固定 1080×1920（合集画布，也是读线 `--width 1080` 在 9:16 帧上的输出）：空墙帧按读线同样的 INTER_AREA 缩放，岩点外接框与序号牌按同一比例映射。非 9:16 的帧（横屏源）拒绝并提示，横屏裁窗归合集的填充变换。
- `--reserved-top`：画布顶部保留区的高度（像素，从 y=0 起），默认 0——本能力自己没有要留的带，序号牌贴着岩点放；合集入口给自己的进度条与章节牌带留位置，调用时传 110。序号牌顶边钳到保留区之下，画布底部仍留 4 px；岩点本身落在带内只报告、不拒绝。
- PNG 文件名带内容哈希前 8 位（剪映按路径缓存素材，内容变了换名字），清单文件名固定。退出码 0 成功，stdout 打印清单 JSON；2 输入、契约或尺寸门失败，失败不写任何产物。

**线路图卡**：`route_card_<sha8>.png` + `route_card.json`（`climbing_route_card_v1`）。底图是空墙帧过读线同一个 `grey_lut` 的中性灰，每个 reveal 岩点用同一 soft mask 恢复源片本色，再套读线段扩散环结束后的状态（高亮、浅青轮廓、序号牌 `%02d`），除序号牌外没有文字。`events` 与 reveal 一一对应：`order`、`hold_id`、`phase_id`、画布像素的 `bbox` 与 `badge`；`card` 与 `source_frame` 记路径、sha256 与尺寸，`reveal` 与 `holds` 记输入文件路径和 sha256，`media` 原样照抄。`holds_in_reserved` 列出外接框或序号牌与保留区相交的事件（`parts` 为 `bbox` / `badge`），同时向 stderr 打一行警告；合集据此决定是否调整自己的 HUD。

**接触进度牌图层集**：每个 reveal 事件一张 `badge_<order>_<sha8>.png`（1080×1920 全透明，只有该事件的序号牌不透明，位置与图卡上的同一枚牌逐像素相同）+ `progress_badges.json`（`climbing_progress_badges_v1`）。清单记录与图卡相同的 `reveal/holds/source_frame/media` 身份，事件镜像 `order/hold_id/phase_id`。`window=[t_i, t_{i+1})`，最后一个到媒体时长（两事件同帧首次接触时窗口零长，合集按自己的最短子段规则处理）；`t`、`t_end` 照抄 reveal 的接触事实，不决定窗口；确认完成 `confirmed_t` 也不替代首次接触 `t` 来排序或开窗。图层不描轮廓、不画岩点，合集按窗口把牌铺在叠加轨上，只在下一个新岩点被触摸时换牌。

## 拒绝路径

退出 2，不留产物：legacy v1、缺输入文件、空墙帧不可解码、空墙帧与 holds/媒体尺寸不一致、非 9:16、不是 holds 的分析帧、reveal 与当前 holds/媒体身份不一致、reveal 交集为空或没有事件、媒体尺寸与 holds 或 reveal 不一致、`--reserved-top` 放不下一枚牌、任一契约不符。
