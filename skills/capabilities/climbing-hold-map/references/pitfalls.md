# 排错 · 岩点图

## sample

- **退出 2 moving**：机位位移 >40 px 或缩放 >2%——跟拍、运镜、人走到相机前改了焦距。取零位移的片段重做；本技能不做稳像拼接。
- **参考帧上有攀爬者**：全片人都 在墙上。仍可用（关键帧会换位看遮挡），但 `source.image` 作图卡底图会带人；接受或换片段。
- **ECC 全部失败退到 ORB**：墙面纹理太少（纯色板）。看 `params.method`；若 orb 也不稳，加 `--downscale 1600`。
- **帧数与姿态账本差一两帧**：解码器差异，配准按帧号插值，无害；尺寸不同才是错。

## map

- **GRIP analyze 退出非 0**：看括号内 stderr；常见是模型文件不在 `models/` 查找路径上（`climb-cli` 的所有上级目录）。
- **复用会话说 max_dim 不是 3200**：旧会话用 1600 分析过，`--reanalyse`。
- **kept 点数比单帧还少**：参考帧被特写或人占满；加 `--n-keyframes 6`，或 `--mask-*` 排除非墙面区域。
- **单帧降级误伤真点**（被挡在所有可见帧之外的真点不会降级，但检测器召回低时会）：复核 restore；或不要 `--detections` 只用 GRIP（此时只触发 seen_once 不降级）。
- **孤儿总切不出来**：孤儿在所有关键帧都被挡，或框太小；复核瓦片补点，或加关键帧。
- **簇名变成 A / B**：复核合并过；reveal 用 `--cluster` 单个 id 或 `--color` 任一词都能选中。

## number

- **编号顺序颠倒**：起步点错；看 `axis.from`，`--start` 指定。
- **一串脚点同一个号**：`tie` 太大；`--tie 0.04` 或 `--hands-only`。
- **untouched 很多**：用簇选集合时没摸过的候选点都在里面，这是读线模式；只要爬过的点用 `--reveal` 选集合。

## review / apply

- **packet_sha256 不符**：裁决是为另一个复核包做的，或 review_task.json 被改过；重跑 `review review`。
- **地图已变**：复核包生成后有人重跑了 map；重新复核（`--force` 只在你确定时用）。
- **add 总被拒「与点 N 重叠」**：智能体把已有点又补了一遍；它的 id 就是 N，无需处理。
- **apply 后 check map 失败**：不应发生；若出现，保留 review_decision.json 与 hold_map.json 的 history 报 issue。
