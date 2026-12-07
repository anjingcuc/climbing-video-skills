"""夹具自测：scripts/run.py 能读出 data/table.json（tests/ 不随安装副本分发）。"""
import importlib.util
import unittest
from pathlib import Path

RUN = Path(__file__).resolve().parents[1] / "scripts" / "run.py"


def load_run():
    spec = importlib.util.spec_from_file_location("demo_run", RUN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RunTest(unittest.TestCase):
    def test_load_returns_table(self):
        self.assertEqual(load_run().load(), {"a": 1, "b": 2})


if __name__ == "__main__":
    unittest.main()
