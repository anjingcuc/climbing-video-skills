# 导演剪辑、气口与完成门禁

## 目录

1. 教学闭环与完整结构
2. plan.json 契约
3. 动画引用边界与源片零转码
4. 气口切换
5. 字幕、音量与标题卡
6. G1–G8 完成门禁

## 1. 教学闭环与完整结构

真实攀爬用于模仿姿势，后续动画用于理解原理。每个难点必须形成“真实准备/动作 → 动画解释 → 真实完整重放”的闭环。

```text
hook_real(1.5–2.5s)
  → hook_anim(2–3s 高光)
  → [title(可选，约 2.6s)]
  → main(真实攀爬)
  → anim(难点 1 完整动画)
  → replay(难点 1 完整真实重放)
  → [review(难点 1 教练点评，可选)]
  → main 继续
  → anim/replay(难点 2，如有)
  → …
  → main 结尾
```

- `hook_real` 选用户已确认难点的戏剧瞬间，不另造悬念；入点落在某个词首之前（dyno_2400：23.32 s，教练的「好」在 23.343 s 起），
  否则成片开头第一个词被切掉一半。
- `hook_anim` 从同一 `anim3d/<id>/final` 成品裁入出点，优先采用其 `meta.json` 的 `hook_window`；不额外渲染高光版本。
- 每个 `main → anim` 切出点位于难点动作发起前 0.5–1.0s，保留准备姿态。
- 每个完整 `anim` 后必须立即 `replay`；replay 窗口覆盖完整难点，可向外加宽。replay 的入点规划在难点前最后一个词首之后几帧
  （吸附只能向外，这样才落在那个词上而不是重复更早的词）；出点之后的 `main` 入点会被吸到下一个词首，所以 replay 出点要落在词尾之后，否则中间丢一个词。
- `review`（教练点评段）只在用户要求时出现，紧跟 replay，之后回 main 或结束；点评段里的慢放重看不受「不回放」规则约束，那条规则只管讲解片。
- 每片 1–3 个难点，每个难点最多一次完整动画插入；顺序遵循已确认 manifest，用户项优先。
- 单 footage 轨首尾相接，零黑场、零间隙、零重叠；标题卡也占自己的时间槽。

## 2. plan.json 契约

```json
{
  "series": "mellow 11月 · 难点拆解",
  "sources": [
    {"id": "v01", "path": "D:/videos/source.mp4", "kind": "source"},
    {"id": "anim01", "path": "anim3d/crux_user_01/final", "kind": "anim"}
  ],
  "segments": [
    {"id": "hook_real", "src": "v01", "in": 120.0, "out": 122.0, "role": "hook"},
    {"id": "hook_anim", "src": "anim01", "in": 8.0, "out": 10.5, "role": "hook_anim"},
    {"id": "title", "role": "title", "dur": 2.6, "png": "draft_assets/title_card_v1.png"},
    {"id": "main1", "src": "v01", "in": 0.0, "out": 114.7, "role": "main"},
    {"id": "anim1", "src": "anim01", "in": 0.0, "out": null, "role": "anim"},
    {"id": "replay1", "src": "v01", "in": 114.7, "out": 126.5, "role": "replay"},
    {"id": "main2", "src": "v01", "in": 126.5, "out": null, "role": "main"}
  ],
  "captions": [
    {"src": "v01", "file": "work/caps.json"},
    {"src": "anim01", "file": "anim3d/crux_user_01/narration.json"}
  ],
  "breaths": {"v01": "work/words.json"}
}
```

字段规则：

- 固定机位单线路计划恰好一个 `kind=source`，可有一个或多个 `kind=anim`；所有 ID 唯一。
- 非 title 段：`src` 必须已声明，`in >= 0`，`out=null` 表示用到源尾，否则 `out > in`。过短段由共享 builder 拒绝。
- `hook/main/replay` 只能引用 source；`hook_anim/anim/review` 只能引用 anim。首个两段必须依次为 `hook`、`hook_anim`。
  完整闭环是 `hook → hook_anim → [title] → main → anim → replay → main…`；有教练点评段时在 replay 之后接 `review`，再回 main 或结束（见 §4 第 9 条）。
