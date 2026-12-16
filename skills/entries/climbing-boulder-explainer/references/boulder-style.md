# 抱石箭头与标注规则

视觉事实源只有 climbing-explain-render 的 boulder 样式（设计 tokens、boulder_style.py、label_placement.py）；本文件是它之外唯一的标注规则来源。入口的 annotate.py 把规则做成剪映可编辑静态图层，讲解段的逐帧渲染仍归 climbing-explain-render。不要在第三个技能另立颜色、箭头几何或接触口径。

## 目录

1. 时间与坐标
2. 标注规则
3. 视觉与版面
4. 草稿拼装
5. 追踪与防遮挡
6. 排错

## 时间与坐标

- 所有 t0/t1、cue、contact 都是**源片秒**；annotate 只消费 align_narration.py 已解析的时间。手写 t0 只在首次运行时成为 t_hint，用于在重复短语中选一次，不是表演时间。
- `cue: ["交叉","脚","回来"]`：各词按顺序出现在词级账本里；t0=首词 start，t1=末词 end。短词至少显示 1.2 s；相邻词间隔 ≥0.45 s 算下一句，标注最迟在下一句开始前 0.05 s 收起，硬下限 0.4 s。提示与命中超过 6 s 报错。
- `cue_end` 给跨多个动作的流动带终点；两条流动带交接时，前一条在后一条起点截断。
- `contact: {limb, hold, hold_time}`：只在口播没命名动作时用。该肢体在同一岩点连续 on ≥0.1 s 才算落点，一帧擦过不算；t0 是稳定接触起点。
- `not_before: {limb, hold}`：教练先说后做时，cue 仍选词，但箭头等到真实稳定接触后才亮。cue 与 contact 同给时 cue 优先。
- dropped 的词不参与找 cue；找不到锚点、接触不成立或输出不合契约，不写目标 JSON。
- 岩点、关节都是显示像素，原点左上、y 向下；映射到 1080×1920 时保持宽高比。向量 vector 是画布像素，facing.angle 是源图角度（0=右，90=下）。

## 标注规则

**证据先于箭头**。先抽帧看「口播句 → 岩点 id → 方向」，再写 draft/annotations.json（contracts/annotations.schema.json）。只在实攀区间画墙上标注；垫上比划与无墙分解不加。假设动作只做高亮，不画成真实位移。2D 左右与教练口径冲突时，以口播和画面复核，不把 unknown 改成 off 放行。

| 组 | 必填与含义 | 硬门 |
|---|---|---|
| prompts | id、t0/t1、label、可选 sub：技术动作卡 | 「停住/稳住」用卡，不用近零位移 motion |
| highlights | id、t0/t1、holds=[[id,target/origin/support]] | 岩点必须存在；与箭头同窗不重复写说明标签 |
| arrows.force | from_hold；to_hold、horizontal_to 或 vector 选一种（缺省 vector=[120,0]） | 从真实岩点轮廓边缘出发，不从手腕/脚踝起画 |
| arrows.motion | motion=hips/shoulders/com/lh/rh/lf/rf | 从窗口起点到当前的真实位移；不足 40 px 收起 |
| flow.facing | hold；显示时还需人工确证 angle、mode=pull/push/opposed、limb=lh/rh、evidence_frame，可选 against | evidence_frame 是源片帧号，须证明该手 on 此点；显示采样点需连续 ≥0.1 s 稳定接触。人工字段或证据缺失即收起并写 warning，不自动猜手或方向；从真实接触岩点轮廓沿 angle 的边缘点起画，pull/push/opposed 都沿法向寻找零遮挡净空候选并保持方向，找不到即收起并写 warning，不采用较少遮挡候选。标签写明哪只手；对抗脚在整个窗口 ≥1/3 时间 on |
| flow.tension | limbs=[两肢] | 两端同时 on 才画，off/unknown 都收起；从没有同时接触则失败 |
| flow.flow | id、起止锚点 | 沿真实重心轨迹画细箭头线（4–9 px，不盖人物）；没有轨迹失败；必须有图例 |
| flow.contact | t0/t1，可选 id | N 点只数 on；off 与 unknown 分开显示，unknown 不算离开 |
| flow.principle | id、t0/t1、text、citation | citation 必须带页码；无书源覆盖只能写「通用生物力学」 |

同一句既有发力又有位移时拆两条。force/facing push/tension 使用 tokens 的 force，motion、其它抓握与流动带使用 motion，流动带配「力量流动 · 重心轨迹」图例。普通 force 是 hold→hold / horizontal_to / vector 几何，不携带也不替代 facing 的 angle/mode/limb/evidence_frame；overlay schema 会拒绝把这两类证据混写。色板、字号与箭头线宽由 `annotate.py --tokens` 指定文件唯一决定，入口不再复制 hex、像素字号或线宽。

## 视觉与版面

- 不画骨架、关节、接触圈、支撑三角或旧支撑瓦片；墙面层只画岩点高亮、箭头、张力线和重心轨迹，箭头文字标签与技术卡、N 点支撑药丸、原理来源条、图例一起进入 HUD 层。
- 目标岩点琥珀，起点/支撑青；只画 GRIP 轮廓，没有轮廓时才用 bbox。facing 不从岩点中心或 bbox 半径起画，而是求实际轮廓在发力方向上的边缘点。
- 标签用本地 label_placement.py：避开人物、它所说明的岩点与同屏标签；选离锚点最近的干净位，不逐帧跳动。人物覆盖率阈值 0.12 与 boulder 样式相同。标签有无不得改变墙面 PNG 像素。
- 顶部是纵向堆叠带：第一行左接触药丸、右技术卡；第二行原理条；流动图例在原理条下靠右。原理正文 38 px、出处 24 px，长句折行不缩小；源片字幕线不被占用。
- 难度入口的蓝图底带高 96 px 时，给 `annotate.py` 传 `--hud-offset-y 96`：只整体下移技术卡、接触药丸、原理条与图例，岩点、箭头和源片时间不变。
- 本入口 PNG 取标注窗口中点的证据；facing、tension、contact 另按 0.4 s 采样切窗（末端也不短于 0.4 s），采样点离点即无图。讲解段的逐帧生长、重放与标签重避让只在 climbing-explain-render 中实现。

