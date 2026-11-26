# 技术动作识别纠错层（refine_tech.py）

tech_moves.py 的检测器是 2D 几何启发式（见 climbing-pose-analysis
TECHNIQUES.md），已知误报模式（2026-11-22 用户实审）：
**高脚被标成侧身、换脚被标成 dyno**。本层用 analysis 关键点重算
「判别性特征」直接重判，每个决定携带数字证据。

## 规则与阈值（改动必须在此留依据）

| 规则 | 条件 | 阈值依据 |
|---|---|---|
| 侧身不成立 | 窗口内肩投影中位数 ≥0.48 身位 | 检测器自己的退出阈值；投影从未塌陷=髋没转 |
| → 高脚 | 上述 + 明确 off→on 的再接触落点高于对侧膝 0.12 身位且高于本侧髋 | TECHNIQUES.md high_step；unknown 不算离点 |
| → 重心转移 | 上述但无高脚落点 | 兜底：大位移但既非侧身也非高脚 |
| dyno 不成立 | contact_evidence 中双脚同时明确 off <0.20s，或无正向 off 证据 | 漏检/遮挡=unknown；旧 contacts=False 不再算作腾空 |
| → 换脚 | A 脚明确 on→off→B 脚 0.9s 内落于 A 原位置 0.35 身位内；双向 | TECHNIQUES.md foot_swap；比较跨脚位置，unknown 中断证据链 |
| → 重心转移 | 兜底 | — |

输出条目带 `refine{proj_shoulder_med, both_feet_off_s,
high_step_landing, foot_swap_pattern}`；重判保留 `orig_tech`。
GLM-4.6V 帧级二元核查（在墙上/动态）仍是第二道门，两层互补。
