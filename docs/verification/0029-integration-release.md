# #29 集成文档与真实小样本验收

## 范围与基线

- 规格：#25；依赖：#26 / #27 / #28。
- 分支：`ticket/29-integration-release`。
- 基线：`aad35a070c19ec903df2cd8c5e6c90fda2a5a6c2`。开始时工作树干净，`integrate/difficulty-occlusion-readline` 指向同一提交。
- 本轮完成领域文档、渐进式披露、回归与真实 GPU 小样本验收。按本轮指令，不安装、不打包、不关票。

## 文档与集成修正

- `GLOSSARY.md` 分开读线展示事件与接触事实，补充人工开口证据、派生主片和防遮挡实测审计；明确主片可在装配前受控重编码一次，剪映仍零转码链接装配。
- ADR 0004 移除“激光跟随 reveal 事件”和主片尚未接入的旧口径；新增 ADR 0006 记录展示事件、双层 Guard、人工 facing、派生媒体身份与实测审计。
- 难度入口与难点技能的 `SKILL.md` 只保留阶段编排、交接和判据，详细规则留在生产者 references。`difficulty-with-boulder-crux` 操作上下文从 53,398 字节降至 51,190 字节，低于 51,361 字节门禁。
- 真实验收发现 ultralytics 的灰度读取兼容问题后，公共 `main` / `crux` 的编码证据读取统一接受 `(h,w)` 与 `(h,w,1)`，并增加公共 CLI 回归。

## 自动回归

统一使用仓库默认 Python 3.13.11；所有命令均在本工作树根执行，并设置 `PYTHONDONTWRITEBYTECODE=1`。

| 范围 | 命令（省略公共前缀 `python -m unittest discover -s`） | 数量 | 结果 |
|---|---|---:|---|
| climbing-explain-render | `skills/capabilities/climbing-explain-render/tests` | 84 | OK |
| climbing-difficulty-explainer | `skills/entries/climbing-difficulty-explainer/tests` | 9 | OK |
| climbing-boulder-explainer | `skills/entries/climbing-boulder-explainer/tests` | 26 | OK |
| climbing-crux-breakdown | `skills/capabilities/climbing-crux-breakdown/tests` | 11 | OK |
| climbing-narration | `skills/capabilities/climbing-narration/tests` | 95 | OK |
| 仓库工具 | `scripts/tests` | 58 | OK |
| 技能校验 | `python scripts/check_skills.py` | 14 技能 | 0 violation |
| **合计测试** | 上述六个 unittest 套件 | **283** | **全部通过** |

渐进式披露门禁曾以 53,398 / 51,361 字节失败，精简后转绿。难度入口的单主题步骤曾因精简丢失必要关键词而出现 1 项失败，恢复 `t_peak`、核心技术主题、直接力学条件、下一动作、公共 crux Guard 与编码后抽帧判据后，9 项全过；最终字节数仍为 51,190。

## 真实 GPU 小样本

### 环境与输入

- 解释器：`CLIMBING_PYTHON_POSE`，Python 3.11.15；PyTorch 2.6.0+cu124，CUDA 可用。
- GPU：NVIDIA GeForce RTX 3060；ultralytics 8.4.128；OpenCV 5.0.0。
- 权重：`CLIMBING_YOLO_SEG_WEIGHTS`，SHA-256 `4e53a5f5fd3ee2ae3361c62169c6bb3ed4ae251dd0e57606e230955aa52d919c`。
- 只读项目证据：`runs/mellow-green510bc-1215` 的本地副本、transcript、holds/contacts、biomech、空墙帧与 annotations。原始本地副本 SHA-256 复算仍为 `7bcc7a1e31f4a7691d130d2a1f5ccbec42a192588b7a47f1f864bad77f1f75d7`，与身份记录一致。
- 样本窗口：源片 47.759–48.559 s，缩小为 540×960、30 fps、23 帧；样本 SHA-256 `bb5443588c98444da7126397209ea1c24424c7991f72d6fdc8660f4465fd70bf`。所有切片、分层 PNG、重定时计划与派生物只写 `.verification/`。
- 通过原项目字幕与接触证据重新运行 `align_narration.py` 和 `annotate.py`，取得 `wall_image` / `hud_image`，再把一个窗口重定时到样本的 0–0.766667 s。墙面层只有岩点与箭头，HUD 层只有技术卡、原理条和箭头标签。
- 为强制覆盖人物防遮挡路径，在墙面层副本的 1080×1920 画布坐标 `(450,1510)–(550,1610)` 加测试用圆形探针；它仅属于验收样本，不写回原项目。