## 草稿拼装

1. `align_narration.py` 只改 arrows 与 flow.facing/tension/flow 的锚点时间；prompts/highlights/contact/principle 是整段窗口，直接写源片秒。
2. `annotate.py` 把每个标注边界切成**标注窗口**：同屏墙面与 HUD 分别合成 `boulder_NNN.wall.png`、`boulder_NNN.hud.png`，并保留旧 `boulder_NNN.png` 合成图；overlay_plan 同时写 `wall_image`、`hud_image` 与兼容 `image`，箭头端点及 facing 人工证据也落盘。契约只接受真正旧单 `image`，或双层齐全的 `wall_image + hud_image`（可带兼容 `image`）；`image + 仅 wall/hud` 均拒绝。annotate 本身不做视频转码。
3. 需要人物防遮挡时，把分层计划交给 climbing-explain-render 的 `climber_occlusion.py main`；它只烘焙墙面层，输出派生 `main.mp4`、六字段 `media.json`、HUD-only 兼容计划与实测审计。命令和门禁见该技能的 camera-and-occlusion。
4. `build_plan.py` 读 draft/boulder.json（contracts/boulder_draft.schema.json）：sources 指身份记录的 local_copy，或 Guard 派生媒体描述（按 JSON 内容识别，不看扩展名）；chapters.cuts 保留原剪辑；overlay_plan 指原分层计划或 Guard 输出计划；explains 只指 ready 段目录与字幕。派生媒体描述与同目录 occlusion_audit 都会核对实际文件 SHA-256，审计必须通过 climbing-explain-render 的 `occlusion_audit` 完整契约且 passed、完整解码；描述或审计读取失败退出 2。
5. 标注窗口映射成 chapter_plan_v1 的章与叠加图层片段。分层计划只把 `hud_image` 接入可编辑叠加轨，旧单 `image` 项目保持原行为。只有 role=main 切窗，hook/replay 不重复标注；out=null 保留到源尾。无标注的原始章节不拆。
6. explains[].after 是原始章节 id；普通精讲 role=explain 且 meta.style 必须为 boulder。review 的先后顺序由 chapter_plan_v1 与装配审计把关。ready meta.video 的 sha256/duration/width/height/fps 原样内嵌，path 落到该目录 final.mp4；入口核对 meta 契约、final 实际 SHA-256 以及 mode=crux、segment id 匹配的完整 occlusion_audit，缺失或失败均不装配。final/审计读取失败退出 2，哈希、mode、segment 等语义冲突退出 1；`hud_status=measured` 的空 crux HUD 不是完整证据。
7. 当前 chapter_plan_v1 的叠加图层是静态 PNG，不含任意 Position/Rotation/ScaleX 箭头轨；因此主片用标注窗口静态图层，不冒充旧的逐帧原生箭头关键帧。需要那种能力时应另开契约变更，不在入口偷写字段。
8. R/E 白名单仍只约束真实 `segments/<crux_id>/` explainer/boulder：它们必须传 `--reveal`、原片保色，R 限制叠加，E 服务证据与取景。主片双层 Guard 负责墙面/HUD 深度与可编辑性，不扩张或替代 reveal 的接触定义。

## 追踪与防遮挡

- **横屏 4K 转 9:16 追踪**：源片为横屏时，先脱旋按平滑解析轨道（三脚架锁定区 + C² 余弦横移过渡）生成 1080×1920 竖屏母带，验证全片攀岩者左右边距为正，再以 `scale=1` 零关键帧接入剪映；勿对带 `-180°` 旋转的横屏原片单写 `KFTypePositionX`。
- **攀岩者零遮挡（Climber Occlusion Guard）**：annotate 保留墙面与 HUD 两层，箭头文字标签归 HUD。主片经 climbing-explain-render 的公共 `climber_occlusion.py main` 只烘焙墙面层；构造与编码后像素、逐窗 HUD 重叠、实际处理/解码帧数和派生 SHA-256 都写入审计。HUD 保持剪映可编辑，超阈值不交 ready 派生主片。
- **原理条排版**：大字正文写实际原理句（`principle_short`），「核心原理」与书页出处作小字副标，避免主次倒置。

## 排错

- `cue … 不在词级账本`：检查原词、纠错和 dropped；重复短语补 t_hint，别手写表演时间。
- `没有稳定接触`：核对 limb/hold 与 0.1 s 连续 on；词先到手后到用 not_before，别把 unknown 改 on。
- `标签无法避开`：先删重复说明同一点的标签，再缩短重叠窗口；不要删流动图例腾地方。
- `citation 没有书页`：回 climbing-narration 查书源；查不到就写「通用生物力学」，不要编页码。
- `没有身份记录`、`不是 ready`、`style 不是 boulder`：分别回 media-prep、explain-render；入口不重新探测或补造 meta。
- 装配报章节/字幕/角色错误：只改 draft/boulder.json 的原始剪辑，不在 plan.json 上手改生成结果。
