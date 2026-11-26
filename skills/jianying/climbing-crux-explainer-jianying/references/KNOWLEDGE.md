# 书籍原理知识库（KNOWLEDGE）

原理讲解有两个权威来源，产出时必须区分标注：
**书籍原文**（`climbing-books/` 的 6 份合法 PDF，带页码可回溯）与
**教练视角**（专业攀岩教练的生物力学分析框架，作为独立补充层）。
知识库跨视频沉淀复用（同 DICT.md 模式）。

## 教练视角（coach lens）

从教练专业视角为每个技术动作补充书籍覆盖不到的内容，写入 principle.json
的 `coach` 字段（与 `source` 分离——教练观点**不冒充书籍引用**）：

```json
"coach": {
  "cue": "想象肚脐去找岩壁，而不是用手把身体拉过去",
  "common_error": "只转肩膀不转髋，重心还挂在门外",
  "drill": "同一线路刻意爬两遍：一遍正对岩壁，一遍侧身，对比手上的负荷"
}
```

- `cue`：一句可执行的本体感觉提示（教练口令），≤20 字；
- `common_error`：该动作最高频的错误及其力学后果；
- `drill`：一个可落地的训练/对比练习（有条件时进动画的步骤或字幕）。
- 撰写纪律：以通用生物力学 + 书籍原理为依据做演绎，不编造具体研究数据；
  与书源冲突时以书源为准并回查原文。

## 版权红线（违反即返工）

1. 只从本地 6 份 PDF 提取与引用；每条知识必须带 `source{book,page}`；
2. 受版权保护的当代书籍（《攀岩训练科学》《攀岩技术全图解》《攀岩医学》等，
   见 climbing-books/README-书籍来源与版权说明.md）**无合法 PDF，禁止引用其
   内容**，只能提书名+正版渠道；引用需求改走"通用力学表述+研究数据出处"；
3. 1920/1894/1871 三本公版英文书内容古老，只作"技术溯源"彩蛋级引用，
   不作为现代技术教学的权威依据。

## 知识库布局（工作区，跨视频复用）

```
knowledge/
  principles/           # 每技术一个 json（gen_anim 的 --principle 输入）
    side_on.json
    heel_hook.json ...
  raw_extracts.md       # extract_book_pages.py 的原始页定位（中间产物）
  .bookcache/           # PDF 文本缓存（自动）
```

## principle.json 格式（gen_anim 消费，导演撰写）

```json
{
  "id": "side_on",
  "name_zh": "侧身", "name_en": "Twist-lock / Side-on",
  "hook": "为什么侧身能省一半力气？",
  "principle_short": "重心收进支撑三角",
  "principle": "侧身转髋让肩线投影变窄，重心收进支撑三角内，缩短重力对支点的力臂，手上分力随之下降。",
  "steps": [
    {"t": "转髋贴墙", "d": "踩点脚外旋，膝盖指向岩壁"},
    {"t": "重心内收", "d": "髋部转向岩壁，重心移进三角区"}
  ],
  "citation": "《攀岩训练手册》HKCMCU 2023",
  "source": {"book": "zh-香港中国攀山及攀登总会-攀岩训练手册-2023.pdf", "page": 42}
}
```

约束：`hook` ≤18 字问句；`principle_short` ≤22 字；`principle` ≤60 字一句话；
`steps` ≤3 条，`t` ≤8 字（烘焙进卡片），`d` ≤20 字（进原生字幕）；
`citation` 书名+机构/年份；`page` 为 PDF 页码（不是书页码时在 citation 注明）。

## 提取流程（某技术无条目时）

```bash
$PY <skill>/scripts/extract_book_pages.py <climbing-books> \
    --tech side_on -o knowledge/raw_extracts.md
```

1. 脚本按 TECH_KEYWORDS（技术中英文同义词）定位命中页，输出带页码的原文段；
2. 阅读原文段，撰写 principle.json：**忠于原文表述**，力学量化数据
   （如"仰角 10° 脚部垂直分力约 -34%"）只在能给出处时使用——公开研究
   数据可引用 `技术报告/LLM攀岩动画教学方案评估.md` 已核实的条目并注明；
3. 书里查不到的动作（如 knee_bar）：用通用力学表述 + `source.book:
   "通用生物力学"`，**不得虚构书页**；
4. 沉淀：条目写进 knowledge/principles/，下一条视频直接复用；
   发现更好原文时更新条目而非另存。

## 质量门禁

- 每条 `source` 可回溯（能翻到那一页）；`page` 必填（通用力学除外）；
- 术语与 DICT.md、字幕高亮词表保持一致（同一动作全产线同一个中文名）；
- LLM 参与最小化：定位与格式是脚本确定性工作，只有"提炼成一句话"交给 LLM。