直接模型探针运行于 `cuda:0`，人物置信度 0.870157778263092、掩码 16,733 像素。公共命令运行期间 `nvidia-smi` 采得最高 58% GPU 利用率、2,700 MiB 显存。

### TDD：真实 ultralytics 灰度读取兼容

首次真实运行完成分割与编码后，在编码证据读取处失败：

```text
ValueError: operands could not be broadcast together with shapes (960,540,1) (960,540)
```

确认 ultralytics 导入后会把 `cv2.imread` 包装为保留灰度单通道维度的函数；原测试替身未模拟这一公开环境行为。先在 `test_main_occlusion.py` 增加公共 `main` 的同样包装用例，得到相同红色失败，再最小化统一四处灰度证据读取；`test_main_occlusion.py` 6 项转绿，完整 explain-render 84 项转绿。

### 编码像素门与显式容差

公共命令：

```bash
"$CLIMBING_PYTHON_POSE" skills/capabilities/climbing-explain-render/scripts/climber_occlusion.py main \
  --video .verification/source_sample.mp4 \
  --overlay-plan .verification/overlay_plan.retimed.json \
  --wall-frame <项目空墙帧> --seg-weights "$CLIMBING_YOLO_SEG_WEIGHTS" \
  --output <输出目录> [--max-wall-on-climber-px 1]
```

默认零容差结果：`passed=false`，构造墙面覆盖 0、HUD 重叠 0、完整解码 23/23 帧，但末帧编码像素超限 1 个；没有发布 `main.mp4`、`media.json` 或 `overlay_plan.json`。

独立定位该像素为末帧 `(x=240,y=798)`，BGR 值如下：

| 图像 | BGR |
|---|---|
| 源帧 | `[121,118,119]` |
| 构造帧 | `[120,118,119]` |
| 编码帧 | `[96,108,113]` |

构造帧与源帧最大通道差仅 1，差异来自编码而非墙面画到人物核心。随后使用公开 CLI 参数显式允许最多 1 个编码差异像素，得到 `passed=true`；默认拒绝结果与容差依据同时保留，没有修改审计值或生成后的计划。

通过产物：派生 SHA-256 `09cf9ad846473caafd804d4c06eca2b80a48c8c4b9b577e34b6e6b1611d06ade`，540×960、30 fps、23 帧完整解码，构造墙面覆盖 0、HUD 重叠 0、编码抽帧最大差异 1。

### 独立复算与 HUD-only 交接

- `media.json` 六字段齐全，实际文件 SHA-256 与审计一致，且不同于样本源片 SHA-256。
- 输出 overlay_plan 通过 `climbing_boulder_overlay_plan_v1` schema；唯一 clip 的兼容 `image` 与 `hud_image` 完全相同，`wall_image` 仍保留墙面探针描述。
- 逐样本重新读取源帧、构造帧、编码帧、人物核心与墙面掩码，独立复算的 `wall_overlay_on_climber_px` 与审计完全一致。
- 为核验 HUD 未烘焙，把编码帧分别与“无 HUD 构造帧”和“构造帧 + HUD”比较。三张样本在无 HUD 区域的平均绝对通道差为 2.35–2.39；若按烘焙 HUD 计算则为 103.28–103.39，输出明确接近无 HUD 构造帧。最终编码图抽帧也未显示技术卡或原理条。

| 帧 | 人物核心像素 | 探针 ∩ 人物核心 | 编码超限像素 |
|---:|---:|---:|---:|
| 0 | 19,095 | 1,437 | 0 |
| 11 | 20,799 | 1,931 | 0 |
| 22 | 20,130 | 1,856 | 1 |

