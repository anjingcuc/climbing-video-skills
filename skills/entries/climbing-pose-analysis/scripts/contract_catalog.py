# -*- coding: utf-8 -*-
"""Explicit external contract catalog; never searches skill ancestors."""
import json
from pathlib import Path


class ContractCatalog:
    def __init__(self, root):
        if not root:
            raise ValueError("prepare 需要 --contracts-root 指定外部契约根")
        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise ValueError("外部契约根不存在：%s" % self.root)

    def schema(self, skill, name):
        path = self.root / skill / "contracts" / (name + ".schema.json")
        if not path.is_file():
            raise ValueError("外部契约根缺少 %s / %s：%s" % (skill, name, path))
        return json.loads(path.read_text(encoding="utf-8"))
