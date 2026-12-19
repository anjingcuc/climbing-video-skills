# 抱石讲解 · 写清单与拼装规则

标注引擎（口播对齐、分层标注窗口与叠加图层计划）归 climbing-explain-render：入口按技能名调用该技能的 `align_narration.py` 与 `annotate.py`，不保留副本；字段硬门、时间与坐标口径、版面与引擎排错见该技能的 references/annotation-engine.md。视觉事实源只有 climbing-explain-render 的 boulder 样式（设计 tokens、boulder_style.py、label_placement.py）。本文件只保留本入口自己的规划与拼装规则；不要在第三个技能另立颜色、箭头几何或接触口径。

## 目录

1. 写清单的规划规则
2. 草稿拼装
3. 追踪与防遮挡
4. 排错

## 写清单的规划规则

- 证据先于箭头：先抽帧看「口播句 → 岩点 id → 方向」，再写 draft/annotations.json（契约是 climbing-explain-render 的 annotations.schema.json）。只在实攀区间画墙上标注；垫上比划与无墙分解不加。假设动作只做高亮，不画成真实位移。
- 动作项写 cue/contact 锚点，交给 align_narration.py 解析成源片秒，不手写表演时间；prompts/highlights/contact/principle 是整段窗口，直接写源片秒。
- 同一句既有发力又有位移时拆两条；技术卡用于「停住/稳住」，不写成近零位移 motion。
- 原理条排版：大字正文写实际原理句（`principle_short`），「核心原理」与书页出处作小字副标，避免主次倒置。

## 草稿拼装

1. 对齐后的清单交 climbing-explain-render 的 `annotate.py`，得到含 `wall_image` / `hud_image` 与兼容 `image` 的叠加图层计划（draft/overlay_plan.json）。
2. 需要人物防遮挡时，把分层计划交给 climbing-explain-render 的 `climber_occlusion.py main`；它只烘焙墙面层，输出派生 `main.mp4`、六字段 `media.json`、HUD-only 兼容计划与实测审计。命令和门禁见该技能的 camera-and-occlusion。
3. `build_plan.py` 读 draft/boulder.json（contracts/boulder_draft.schema.json）：sources 指身份记录的 local_copy，或 Guard 派生媒体描述（按 JSON 内容识别，不看扩展名）；chapters.cuts 保留原剪辑；overlay_plan 指原分层计划或 Guard 输出计划，按 climbing-explain-render 的 overlay_plan 契约校验；explains 只指 ready 段目录与字幕。派生媒体描述与同目录 occlusion_audit 都会核对实际文件 SHA-256，审计必须通过 climbing-explain-render 的 `occlusion_audit` 完整契约且 passed、完整解码；描述或审计读取失败退出 2。
4. 标注窗口映射成 chapter_plan_v1 的章与叠加图层片段。分层计划只把 `hud_image` 接入可编辑叠加轨，旧单 `image` 项目保持原行为。只有 role=main 切窗，hook/replay 不重复标注；out=null 保留到源尾。无标注的原始章节不拆。
5. explains[].after 是原始章节 id；普通精讲 role=explain 且 meta.style 必须为 boulder。review 的先后顺序由 chapter_plan_v1 与装配审计把关。ready meta.video 的 sha256/duration/width/height/fps 原样内嵌，path 落到该目录 final.mp4；入口核对 meta 契约、final 实际 SHA-256 以及 mode=crux、segment id 匹配的完整 occlusion_audit，缺失或失败均不装配。final/审计读取失败退出 2，哈希、mode、segment 等语义冲突退出 1；`hud_status=measured` 的空 crux HUD 不是完整证据。
6. 当前 chapter_plan_v1 的叠加图层是静态 PNG，不含任意 Position/Rotation/ScaleX 箭头轨；因此主片用标注窗口静态图层，不冒充旧的逐帧原生箭头关键帧。需要那种能力时应另开契约变更，不在入口偷写字段。
7. R/E 白名单仍只约束真实 `segments/<crux_id>/` explainer/boulder：它们必须传 `--reveal`、原片保色，R 限制叠加，E 服务证据与取景。主片双层 Guard 负责墙面/HUD 深度与可编辑性，不扩张或替代 reveal 的接触定义。

## 追踪与防遮挡

- **横屏 4K 转 9:16 追踪**：源片为横屏时，先脱旋按平滑解析轨道（三脚架锁定区 + C² 余弦横移过渡）生成 1080×1920 竖屏母带，验证全片攀岩者左右边距为正，再以 `scale=1` 零关键帧接入剪映；勿对带 `-180°` 旋转的横屏原片单写 `KFTypePositionX`。
- **攀岩者零遮挡（Climber Occlusion Guard）**：climbing-explain-render 的 annotate 保留墙面与 HUD 两层，箭头文字标签归 HUD。主片经该技能的公共 `climber_occlusion.py main` 只烘焙墙面层；构造与编码后像素、逐窗 HUD 重叠、实际处理/解码帧数和派生 SHA-256 都写入审计。HUD 保持剪映可编辑，超阈值不交 ready 派生主片。

## 排错

- `cue … 不在词级账本`、`没有稳定接触`、`标签无法避开`、`citation 没有书页`：是标注引擎的门禁，按 climbing-explain-render 的 annotation-engine 排错；不改证据或生成后的 plan 凑门禁。
- `没有身份记录`、`不是 ready`、`style 不是 boulder`：分别回 media-prep、explain-render；入口不重新探测或补造 meta。
- 装配报章节/字幕/角色错误：只改 draft/boulder.json 的原始剪辑，不在 plan.json 上手改生成结果。