## 覆盖边界与后续

- 本次是 23 帧真实人物小样本，编码像素审计覆盖首 / 中 / 尾 3 个抽帧；完整解码覆盖 23 帧。没有重渲染原项目 174 秒全片，也不声称完成全片逐像素验收。
- 另一处 80.882 s 样本未被该权重检出人物，已排除，不作为通过证据；本验收不证明所有攀爬姿态都能被分割。
- 本样本使用普通 force 与测试墙面探针；人工 facing 的证据规则由 ADR、生产者 references 与既有契约测试覆盖，本次未新增真实 facing 标注。
- strict 安装零漂移检查、14 技能打包、关票与发布按本轮指令留待后续。

## 最终真实验收（2026-12-16）

### 基线、隔离与命令约定

- 分支 `ticket/29-final-verification`，起点 `ee2c9146f4e941ec529aa6afa3d61ca0ca12bc86`；开始时该提交同时是 `integrate/difficulty-occlusion-readline` 的末端，工作树干净。
- 只读项目仍是 `<工作区>/runs/mellow-green510bc-1215`，本节简称 `<项目>`；`<工作区>` 指运行工作区根。所有切片、改写夹具、审计、日志和证据帧均在本 worktree 的 `.verification/`，没有写回原项目。原源片、所用 crux 的 final/meta/audit、reveal 与 annotations 的基线哈希复算保持一致。
- CUDA 命令使用 `"$CLIMBING_PYTHON_POSE"` 与 `"$CLIMBING_YOLO_SEG_WEIGHTS"`；读线使用仓库默认 Python 3.13.11（OpenCV 5.0.0、jsonschema 4.26.0）。pose 环境没有 jsonschema，因此不能作为读线解释器。
- 上一节的“未新增真实 facing”仅指上一轮；本节补齐该缺口。没有安装、打包或关票，也没有改 HyperFrames / caption-motion。

### 真实 crux Guard：严格通过与故意失败

从 `segments/crux_halfmoon_grip` 的 0–0.8 s 各取 `final.mp4` / `retimed.mp4` 前 24 帧，CRF 0、无音轨，保留真实 `crop_source_px`、静态机位和 `card:hook`。切片只用于小样本 Guard 验收，辅助 meta/data 的时长与 HUD 窗口同步到 0–0.8 s。制备形式：

```bash
ffmpeg -ss 0 -i <项目>/segments/crux_halfmoon_grip/final.mp4 \
  -map 0:v:0 -frames:v 24 -an -c:v libx264 -crf 0 -preset fast \
  -pix_fmt yuv420p -movflags +faststart .verification/crux/candidate_0000/final.mp4
# retimed.mp4 同样取 24 帧；index/meta.draft 来自原段，输出目录彼此隔离。
```

通过与失败均执行同一公共命令，只替换 `--segment`：

```bash
"$CLIMBING_PYTHON_POSE" \
  skills/capabilities/climbing-explain-render/scripts/climber_occlusion.py crux \
  --segment .verification/crux/candidate_0000 \
  --wall-frame <项目>/work/wall/wall_000_0.500s.png \
  --seg-weights "$CLIMBING_YOLO_SEG_WEIGHTS"
```

| 判据 | 通过样本 `candidate_0000` | 故意失败样本 `fail` |
|---|---|---|
| 唯一夹具差异 | 真实 `card:hook` 窗口 | 验收副本把该 HUD 审计矩形改为全画面 |
| 退出码 / `passed` | 0 / true | 3 / false |
| 构造墙面最大覆盖 | 0 px | 0 px |
| 编码抽帧最大覆盖 | 0 px | 0 px |
| HUD 窗口 | `card:hook` 0–0.8 s，0 帧重叠，max 0 px | 24/24 帧重叠，累计 4,946,727 px，max 212,301 px |
| 完整解码 | 24/24，1080×1920，30 fps | 24/24，1080×1920，30 fps |
| 交付发布 | final 更新为 SHA-256 `87df6b5e…facb`，audit 与 meta 哈希均匹配 | 原 final SHA-256 `a30a58b0…3b05`、meta SHA-256 `2847d90a…64d2`、retimed SHA-256 `9072931f…c3bb` 均不变；无 `_tmp_final_occ.mp4` |

