---
name: climbing-pose-analysis
description: 固定机位攀岩视频的姿态与生物力学分析成片：骨架、重心轨迹、接触三态、三点平衡状态机、支撑三角、重心转移事件叠加。触发：姿态分析成片、三点平衡重心转移、抱石技术分析骨架标注。移动机位不适用。
---

# 姿态分析成片 · 固定机位视频 → 9:16 渲染成片

交付形态是**渲染成片**：真实攀爬画面叠加骨架、重心、接触三态、三点平衡、技术动作面板与教练原声字幕。
本入口只写成片规格、准备渲染参数并核验；姿态、转写、接触与渲染引擎一律按技能名调用，不复制或 import 别的技能。

## 前置

- 固定机位单源视频；移动机位跟拍、3D 关节力矩或肌肉力科研分析不适用。
- 项目目录与依赖位置由运行工作区给出。`make_film.py` 用 base Python + jsonschema；ffprobe / ffmpeg 可用 `--ffprobe` / `--ffmpeg` 指定。`prepare` 用 `--contracts-root` 指定**外部契约根**（直接包含 `<生产者>/contracts`），缺省读 `CLIMBING_SKILLS_ROOT`；它只是只读契约目录，不是技能脚本目录，未设置时直接报错，绝不扫描祖先；显式目录由入口内部的 `contract_catalog.py` 读取。`check` 不需要该参数。
- 先读 [references/film-spec.md](references/film-spec.md)：写窗口、面板或消抖参数，以及验收成片时都必须读。

## 步骤

下文 `<项目>` 是一次运行的项目目录，`<工作>` 是 `<项目>/work/pose-analysis/`。所有输入必须是项目内文件。

### S1 源片准备

完成判据：本地副本身份核对通过且后续只引用副本。

1. 调用 **climbing-media-prep**：`run.py copy <源片> --dest <项目>/assets`；网络盘加 `--decode`。
2. 判据：`assets/identity.json` 的记录 `match=true`，后续只用其中的 `local_copy`，不再读源片。

### S2 姿态、技术动作与接触证据

完成判据：主跟踪、biomech、techniques 与接触三态契约齐全且属于同一攀岩者。

1. 调用 **climbing-pose-tracking**，依次跑 `extract → select → biomech → tech`，再跑 `check ledger / subject / biomech`。产物固定为 `pose/pose.jsonl`、`subject.json`、`biomech.json`、`techniques.json`。判据：四份产物与三项 check 均完成。
2. 抽帧确认主跟踪是攀岩者；状态或支撑明显不对时先回该技能校准，不在入口重算。判据：关键时刻主跟踪与攀岩者一致，异常已回生产者校准。
3. 接触三态是渲染契约的必需输入：调用 **climbing-grip-contact** 的 `holds → contacts → check`，得到 `holds/holds.json` 与 `holds/contacts.jsonl`。`unknown` 不得改成 `off`。判据：接触检查退出 0，三态与帧数同 biomech 对齐。

### S3 转写与纠错

完成判据：教练原声、字幕、词账本与术语产物覆盖成片窗口。

1. 调用 **climbing-transcribe**：先 `lexicon.py` 注入 DICT 与项目 fixes，再 `run.py <本地副本> --outdir <项目>/subs …`。落地声误报尾部覆盖时按该技能说明加 `--speech-end`。
2. 判据：`subs/cues.json`、`terms.json`、`transcript.json`、`subtitles.srt` 齐；术语与时间轴抽查通过。
3. 本入口使用教练原声，不调用书源口播。给渲染器的音频取这次转写实际使用的 PCM WAV（例如 `subs/narration_cut.wav`）；它必须覆盖成片窗口，短于源片时不得谎称覆盖了完整源片。判据：WAV 可读取且实测时长覆盖窗口，没有生成 TTS。

### S4 生成成片规格与渲染参数

