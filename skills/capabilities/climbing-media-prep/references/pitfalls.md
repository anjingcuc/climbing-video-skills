# 坑 · 映射盘坏读与 ffprobe

都是实测踩过的：2026-11-28 与 2026-12-07，Windows、Synology 映射盘、gyan full build 的 ffprobe。
下面的秒数来自一台 16 线程的 i7-10700，对一段 90 s、468 MB 的 4K HEVC 竖屏片。

## 映射盘：顺序读也会坏

- **现象**：源片在 Synology 映射盘上，不只是随机读坏——**顺序读也会坏**。YOLO 读到约 20 s 处报 `Invalid NAL unit size`，90 s 的片只跑出 619 帧。
- **不是文件的错**：同一份字节复制到本地后整段解码无报错。坏的是「经由映射盘的那次读取」。
- **做法**：长任务一律先做字节级副本进项目 `assets/`（`copy`，Windows 上 `robocopy /J` 无缓冲复制），核对 sha256，再对**本地副本**探测；分析、渲染、草稿只引 `local_copy`。
- **sha256 一致只证明**副本等于这次从源盘读到的字节。坏读若是确定性的（每次都读到同样的坏字节），两枚哈希会一致地错，所以 `copy` 复制后还会探测副本，分两档：
  - **默认（只数视频包，约 1.3 s）**：读遍全文件，对索引声明数包、看 ffprobe 的 stderr。截断的文件在这一档就被拦下。
  - **`--decode`（整段解码，约 50 s）**：解码器报任何错都算失败。**源片在映射盘上时用这一档**（`copy --decode` 或对副本 `probe --decode`）。
- **默认那一档看不出包里的坏字节**，实测：把那份 4K HEVC 片中间 64 KB 置零，文件大小、索引、包数全都对得上，默认探测照样通过；`--decode` 立刻报 `CABAC_MAX_BIN`、`cu_qp_delta … outside the valid range`。H.264 的坏字节有时在数包时就会报 `Invalid NAL unit size`，但不能指望它。
- **失败别硬来**：`copy` 非零退出后 `assets/` 里没有这次留下的副本，也没有新写的 `identity.json`。回源片重来（必要时换网络路径、换机器），不要把坏副本改名硬用。

## ffprobe

- **组合选项的坑**：`ffprobe --show_format --show_streams`（双横线）在本机直接 `exit 1` 且没有任何输出（`Failed to set value '--show_streams' for option '-show_format'`）。旧的共享草稿脚本这么写又不查返回码，时长就成了 0。**一律用 `-show_entries` 加 `-of json`，并检查返回码。**
- **退出码 0 不代表文件完好**：
  - 索引（moov）在文件头的截断文件（faststart；实测手机录像就是这种布局）：元数据完好，ffprobe 报满时长、满帧数、退出码 0。只有把包数完（`-count_packets`）才知道少了。
  - 数包碰到截断时，ffprobe 可能只在 stderr 写一行 `partial file`，退出码仍是 0。
  - 所以探测三样都看：返回码、stderr 里有没有东西、读到的包数（或解出的帧数）对不对索引声明。
- **包数核对只对带帧数索引的容器有效**（mp4 / mov）；没有 `nb_frames` 的容器只看返回码与 stderr。
- **宽高是码流尺寸，不是显示尺寸**：手机竖拍存成 3840×2160 加旋转 -90°，显示是 2160×3840。旋转有两种写法（流侧数据 `rotation`、旧标签 `rotate`），都要读；`ffmpeg` 取帧默认自动旋转，出的是显示方向。
- **别用 `ffmpeg … -f null -` 做整段解码检查**：健康的手机片也会报 `Application provided invalid, non monotonically increasing dts to muxer`（源片时间戳有重复），把好文件误判成坏的。用 `ffprobe -count_frames`，没有这个假警报；加 `-threads 0` 多线程解码，快一倍多。
- **帧率**：`avg_frame_rate` 可能不是整数（30.035），别取整；有的容器报 `0/0`，此时取 `r_frame_rate`。

## robocopy

- 退出码 **小于 8 都是成功**：1 = 已复制，2 = 目标有多余文件，4 = 有不匹配的文件……大于等于 8 才是失败。按「非零即失败」会把成功当失败。
- `/J` 是无缓冲 I/O；`/COPY:DAT` 保留修改时间。它默认失败重试 100 万次、每次等 30 s——脚本里用 `/R:1 /W:1`，免得网络盘掉线时卡死。
- `/NJH /NJS /NP /NFL /NDL` 关掉各种清单输出；失败原因在剩下的 stdout 里。

## 取帧

- `-ss` 放在 `-i` 前是输入端定位：先跳到关键帧再解到精确时间点，快而且准。
- 时间点必须落在最后一帧之前；容器时长比视频流略长，贴近结尾的时间点会「没有解出帧」（退出码 3），取稍早一点。
- 4K 竖屏一帧 PNG 有十几 MB；只做预览、证据图时加 `--max-side` 缩长边，短边按比例且取偶数。