独立重新读取通过样本的编码帧、源帧和两张 mask，三个抽帧的测量均与审计一致：

| 帧 | 人物核心像素 | 墙面 mask 像素 | 独立复算超限像素 |
|---:|---:|---:|---:|
| 0 | 203,105 | 41,723 | 0 |
| 12 | 194,272 | 138,903 | 0 |
| 23 | 196,133 | 169,600 | 0 |

证据在 `.verification/crux/candidate_0000/{occlusion_audit.json,independent_verification.json,occlusion_snapshots/}`；失败保留检查在 `.verification/crux/fail/preservation_check.json`。另一个 4.0 s、CRF 16 切片出现构造 2 px / 编码 3 px 差异并被拒绝，未计入通过证据；本验收不声称任意压缩参数或任意窗口都为零。

### 真实 facing：人工 `#91` 开口与右手证据

人工查看 `.verification/facing/frame_3510_t117.000_crop.png`：源片帧 3510（117.000 s）右手开放手型铺在 `#91` 半月大包上方，左手仍稳在 `#231`。据此手写 `angle=90`（源图坐标向下）、`mode=push`、`limb=rh`、`evidence_frame=3510`；角度不是从 GRIP 轮廓或姿态自动推断。接触账本证明该帧 `rh/on/#91`，且 116.9、116.933、116.967、117.000 s 连续稳定，116.8–117.6 s 标注窗内没有离点。

```bash
python skills/entries/climbing-boulder-explainer/scripts/annotate.py \
  .verification/facing/annotations.facing.json \
  --holds <项目>/holds/holds.json --biomech <项目>/pose/biomech.json \
  --contacts <项目>/holds/contacts.jsonl \
  --output .verification/facing/overlay_plan.json \
  --assets-dir .verification/facing/assets \
  --tokens skills/capabilities/climbing-explain-render/assets/tokens.json \
  --font "$CLIMBING_BOLD_FONT"
```

真实 annotate 退出 0，产生两个 0.4 s clip、无 warning。独立几何复算：

- `outline_source=pixels`，未偏移轮廓起点 `(588.995,329.397)`，输出 `p0` 完全相同；`p1=(588.995,499.397)`。
- 向量为 `(0,170)`，反算角度 90°；标签为“开放手型下压 · 右手”，保留 `mode=push`、`limb=rh`、帧 3510。
- 原始线已经满足零遮挡，所以净空偏移为 `(0,0)`；两个窗口中点 117.0 / 117.4 s 的 25 个线上采样点均为 0 个人物矩形命中。

另把验收专用的 biomech 副本在真实窗口的 25 帧上扩大人物矩形，保持真实 contacts 和 facing 声明不变，再运行同一 annotate（`--biomech .verification/facing/biomech.blocked.json`）。退出 0、`clips=[]`，warning 明确收起该 facing；没有改画较低遮挡候选。这个失败分支是人为阻塞夹具，不冒充真实帧中天然无净空。证据与结果在 `.verification/facing/{geometry_audit.json,verification.json,frame_3510_facing_composite_crop.png}` 及 `blocked/overlay_plan.json`。

### 读线公共 CLI：真实逆序、部分激光与零 events

为同时容纳展示时刻与正式接触时刻，`.verification/readline/*/reveal.prefix.json` 只投影正式 reveal 的事件前缀：激光样本前 11 条，零事件样本前 2 条。事件对象、`order` 和接触时刻逐字段等于原 reveal；原 reveal SHA-256 始终为 `f949559a…36ab4`。展示事件沿用项目已有 `work/readline_event_provenance.json` 人工清单，不新增通用激光检测器；本轮没有重新完成全套激光点视觉复核。

