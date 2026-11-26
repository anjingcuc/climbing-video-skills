# HyperFrames 启动与渲染排障

## 目录
- [固定入口](#固定入口)
- [0x800700e8](#0x800700e8)
- [预览与验收](#预览与验收)

## 固定入口

本技能统一用 `scripts/hf.py`，固定 **HyperFrames 0.9.84**，不要继续在旧命令里写死 0.8.6。

```powershell
python scripts/hf.py --cwd <project> -- check
python scripts/hf.py --cwd <project> -- snapshot --at 2.5,10.8,28.5 --no-end
python scripts/hf.py --cwd <project> -- render --quality high --gpu
```

`hf.py` 优先使用本机已安装的 Chrome（`HYPERFRAMES_BROWSER_PATH` 或标准安装路径），避免无必要的 headless-shell 下载/残留安装锁；只有找不到已安装浏览器时才让 HyperFrames 自行准备。保留两次启动日志到 `hf_last_attempt1.log`、`hf_last_attempt2.log`，合并到 `hf_last.log`。合成数据/代码错误直接返回，不做重试。若日志持续出现 `Waiting for another hyperframes process to finish installing chrome-headless-shell`，先确认是否误入下载锁；不要等待它无限自恢复。

## 0x800700e8

该 Windows 浏览器启动错误可能是间歇性的。按以下顺序定位，不先删缓存或杀光浏览器：

1. 运行 `npx hyperframes doctor --json`，分别检查 `Chrome/FFmpeg/FFprobe`；可选 TTS/Docker 失败不阻断本地渲染。
2. 直接验证缓存二进制能启动：`chrome-headless-shell.exe --version`，再运行 `--no-sandbox --disable-gpu --dump-dom about:blank`。能输出版本和 DOM 说明不是简单安装损坏。
3. 同一项目用 0.9.84 跑 `check`；确认版本兼容后再渲染。旧 0.8.6 不再作为默认入口。
4. 仅当日志含 `0x800700e8`、NetworkService 或明确浏览器启动失败时，`hf.py` 自动重试一次：优先已安装 Chrome，未显式 `--gpu` 时追加 `--browser-gpu=software`。手工等效配置：

```powershell
$env:HYPERFRAMES_BROWSER_PATH="C:\Program Files\Google\Chrome\Application\chrome.exe"
npx hyperframes@0.9.84 check <project> --browser-gpu=software
```

5. 仍失败则保留两次日志，检查 Windows Application Control/杀毒拦截、内存和 Chrome 进程；需要重新下载时才运行 `npx hyperframes browser ensure --force`。不得用反复清缓存代替诊断。

## 预览与验收

- HyperFrames 0.9.x Studio 默认端口为 `3002`；根页面是 Studio，不一定包含 `window.__ANIM3D`。
- 浏览器契约验证应打开原始合成 frame：`/api/projects/<project-name>/preview`。项目名默认是项目目录名。
- 先 `check` 0 error，再逐 shot 抽帧；渲染后用 ffprobe 验证时长和音轨，并从 MP4 解码抽帧。
- `python -m pytest tests/test_hf_startup.py -q` 覆盖启动重试、合成错误不重试和版本固定。
