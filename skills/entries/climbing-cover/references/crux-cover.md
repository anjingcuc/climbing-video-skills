# 没有照片：从攀岩视频取帧做封面

> 何时读：用户没有单独照片、需要从本地攀岩视频取帧交给 `libtv` 做 3:4 封面时。

## 目录

1. 取源帧与 3:4 预裁
2. 定文案与提示词确认
3. 逐字与事实目检
4. 同画布迭代

## 1. 取源帧与 3:4 预裁

1. 只对 `climbing-media-prep` 产出的本地副本取帧：
   `python <media-prep scripts/run.py> frames <本地副本> --at <t1,t2,...> --out-dir <项目目录>/work/cover/frames --prefix src`
2. 选帧原则：优先取 `crux/manifest.json` 难点峰值或动作剪影最有张力的一帧（如后撤步弓步舒展、挂脚、大跨度伸手），同时确认上半幅或下半幅有足够干净留白放两行主文案。
3. 喂 `libtv` 前必须用 `scripts/crop.py` 预裁成 3:4（`--center` 取 0–1 归一化坐标，`--height` 控人高占画面约 40–55%），记下 stdout 的 `crop` 框写入 `cover_manifest.json` 的 `source.crop`。

## 2. 定文案与提示词确认

- 主文案、可选引导语、线路信息与可选系列名按 [prompt-template.md](prompt-template.md) 交给 `scripts/cover_prompt.py` 生成完整 `libtv` 提示词；用户指定文案原样保留，没给时先推荐关键技术动作。
- 动作词只用有证据的真实动作（口播、接触、姿态），以用户确认术语为准（如挂脚 vs 勾脚、反肩）。
- `libtv` 4K 图生图是计费调用：先确认 `libtv status` 登录未过期，再跑 `scripts/make-cover.ps1`；**不要用本地脚本自画替代 `libtv`**。

## 3. 逐字与事实目检（每版必做）

- **字形**：逐字核对主文案、系列名、副标题的每个汉字、英文与数字，检查删除线/强调色是否准确，零错字、零多字漏字。
- **事实**：对照 `work/cover/source.png`，确认攀岩者动作、表情、手脚与岩点位置未被改绘，白色描边准确贴合攀岩者与所爬线路颜色的岩点。
- **避让**：文字落在留白区，不遮挡攀岩者头部、手脚及踩踏岩点。

## 4. 同画布迭代

发现错字、描边漏点或版面偏移时，在 `work/cover/canvas` 同一画布修改同一节点重跑：
`libtv node "封面" --prompt "<修正后的完整提示词>" --run`
不新建画布，不退回本地手画；选中版同时存为 `work/cover/plate.png` 与 `dist/封面-<焦点词>.png`。
