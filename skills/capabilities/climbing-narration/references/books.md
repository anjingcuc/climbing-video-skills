# 书源清单与版权

本技能只认登记过的书。机器读的那一份是 `scripts/book_catalog.json`，本页是同一份清单给人看的版本；
两处必须一致，`tests/test_narration_catalog.py` 盯着：改一处的同一刻改另一处。

## 默认两卷

口播默认只引 The Climbing Bible 两卷，也是检索的默认范围：

| 书 id | 书名 | 在口播里的角色 |
|---|---|---|
| `climbing-bible` | The Climbing Bible（攀岩圣经） | 技术原理主参考：第 1 章 Technique 讲握法、脚法、平衡、张力、twisting、flagging、挂脚、dyno 等 |
| `climbing-bible-practical-exercises` | The Climbing Bible: Practical Exercises（攀岩圣经·实用练习） | 练习与分解动作的补充参考 |

- 同一主题两卷都命中时，先读主卷，再用练习卷补「怎么练」。
- 其它书源都要显式 `--include <书 id>`。`climbing-bible-managing-injuries`（伤病管理）默认排除，不进技术口播检索。
- 查不到合法书源时走「通用生物力学」兜底（见 `knowledge-schema.md` 的 `basis`），不虚构书页。无命中既不否定明确用户更正的项目显示名，也不授权把该名称登记成书源术语、英文同义词或全局技术 id；名称来源见 `knowledge-schema.md`。

## 登记（license）

| license | 含义 | 能否检索 |
|---|---|---|
| `all-rights-reserved` | 版权保留；本地合法持有电子版，只在本机提取与检索 | 默认两卷；其余 `--include` |
| `public-domain` | 公版 | `--include`；只作技术溯源，不作现代技术教学的唯一权威 |
| `unregistered` | 查不到版权依据，不是合法书源 | 不能：默认排除，`--include` 也拒绝 |

规则：

- 没有可查的版权依据就不是合法书源。登记是人的决定，工具不替人做。
- 要启用一本 `unregistered` 的书：在 `book_catalog.json` 补 `license` 与 `source`（写明依据来自哪里），同步改本页，再跑 tests。
- 书按 PDF 的 sha256 识别，`file` 只是给人看的文件名：换了扫描件或版本就是另一本书，要重新登记。
- 书源目录里不在清单上的 PDF 一律不提取、不检索。
## 清单（10 本）

| 书 id | 书名 | 作者 · 年份 | 语言 | license | 默认 |
|---|---|---|---|---|---|
| `climbing-bible` | The Climbing Bible | Martin Mobråten & Stian Christophersen · 2018 挪威语初版，英译数字版 2021 | en | `all-rights-reserved` | 是 |
| `climbing-bible-practical-exercises` | The Climbing Bible: Practical Exercises | Martin Mobråten & Stian Christophersen · 2020 挪威语初版，英译版 2022 | en | `all-rights-reserved` | 是 |
| `climbing-bible-managing-injuries` | The Climbing Bible: Managing Injuries | Stian Christophersen · 2024 | en | `all-rights-reserved` | 否（伤病管理） |
| `climbing-british-isles-1894` | Climbing in the British Isles, Vol. I: England | W. P. Haskett Smith · 1894 | en | `public-domain` | 否 |
| `scrambles-amongst-the-alps-1871` | Scrambles amongst the Alps in the Years 1860–69 | Edward Whymper · 1871 | en | `public-domain` | 否 |
| `mountain-craft-1920` | Mountain Craft | Geoffrey Winthrop Young · 1920 | en | `public-domain` | 否 |
| `training-for-bouldering-102` | Training for Bouldering 102: A Guide to Self-Sufficient Training | Carlos Tkacz · 2019 | en | `unregistered` | 否 |
| `youth-climbing-syllabus-2023` | 青少年攀岩教学训练大纲（试行） | 国家体育总局登山运动管理中心 · 2023 | zh | `unregistered` | 否 |
| `chkmcu-training-manual-2023` | 攀岩訓練手冊 | 中國香港攀山及攀登總會 · 2023 | zh | `unregistered` | 否 |
| `chkmcu-training-manual-2023-consult-draft` | 攀岩訓練手冊（2023 咨询版 V2.1） | 中國香港攀山及攀登總會攀岩委員會 · 2023 | zh | `unregistered` | 否 |

