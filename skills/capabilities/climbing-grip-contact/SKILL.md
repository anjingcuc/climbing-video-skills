---
name: climbing-grip-contact
description: GRIP 引擎识别全线岩点与颜色候选，结合姿态输出逐肢接触三态（接触 / 离开 / 未知），并由颜色候选与接触的交集确认线路。触发：岩点识别、颜色候选、岩点轮廓、接触确认、读线的线路 reveal。需要 climbing-pose-tracking 的输出。
---

# 岩点与接触 · 一帧岩壁 + 姿态 → 岩点、逐肢接触三态、线路 reveal

固定机位下岩点不动：GRIP 在一帧上找出全部岩点与颜色候选，姿态的末端位置对照岩点得到每只手脚每帧的接触 / 离开 / 未知。
本技能只有一份引擎：GRIP 识点，本技能判接触；叠加渲染归 climbing-explain-render，难点确认归 climbing-crux-breakdown。移动机位跟拍不适用。

## 前置

- 源片固定机位。岩点、姿态账本、视频是同一画面尺寸；坐标一律是显示像素，原点在左上，y 向下。
- 取一帧岩壁完整可见、攀爬者不在墙上的画面（通常是起步前的第一帧）：`climbing-media-prep` 的 `frames`。
- 姿态：`climbing-pose-tracking` 的 `pose/biomech.json`（已过它的 `check biomech`）。
- GRIP 引擎 `climb-cli`：`--grip-cli` 显式给，缺省回退环境变量 `CLIMBING_GRIP_CLI`；本机位置见运行工作区 AGENTS.md 的依赖表。
- 一律经 `scripts/run.py`：`python scripts/run.py <命令> …`，`<命令> --help` 看参数。需要 numpy、OpenCV、jsonschema。
- 产物写进项目目录的 `holds/`，下文记作 `<项目>/holds/`。

## 步骤

1. **识点**：`python scripts/run.py holds <帧> -o <项目>/holds/holds.json --session <项目>/work/grip_session`。
   完成判据：退出码 0；打印的岩点数与颜色簇合理（整面墙几十到几百个点、颜色名对得上墙上真实的线路色）。
2. **判接触**：`python scripts/run.py contacts <项目>/holds/holds.json <项目>/pose/biomech.json -o <项目>/holds/contacts.jsonl --ledger <项目>/pose/pose.jsonl`。
   完成判据：退出码 0；打印的 unknown 不占大头（攀爬者全程在画面里时通常一两成），on 多于 off。
   垫子不在固定画面比例处：脚低于全部可用岩点、或姿态技能判定「不在攀爬」时算站在垫上，不用调阈值。
3. **定线路**（读线段、封面、要标出整条线时才做）：
   `python scripts/run.py reveal <项目>/holds/holds.json <项目>/holds/contacts.jsonl -o <项目>/holds/reveal.json --color <线路颜色>`。
   完成判据：退出码 0；reveal 数是这条线实际用到的点数（几到十几个），没有 `no hold of the line was touched` 警告。
   颜色中文或英文都行；多色点、胶带分线的 spray wall 用 `--color all`，线路全凭接触确认。
4. **过门禁**：`python scripts/run.py check holds <项目>/holds/holds.json`、`check contacts <项目>/holds/contacts.jsonl --holds <项目>/holds/holds.json`、`check reveal <项目>/holds/reveal.json --holds … --contacts …`，各打印 OK。完成判据：三项检查均退出 0，且 contacts/reveal 引用的是同一批 holds。

## 契约

schema 在 `contracts/`，字段含义、来源与例外写在 references/contract.md（何时读：写消费这些产物的代码时；要改 schema 时）。

- `contracts/holds.schema.json`——岩点：一帧上全部岩点与颜色候选，显示像素坐标。`holds` 的输出。
- `contracts/contacts.schema.json`——接触：逐帧逐肢的接触三态，JSON Lines（首行 meta，之后每帧一行）。**接触三态只在这里定义**；`contacts` 的输出。
- `contracts/reveal.schema.json`——线路 reveal：颜色候选 ∩ 接触确认的岩点，按首次接触排序的事件。`reveal` 的输出，读线段只点亮这个集合。

退出码：0 成功；1 门禁不过（`check`）；2 输入错误（参数、文件不存在、画面尺寸对不上、颜色对不上任何簇）；3 工具失败（GRIP 退出非零、会话的分析参数不是 3200）。

## 分支

- 要人工排除误检或补测区域：在会话上跑 `grip edit --session <目录> --remove <id> / --add …`，再重跑第 1 步——同一帧的会话会被复用，不重新识点；`--reanalyse` 才重调 GRIP。
- 只要接触、不要读线（抱石讲解、难点精讲）：做完第 2、4 步就交接，不必 reveal。
- GRIP 漏点、调试图导出报错、颜色簇与线路颜色怎么对上：读 references/grip-pitfalls.md。

## 核对

- 三个产物都过 `check`。
- 抽看几帧叠加图：岩点框落在岩点上；判「接触」的时刻手脚在点上，判「离开」的时刻手脚确实悬空，判「未知」的时刻是没检出关节。
- reveal 的点连起来是那条线：多出别的颜色的点说明颜色簇对错了，漏了起步点说明攀爬者起爬前的那几帧没算进去。

## 排错

- `GRIP analyze exited …`：引擎本身失败，看括号里的 stderr；多半是帧文件不是 RGB 图片。
- `the session was analysed with --max-dim 1600`：会话是旧的，加 `--reanalyse`。
- 岩点数是 0 或只有个位数：取的帧不对（人挡住了墙、特写、地面），换一帧。
- `the pose ledger is …x… but the holds frame is …x…`：姿态与岩点帧不是同一画面，检查取帧与姿态是否来自同一条源片。
- `only …% of the frames have a pose`：主跟踪跟丢了或选错了，回 `climbing-pose-tracking` 重选。