逆序 / 部分激光命令（默认 1080×1920）：

```bash
python skills/capabilities/climbing-explain-render/scripts/readline.py \
  --holds <项目>/holds/holds.json \
  --reveal .verification/readline/laser_1080/reveal.prefix.json \
  --events .verification/readline/laser_1080/events.inverse.partial.json \
  --media <项目>/work/source.media.json \
  --out .verification/readline/laser_1080/final.mp4 --start 10.0 --end 80.0
```

结果退出 0，2103/2103 帧完整解码，fps 30.035002609843716、时长 70.018305885 s。必须覆盖最后一个接触时刻 79.767 s，所以该真实逆序样本不能任意缩短：

- 展示顺序为 `#85 / contact_order=11 / display_t=10.2` → `#71 / contact_order=10 / display_t=10.9`；正式接触事实仍是 `#71@75.267` → `#85@79.767`。
- `mode=laser`，`render_event_count=2`；其余 9 点均只写 `no_laser_event`（orders 1–9），没有补造事件或时刻，`fallback_reason=null`。
- 激光在首事件前 0.25 s 出现，末事件后 0.651 s 已消失。独立重建无高亮基线并排除当前激光盘，测得：

| 岩点 | 前一帧（dt<0）mean / p95 | 展示后一帧 mean / p95 |
|---|---|---|
| #85，frames 6→7 | 5.4525 / 11 | 10.4487 / 38 |
| #71，frames 27→28 | 5.8125 / 12 | 9.0553 / 33.8 |

对照缺漏 `#3` 同期均值仅 3.2722–3.5678、p95 6–7，没有补画高亮。证据图为 `.verification/readline/laser_1080/display_t_evidence_sheet.png`。

- 编码像素门通过：首帧与 frame 28 共 556 个旁线测量，最大平均 HSV 饱和度 22.167（阈值 36）；22 个 reveal 测量，最大中位逐通道误差 3.0（阈值 28）。
- 同一窗口降到 540×960 时曾在 frame 28 以旁线 `#97` 饱和度 80.967、`#71` 保色误差 38 失败，CLI 退出 2 且不发布产物。最终通过证据采用默认 1080×1920；不声称降分辨率也具有相同像素余量。

零 events 命令：

```bash
python skills/capabilities/climbing-explain-render/scripts/readline.py \
  --holds <项目>/holds/holds.json \
  --reveal .verification/readline/zero/reveal.prefix.json \
  --events .verification/readline/zero/events.empty.json \
  --media <项目>/work/source.media.json \
  --out .verification/readline/zero/final.mp4 --start 39.8 --end 43.3 --width 540
```

结果退出 0，106/106 帧，时长 3.529215608 s；`mode=numbered`、`fallback_reason=no_usable_laser_events`、`missing_events=[]`。两条高亮槽的 `display_t` 分别取真实接触时刻 39.933 / 43.167，`source=contact_order`，编号仍为 1 / 2。旁线 574 个测量最大饱和度 26.0，reveal 4 个测量最大通道误差 4.0；审计通过。对全部 106 帧的两个事件中心 5×5 区域另查亮绿激光签名（G>220 且 G-max(R,B)>30），`#3/#230` 都为 0 px，最大 G 分别只有 118 / 148。该附加检查覆盖两个中心区域，不夸大为全画面逐像素证明。证据在 `.verification/readline/zero/{independent_verification.json,evidence_sheet.png}`。

### 本轮实现缺陷与 TDD

真实源片的非整数 fps 首次运行均失败：激光窗实际 2102 帧而渲染请求 2103，零事件窗实际 105 帧而请求 106，CLI 拒绝发布。定位为 `readline.py` 的渲染循环按 `ceil` 生成帧，但 ffmpeg 用 `-t <秒>` 截断时少一帧。

先在公共 `test_readline.py` 增加 30.03500260931554 fps、0.1–1.4 s 的 CLI 回归；修复前 14 项中该项红色（39/40 帧），日志为 `.verification/readline/regression_before.txt`。随后仅把 `-t` 改成显式 `-frames:v <渲染循环帧数>`，不改时间轴或审计阈值；同一 14 项转绿，explain-render 全量 88 项转绿。修复后的上述两个真实窗口分别得到 2103 和 106 帧。

