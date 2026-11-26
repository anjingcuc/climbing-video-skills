# 导演规则与 plan.json（难点讲解片的编排契约）

观众要得到两样东西：从真实攀爬**模仿姿势**，从动画**理解原理**。切换的全部
目的就是让这两件事互相放大——动画里的每一根骨架线都来自真实姿态数据，
切回实战时观众能"看懂"刚才发生了什么。

## 时间线结构（竖屏单链，零黑场）

**开场钩子 = 难点 + 动画的组合**（用户 2026-11-21 指定，勿回退）：冷开场先给
真实攀爬的难点戏剧瞬间，**立刻**接一段动画高光切片（同一动画成品、只取
hold/力臂最大窗口 2–3s，靠 in/out 裁出），观众先被「这步为什么这么难」抓住，
标题卡后再进入完整讲解——

```
hook_real(1.5-2.5s 真实难点瞬间) → hook_anim(2-3s 动画高光切片)
   → [title(可选标题卡)] → main(真实攀爬)
   → 遇难点 t0-0.5~1s 切出 → anim(8-20s 动画讲解) → replay(同一难点完整重放)
   → main 继续 → （下一个难点同样三段式）→ 结尾
```

hook_anim 直接引用动画成品文件（`meta.json` 的 `hook_window` 给出建议入出点），
零额外渲染。

## 切换纪律（硬规则）

1. **切出点**：难点动作发起前 0.5–1s——观众要先看到"准备姿态"，动画才有着落；
2. **切回点**：动画结束后**必须重放该难点完整动作**（同源第二次引用，可加宽
   in/out 窗口），先懂原理再看实践是本产线的核心教学闭环；
3. **气口切换**（2026-11-22 用户指定）：实拍↔动画的切点吸附到口播气口——
   切出落在**词尾**（句子说完进静默再切），切回落在**词首**（新句起音入画）。
   实现于 build_draft.py `snap_breaths`：plan 声明
   `"breaths": {"v01": "work/words_<n>.json"}`，±1.2s 窗口内找最近词界；
   replay/hook 窗口只向外扩（绝不吃动作），main 自由吸附但不越邻段；
   builder 输出每条 `breath:` 调整日志供复核；
4. 每个难点最多 1 次动画插入；动画时长由旁白音频驱动（见 ANIMATION.md），
   无配音时默认参数落在 8–15s 区间；
5. 同轨段零间隙零重叠（≤1 帧），标题卡也作为 footage 段占满自己的槽位；
6. 真实段与动画段 volume=1（口播原声 + IndexTTS 克隆配音），标题卡 volume=0；
   动画的讲解文案同时进原生字幕轨（可改字，配音明日可重生成）；
7. 每片选 1–3 个难点（crux_candidates 打分只是输入，选择是导演判断）：
   优先"观众看了能学会"的动作，而非纯力量时刻；候选先过
   refine_tech.py 几何重判（见 [TECH-REFINE.md](TECH-REFINE.md)）与
   GLM 帧级核查（在墙上/动态姿势）双门。

## plan.json schema（build_draft.py 的输入）

```json
{
  "series": "mellow 11月 · 难点拆解",
  "sources": [
    {"id": "v01", "path": "assets/xxx.mp4", "kind": "source"},
    {"id": "anim01", "path": "anim/side_on/renders", "kind": "anim"}
  ],
  "segments": [
    {"id": "hook",  "src": "v01", "in": 12.0, "out": 15.4, "role": "hook"},
    {"id": "title", "role": "title", "dur": 2.6, "png": "draft_assets/title_card.png"},
    {"id": "main1", "src": "v01", "in": 0.0, "out": 12.0, "role": "main"},
    {"id": "anim1", "src": "anim01", "in": 0.0, "out": null, "role": "anim"},
    {"id": "replay1", "src": "v01", "in": 11.2, "out": 15.4, "role": "replay"},
    {"id": "main2", "src": "v01", "in": 15.4, "out": 60.0, "role": "main"}
  ],
  "captions": [
    {"src": "v01", "file": "work/caps_v01.json"},
    {"src": "anim01", "file": "anim/side_on/narration.json"}
  ]
}
```

- `path` 相对 project 目录或绝对路径（builder 一律 resolve 成绝对——
  相对路径=剪映里媒体丢失，2026-11-22 实测）；动画 `path` 可以直接写
  renders/final 目录（builder 取最新 mp4）；`out: null` = 整段用完；
- `breaths` 可选：`{"<src_id>": "<words json>"}`，启用气口吸附（规则 3）；
- `captions` 的时间是**各自源的本地时间**（源视频=源时间轴，动画=动画时间轴），
  builder 自动映射到影片时间并裁剪到段边界——不要手工预换算；
- `role` 仅作校验与汇报用：hook/main/anim/replay/title；
- 校验失败（缺文件、段重叠、超出源时长）builder 直接报错退出，修 plan 再跑。

## 文案规则（讲解的"导演"部分）

- 动画钩子句（principle.hook）= 该难点的核心问题（"为什么侧身能省一半力气？"），
  同时是封面主文案的第一候选；
- 步骤句短、祈使、可执行（"踩点脚外旋，膝盖指向岩壁"），≤3 步；
- 原理句一句话点破力学本质，不堆术语；书籍依据进 `citation`，不进正文；
- 口播与分析冲突时以动作分析为准（继承 pose-analysis 纪律）。
