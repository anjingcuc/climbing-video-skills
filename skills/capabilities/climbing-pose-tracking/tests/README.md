# 测试怎么跑

两套，各用各的解释器。都先设 `PYTHONDONTWRITEBYTECODE=1`，别在技能目录里留缓存
（`scripts/check_skills.py` 的 R7 与 `scripts/install.py` 都拒绝 `__pycache__`、`.pytest_cache`）。

```
# 引擎行为：numpy + scipy + pytest，用姿态环境的解释器
$env:PYTHONDONTWRITEBYTECODE = "1"
& $env:CLIMBING_PYTHON_POSE -m pytest tests -q

# 契约夹具与端到端契约：jsonschema（+ numpy、scipy），用 base Python，不需要 pytest
$env:PYTHONDONTWRITEBYTECODE = "1"
python -m unittest discover -s tests -p "test_contract_*.py"
```

- `synth.py` 是不依赖测试框架的合成人体、账本、生物力学帧与假跟踪结果构造器，两边共用；`conftest.py` 只放 pytest 夹具。
- `contract_util.py` 是契约测试共用的加载器：`fixtures/` 与 `contracts/` 的路径只在那里写一遍。
- `fixtures/` 是契约夹具：`*.good.*` 必须逐条过 schema，`*.bad.*` 的每一行 / 每一份都必须被拒。
  `biomech.good.json` 是用合成账本跑真实引擎生成的；schema 变了就用同一条合成账本重生成，再手改出 `bad`。
- 姿态环境里没有 jsonschema，pytest 会把契约测试标成跳过——契约要在 base Python 下再跑一遍才算数。
- 改 `contracts/` 的那一次变更里同时改夹具，并把两套都跑完。
