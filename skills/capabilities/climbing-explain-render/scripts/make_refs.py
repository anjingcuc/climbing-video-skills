# -*- coding: utf-8 -*-
"""Create or dry-run MAGI-2 reference clips and shared appearance keyframes."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

import jsonschema


HERE = Path(__file__).resolve().parent
SKILL = HERE.parent


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def validate(value, schema_name):
    schema = load(SKILL / "contracts" / schema_name)
    jsonschema.Draft202012Validator(schema).validate(value)


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run(command, executable):
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode:
        raise SystemExit("%s failed (%d): %s" % (executable, result.returncode, result.stderr[-1500:]))
    return result


def duration_of(path, ffprobe):
    result = run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of",
                  "default=nw=1:nk=1", str(path)], ffprobe)
    try:
        return float(result.stdout.strip())
    except ValueError as exc:
        raise SystemExit("无法探测参考片时长：%s" % path) from exc


def planned_document(shots_doc, shots_path, video):
    keys = [{"file": "key_start.jpg", "at": round(float(shots_doc["window"][0]) + 0.3, 3), "status": "planned"}]
    if shots_doc.get("t_peak") is not None:
        keys.append({"file": "key_peak.jpg", "at": shots_doc["t_peak"], "status": "planned"})
    clips = []
    for shot in shots_doc["shots"]:
        start, end = map(float, shot["ref"])
        duration = round(end - start, 3)
        if not 2.0 <= duration <= 30.0:
            raise SystemExit("%s 参考窗口 %.3fs 不在 2–30s" % (shot["role"], duration))
        clips.append({"role": shot["role"], "file": shot["role"] + ".mp4", "src": shot["ref"],
                      "duration_s": duration, "status": "planned"})
    return {"schema": "climbing_gen_angle_refs_v1", "crux_id": shots_doc["crux_id"], "mode": "dry-run",
            "source": str(video), "shots_sha256": sha256(shots_path), "keys": keys, "clips": clips}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shots", required=True, type=Path)
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--crf", type=int, default=18)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="只写 refs.json；不调用 ffmpeg/ffprobe，不写媒体")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--ffprobe", default="ffprobe")
    args = parser.parse_args(argv)

    shots_doc = load(args.shots)
    validate(shots_doc, "shots.schema.json")
    planned = planned_document(shots_doc, args.shots, args.video)
    validate(planned, "refs.schema.json")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    output = args.out_dir / "refs.json"
    if args.dry_run:
        output.write_text(json.dumps(planned, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("dry-run：未调用 libtv/ffmpeg/ffprobe，未写参考媒体；wrote", output)
        for clip in planned["clips"]:
            print("%-9s %-15s planned %.2fs" % (clip["role"], clip["src"], clip["duration_s"]))
        return
    if not args.video.is_file():
        raise SystemExit("本地副本不存在：" + str(args.video))

    rendered = {**planned, "mode": "rendered", "keys": [], "clips": []}
    vf = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"
    for key in planned["keys"]:
        path = args.out_dir / key["file"]
        if not path.exists() or args.force:
            run([args.ffmpeg, "-v", "error", "-y", "-ss", "%.3f" % key["at"], "-i", str(args.video),
                 "-frames:v", "1", "-vf", vf, "-q:v", "2", str(path)], args.ffmpeg)
        rendered["keys"].append({"file": key["file"], "at": key["at"], "status": "ready",
                                 "bytes": path.stat().st_size, "sha256": sha256(path)})
    for clip in planned["clips"]:
        path = args.out_dir / clip["file"]
        start, end = clip["src"]
        if not path.exists() or args.force:
            run([args.ffmpeg, "-v", "error", "-y", "-ss", "%.3f" % start, "-to", "%.3f" % end,
                 "-i", str(args.video), "-vf", vf, "-c:v", "libx264", "-preset", "fast", "-crf", str(args.crf),
                 "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart", str(path)], args.ffmpeg)
        duration, size = duration_of(path, args.ffprobe), path.stat().st_size
        if not 2.0 <= duration <= 30.0:
            raise SystemExit("%s：参考片时长 %.3fs 不在 2–30s" % (path.name, duration))
        if size > 200_000_000:
            raise SystemExit("%s：参考片超过 200 MB" % path.name)
        rendered["clips"].append({"role": clip["role"], "file": clip["file"], "src": clip["src"],
                                  "duration_s": round(duration, 3), "status": "ready", "bytes": size,
                                  "sha256": sha256(path)})
        print("%-9s %.2fs %.1f MB" % (clip["role"], duration, size / 1e6))
    validate(rendered, "refs.schema.json")
    output.write_text(json.dumps(rendered, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("wrote", output)


if __name__ == "__main__":
    main()
