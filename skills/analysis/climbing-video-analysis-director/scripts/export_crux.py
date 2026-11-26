# -*- coding: utf-8 -*-
"""Export one confirmed crux instance and its unique downstream paths."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re

SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


class CruxExportError(ValueError):
    pass


def export_instance(manifest_path: Path, crux_id: str, output: Path) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("schema") != "climbing_crux_manifest_v1":
        raise CruxExportError("manifest schema 必须是 climbing_crux_manifest_v1")
    if (manifest.get("confirmation") or {}).get("status") != "confirmed":
        raise CruxExportError("只有 confirmation.status=confirmed 的 manifest 可以导出")
    if not SAFE_ID.fullmatch(crux_id):
        raise CruxExportError("crux_id 只能含字母/数字/_/-，且最长64字符")
    selected = manifest.get("selected")
    if not isinstance(selected, list):
        raise CruxExportError("manifest.selected 必须是数组")
    hits = [item for item in selected if isinstance(item, dict) and item.get("id") == crux_id]
    if len(hits) != 1:
        raise CruxExportError(f"必须恰好找到一个已确认 crux_id={crux_id}，实际 {len(hits)}")
    ids = [item.get("id") for item in selected if isinstance(item, dict)]
    if manifest["confirmation"].get("selected_ids") != ids:
        raise CruxExportError("confirmation.selected_ids 必须按顺序等于 selected[].id")
    result = dict(hits[0])
    result.update({
        "schema": "climbing_crux_instance_v1",
        "crux_id": crux_id,
        "manifest_source": str(manifest_path.resolve()),
        "paths": {
            "narration_dir": f"narration/{crux_id}",
            "scene_file": f"scene/{crux_id}/scene.json",
            "anim_data_dir": f"anim/{crux_id}",
            "anim3d_dir": f"anim3d/{crux_id}",
        },
    })
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--crux-id", required=True)
    parser.add_argument("-o", "--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        result = export_instance(args.manifest, args.crux_id, args.output)
    except (OSError, json.JSONDecodeError, CruxExportError) as exc:
        parser.exit(2, f"export-crux failed: {exc}\n")
    print(f"exported {result['crux_id']} ({result['tech']}) -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