四本 `unregistered`：`training-for-bouldering-102` 书内自述免费传播但没有正式许可文本；三本中文书是书源目录里的既有文件，未见转载与引用许可。

## 识别（sha256）

- `climbing-bible`：`3f82243fd586d59965aad141badbbb2e5b14ea03c967caabfa51fde43328f5db`
- `climbing-bible-practical-exercises`：`05ac9e210d873b5af3bc1ba07b5a049db2679eb2f8fca6f6873e49683c57c2ec`
- `climbing-bible-managing-injuries`：`f7ea62c5cd60b41b0edb164a3ec388638316ed236293033639d02b629f9b8ee7`
- `climbing-british-isles-1894`：`c4a5873d3ed6adbc9546122cc5bfcb237013fc51b9ecfb31aa905bfb70fcd790`
- `scrambles-amongst-the-alps-1871`：`3a7b4c3c771ac2e5de314e1d7583ab6f07e4450ff49a43ead28b5cc765494e81`
- `mountain-craft-1920`：`9f35ebafbc48933844c9d261249c3e79dcd19e9dde076fbf5150cadf46651fdc`
- `training-for-bouldering-102`：`bedcfce69f397bcf5a79e7d725c92966ba726c6faace9a725e47b74fb3c52fa9`
- `youth-climbing-syllabus-2023`：`7a6637922b78d6c5c9c1091a6fdaf9f221cc6f0d2359ffeb27996791fce332d1`
- `chkmcu-training-manual-2023`：`4a4c5b115b11f4a564b8c66e3482b5bb11f776177b131db4c645894582396836`
- `chkmcu-training-manual-2023-consult-draft`：`1c8d6c7893713b5c0d84a325bb47275db64d95b62cc90f5feb9b17d5f85e06e0`

## 版权红线

- 页文本与页图是版权衍生品：只留在运行工作区（共享缓存与项目 `knowledge/`），不入公开仓，不整本出图，不外发。
- 引用要短，并且每条都能回溯到书 id 与 PDF 页码；不凭记忆摘录、改写或分配页码。
- 角度、百分比、力量或研究结论，只有原文明确给出时才写；没有证据就不写数字，不以「教练经验」包装数字。
- PDF 与书源目录本身不动：书源目录里只多出一个由本技能维护的提取缓存。

## 共享缓存

- 位置：书源目录下的 `extracted/`（`CLIMBING_WORKSPACE` 下的 `climbing-books/extracted/`，或 `--cache-dir`）。它跟着 PDF 走，不进项目目录，也不进公开仓；可以整体删掉重建，一次只要几秒。
- `index.json`：每本书记 `file`、`sha256`、`pages`、`outline_entries`、`extracted_at`、`extract_seconds`、`extractor`（提取算法版本）。
- `<书 id>.pages.jsonl`：每行一页 `{"book", "page", "chapter", "text"}`。
  - `page` 是 PDF 页码（从 1 起），不是印刷页码；
  - `chapter` 是 PDF 书签里该页所属的最深一级标题，没有书签的书是空串；
  - `text` 按版面顺序取（从上到下、同一行从左到右）。
- 只提取一次：`python scripts/book_pages.py extract` 把书源目录里所有登记过、license 有依据的书提一遍。同一份 PDF（sha256 相同）、同一版提取算法、页数对得上就只报告 `cached`，文件不动；换了版本或改了提取算法，重跑会自动重建，`--force` 强制重建。
- 只读：缓存只有 `book_pages.py extract` 会写，别的脚本与智能体只读它。页图不在缓存里，按需渲染进项目 `knowledge/`。
