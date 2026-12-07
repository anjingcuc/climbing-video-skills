"""读取 scripts/data/table.json 的占位脚本（测试夹具，不做实际工作）。"""
import json
from pathlib import Path

TABLE = Path(__file__).resolve().parent / "data" / "table.json"


def load() -> dict:
    return json.loads(TABLE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    print(load())
