# 管线坑册（2026-11 mellow V2 合集实测）

## 转写

- funasr（文本+标点）+ whisper（时间轴）双引擎；repo 的 warp 步在部分文件把时间拉伸越界（实测 +8~+20s）→ **每次都跑 realign.py**（difflib 字符流对齐到 whisper，时间有界）。完成判据：`words 末词 end ≤ 视频时长+2s`。
- torch≥2.6 + pyannote VAD：`TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD=1`（transcribe_all.py 已内置）。
- DICT.md 热词显著改善攀岩术语；每批线路先更新「口播高频术语」与 initial-prompt 段。

## 颜色与画面判定

- **颜色以口播为准**（攀爬者自己报色）；GLM-4V 全帧判色只做交叉——小图/灯光下紫蓝、橘红常混。口播没报色的视频才以视觉判定，并标注待用户确认。
- 视觉模型对"动作剧烈程度/评分类"问题输出无区分度（全 8 分）；要问**二元可判**问题（在墙上/地面、腾空/未腾空、有/无某元素）。

## PIL 素材

- **ImageDraw 的 RGBA 填充是像素替换不是混合**：透明画布上存 alpha=想要的半透明（正确）；**不透明底上转 RGB 会丢 alpha 变实色块吞掉同色文字**（标题卡实测）→ 不透明底一律预混合实色 `blend(fg, alpha, bg)`。
- 字体：msyhbd.ttc（粗）/ msyhl.ttc（细）；颜色分量必须 int。

## 剪辑规则

- **零黑场**：相邻段 at 差 ≤1 帧（30fps）；唯一保留槽位=钩子后的标题卡。
- 剪除项=静默≥3s 的下降/走动、TOP 后无解说下攀、尾聊；保留项=解说覆盖的攀爬全程（含安静的第二遍）。
- 切点选语音 run 边界；字幕边界 bleed ≤0.4s 可接受。
- 同轨片段**禁止重叠**（cum 累积层实测 bug：剪映解析重叠后保留旧素材，视觉=上一章重置透明）。cum_N 只在路线 N 窗口内显示，边界硬切。

## 环境事实

- 转写环境：`C:\Users\anjing\Miniconda3\envs\climb\python.exe`（torch cu124+funasr+whisperx，RTX 3060 12GB）。
- 转写脚本：`D:\workspace\climbing-videos\climbing-pose-analysis-repo\scripts\{transcribe,caption_fix}.py`。
- 视觉 QA：`~/.dsh/.env` 的 BIGMODEL_API_KEY → GLM-4V（flash 免费 / plus 终审）。
- 剪映草稿库路径见 jianying-draft-notes.md。

## 草稿所有权（实测）

- 剪映一旦打开草稿会接管整个目录：draft_content.json 重写为自有富格式（体积膨胀数倍）、出现 draft_content.json.bak / subdraft/ / Timelines/ / template-*.tmp。此后**该草稿归用户所有，禁止覆盖重装**——要更新就用新草稿名安装（install_draft.py 会检测并拒绝）。
- 冒烟教训：技能 scripts/ 目录内的文件名不能与标准库同名（struct.py 遮蔽 struct 导致 PIL 崩）——已改名 probe_struct.py，新增脚本注意。
