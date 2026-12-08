# 硬教训（Pitfalls)

本项目（130s 4K 攀岩视频，1080p 管线）实际踩过的坑，每条都花了真金白银的时间。

## 1. `<audio>` 元素 + 大视频源 = 渲染器 seek 挂起

**症状**：合成里按 talking-head 模板挂 `<audio src="input-video.mp4">` 后，快照/渲染在 t≥8s 处永久挂起（单帧 t≤5.5s 正常）。

**根因**：渲染器对 137MB 视频源的音轨 seek 超时。

**解法（强制）**：合成里**不放任何 `<audio>`**。渲染无声 MP4 后 ffmpeg 回挂：

```bash
ffmpeg -i output.mp4 -i input-video.mp4 -map 0:v -map 1:a -c:v copy -c:a aac -shortest final.mp4
```

换成小 mp3 音轨（1.26MB）依然挂起——问题在 audio 元素本身，与大小无关。

## 2. `hyperframes snapshot` 在大视频上不可靠

- 批量 `--at t1,t2,...`：经常在第 1-2 帧后挂起
- 单帧：t≤5.5s 能成，t≥8s 挂起（与 audio 无关，audio 移除后仍间歇复发）
- 静默退出（4.4s 无输出无文件），无错误信息

**解法**：核对走「渲染预览 → 成片抽帧」路径（见 verification.md)。snapshot 只用于最小 smoke test。

## 3. 缩略图 API 有视频 seek 竞态

`/api/projects/<p>/thumbnail/index.html?t=T` 偶发返回**错误时间点的视频帧**（叠加层时间正确，视频却是别的时刻——见过 t=31 返回 t≈73 的空镜）。

**解法**：可疑帧一律 `ffmpeg -ss T -i 源视频` 取真值复核；位置类问题用实时预览 DOM 测量定位。

## 4. Studio 预览的位置编辑只在内存

用户在 Studio 拖动元素后，**文件不变**（备份目录里也只是中间态）。若直接渲染，用户调整全部丢失。

**解法**：见 verification.md §5——DOM 测量提取 → 写回 build.mjs 数据表 → 重建。

## 5. GSAP 不能碰 clip 元素的 visibility

`tl.set('#x',{visibility:'visible'})` 作用于 `.clip` 元素会触发 `gsap_animates_clip_element`（每元素 1 个 error，62 元素=62 错）。

**解法**:clip 显隐交给框架按 data-start/duration 门控；GSAP 只动画 opacity/transform。初始内联样式也不写 `visibility:hidden;opacity:0`（框架管）。

## 6. 中文字体：思源黑体可变字重一步到位

- 技能包自带字体（Caveat/LXGW/Inter/Virgil）不满足中文 Heavy/Bold 海报风
- **解法**：从显式给出的字体路径把 `NotoSansSC-VF.ttf`（可变 100-900）复制到 `public/fonts/`；`@font-face format("truetype-variations"); font-weight:100 900`
- body 的 `font-family` 必须写具体名（"Noto Sans SC","Inter",sans-serif)，写 var() 会被 lint 回退
- SVG 文本同样吃该 @font-face

## 7. 多帧分析的正确姿势

- 并行后台多模态代理（3 批 × 9 帧）比串行 look_at 快 3 倍且不被超时打断
- 每批必须给**严格输出契约**(bbox/四肢/empty_zones/notes)，否则结果不可拼
- 代理会把左右手/脚搞混（攀岩者背对镜头时）——**关键位置（圈注目标）必须人工抽真值帧复核**，本项目 3 处圈位最终由用户目视校正
- look_at 同步调用在批量图片上容易 120s 超时，改用后台 task 代理或直接 read 图片

## 8. 其他小坑

- **重编码必须 `-g <fps> -keyint_min <fps>`**：稀疏 GOP 的源在渲染器里 seek 冻帧
- **渲染必须带 `--gpu --browser-gpu`**：默认走 CPU/软件渲染，长片差距是数量级的。实测 RTX 3090 渲 482s/1080p/30fps（267 个定时元素）约 11 分钟；`--gpu` 管编码、`--browser-gpu` 管 Chrome 截图（auto 探测失败会静默回退 SwiftShader，长片一定要显式开）
- **SRT 时长**：末条字幕 end 可能略超视频时长，`run.py prepare` 按身份记录里的媒体时长 clamp
- **lint 噪音**:`pointer-events:none` 写内联 style 会每元素报 info；移到 CSS 类选择器
- **同轨重叠**：两个圈时间窗重叠时须分 `data-track-index`（否则 overlapping_clips_same_track)
- **Studio 预览端口**：长跑服务不用时 `--stop`，避免占着文件句柄