最终回归（均设 `PYTHONDONTWRITEBYTECODE=1`）：

| 范围 | 数量 | 结果 |
|---|---:|---|
| climbing-explain-render | 88 | OK |
| climbing-difficulty-explainer | 11 | OK |
| climbing-boulder-explainer | 32 | OK |
| climbing-crux-breakdown | 11 | OK |
| climbing-narration | 95 | OK |
| 仓库工具 `scripts/tests` | 58 | OK |
| **合计** | **295** | **全部通过** |
| `python scripts/check_skills.py` | 14 技能 | 0 violation |

### 最终覆盖边界

- crux 只覆盖真实段 24 帧与首/中/尾 3 个编码抽帧；facing 覆盖两个真实 0.4 s 窗口和一个人为阻塞反例；读线使用正式 reveal 的前缀投影，不是全部 22 点的整条线路重渲染。
- 激光证据来自项目已有人工 provenance；本轮验证明公共 CLI 的编号、展示时序、缺漏回退和编码像素行为，不声称重新识别或复核了所有原始激光点。
- 540×960 激光失败和 4.0 s crux 切片失败均保留为边界证据，没有用提高阈值、改审计值或修改生成后计划换取通过。
- 未执行全片难点重渲染、完整草稿 GUI 拖查、strict 安装检查、打包或发布；这些不在本轮指令范围内。

## 最终 code-review 修复（2026-12-16）

### 六项红绿证据

| 审查项 | 红色证据 | 绿色证据 |
|---|---|---|
| 读线音轨终点 | `test_noninteger_fps_preserves_frames_and_limits_audio_to_frame_window` 记录公共 FFmpeg 命令缺少显式 `-t`。本机 7.1 / 9.0 在该样例上原本已随视频停止，未把它们伪称为音轨延尾复现。 | 同一公共 CLI 用 4.0 s 源音轨和非整数 fps 实测：40/40 帧，音频与容器均落在 `40/fps` 的 0.04 s 容差内；命令保留 `-frames:v=40` 且新增 `-t=40/fps`，两版 FFmpeg 均通过。 |
| overlay 分层 | `overlay_plan.invalid.json` 的 `image + 仅 wall` 未触发 `ValidationError`，装配也接受缺层计划。 | 合规/反例契约及两种缺层装配反例通过；双层含/不含兼容 image、真正旧单层与 Guard `image=hud_image` 的 5 项联合回归通过。 |
| final 读取退出码 | 缺 `final.mp4` 的公共 build_plan 返回 1，期望 2。 | 缺文件返回 2、无 traceback；SHA-256 冲突仍返回 1；既有缺失/损坏审计读取回归通过。 |
| 动态 HUD 几何 | 技术卡与原理条静止底边 590、人物从 600 开始时，旧 CLI 两子例都返回 0，静止矩形没有重叠。 | 技术卡并集底边 604、原理条 606；只在动画偏移区重叠时均返回 3 且实测重叠非零。支撑/速度药丸与箭头 home/moves 既有覆盖通过。 |
| crux 空 HUD | `passed=true + hud_status=measured + hud_windows=[]` 同时通过 schema 和抱石入口。 | schema 与入口均拒绝；crux 缺数据仍为 `unknown + passed=false`；main 真空 `clips=[]` 仍通过且允许空 HUD。5 项联合回归通过。 |
| 验收文档路径 | 最终验收新增节含项目、解释器、权重与字体绝对路径。 | 改用 `<工作区>`、`<项目>`、`CLIMBING_PYTHON_POSE`、`CLIMBING_YOLO_SEG_WEIGHTS`、`CLIMBING_BOLD_FONT`；路径扫描零命中，原命令、哈希、帧数与测量数值保留。 |

### annotate 主片 R 边界复核