```bash
python scripts/make_film.py prepare --project <项目> \
  --contracts-root <外部契约根> \
  --identity <项目>/assets/identity.json \
  --biomech <项目>/pose/biomech.json --techniques <项目>/pose/techniques.json \
  --holds <项目>/holds/holds.json --contacts <项目>/holds/contacts.jsonl \
  --cues <项目>/subs/cues.json --terms <项目>/subs/terms.json \
  --audio <项目>/subs/narration_cut.wav --title <线路与主题> [--window-end 秒]
```

- 判据：退出码 0；得到 `<工作>/film.json` 与 `<工作>/render/{beats.json,crux.json,narration_timed.json,narration_preview.wav}`。
- `film.json` 过本入口 `contracts/film_spec.schema.json`；路径全部相对项目。未给 `--window-end` 时取最长攀爬段结束后 1.5 s，并受媒体、原声与末尾字幕 7 s 上限约束。
- `narration_timed.json` 只是当前渲染器的教练原声适配输入：角色仅为时间轴占位，来源是「教练原声」，不生成 TTS、不写书源出处，也不回写 `narration/`。

### S5 分析样式渲染

按名调用 **climbing-explain-render** 的分析样式渲染，在该技能内运行 `scripts/gen_overlay.py`，其余输入用 S2 的产物：

```bash
python scripts/gen_overlay.py --video <本地副本> \
  --biomech <项目>/pose/biomech.json --holds <项目>/holds/holds.json \
  --contacts <项目>/holds/contacts.jsonl --tech <项目>/pose/techniques.json \
  --cues <工作>/render/narration_timed.json --beats <工作>/render/beats.json \
  --crux <工作>/render/crux.json --out-dir <项目>/segments/pose_analysis --render
```

判据：check/render 同版本成功，`final.mp4 + meta.json + beats.json` 齐。不要在入口调用 HyperFrames 或另写模板。

### S6 核验与交付

完成判据：机检报告为 verified，最终抽帧目检通过，交付媒体与核验记录齐全。

1. `python scripts/make_film.py check --project <项目> --spec <工作>/film.json --segment <项目>/segments/pose_analysis`。
2. 判据：退出码 0 并写 `verification.json`；film 自契约、渲染器已验证的 beats/meta 身份、sha256、时长、1080×1920、30 fps、音轨、完整解码、六个面板与源时间单调全过。check 复用渲染段的验证结果，不再定位生产者 schema。
3. 用渲染技能的 `hf.py snapshot` 或从 final.mp4 抽帧，目检骨架贴身、重心轨迹、接触三态、三点平衡状态、支撑三角、事件卡、技术面板与字幕确实出现。抽帧不能只查 data.js。判据：准备、攀爬、转移与结尾帧均有目检结论。
4. 交付 `segments/pose_analysis/final.mp4`；按项目交付约定复制到 `dist/` 时保留同名 meta 与核验报告。判据：交付文件 sha256 与 meta 一致，verification.json 随附。

## 契约

- 本入口只拥有 `film_spec` 与核验报告；输入分别遵循 climbing-media-prep、climbing-pose-tracking、climbing-grip-contact、climbing-transcribe 的生产者契约。
- 渲染交接复用 climbing-explain-render 的 `beats` 与 `segment`；check 只核验其已验证身份和跨字段一致性，不复制 schema。

## 分支

- 默认是固定机位、原速、六面板全开的分析成片；移动机位与跟拍素材不进入本流程。
- 只需讲解段而不要完整分析成片时，按名调用 climbing-explain-render，不走本入口的 S1–S6。

## 核对与排错

- [ ] 六个面板全开；骨架与支撑三角来自 biomech，接触三态来自 contacts，二者不混用。
- [ ] 原声字幕逐条来自 cues，术语高亮来自 terms；没有伪造书页或合成语音。
- [ ] 成片无源时间回退；完整解码通过；最终抽帧确认面板没有被 draw() 异常吞掉。
- 退出码：0 成功；2 输入、路径、契约或参数错误；3 成片核验失败。失败不会新写 ready 的 `verification.json`。
- 姿态、转写、接触、渲染错误各回对应技能排错；本入口不复制它们的阈值表、词典规则或启动器。

测试：`PYTHONDONTWRITEBYTECODE=1 python -B -m unittest discover -s skills/entries/climbing-pose-analysis/tests`。
