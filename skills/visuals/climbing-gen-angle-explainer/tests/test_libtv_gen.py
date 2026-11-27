# -*- coding: utf-8 -*-
"""Pure-logic tests for libtv_gen.py's output parsing (no CLI, network or models)."""
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "libtv_gen.py"
spec = importlib.util.spec_from_file_location("libtv_gen", SCRIPT)
lg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lg)

REF = "https://libtv-res.liblib.art/upload-images/u/f2feefb.mp4"
KEY = "https://libtv-res.liblib.art/upload-images/u/038b79.jpg"
OUT = "https://libtv-res.liblib.art/sd-gen-save-img/genius_playground/video/u/d4c6e8.mp4"


def terminal():
    return {"mode": "create-and-connect", "reactFlowNode": {"data": {
        "type": "video", "url": [OUT], "action": "video_generate",
        "params": {"prompt": "x", "model": "MAGI-2", "modeType": "mixed2video",
                   "imageList": [{"nodeId": "a", "url": KEY}],
                   "videoList": [{"nodeId": "b", "url": REF, "label": "ref"}]},
        "taskInfo": {"taskId": "1", "status": 2, "progressPercent": 100},
        "resourceMeta": {"items": [{"kind": "video", "durationSec": 4.24}]}}}}


def test_output_url_never_returns_an_input_reference():
    objs = [terminal()]
    assert lg.output_url(objs) == OUT
    assert lg.input_urls(objs) == {REF, KEY}


def test_output_url_none_while_generation_pending():
    pending = terminal()
    pending["reactFlowNode"]["data"]["url"] = []
    assert lg.output_url([pending]) is None


def test_tree_prefixed_query_output_is_parsed():
    text = " + {\n  \"nodeKey\": \"abc\",\n  \"data\": {\"url\": [\"%s\"]}\n}" % OUT
    objs = lg.json_objects(text)
    assert objs and objs[0]["nodeKey"] == "abc"
    assert lg.output_url(objs) == OUT


def test_cli_version_parse():
    assert lg.cli_version() is None or len(lg.cli_version()) == 3
