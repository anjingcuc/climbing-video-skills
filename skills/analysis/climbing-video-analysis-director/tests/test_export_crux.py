import json
from pathlib import Path

import pytest

from export_crux import CruxExportError, export_instance


def manifest(tmp_path: Path) -> Path:
    value = {
        "schema": "climbing_crux_manifest_v1",
        "selected": [
            {"id": "hook_top", "tech": "foot_hook", "t0": 160, "t1": 170},
            {"id": "hook_mid", "tech": "foot_hook", "t0": 80, "t1": 88},
        ],
        "confirmation": {"status": "confirmed", "selected_ids": ["hook_top", "hook_mid"]},
    }
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def test_same_tech_instances_get_disjoint_paths(tmp_path):
    source = manifest(tmp_path)
    a = export_instance(source, "hook_top", tmp_path / "a.json")
    b = export_instance(source, "hook_mid", tmp_path / "b.json")
    assert a["tech"] == b["tech"] == "foot_hook"
    assert a["crux_id"] != b["crux_id"]
    for key in ("narration_dir", "scene_file", "anim_data_dir", "anim3d_dir"):
        assert a["paths"][key] != b["paths"][key]
        assert a["tech"] not in a["paths"][key]


def test_export_requires_confirmation_and_safe_unique_id(tmp_path):
    source = manifest(tmp_path)
    with pytest.raises(CruxExportError):
        export_instance(source, "missing", tmp_path / "x.json")
    with pytest.raises(CruxExportError):
        export_instance(source, "../hook", tmp_path / "x.json")
    value = json.loads(source.read_text(encoding="utf-8"))
    value["confirmation"]["status"] = "pending"
    source.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(CruxExportError):
        export_instance(source, "hook_top", tmp_path / "x.json")
