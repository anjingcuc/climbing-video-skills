# HyperFrames · 共享启动器、版本与渲染节点

`scripts/hf.py` 是共享启动器，`scripts/hf_node.py` 是远程节点执行器，默认 **0.10.45**；`--version x.y.z` 优先，其次 `HF_VERSION`。check 与 render 必须保持同一版本。`HYPERFRAMES_BIN` 或 `--bin` 可给本地固定二进制，否则优先解析 npx 缓存中完全同版本的 package，再回退 npx 安装；本地 Node 可用 `--node-bin` 指定。

```bash
python scripts/hf.py --cwd <段目录> -- check
python scripts/hf.py --cwd <段目录> -- render
HF_VERSION=0.10.45 python scripts/hf.py --cwd <段目录> -- check   # POSIX 示例
```

攀岩体系独立锁定 HF，不依赖全局 HF 升级。升级窗口用目标版本执行 `npx hyperframes@0.10.45 browser ensure`，本地首次启动让 CLI 管理配套浏览器；不要用旧浏览器路径覆盖快速捕获路径。Windows 本地启动默认 `PRODUCER_WINDOWS_BEGINFRAME=true`，可用同名环境变量显式覆盖；远程 Linux 不需要该开关。升级后必须重跑 check、真实 render、ffprobe 与成片抽帧，并确认摘要为 `beginframe capture`。

## 本地环境文件

节点连接信息与运行时路径只放本地文件，不进 SKILL 或仓库。加载优先级：进程环境 > `CLIMBING_HF_ENV` 指定文件 > `$CLIMBING_WORKSPACE/hf-render.env` > `$CLIMBING_WORKSPACE/.env`。未设置工作区变量时，从 `--cwd` 向上发现含 `hf-render.env` 的工作区。文件采用无变量展开的 `KEY=VALUE`；`--env-file` 可显式指定。

```dotenv
HF_VERSION=0.10.45
CLIMBING_HF_NODE=gpu-a
CLIMBING_HF_GPU_A_SSH=<SSH 别名>
CLIMBING_HF_GPU_A_BROWSER=<远端 Chrome 绝对路径>
CLIMBING_HF_GPU_A_NPX=<远端 npx 绝对路径>
CLIMBING_HF_GPU_A_PATH=<远端 Node bin 目录>
CLIMBING_HF_GPU_A_HOME=<可选隔离 HOME>
CLIMBING_HF_GPU_A_ROOT=~/.climbing-hf
CLIMBING_HF_GPU_A_GPU=gpu
CLIMBING_HF_GPU_A_LANES=2
CLIMBING_HF_GPU_A_MAX_LOAD1=8
CLIMBING_HF_GPU_A_MAX_GPU=50
```

逻辑节点名转为大写、非字母数字转为下划线后构成变量前缀。`CLIMBING_HF_NODE=local` 是默认值。远程必须配置 `SSH` 与 `BROWSER`；`GPU` 为 `gpu` 或 `none`，`LANES` 为 1–32，负载阈值可留空。SSH 别名需支持免交互登录，远端需有 Node ≥22.19、npm/npx、ffmpeg、tar、flock、setsid 与已安装 Chrome。

## 节点路由与并发

只有 `render` 路由到 `CLIMBING_HF_NODE`；`check`、`snapshot` 与人工审看留在本机。项目首次 render 写 `work/hf-render-context.json`，记录逻辑节点与 HF 版本；后续所有段必须一致，换节点或版本须另建项目目录。旧项目已有 ready 段但无节点记录时，只在本地且所有旧段与本次版本一致才允许续跑。

远程协议：tar-over-SSH 上传当前合成（排除缓存、旧渲染与审看产物）→ `setsid` 脱离会话启动 → `flock` 获取车道 → 负载守卫 → `nice -n 10` 渲染 → 拉回单个输出并清理作业目录。每车道使用持久独立 `HYPERFRAMES_CACHE_DIR`，同时设 `HYPERFRAMES_RENDER_LOCK=off`、`umask 022`。多个段可由多个进程并发提交；每节点并发上限由 `LANES` 决定，本地渲染仍一次一个。

未传 `-o` 时，远程 MP4 拉回 `<段目录>/renders/remote-<作业id>.mp4`；显式 `-o` 保留调用方输出位置。远程默认格式为 MP4，其它格式必须显式传 `-o`。`hf_last_attempt1.log` 与 `hf_last.log` 保存远端摘要和错误，节点密钥或别名不写入项目节点记录。

## 浏览器重试与审看

本地第一次失败日志命中浏览器启动标记时，只重试一次：寻找 `HYPERFRAMES_BROWSER_PATH` / `--browser` / 系统浏览器，并加 software ANGLE（调用者未显式给 --gpu 时）。布局、遮挡、媒体适配等合成错误不重试。每次尝试有界，日志在 `hf_last_attempt*.log` 与 `hf_last.log`。

快照是 `snapshot --at a,b,c -o <dir>`。没有新快照时不要用旧图充数；最终应从 final.mp4 抽帧确认箭头/HUD 没有因 draw() 回调异常消失。

## 历史实测与当前升级门禁

2026-12-08 的同一份 3 s、1080×1920、30 fps 真实叠加对照中，0.9.84 的 check+render 为 34.337 s，0.8.6 为 42.132 s；两者 H.264/AAC、时长与完整解码均通过。这是历史选型记录，不代表当前版本性能。

0.10.45 升级与多节点改造必须另留同素材 check/render、ffprobe、抽帧和远程摘要证据；跨平台渲染不作逐像素比较，同项目只比较同节点同版本产物。

2026-12-15 冒烟结果：10 s 最小合成在本机默认硬件 BeginFrame 下 render 9.8 s；GPU 远程节点 render 5.0 s、含传输 13.1 s；CPU 远程节点 render 10.5 s、含传输 34.9 s。3 s 真实攀岩叠加在 GPU 节点 render 9.3 s、含传输 18.9 s，`finalize_segment` 已产出 1080×1920、30 fps、90 帧的 ready `final.mp4 + meta.json`。本地旧安装器若长期停在下载阶段，可使用代理获取同一官方 Chrome 构建，再用 `browser ensure` 确认缓存可用。

## 合成检查要点

- 相机与 SVG 层需要 data-layout-allow-overflow / data-layout-allow-overlap。
- 视频只按时间播放；慢放/定格已在上游完成，禁止脚本 seek。
- 系统字体声明 @font-face local；GSAP 使用包内 assets/gsap.min.js，避免运行时 CDN 差异。
- clip 的 data-duration 用实测口播与计划帧数；退出动画后硬设 opacity 0。
- GSAP onUpdate 异常可能不进入 page_error，所以 check=0 仍必须抽帧。
