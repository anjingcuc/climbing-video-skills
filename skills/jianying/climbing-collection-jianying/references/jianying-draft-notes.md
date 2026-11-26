# 剪映草稿契约（jianying_writer 时间线 schema 与关键帧数学）

单一事实源：`C:\Users\anjing\.agents\skills\course-compose\scripts\jianying_writer.py` 的 `write_jianying_draft(timeline, name, folder, root)`。本文件只缓存源码查不出来的坑与推导。

## 时间线 JSON

```json
{
  "fps": 30, "width": 1080, "height": 1920, "duration_frames": 58251,
  "files":   [{"id","path","duration_frames","video":{"w","h","still"}}],
  "video":   [{"name","enabled","clips":[...]}],
  "audio":   [],
  "texts":   [{"text","start","end","transform":{"x","y"}}]
}
```

- `files[].path` **绝对路径链接**，剪映打开草稿时自读——不复制、不转码；视频裁剪全部经 clip 的 `in/out`（源时间轴帧数）。
- `video[].clips[]`：`start/end`=目标轨帧数；`in/out`=源文件帧数；`transform` 单位=画布像素、原点画布中心、y 向上、scale 1=contain 铺满。**全画布尺寸 PNG（1080×1920）contain 后=精确落位，transform 恒等即可**。
- 轨序：`timeline["video"]` 顺序即 render_index 递增 = **自底向上**（footage 最底、字幕最顶）。
- `texts` → 原生字幕轨（每 cue 一段，样式/时间/文案在剪映里可改）；`transform.y` 是相对默认底位 -0.8 的**像素偏移**（y 向上）：字幕放在 72% 线 → y_px=+345.6。
- writer 会把 content 同步写 `draft_content.json` 与 `draft_info.json` 两份——注入 KF 后**两份都要重写**。

## 关键帧（原生可调进度条）

- 段上 `common_keyframes[]`，每属性一组 `{id, keyframe_list, material_id:"", property_type}`；帧点 `{curveType:"Line", time_offset(段内µs), values:[v], left/right_control, id}`。
- 值口径与静态 clip 字段一致：position=半画布分数，scale=倍率。
- **进度条填充**：每段一个 segfill PNG，`KFTypeScaleX` 0.001→1 + `KFTypePositionX` dx0→0，各 2 帧线性；`dx0=(x0-cx)/(W/2)`（x0=段左缘像素，cx=540）。左缘锚定公式：`dx=(x0-cx)(1-s)`。
- **禁写 KFTypeAlpha**：剪映 11.5 实机证据（T5）不透明视频段渲染整段黑场；淡入淡出语义回退硬切或烘焙。
- `uniform_scale.on` 置 false 后 ScaleX 才不被 UI 耦合。

## 草稿库

- 根：`C:\Users\anjing\AppData\Local\JianyingPro\User Data\Projects\com.lveditor.draft\<草稿名>\{draft_content,draft_info,draft_meta_info}.json`
- **首页列表的事实源是根目录 `root_meta_info.json` 的 `all_draft_store`**（按
  `tm_draft_create` 降序）：剪映扫描吸收一次 tm 值后**不再回读**各草稿 meta——
  只改草稿目录里的文件修不好排序（2026-11-22 四份草稿实测）。install_draft.py
  现已 upsert 索引条目；手工修也要直接改 root_meta_info.json（先退出剪映含托盘）。
- **`tm_draft_create`/`tm_draft_modified` 单位是微秒（16 位）**：写成 13 位毫秒
  会被首页按 1970 排序沉底。install_draft.py 已修。
- meta 里 `draft_fold_path`/`draft_root_path`/`draft_name`/时间戳要指向安装位置。
- **剪映按路径缓存素材**：PNG 内容变更后优先**换文件名**再重装（如 title_card_v2.png），靠重开刷新不可靠。
- 安装后验证：JSON 可解析、轨数=footage+N 层+Subtitles、同轨相邻段零重叠（`b.start < a.start+a.duration` 即违规）。
