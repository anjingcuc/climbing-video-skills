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
