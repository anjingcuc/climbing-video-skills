"""Report a compact, read-only difficulty-project status for the next agent batch."""
import argparse
from datetime import datetime
import functools
import hashlib
import json
from pathlib import Path

import contract_utils as contracts


SCRIPT = Path(__file__).resolve()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


@functools.lru_cache(maxsize=None)
def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def schema_errors(document, producer, name):
    media = contracts.producer_schema(SCRIPT, "climbing-media-prep", "media_description.schema.json")
    return contracts.schema_errors(document, contracts.producer_schema(SCRIPT, producer, name), media)


def inspect(project):
    stages = []

    def add(stage, check):
        try:
            stages.append({"stage": stage, **check()})
        except FileNotFoundError as exc:
            stages.append({"stage": stage, "status": "pending", "missing": Path(exc.filename or stage).name})
        except (OSError, ValueError, TypeError, KeyError) as exc:
            stages.append({"stage": stage, "status": "invalid", "error": str(exc)[:300]})

    def source():
        identities = read_json(project / "assets" / "identity.json")
        if not identities or any(record.get("match") is not True for record in identities):
            return {"status": "invalid", "error": "源片身份记录未核对通过"}
        for record in identities:
            if sha256(record["local_copy"]) != record["local_sha256"]:
                return {"status": "invalid", "error": "本地副本字节与身份记录不符"}
        media = identities[0]["media"]
        return {"status": "ready", "duration": media["duration"],
                "size": [media["width"], media["height"]], "fps": media["fps"]}

    def transcribe():
        required = ["transcript.json", "cues.json", "subtitles.srt", "terms.json"]
        missing = [name for name in required if not (project / "subs" / name).is_file()]
        if missing:
            return {"status": "pending", "missing": missing}
        words = read_json(project / "subs" / "transcript.json").get("words", [])
        return {"status": "present", "words": len(words),
                "note": "语义与词级门禁仍由转写技能判定"}

    def pose():
        document = read_json(project / "pose" / "biomech.json")
        errors = schema_errors(document, "climbing-pose-tracking", "biomech.schema.json")
        if errors:
            return {"status": "invalid", "error": errors[0]}
        return {"status": "ready", "frames": document["n_frames"],
                "cache_artifact": (project / "pose" / "pose.cache.json").is_file()}

    def holds():
        document = read_json(project / "holds" / "reveal.json")
        errors = schema_errors(document, "climbing-grip-contact", "reveal.schema.json")
        if errors:
            return {"status": "invalid", "error": errors[0]}
        return {"status": "ready", "reveal": len(document["reveal_hold_ids"])}

    def readline():
        directory = project / "segments" / "readline"
        meta = read_json(directory / "final.meta.json")
        audit = read_json(directory / "final.audit.json")
        for document, name in ((meta, "readline_meta.schema.json"),
                               (audit, "readline_audit.schema.json")):
            errors = schema_errors(document, "climbing-explain-render", name)
            if errors:
                return {"status": "invalid", "error": errors[0]}
        if not audit.get("passed") or sha256(directory / "final.mp4") != meta["media"]["sha256"]:
            return {"status": "invalid", "error": "读线审计或最终媒体身份未通过"}
        return {"status": "ready", "duration": meta["duration_s"], "events": len(meta["events"]),
                "cache_artifact": (directory / "final.cache.json").is_file()}

    def crux():
        direction = project / "draft" / "difficulty.json"
        ids = ([entry["id"] for entry in read_json(direction).get("explains", [])]
               if direction.is_file() else [])
        reports = []
        for segment_id in ids:
            directory = project / "segments" / segment_id
            meta = read_json(directory / "meta.json")
            audit = read_json(directory / "occlusion_audit.json")
            for document, name in ((meta, "segment.schema.json"),
                                   (audit, "occlusion_audit.schema.json")):
                errors = schema_errors(document, "climbing-explain-render", name)
                if errors:
                    raise ValueError(errors[0])
            if (not audit.get("passed") or audit.get("segment") != segment_id
                    or audit.get("video_sha256") != sha256(directory / "final.mp4")
                    or meta["video"]["sha256"] != audit["video_sha256"]):
                raise ValueError("难点审计或最终媒体身份未通过：%s" % segment_id)
            reports.append({"id": segment_id, "duration": meta["video"]["duration"],
                            "cache_artifact": (directory / "guard.cache.json").is_file()})
        if not reports and direction.is_file() and not read_json(direction).get("explains"):
            return {"status": "not_requested", "segments": []}
        return {"status": "ready" if reports else "pending", "segments": reports}

    def draft():
        plan = project / "draft" / "plan.json"
        if not plan.is_file():
            return {"status": "pending"}
        errors = schema_errors(read_json(plan), "climbing-jianying-draft", "chapter_plan_v1.schema.json")
        if errors:
            return {"status": "invalid", "error": errors[0]}
        for source in read_json(plan)["sources"]:
            media = source["media"]
            if sha256(media["path"]) != media["sha256"]:
                return {"status": "invalid", "error": "章节计划引用的媒体已变化：%s" % source["id"]}
        install_path = project / "draft" / "install.json"
        if not install_path.is_file():
            return {"status": "pending", "plan": "ready", "install": "pending"}
        install = read_json(install_path)
        if not install.get("audit", {}).get("ok"):
            return {"status": "invalid", "error": "安装审计未通过"}
        installed_at = datetime.fromisoformat(install["installed_at"]).timestamp()
        if installed_at < plan.stat().st_mtime:
            return {"status": "pending", "plan": "ready", "install": "stale"}
        return {"status": "ready", "draft_name": install["draft_name"]}

    for name, check in (("source", source), ("transcribe", transcribe), ("pose", pose),
                        ("holds", holds), ("readline", readline), ("crux", crux), ("draft", draft)):
        add(name, check)
    next_stage = next((item["stage"] for item in stages
                       if item["status"] not in ("ready", "not_requested")), None)
    return {"schema": "climbing_difficulty_progress_v1", "project": str(project),
            "next": next_stage or "human_review", "stages": stages}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    args = parser.parse_args(argv)
    report = inspect(args.project.resolve())
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if report["next"] == "human_review" else 1


if __name__ == "__main__":
    raise SystemExit(main())