- title 只有 `role/dur/png`，`dur > 0`。相对路径均相对 project 根目录解析。
- `captions[].src` 必须已声明；每个动画源必须有 narration 字幕。有源片字幕时必须同时为该源片提供 `breaths` 词级 words。
- captions 使用各自源的本地时间，builder 映射到影片时间并裁到段边界；不要手工预换算。

## 3. 动画引用边界与源片零转码

对后续技能的动画引用采用白名单：

| 用途 | 允许路径 |
|---|---|
| anim source | `anim3d/<crux_id>/final/` 目录，或该目录内的最终 MP4；教练点评段是另一个 anim 源 `anim3d/review_<crux_id>/final/` |
| anim captions | `anim3d/<crux_id>/narration.json`；点评段 `anim3d/review_<crux_id>/narration.json` |

中间 HTML/JS、2D 动画、逐句 WAV、alignment、临时 render、口播原理 JSON 都不进入 plan。final 与 narration 由后续技能完成；本技能只检查路径、存在性和剪辑适配，不替其生成。

零转码是素材血缘约束：

1. 唯一 source 使用原片绝对路径，且与 `analysis_route.meta.video` 解析后相同。
2. 源片仅用 `in/out` 裁剪；不得用转码切片、代理、缩放版、重新封装版替代。
3. builder 对源片只做媒体探测与草稿引用。标题 PNG 是生成图像，anim final 是后续技能的新媒体，二者不属于源片转码。
4. 所有草稿媒体用绝对路径。相对 plan 路径由 builder resolve；不得把相对路径直接交给剪映。

## 4. 气口切换

实拍与动画互切时，语句完整性优先于机械时间点。`breaths` 的 key 是 source ID，value 是 transcribe 的词级 JSON；无词级时间轴时不能声称完成气口吸附。

共享 `build_draft.py` 的规则：

1. 搜索窗为原切点 ±1.2s，词界 padding 为 0.04s。
2. **切出到动画**：在附近找词尾，将 source `out` 吸附到词尾之后；让观众听完当前句，再进入动画。
3. **切回真实片**：在附近找新词词首，将 source `in` 吸附到词首之前；新句起音时真实画面回来。
4. replay/hook 的窗口只能向外扩，不能吃动作；main 可在窗口内吸附，但不得越过相邻段。
5. 只有相邻段发生真实 source 切换时才吸附；同源连续段和 title 不错位处理。
6. 找不到合适词界时保留原切点并人工审听，不跨越大段语句硬吸附。
7. builder 的每条 `breath: <segment>:<in/out> <old>-><new>` 都要复核。气口调整后再检查 replay 仍覆盖难点。
8. 词界取**离计划切点最近**的那个（不是离搜索窗中心最近的）；切回真实片时不得跳到动画前观众已经看过的画面之前
   （不晚于同源上一段的出点），否则动画前刚说完的那个词会再响一遍（dyno_1124：replay 入点 9.86 s 曾被吸到 9.118 s，
   「起来」听了两次）。replay 的入点想落在新词上，就把它规划在该词词首之后几帧（如「屁股」9.835 → 规划 9.86）。
9. **教练点评段**（`role: "review"`，用户 2026-11-26：慢动作讲解之后加一段专业教练的点评和纠错）：它是讲解片的姊妹片
   （`climbing-pose-overlay-explainer` 的 `beats.kind = review` 成片，放在另一个 `anim3d/<review_id>/final/`），
   **必须紧跟在 replay 之后**（观众先看慢动作原理、再看真实速度的一遍、然后听点评），点评之后直接回到 `main` 或结束，不再回放。
   它在 `sources` 里是第二个 `kind: "anim"` 源，字幕同样引用它自己的 `anim3d/<review_id>/narration.json`；可选，没有时不影响原闭环。

