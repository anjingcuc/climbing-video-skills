# -*- coding: utf-8 -*-
"""Drive MAGI-2 through libtv with bounded parallelism and resumable shots."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import urllib.request

import jsonschema


HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
MODEL = "MAGI-2"
MIN_CLI = (1, 2, 0)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def validate(value, schema_name):
    schema = load(SKILL / "contracts" / schema_name)
    jsonschema.Draft202012Validator(schema).validate(value)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run(command, cwd, timeout):
    return subprocess.run(command, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, check=False)


def json_objects(text):
    text = (text or "").strip()
    if not text:
        return []
    if "{" in text:
        try:
            return [json.loads(text[text.index("{"):])]
        except ValueError:
            pass
    result = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                result.append(json.loads(line))
            except ValueError:
                continue
    return result


def walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


def find_first(objects, keys):
    for value in objects:
        for node in walk(value):
            for key in keys:
                item = node.get(key)
                if isinstance(item, (str, int)) and str(item).strip():
                    return str(item)
    return None


def task_info(objects):
    for value in objects:
        for node in walk(value):
            if isinstance(node.get("taskInfo"), dict):
                return node["taskInfo"]
    return None


def input_urls(objects):
    urls = set()
    for value in objects:
        for node in walk(value):
            for key in ("imageList", "videoList", "audioList", "mixedList"):
                for item in node.get(key) or []:
                    if isinstance(item, dict) and item.get("url"):
                        urls.add(item["url"])
    return urls


def output_url(objects):
    skip = input_urls(objects)
    candidates = []
    for value in objects:
        for node in walk(value):
            url = node.get("url")
            if isinstance(url, list):
                candidates.extend(item for item in url if isinstance(item, str) and item.startswith("http"))
            elif isinstance(url, str) and url.startswith("http") and "sd-gen-save-img" in url:
                candidates.append(url)
    candidates = [item for item in candidates if item not in skip]
    generated = [item for item in candidates if "sd-gen-save-img" in item or "/video/" in item]
    return (generated or candidates or [None])[0]


def cli_version(binary):
    try:
        result = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=30, check=False)
        match = re.search(r"(\d+)\.(\d+)\.(\d+)", (result.stdout or "") + (result.stderr or ""))
        return tuple(int(item) for item in match.groups()) if match else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def libtv(binary, args, cwd, timeout):
    result = run([binary, *args], cwd, timeout)
    objects = json_objects(result.stdout) or json_objects(result.stderr)
    if result.returncode and not objects:
        error = (result.stderr or "") + (result.stdout or "")
        match = re.search(r"(API Request Error|创建生成任务失败|error:|校验失败)[^\n]*(\n[^\n]*){0,6}", error)
        raise RuntimeError("libtv %s failed (%d): %s" % (
            " ".join(args[:2]), result.returncode, match.group(0) if match else error[-800:]))
    return result, objects


def ensure_canvas(binary, canvas_dir, name, timeout):
    canvas_dir.mkdir(parents=True, exist_ok=True)
    state = canvas_dir / ".libtv" / "project.json"
    if state.is_file():
        try:
            uuid = load(state).get("projectUuid")
            if uuid:
                return uuid
        except ValueError:
            pass
    result, objects = libtv(binary, ["project", "create", name, "-d", "generated-angle crux explainer"], canvas_dir, timeout)
    uuid = find_first(objects, ["uuid", "projectUuid", "projectId", "id"])
    if not uuid:
        raise RuntimeError("libtv project create 没有画布 UUID：" + (result.stdout or result.stderr)[-800:])
    libtv(binary, ["project", "use", uuid], canvas_dir, timeout)
    return uuid


def upload(binary, canvas_dir, name, path, kind, timeout):
    result, objects = libtv(binary, ["upload", name, "-t", kind, "--resource", str(path)], canvas_dir, timeout)
    key = find_first(objects, ["nodeKey", "nodeId", "id", "uuid"])
    if not key:
        raise RuntimeError("libtv upload %s 没有 nodeKey：%s" % (name, (result.stdout or result.stderr)[-800:]))
    return key


def probe_duration(path, ffprobe):
    result = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of",
                             "default=nw=1:nk=1", str(path)], capture_output=True, text=True, check=False)
    try:
        return round(float(result.stdout.strip()), 3)
    except ValueError:
        return None


def download(url, destination):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    temporary = destination.with_suffix(destination.suffix + ".part")
    with urllib.request.urlopen(request, timeout=600) as response, temporary.open("wb") as handle:
        while True:
            chunk = response.read(1 << 20)
            if not chunk:
                break
            handle.write(chunk)
    temporary.replace(destination)


def prompt_hash(shot, clip):
    identity = "|".join([shot["prompt"], str(shot["gen_dur"]), shot["angle"], sha256(clip)])
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shots", required=True, type=Path)
    parser.add_argument("--refs", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--only", default="")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--jobs", type=int, choices=(1, 2), default=2)
    parser.add_argument("--canvas", default="")
    parser.add_argument("--timeout", type=int, default=2400)
    parser.add_argument("--dry-run", action="store_true", help="只写 plan.json；不查版本、不建画布、不上传、不生成")
    parser.add_argument("--libtv", default=os.environ.get("CLIMBING_LIBTV", "libtv"))
    parser.add_argument("--ffprobe", default="ffprobe")
    args = parser.parse_args(argv)
    if args.count < 1:
        raise SystemExit("--count 必须 ≥1")

    shots_doc = load(args.shots)
    validate(shots_doc, "shots.schema.json")
    refs_doc = load(args.refs / "refs.json")
    validate(refs_doc, "refs.schema.json")
    if refs_doc["crux_id"] != shots_doc["crux_id"] or refs_doc["shots_sha256"] != sha256(args.shots):
        raise SystemExit("refs.json 与 shots.json 的 crux_id/哈希不一致")
    selected = {item.strip() for item in args.only.split(",") if item.strip()}
    shots = [shot for shot in shots_doc["shots"] if not selected or shot["role"] in selected]
    unknown = selected - {shot["role"] for shot in shots_doc["shots"]}
    if unknown:
        raise SystemExit("--only 含未知角色：" + ", ".join(sorted(unknown)))
    if args.dry_run:
        plan = {"schema": "climbing_gen_angle_plan_v1", "dry_run": True, "crux_id": shots_doc["crux_id"],
                "minimum_libtv": ".".join(map(str, MIN_CLI)), "jobs": args.jobs, "model": shots_doc["model"],
                "shots": [shot["role"] for shot in shots]}
        write_json(args.out_dir / "plan.json", plan)
        print("dry-run：未调用 libtv，未建画布/上传/生成；jobs=%d；wrote %s" % (args.jobs, args.out_dir / "plan.json"))
        return 0
    if refs_doc["mode"] != "rendered" or any(item["status"] != "ready" for item in refs_doc["clips"] + refs_doc["keys"]):
        raise SystemExit("真实生成需要 mode=rendered 且全部 ready 的 refs.json；dry-run 清单不能计费执行")

    clips = {item["role"]: item for item in refs_doc["clips"]}
    args.out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = args.out_dir / "gen.json"
    manifest = load(manifest_path) if manifest_path.is_file() else {
        "schema": "climbing_gen_angle_generation_v1", "crux_id": shots_doc["crux_id"], "shots": {}}
    manifest.setdefault("shots", {})
    todo = []
    for shot in shots:
        role = shot["role"]
        if role not in clips:
            raise SystemExit("refs.json 缺镜头：" + role)
        clip = args.refs / clips[role]["file"]
        if not clip.is_file() or sha256(clip) != clips[role]["sha256"]:
            raise SystemExit("参考镜头不存在或哈希漂移：" + str(clip))
        digest = prompt_hash(shot, clip)
        destination = args.out_dir / (role + ".mp4")
        done = manifest["shots"].get(role)
        if destination.is_file() and done and not args.force and done.get("prompt_hash") == digest:
            print("skip %s（本地已完成，不调用 libtv）" % role)
            continue
        todo.append((shot, clip, destination, digest))
    if not todo:
        print("全部所选镜头已完成；未调用 libtv")
        return 0

    version = cli_version(args.libtv)
    if version is None:
        raise SystemExit("找不到 libtv 或无法解析版本；真实 MAGI-2 生成需要 >= 1.2.0（--libtv / CLIMBING_LIBTV）")
    if version < MIN_CLI:
        raise SystemExit("libtv %s 过旧；MAGI-2 参考视频需要 >= 1.2.0" % ".".join(map(str, version)))
    canvas_dir = args.out_dir / "libtv"
    uuid = ensure_canvas(args.libtv, canvas_dir, args.canvas or "climbing-%s" % shots_doc["crux_id"], args.timeout)
    manifest.update({"canvas": {"uuid": uuid, "url": "https://www.liblib.tv/canvas?projectId=%s" % uuid},
                     "model": shots_doc["model"], "shots_sha256": sha256(args.shots), "jobs": args.jobs,
                     "minimum_libtv": ".".join(map(str, MIN_CLI))})
    lock = threading.RLock()

    def save():
        with lock:
            write_json(manifest_path, manifest)

    save()
    keys = manifest.setdefault("keyframes", {})
    ref_keys = {item["file"]: item for item in refs_doc["keys"]}
    for name in ("key_peak.jpg", "key_start.jpg"):
        item = ref_keys.get(name)
        if item is None:
            continue
        path = args.refs / name
        if not path.is_file() or sha256(path) != item["sha256"]:
            raise SystemExit("关键帧不存在或哈希漂移：" + str(path))
        remembered = keys.get(name)
        if isinstance(remembered, dict) and remembered.get("sha256") == item["sha256"]:
            continue
        node = "%s-%s" % (shots_doc["crux_id"], name.rsplit(".", 1)[0])
        upload(args.libtv, canvas_dir, node, path, "image", args.timeout)
        keys[name] = {"node": node, "sha256": item["sha256"]}
        save()

    def finished_on_canvas(node_name, prompt):
        try:
            result = run([args.libtv, "node", node_name], canvas_dir, 120)
        except (OSError, subprocess.TimeoutExpired):
            return None
        objects = json_objects(result.stdout) or json_objects(result.stderr)
        if not objects:
            return None
        data = objects[0].get("data") or {}
        if (data.get("params") or {}).get("prompt") != prompt:
            return None
        url = output_url(objects)
        if not url:
            return None
        resource = next((node.get("resourceMeta") for value in objects for node in walk(value) if node.get("resourceMeta")), None)
        return {"url": url, "taskInfo": task_info(objects), "meta": resource, "node": node_name}

    def work(item):
        shot, clip, destination, digest = item
        role = shot["role"]
        previous = manifest["shots"].get(role) or {}
        attempt = int(previous.get("attempt", 0)) + (1 if previous else 0)
        suffix = "-%s-%d" % (digest[:6], attempt) if previous else ""
        node_name, ref_node = role + suffix, "%s-ref-%s%s" % (shots_doc["crux_id"], role, suffix)
        started = time.time()
        try:
            done = None
            for candidate in dict.fromkeys((node_name, role, role + "-" + digest[:6])):
                done = finished_on_canvas(candidate, shot["prompt"])
                if done:
                    node_name = candidate
                    break
            if done is None:
                upload(args.libtv, canvas_dir, ref_node, clip, "video", args.timeout)
                command = ["node", "create", node_name, "-t", "video", "-s", "model=%s" % MODEL,
                           "-s", "modeType=mixed2video", "-s", "ratio=9:16", "-s", "resolution=1080p",
                           "-s", "duration=%d" % shot["gen_dur"], "-s", "count=%d" % args.count,
                           "--left", ref_node]
                for name in ("key_peak.jpg", "key_start.jpg"):
                    if name in keys:
                        command += ["--left", keys[name]["node"]]
                command += ["--prompt", shot["prompt"], "--run"]
                result, objects = libtv(args.libtv, command, canvas_dir, args.timeout)
                url = output_url(objects)
                if not url:
                    done = finished_on_canvas(node_name, shot["prompt"])
                if not url and done:
                    url = done["url"]
                if not url:
                    error = (result.stderr or "") + (result.stdout or "")
                    raise RuntimeError("没有成片 URL（exit %d）：%s" % (result.returncode, error[-600:]))
                done = {"url": url, "taskInfo": task_info(objects),
                        "meta": next((node.get("resourceMeta") for value in objects for node in walk(value)
                                      if node.get("resourceMeta")), None), "node": node_name}
                reused = False
            else:
                reused = True
            download(done["url"], destination)
            duration = probe_duration(destination, args.ffprobe)
            if duration is None or duration < 4:
                raise RuntimeError("生成镜头时长不可探测或短于 4s：" + str(destination))
            with lock:
                manifest["shots"][role] = {
                    "prompt_hash": digest, "prompt": shot["prompt"], "gen_dur": shot["gen_dur"],
                    "angle": shot["angle"], "url": done["url"], "file": destination.name,
                    "duration_s": duration, "node": node_name, "ref_node": ref_node,
                    "bytes": destination.stat().st_size, "sha256": sha256(destination),
                    "elapsed_s": round(time.time() - started, 1), "resourceMeta": done["meta"],
                    "taskInfo": done["taskInfo"], "reused_canvas_result": reused, "attempt": attempt,
                }
                manifest["shots"][role].pop("error", None)
                save()
            print("%s %-9s %.2fs" % ("reuse" if reused else "ok", role, duration))
            return True
        except Exception as exc:
            with lock:
                entry = manifest["shots"].setdefault(role, {})
                entry.update({"error": str(exc)[-800:], "attempt": attempt})
                save()
            print("FAILED %s: %s" % (role, str(exc)[-500:]), file=sys.stderr)
            return False

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(work, todo))
    failed = [item[0]["role"] for item, ok in zip(todo, results) if not ok]
    if failed:
        print("failed shots: " + ", ".join(failed), file=sys.stderr)
        return 1
    print("wrote", manifest_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
