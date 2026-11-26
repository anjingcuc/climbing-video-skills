# -*- coding: utf-8 -*-
"""askvision.py — GLM-4V frame QA (color ID, state checks, text proof-read).

Reads BIGMODEL_API_KEY from ~/.dsh/.env. glm-4v-flash is free;
glm-4v-plus-0111 for final acceptance reads.

Usage: python askvision.py <image> <prompt> [--model m]
"""
import base64
import json
import sys
import urllib.request
from pathlib import Path

ENV = Path.home() / ".dsh" / ".env"


def key():
    for ln in ENV.read_text(encoding="utf-8").splitlines():
        if ln.startswith("BIGMODEL_API_KEY="):
            return ln.split("=", 1)[1].strip().strip('"')
    raise SystemExit("no BIGMODEL_API_KEY in ~/.dsh/.env")


def ask(image_path, prompt, model="glm-4v-flash"):
    b64 = base64.b64encode(Path(image_path).read_bytes()).decode()
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": [
            {"type": "image_url",
             "image_url": {"url": "data:image/jpeg;base64," + b64}},
            {"type": "text", "text": prompt}]}],
        "temperature": 0.1, "max_tokens": 1024,
    }).encode()
    req = urllib.request.Request(
        "https://open.bigmodel.cn/api/paas/v4/chat/completions", data=body,
        headers={"Authorization": "Bearer " + key(),
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            j = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise SystemExit("HTTP %s: %s" %
                         (e.code, e.read().decode("utf-8", "replace")[:600]))
    return j["choices"][0]["message"]["content"]


if __name__ == "__main__":
    model = "glm-4v-flash"
    if "--model" in sys.argv:
        model = sys.argv[sys.argv.index("--model") + 1]
    print(ask(sys.argv[1], sys.argv[2], model))
