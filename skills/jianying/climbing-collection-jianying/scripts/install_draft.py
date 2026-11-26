# -*- coding: utf-8 -*-
"""install_draft.py — install a staging draft into the JianYing drafts
library (name/meta fixes included).

JianYing caches materials by path: when a PNG's CONTENT changed, prefer
bumping its filename in the draft references instead of relying on a
re-open to refresh.

Usage: python install_draft.py <staging_dir> <draft_name>
"""
import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(r"C:\Users\anjing\AppData\Local\JianyingPro\User Data\Projects"
            r"\com.lveditor.draft")


def upsert_root_index(dst, name, ts_us):
    """The home list reads root_meta_info.json (all_draft_store), NOT the
    per-draft meta — JianYing ingests tm values once at scan-in and never
    re-reads them (2026-11-22: four drafts sorted to the bottom because the
    index kept the original 13-digit ms while the per-draft fix came later).
    Upsert our entry so ordering is correct from the first launch."""
    idx = ROOT / "root_meta_info.json"
    if not idx.exists():
        return
    j = json.loads(idx.read_text(encoding="utf-8"))
    fold = str(dst).replace("\\", "/")
    entry = None
    for e in j.get("all_draft_store", []):
        if e.get("draft_fold_path", "").replace("\\", "/") == fold:
            entry = e
            break
    if entry is None:
        meta = json.loads((dst / "draft_meta_info.json").read_text(
            encoding="utf-8"))
        entry = {k: v for k, v in meta.items()}
        entry["draft_fold_path"] = fold
        j.setdefault("all_draft_store", []).append(entry)
    for k in ("tm_draft_create", "tm_draft_modified"):
        v = entry.get(k)
        if not isinstance(v, int) or not (1e15 < v):
            entry[k] = ts_us
    entry["tm_draft_modified"] = ts_us
    idx.write_text(json.dumps(j, ensure_ascii=False), encoding="utf-8")


def main():
    src = Path(sys.argv[1])
    name = sys.argv[2]
    dst = ROOT / name
    if dst.exists():
        # A draft JianYing has opened is the user's live document: it is
        # rewritten in JianYing's own format (draft_content.json.bak,
        # subdraft/, template-*.tmp appear). Overwriting destroys their
        # edits — refuse and tell the agent to install under a new name.
        adopted = any((dst / n).exists() for n in
                      ("draft_content.json.bak", "subdraft", "Timelines"))
        if adopted:
            raise SystemExit(
                "draft '%s' was opened in JianYing (its own files present) "
                "- install a NEW name instead of overwriting" % name)
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for fn in ("draft_content.json", "draft_info.json",
               "draft_meta_info.json"):
        shutil.copy2(src / fn, dst / fn)
    c = json.loads((dst / "draft_content.json").read_text(encoding="utf-8"))
    c["name"] = name
    for fn in ("draft_content.json", "draft_info.json"):
        (dst / fn).write_text(
            json.dumps(c, ensure_ascii=False, separators=(",", ":")) + "\n",
            encoding="utf-8")
    m = json.loads((dst / "draft_meta_info.json").read_text(encoding="utf-8"))
    ts = int(time.time() * 1000000)   # MICROseconds: 13-digit ms sorts as
    # 1970 and the draft sinks out of the home list (T: 2026-11-22 four
    # drafts invisible until unit fixed)
    m["draft_name"] = name
    m["draft_fold_path"] = str(dst)
    m["draft_root_path"] = str(ROOT)
    m["tm_draft_create"] = ts
    m["tm_draft_modified"] = ts
    (dst / "draft_meta_info.json").write_text(
        json.dumps(m, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8")
    upsert_root_index(dst, name, ts)
    print("installed:", dst)
    print("tracks:", [(t.get("name"), len(t["segments"])) for t in c["tracks"]])


if __name__ == "__main__":
    main()
