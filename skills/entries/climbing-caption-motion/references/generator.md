# 生成器架构（build.mjs)

## 目录

- 总体结构与 HyperFrames 合成契约
- S1–S4、M1–M6 的实现片段
- K 因子双分辨率、音轨与片头卡

**核心思想：不写一次性 HTML，写参数化生成器。** 单源生成 1080p 与 4K 两份合成；内容全部进数据表，改内容不改结构。

## 1. 总体结构

```
build.mjs
├── K 系数: 所有几何以 1080×1920 书写, px(n)=n*K; --k=2 出 4K 版
├── captions.json 输入(SRT 解析产物)
├── 数据表(唯一事实源):
│   ├── EDIT   { 行号: {text?, kw?, rows?} }      逐句: 显示文本/行内红词/断行
│   ├── S2     [ {t0,t1,ctx,word,x,y,fs} ]         考点红词(≤6)
│   ├── CIRCLES[ {id,t0,t1,cx,cy,r,tr} ]           M3 圈注
│   └── STEPS  [ [t, "STEP n/N · 名"] ]            S4 角标步骤
├── 元素发射器: S1 字幕 / S2 红词 / M3 圈 / S4 角标 / S3 chip / 片头卡
├── GSAP 语句生成: 每个元素入场+退场(绝对时间, 量化到 1/fps)
└── 输出: public/index.html(K=1) / index-4k.html(K=2)
```

## 2. HyperFrames 合成契约（lint 硬规则）

- 根：`#stage[data-composition-id][data-start][data-duration][data-fps][data-width][data-height]`
- 每个定时元素：`class="... clip" data-start data-duration data-track-index`
- **clip 显隐由框架门控，GSAP 绝不写 visibility**（否则报 `gsap_animates_clip_element`，每元素 1 错）
- 主时间线：`window.__timelines["<composition-id>"] = gsap.timeline({paused:true})`，同步构建，禁 async/setTimeout/Math.random
- body `font-family` 必须写具体字体名（不能 var())，否则字体回退
- 时间量化：`T = Math.round(absSec * fps) / fps`

## 3. 关键实现片段

### S1 字幕（SVG 描边文本）

```js
// 容器 top:1420px 高 240px; 单行基线 y=170(=abs 1590), 双行 95/185
<text x="540" y="170" text-anchor="middle" class="ct">我们<tspan fill="#f04438">反提</tspan>起步上脚</text>
// .ct: font 52px/700 Noto; fill:#fff; stroke:#17171c 8px; paint-order:stroke; stroke-linejoin:round
// M1: tl.fromTo('#cap-N svg', {opacity:0, y:16, scale:0.94}, {opacity:1, y:0, scale:1, duration:0.24, ease:'back.out(1.4)'}, T)
```

### S2 锤击（M2)

```js
tl.fromTo('#s2-N svg', {opacity:0, scale:2.1, rotation:-7},
  {keyframes:[
    {opacity:1, scale:0.94, rotation:1, duration:0.21},   // 55% 落点
    {scale:1.05, rotation:-0.5, duration:0.076},          // 75% 回弹
    {scale:1, rotation:0, duration:0.095}
  ], ease:'power2.in'}, t0);
tl.to('#s2-N', {opacity:0, duration:0.18}, t1-0.18);       // 退场淡出, clip 隐藏
```

### M3 圈注（SVG pathLength 描画）

```js
// 手绘圈路径(viewBox 100×100, pathLength=100):
const CIRCLE_PATH = "M50,6 C78,5 96,22 95,48 C94,76 74,95 48,94 C22,93 5,74 6,47 C7,21 26,7 50,6 Z";
// 容器: d=(2r+48)px 正方形, 中心对 (cx,cy); path stroke-width 6(等效≈12px@1080)
tl.fromTo('#ID .circ', {strokeDasharray:100, strokeDashoffset:100},
  {strokeDashoffset:0, duration:0.6, ease:'power1.out'}, t0+0.1);
tl.to('#ID', {opacity:0, duration:0.24}, t1-0.24);
```

### S4 角标 + M6 转场

```js
// 结构: <div class="badge"><span id="badge-txt">STEP 01/12 · 反提起步</span><span id="badge-wipe"></span></div>
// 每次换步: wipe 覆盖→换字→wipe 收起 (后两条错开 ≥0.04s 避免 overlapping_gsap_tweens)
tl.fromTo('#badge-wipe', {scaleX:0, transformOrigin:'0% 50%'}, {scaleX:1, duration:0.2, ease:'power3.inOut'}, t);
tl.set('#badge-txt', {innerHTML:"STEP 02/12 · 往左顶"}, t+0.2);
tl.to('#badge-wipe', {scaleX:0, transformOrigin:'100% 50%', duration:0.25, ease:'power3.inOut'}, t+0.24);
```

### M5 画面呼吸

```js
tl.to('#video-wrap', {scale:1.055, duration:0.09, ease:'power2.out', transformOrigin:'50% 50%'}, t);
tl.to('#video-wrap', {scale:1.02, duration:0.11, ease:'power2.out'}, t+0.09);
tl.to('#video-wrap', {scale:1, duration:0.35, ease:'power2.inOut'}, t+2.4);
```

### 贴纸（M4，用于 S3 chip/角标/tag)

```js
tl.fromTo(SEL, {opacity:0, scale:0.5, rotation:-14},
  {keyframes:[{opacity:1,scale:1.1,rotation:3,duration:0.21},{scale:1,rotation:-1.5,duration:0.09}],
   ease:'back.out(1.4)'}, t);
```

## 4. K 因子双分辨率

- 所有 `px` 值经 `px(n)=Math.round(n*K)+"px"`;SVG viewBox/字号同理
- K=1: `data-width=1080 data-height=1920`, video `input-video.mp4`
- K=2: `data-width=2160 data-height=3840`, video `input-video-4k.mp4`（原片按 2160×3840 重编码）
- 文字/SVG 为矢量，×2 后依然锐利；**不要用 scale 包装容器放大 1080 产物冒充 4K**（会丢细节）

## 5. 音轨（必踩的坑，详见 pitfalls.md)

合成里**不放 `<audio>`**——大视频源会让渲染器远端 seek 挂起。渲染无声 MP4 后回挂：

```bash
ffmpeg -i output.mp4 -i public/input-video.mp4 -map 0:v -map 1:a -c:v copy -c:a aac -b:a 192k -shortest final.mp4
```

## 6. 片头卡（可选但推荐）

- 元素：墨块标题（M1@0.3s)+ 线路 tag(M4@0.75s)+ 步数 chip(M4@1.0s)+ 考点句（M1@1.35s)+ 红圈（M3@1.75s)
- 停留 ~2.5-3s，整体淡出 0.3s；口播闲聊垫在下面不配字幕
- 考点句红圈：按文字块 bbox 重算 SVG transform(`translate(cx-50*sx, cy-50*sy) scale(sx,sy)`)，勿手写估
