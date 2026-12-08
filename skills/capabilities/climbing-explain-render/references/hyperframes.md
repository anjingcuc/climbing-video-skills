# HyperFrames · 唯一启动器与版本实测

`scripts/hf.py` 是全体系唯一启动器。默认 **0.9.84**；`--version x.y.z` 优先，其次 `HF_VERSION`，check 与 render 必须显式保持同一版本。`HYPERFRAMES_BIN` 或 `--bin` 可给固定二进制，否则优先解析 npx 缓存中完全同版本的 package，再回退 npx 安装。

```bash
python scripts/hf.py --cwd <段目录> -- check
python scripts/hf.py --cwd <段目录> -- render
HF_VERSION=0.8.6 python scripts/hf.py --cwd <段目录> -- check   # POSIX 示例
```

## 浏览器重试

第一次失败日志命中浏览器启动标记时，只重试一次：寻找 `HYPERFRAMES_BROWSER_PATH` / `--browser` / 系统浏览器，并加 software ANGLE（调用者未显式给 --gpu 时）。布局、遮挡、媒体适配等合成错误绝不重试。每次尝试有界，日志在 `hf_last_attempt*.log` 与 `hf_last.log`。

启动器直接共享当前控制台，不加 CREATE_NO_WINDOW；旧经验表明那会让引擎输出和 --help 在 Windows 上无声消失。一次只跑一个 HyperFrames 作业；中断后清理段目录 `.hyperframes/video-state-lock` 再重跑。

快照是 `snapshot --at a,b,c -o <dir>`。没有新快照时不要拿旧图充数；最终应从 final.mp4 抽帧确认箭头/HUD 没有因 draw() 回调异常消失。

## 0.9.84 与 0.8.6 同素材实测

测试方法：同一份 3 s、1080×1920、30 fps 的真实叠加合成，分别指定版本跑 check 与 render；记录 wall time、退出码、日志与 final 可播放性。运行产物只在冒烟目录，不进技能包。

| 版本 | check | render | 耗时 | 结论/错误 |
|---|---|---|---|---|
| 0.9.84 | 待实测 | 待实测 | 待实测 | 默认候选 |
| 0.8.6 | 待实测 | 待实测 | 待实测 | 对照旧 hf_run.py 的钉版 |

最终取值与实测命令在收尾时回填本表；不得以旧笔记中的历史卡顿代替本次对照。

## 合成检查要点

- 相机与 SVG 层需要 data-layout-allow-overflow / data-layout-allow-overlap。
- 视频只按时间播放；慢放/定格已在上游完成，禁止脚本 seek。
- 系统字体声明 @font-face local；GSAP 使用包内 assets/gsap.min.js，避免运行时 CDN 差异。
- clip 的 data-duration 用实测口播与计划帧数；退出动画后硬设 opacity 0。
- GSAP onUpdate 异常可能不进入 page_error，所以 check=0 仍必须抽帧。
