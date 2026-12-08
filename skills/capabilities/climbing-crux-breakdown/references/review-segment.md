# 教练点评段 · 做得好的 / 可改进的

教练点评段是难点精讲的可选姊妹段：同一已确认难点、同一真实窗口，先肯定做得到的，再指出可改进的现状与正确做法。它不重新判难点，也不绕过 manifest 确认门。

## 契约归属决定

**不把 `narration/review_<crux_id>/review.json` 升为跨技能契约，也不给它新增 schema。**

理由：该文件由 `climbing-narration` 的 `review_lines.py` 落盘，作用是保存口播内容并把 role 对回文案；跨技能消费真正需要的是「时间可信的口播 + 可渲染的现状/正确做法 + 证据/书源」。前一项已有 `narration_timed(kind=review)`，后两项由本技能的 `direction(kind=review)` 承担。若再升 review.json，会把同一内容复制成第三份契约，而且 schema 还会放错生产者。

因此 `runs/README.md` 不新增 review.json 行：它仍是 narration 内部产物；项目对外交接文件是 `crux/plan/review_<crux_id>/direction.json` 与 ready 的 `segments/review_<crux_id>/`。

## 流程

1. 完成精讲 manifest 与几何复核，从证据写点评草稿：做得好的、可改进的现状与正确做法、可选练习。
2. 调 `climbing-narration` 的 `review_lines.py`，得到内部 `review.json`、逐句 WAV 与 `narration_timed.json(kind=review)`。结构句只由口播技能生成：r0 → g1…gN → f1…fN → r9。
3. 写 `--review-content` JSON，给每条 g/f 配 HUD 短标题、来源与证据；每条 f 另写 `correct`。
4. 跑 `plan.py --kind review`，输出 review direction 与 beats.json，并把原始难点对象写到 `crux/review_<crux_id>.json`；不再写段计划目录内的 crux.json。
5. 用 `climbing-explain-render` 渲染 `segments/review_<crux_id>/`，抽帧核对 good/fix 标识、现状与正确做法，再交回入口。

## review-content 示例

```json
{
  "g1": {
    "label": "脚点稳定",
    "source": "通用生物力学",
    "evidence_refs": [
      {"artifact": "contacts", "path": "holds/contacts.jsonl", "pointer": "line:1738/rf"}
    ]
  },
  "f1": {
    "label": "出手时机",
    "source": "《攀岩圣经》p.56",
    "correct": "先蹬直右腿，身体上去后再松手",
    "evidence_refs": [
      {"artifact": "biomech", "path": "pose/biomech.json", "pointer": "/frames/1710"}
    ]
  }
}
```

- gN：必有 `label/source`，`tone=good` 由 plan 写入；说清具体哪里做得好，不写空泛夸奖。
- fN：必有 `label/source/correct`，`tone=fix`。`now`（现状）已经在 narration cue 的 text 里，direction 不另复制一份；`correct` 单独结构化，供 beats 显示正确做法。
- r0/r9 可省内容项，plan 给 info 默认标签；不伪造书页。
- `source` 可写真实书源 citation 或「通用生物力学」；没有书页就不能编页码。点评说的每个可改进事实都要能回到本片证据。
- 附加 `evidence_refs` 会与 manifest 的证据和该句 narration 引用合并。

## 画面与口播

- beats 沿用 r0/gN/fN/r9；gN 用 good，fN 用 fix，开场与练习用 info。
- fN 的 beats 同时带 `source/correct`；schema 会拒绝缺 correct 的 fN，g/f 缺来源也会被拒绝。
- 点评里的慢放重看是讲解需要，不受精讲「完整源片不回放」限制；源时间仍只进不退，不为情绪效果倒放。
- 口播文本、实测 dur 与原时间轴只读；画面窗口变化不能成为重估音频的理由。

## 入口位置

章节结构是：精讲 → 真实难点 replay → **教练点评段** → main 或结束。点评必须紧跟 replay，之后不再回放；它作为独立 explain 源交给 `climbing-jianying-draft`，不把中间 beats、逐句 WAV 或内部 review.json 直接塞进章节计划。