## 5. 字幕、音量与标题卡

- 源片口播与动画 narration 都进入剪映原生 `Subtitles` 文本轨，完整句可编辑；不把整句只烘焙进动画。
- 源片与动画段 `volume=1`；标题卡 `volume=0`。不在本技能新增 TTS 或混音步骤。
- 字幕纵向位置（writer 公式 `transform.y = -0.8 + Y/960`，y 向上）：源片 `Y_FOOTAGE=345.6` → 72% 线；
  动画默认 `Y_ANIM=38.4` → 88% 线，完整口播保留在剪映原生轨。若成片 HUD 预留不同的字幕带，
  在 plan 里显式设置 `anim_subtitle_y`（与 `Y_FOOTAGE` 同单位的像素偏移），不要把字幕放到画布外。
  换算：字幕行中心 y_px ≈ 1728 − Y。姿态叠加片底部 88% 线空白 → 用默认；Three.js 片的步骤卡占 1600–1730 px、
  底部说明在 ~1850 px，字幕放 1790 px → `anim_subtitle_y: -62`。
- 字幕 cue 与段相交不足 0.3s 时 builder 丢弃；因此 plan 切点附近的字幕必须抽看是否缺句。
- 标题卡建议 1080×1920，显式换行有语义。内容改变时使用新文件名，例如 `title_card_v2.png`，避免剪映按路径读缓存。
- 最终只有 footage 视频轨与按需生成的 Subtitles 文本轨；片段数应等于 plan 非重复展开的 segment 数。

## 6. G1–G8 完成门禁

任一硬门失败即停止，不以“已生成文件”代替完成。

| 门禁 | 必须满足的可检查条件 |
|---|---|
| G1 输入/基础分析 | 固定机位、源片绝对路径和线路颜色已登记；可选用户难点已记录；pose/analysis 上游 validate 全过；有口播时 words/caps 齐全 |
| G2 GRIP/接触 | `check-contract route` 与 `check-contract analysis` 通过；route 同时有 candidate_holds+holds；analysis_route 再过上游 validate；难点抽帧岩点/接触正确 |
| G3 候选/用户确认 | tech 在 analysis_route 上重跑；候选有 refine 和视觉核查；manifest 1–3 项且 confirmation=confirmed；用户 directive 全覆盖并优先；`check-contract crux --analysis` 通过，dyno 双脚明确 off ≥0.20s |
| G4 后续素材/计划 | 每个动画 final 有 MP4、narration.json 已齐；plan 只引用白名单动画资产；结构含 hook 组合与每个 anim→replay；`check-contract plan --analysis --check-media` 通过 |
| G5 气口/文案/标题 | 有源片字幕即有词级 breaths；逐条 breath 日志已审；字幕为源本地时间；标题文字正确且改动使用新 PNG 名 |
| G6 staging | builder 输出 `gaps=OK`；clips 数与 plan segments 数一致；`check-contract staging <work>/draft-test --check-media` 通过；媒体绝对路径、源片未替换、视频轨零间隙/重叠、Subtitles 为原生轨 |
| G7 安装核验 | 使用新草稿名显式安装；安装目录三份 JSON 可解析、草稿名一致；`check-contract staging <安装目录> --check-media` 通过；首页索引由共享安装器维护 |
| G8 人工终审 | 用户在剪映拖查 hook、切点、动画位置、replay 完整性、字幕缺句/重叠、标题卡与音量；确认源片可播放；只交可编辑草稿，不渲染整片 |

重新运行已打开/已修改草稿时，必须换草稿名并重新走 G6–G8。分析或动画更新后，从受影响的最早门禁开始重跑，不能只替换 final 文件就宣布完成。