- 从主片分层变更前到本基线的 annotate 差异只涉及墙面/HUD 分层、人工 facing 证据与净空偏移，没有新增遍历全部 holds 自动出图的路径。当前 `draw_highlight` 只迭代 annotations 显式选择的 `spec["holds"]`，holds 总表只用于按 id 查几何。
- 既有 SKILL 明确主片静态 PNG 不必 reveal，可选 crux 必须传当前线路 reveal；ADR 0004 的 R/E 分工不变。抱石 39 项（含 annotate 公共 CLI）通过，没有证据表明新 diff 引入旁线自动出图回归。
- 本轮未修改 annotate 的主片静态路径，未新增强制 reveal，也未增加 Guard 旁路；主片与 crux 的 R 边界按既有契约保持。

### 最终自动回归

所有命令均在 worktree 根执行并设置 `PYTHONDONTWRITEBYTECODE=1`；读线音频用例可通过 `READLINE_TEST_FFMPEG=<FFmpeg 7.1>` 选择引擎。

| 范围 | 数量 | 结果 |
|---|---:|---|
| climbing-explain-render | 95 | OK |
| climbing-boulder-explainer | 39 | OK |
| climbing-difficulty-explainer | 16 | OK |
| climbing-crux-breakdown | 11 | OK |
| climbing-narration | 95 | OK |
| 仓库工具 `scripts/tests` | 58 | OK |
| **合计** | **314** | **全部通过** |
| `python scripts/check_skills.py` | 14 技能 | 0 violation |

SKILL 精简后 `difficulty-with-boulder-crux` 操作上下文为 51,352 字节，低于 51,361 字节门禁。完整草稿 GUI、strict 安装检查、14 技能打包与关票仍留待主代理后续执行，本轮未执行。

## 读线媒体时长对齐（2026-12-16）

### 真实小样本差异

`<项目>` 的 106 帧读线样本中，readline 曾写出 `final.meta.json` 的 `media.duration=3.52921560810051`；media-prep 对同一 `final.mp4` 的 probe 返回 `duration=3.529216`，其余 path/sha/width/height/fps 全同。ffprobe 实测 `stream.duration=format.duration=3.529216`、`nb_frames=106`、`fps=978210/32569`。难度入口逐字段严格比较，因此退出 2 并拒绝装配。

原因是 readline 把 `actual_frames/actual_fps` 同时用于帧窗 `duration_s` 和媒体描述 `media.duration`。media-prep 契约明确 `format.duration` 优先、视频流时长回退，不存在需要放宽容差的舍入差异。

### TDD 与修复证据

- 红：非整数 fps + 4 秒音轨的公共 readline CLI 样例得到 `media.duration=1.3317795904777758`，同一文件 `format.duration=1.332`；新增断言失败。另两个公共用例分别因缺少 `--ffprobe` 参数而红，覆盖 format 优先、stream 回退及失败不发布。
- 绿：readline 复用本技能 `probe_video_meta` 读取临时编码 MP4，helper 改为 format 优先；输出 path 改为正式 final 路径。40 帧样例中 `media.duration` 与真实 ffprobe format 完全相同，`duration_s` 仍严格等于 `frames/fps`，解码 40/40 帧且音轨终点门禁保持通过。
- 同一公共测试再调用真实 media-prep `probe`，`meta.media` 与其六字段逐值相等。format/stream 两个人工 ffprobe 边界用例通过；ffprobe 不存在时退出 2、无 traceback，final/meta/audit 均不发布。main/crux 的实际编码身份回归也通过。

本轮自动回归（均设 `PYTHONDONTWRITEBYTECODE=1`）：explain-render 97、boulder 39、difficulty 16、crux 11、narration 95、scripts 58，合计 316 项全部通过；`python scripts/check_skills.py` 检查 14 技能为 0 violation。

## 源尾标注的时间线展开（2026-12-16）

`<项目>` 的主片为 23 帧 / 30 fps，media-prep 与 Guard 的 `media.duration=0.766667`；唯一 overlay clip 为 `t0=0`、`t1=0.7666666666666667`，难度清单 main 段为 `in=0`、`out=null`。旧展开把 clip 尾点与额外 None 尾段同时保留，生成 `main_sample_segment_02`，因容器精度造成的微短尾超出媒体时长而拒绝装配。

