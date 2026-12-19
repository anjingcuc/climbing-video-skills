# libtv 提示词与同画布迭代

何时读：生成提示词、复用成图或修改原画布时。默认简约风的完整提示词由 `scripts/cover_prompt.py` 生成，线路色主文案、360×480 醒目、角落线路信息和人物净空由代码统一保证。

## 默认生成

```bash
python scripts/cover_prompt.py \
  --color <线路颜色> --focus <主文案> --subtitle <线路信息> \
  --out <项目>/work/cover/prompt.txt
```

`--lead`、`--series` 按需添加；用户给定的文字原样保留。将提示词文件交给 `pwsh scripts/make-cover.ps1 -PromptFile <文件>`。生成器输出与清单 `plate.prompt` 都应是实际使用的完整提示词，不能只存关键词或改写摘要。复用成图也须保留原画布与提示词。

## 同画布迭代

在 `work/cover/canvas` 内对同一节点执行：

```bash
libtv node "封面" --prompt "<修正后的完整提示词>" --run
```

- `--run` 阻塞到终态。stdout 解析失败时先执行 `libtv node "封面"` 读 `data.url` 和 `data.taskInfo.status`；`2` 表示已完成，可下载已有成图，避免再次计费。
- `make-cover.ps1` 不自动重试。先查 `failed.json`、`project.log`、`run.log`，需要改变画面时继续修改同一节点。
- 复杂易错字在完整提示词里补充字形拆解；不要只写“注意不要错字”。

## 可选分支

- 用户明确要求色带、徽章、箭头或大字报风时，在完整提示词中增加这些元素，同时保留指定文案、人物动作和净空要求。
- 用户明确要求本地压字时，才使用无文字底图与 `scripts/compose.py`；版式记为 `simple-v1`，与默认 `libtv-simple-v1` 区分。

## 出图后验收

```bash
python scripts/crop.py <成图> --out <项目>/work/cover/thumbnail.png --width 360
```

实际查看缩略图：主文案最大且醒目，线路信息在角落仍清晰，字形与指定文案逐字一致，人物头手脚、安全绳和主要岩点保持连续可见。视觉问题回到原画布调整。