- 红：公共 difficulty build_plan CLI 使用上述原值返回 1，错误为“时间线段 `main_sample_segment_02` 的入出点超出媒体时长”。
- 绿：展开时以当前源媒体 duration 作为计算尾端，短尾参与既有 0.4 s 合并，完成合并后才把末段映射为 `out=null`。同一公共用例只生成一个 main 段，`in=0`、`out=null`，且装配选取的图像严格等于 `hud_image`。
- 未贴源尾的正常多窗切分、短窗合并、非 main 段和无 overlay 行为由既有公共测试继续覆盖。没有修改验收清单、显式补 out、删除 overlay 或编辑生成后的 plan。
- 失败 crux 审计的公共入口期望已明确为返回 2，并保留“Guard 防遮挡实测审计未通过”错误文本；该行为属于既有 `UpstreamError` 分类。

本轮自动回归（均设 `PYTHONDONTWRITEBYTECODE=1`）：difficulty 17、boulder 39、explain-render 97、crux 11、narration 95、scripts 58，合计 317 项全部通过；`python scripts/check_skills.py` 检查 14 技能为 0 violation。

## 集成发布验收（2026-12-16）

功能合并终点为 `d4fb1dbaebaf93937d04ae5386898a2bc434c086`。真实小样本、章节计划与暂存草稿的证据位于 `<工作区>/runs/skill-refactor-1207/work/final-gates/`。

### 真实媒体与失败路径

- 主片 Guard：23/23 帧完整解码，构造墙面与 HUD 重叠均为 0；编码抽帧末帧 1 px 差异，使用显式 `--max-wall-on-climber-px 1` 判据通过，不表述为默认零容差通过。
- crux Guard：真实 24 帧样本的支撑药丸、速度药丸、动态技术卡均完成逐窗测量，构造/编码墙面与 HUD 重叠均为 0，24/24 帧完整解码。
- 故意把技术卡审计矩形改为全画面后，19 帧发生人物重叠，最大 208,895 px；公共 crux 命令返回 3，原 final 与前置 meta 字节不变，不发布 ready 段。难度入口读取同一失败审计返回 2，未生成 plan。
- 零激光读线重新渲染 106/106 帧，`mode=numbered`；`media.duration=3.529216` 与 media-prep 六字段完全一致，`duration_s=3.52921560810051` 继续等于 `frames/fps`。
- 双层 overlay 去掉兼容 `image` 后仍能装配，只引用 `hud_image`；主片仅一个段且保留 `out=null`，读线首章的角色与标题分别为 `numbered_readline` / “编号读线”。
- 通过样本继续完成 audit plan → build → audit staging：3 章、3 个时间线段、总时长 5.1 s，HUD 使用可编辑叠加轨，进度条使用原生 PositionX / ScaleX 关键帧；未安装到剪映草稿库。

### 最终回归与发布

| 范围 | 数量 | 结果 |
|---|---:|---|
| climbing-explain-render | 106 | OK |
| climbing-boulder-explainer | 39 | OK |
| climbing-difficulty-explainer | 17 | OK |
| climbing-crux-breakdown | 11 | OK |
| climbing-narration | 95 | OK |
| 仓库工具 `scripts/tests` | 58 | OK |
| **合计** | **326** | **全部通过** |

`python scripts/check_skills.py` 为 14 技能 0 violation。全量安装后 `python scripts/install.py --check --strict` 为 14/14 零漂移、0 extra；工作区根生成 14 个 `.skill`，包内包含新审计契约、双层 overlay 契约与渲染/装配脚本，不含 tests 或缓存。

覆盖边界保持：本次真实 GPU 复验使用 23 帧主片、24 帧难点段与 106 帧读线，编码像素按声明抽帧集合测量；没有重渲染 174 秒原项目全片，也没有进行完整草稿的剪映 GUI 拖查。
