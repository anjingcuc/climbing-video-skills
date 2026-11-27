# -*- coding: utf-8 -*-
"""libtv_gen.py — drive MAGI-2 through the libtv CLI for every shot in shots.json.

Per shot: upload its reference clip (once) + shared keyframes, create a video
node (model=MAGI-2, modeType=mixed2video, 9:16, 1080p), `--run` (the CLI blocks
until the terminal state and prints it as JSON on stdout), take the OUTPUT url
from `reactFlowNode.data.url` (never an input reference url) and download it to
gen/<id>/<role>.mp4.

Idempotent: gen/<id>/gen.json records every finished shot (prompt hash, URL,
duration, task); existing shots are skipped unless --force. The canvas binding
lives in gen/<id>/libtv/.libtv/project.json, so re-runs reuse the same canvas.

Measured (2026-11-27, MAGI-2, 4 s clip): one shot takes 10-15 min, so --jobs
runs several libtv processes side by side. Needs libtv >= 1.2.0: 1.1.3 sent
reference videos without their duration and the server rejected every run with
"每段参考视频需要提供至少 2 秒的时长".

Usage:
  python libtv_gen.py --shots anim/<id>/shots.json --refs refs/<id> --out-dir gen/<id> \
      [--only step1,step2] [--force] [--count 1] [--jobs 3] [--canvas "climbing-<id>"] [--timeout 2400]
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MODEL = "MAGI-2"
MIN_CLI = (1, 2, 0)


def run(cmd, cwd, timeout, env=None):
    return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, env=env)


def json_objects(text):
    """Whole-stdout JSON (optionally behind a tree prefix such as ' + '), else one object per line."""
    text = (text or "").strip()
    if not text:
        return []
    if "{" in text:
        try:
            return [json.loads(text[text.index("{"):])]
        except ValueError:
            pass
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def walk(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v)


def find_first(objs, keys):
    for o in objs:
        for node in walk(o):
            for k in keys:
                v = node.get(k)
                if isinstance(v, (str, int)) and str(v).strip():
                    return str(v)
    return None


def input_urls(objs):
    """Urls of the reference media the CLI echoes back (images, videos, audio)."""
    urls = set()
    for o in objs:
        for node in walk(o):
            for k in ("imageList", "videoList", "audioList", "mixedList"):
                for item in (node.get(k) or []):
                    if isinstance(item, dict) and item.get("url"):
                        urls.add(item["url"])
    return urls


def output_url(objs):
    """The generated clip: data.url entries that are not one of the inputs."""
    skip = input_urls(objs)
    cands = []
    for o in objs:
        for node in walk(o):
            u = node.get("url")
            if isinstance(u, list):
                cands += [x for x in u if isinstance(x, str) and x.startswith("http")]
            elif isinstance(u, str) and u.startswith("http") and "sd-gen-save-img" in u:
                cands.append(u)
    cands = [u for u in cands if u not in skip]
    gen = [u for u in cands if "sd-gen-save-img" in u or "/video/" in u]
    return (gen or cands or [None])[0]


def cli_version():
    try:
        r = subprocess.run(["libtv", "--version"], capture_output=True, text=True, timeout=30)
        m = re.search(r"(\d+)\.(\d+)\.(\d+)", r.stdout or "")
        return tuple(int(x) for x in m.groups()) if m else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def libtv(args, cwd, timeout):
    """Run one libtv call. The terminal JSON may land on stdout or stderr, and a
    completed `--run` can still exit non-zero when parallel runs race on the
    canvas write-back — callers decide success by the parsed output, not the code."""
    cmd = ["libtv", *args]
    r = run(cmd, cwd, timeout)
    objs = json_objects(r.stdout) or json_objects(r.stderr)
    if r.returncode != 0 and not objs:
        err = (r.stderr or "") + (r.stdout or "")
        m = re.search(r"(API Request Error|创建生成任务失败|error:|校验失败)[^\n]*(\n[^\n]*){0,6}", err)
        raise RuntimeError("libtv %s failed (%d): %s" % (" ".join(args[:2]), r.returncode,
                                                        (m.group(0) if m else err[-800:])))
    return r, objs


def ensure_canvas(canvas_dir, name, timeout):
    canvas_dir.mkdir(parents=True, exist_ok=True)
    state = canvas_dir / ".libtv" / "project.json"
    if state.is_file():
        try:
            uuid = json.loads(state.read_text(encoding="utf-8")).get("projectUuid")
            if uuid:
                return uuid
        except ValueError:
            pass
    r, objs = libtv(["project", "create", name, "-d", "generated-angle crux explainer"], canvas_dir, timeout)
    uuid = find_first(objs, ["uuid", "projectUuid", "projectId", "id"])
    if not uuid:
        raise RuntimeError("libtv project create: no canvas uuid in output:\n%s" % ((r.stdout or r.stderr)[-800:]))
    libtv(["project", "use", uuid], canvas_dir, timeout)
    return uuid


def upload(canvas_dir, name, path, kind, timeout):
    r, objs = libtv(["upload", name, "-t", kind, "--resource", str(path)], canvas_dir, timeout)
    key = find_first(objs, ["nodeKey", "nodeId", "id", "uuid"])
    if not key:
        raise RuntimeError("libtv upload %s: no nodeKey in output:\n%s" % (name, (r.stdout or r.stderr)[-800:]))
    return key


def probe_duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1",
                        str(path)], capture_output=True, text=True)
    try:
        return round(float(r.stdout.strip()), 3)
    except ValueError:
        return None


def download(url, dst):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=600) as resp, open(dst, "wb") as f:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", required=True)
    ap.add_argument("--refs", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--only", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--count", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=1, help="parallel libtv processes")
    ap.add_argument("--canvas", default="")
    ap.add_argument("--timeout", type=int, default=2400, help="seconds per shot (measured 10-15 min)")
    a = ap.parse_args()

    ver = cli_version()
    if ver and ver < MIN_CLI:
        raise SystemExit("libtv %s is too old for MAGI-2 video references (needs >= 1.2.0): "
                         "upgrade with the official install script" % ".".join(map(str, ver)))

    doc = json.loads(Path(a.shots).read_text(encoding="utf-8"))
    refs_dir, out = Path(a.refs), Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    canvas_dir = out / "libtv"
    manifest_p = out / "gen.json"
    manifest = json.loads(manifest_p.read_text(encoding="utf-8")) if manifest_p.is_file() else {"shots": {}}
    only = {s.strip() for s in a.only.split(",") if s.strip()}
    lock = threading.RLock()               # re-entrant: save() is called while holding it

    def save():
        with lock:
            manifest_p.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    uuid = ensure_canvas(canvas_dir, a.canvas or "climbing-%s" % doc["crux_id"], a.timeout)
    manifest["canvas"] = {"uuid": uuid, "url": "https://www.liblib.tv/canvas?projectId=%s" % uuid}
    manifest["model"] = doc.get("model", {})

    # shared keyframe nodes (uploaded once, remembered by name)
    keys = manifest.setdefault("keyframes", {})
    for kname in ("key_peak.jpg", "key_start.jpg"):
        p = refs_dir / kname
        if not p.is_file() or kname in keys:
            continue
        node = "%s-%s" % (doc["crux_id"], kname.split(".")[0])
        upload(canvas_dir, node, p, "image", timeout=a.timeout)
        keys[kname] = node
        save()

    todo = []
    for s in doc["shots"]:
        role = s["role"]
        if only and role not in only:
            continue
        clip = refs_dir / ("%s.mp4" % role)
        if not clip.is_file():
            raise SystemExit("missing reference clip for %s: %s (run make_refs.py)" % (role, clip))
        dst = out / ("%s.mp4" % role)
        phash = hashlib.sha256((s["prompt"] + "|%d" % s["gen_dur"]).encode("utf-8")).hexdigest()[:12]
        done = manifest["shots"].get(role)
        if dst.is_file() and done and not a.force and done.get("prompt_hash") == phash:
            print("skip %s (already generated)" % role)
            continue
        todo.append((s, clip, dst, phash))
    if not todo:
        print("nothing to generate")
        return 0

    def finished_on_canvas(node_name, prompt):
        """A node of this name that already finished this exact prompt (resume after a crash)."""
        r = subprocess.run(["libtv", "node", node_name], cwd=str(canvas_dir), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        objs = json_objects(r.stdout)
        if not objs:
            return None
        d = objs[0].get("data") or {}
        if (d.get("params") or {}).get("prompt") != prompt:
            return None
        url = output_url(objs)
        if not url:
            return None
        return {"url": url, "taskInfo": d.get("taskInfo"),
                "meta": next((n.get("resourceMeta") for n in walk(objs) if n.get("resourceMeta")), None)}

    def work(item):
        s, clip, dst, phash = item
        role = s["role"]
        # a shot that already has a manifest entry gets its own reference node + video node,
        # named by prompt hash: a re-run never collides with the node it replaces
        # (an entry that only holds an error still reserves the plain name on the canvas)
        suffix = "-" + phash[:6] if role in manifest["shots"] else ""
        ref_node = "%s-ref-%s%s" % (doc["crux_id"], role, suffix)
        node_name = role + suffix
        t0 = time.time()
        try:
            done = finished_on_canvas(node_name, s["prompt"]) if suffix else None
            if done is None:
                upload(canvas_dir, ref_node, clip, "video", timeout=a.timeout)
                args = ["node", "create", node_name, "-t", "video",
                        "-s", "model=%s" % MODEL, "-s", "modeType=mixed2video", "-s", "ratio=9:16",
                        "-s", "resolution=1080p", "-s", "duration=%d" % int(s["gen_dur"]), "-s", "count=%d" % a.count,
                        "--left", ref_node]
                for kname, node in keys.items():
                    args += ["--left", node]
                args += ["--prompt", s["prompt"], "--run"]
                r, objs = libtv(args, canvas_dir, a.timeout)
                url = output_url(objs)
                task = find_first(objs, ["taskInfo"])
                meta = next((n.get("resourceMeta") for n in walk(objs) if n.get("resourceMeta")), None)
                if not url:
                    # `node create --run` prints the terminal state before the canvas write-back,
                    # so the result url can be missing here: read it back from the node
                    done = finished_on_canvas(node_name, s["prompt"])
                    if done:
                        url, task, meta = done["url"], done["taskInfo"], done["meta"]
                if not url:                           # still nothing: report what the CLI said
                    err = (r.stderr or "") + (r.stdout or "")
                    m = re.search(r"(API Request Error|创建生成任务失败|error:|校验失败)[^\n]*(\n[^\n]*){0,6}", err)
                    raise RuntimeError("no output url (exit %d): %s" % (r.returncode, (m.group(0) if m else err[-600:])))
                task = find_first(objs, ["taskInfo"])
                meta = next((n.get("resourceMeta") for n in walk(objs) if n.get("resourceMeta")), None)
                reused = False
            else:                                     # already generated on the canvas: just fetch it
                url, task, meta, reused = done["url"], done["taskInfo"], done["meta"], True
            download(url, dst)
            with lock:
                manifest["shots"][role] = {"prompt_hash": phash, "prompt": s["prompt"], "gen_dur": s["gen_dur"],
                                           "angle": s["angle"], "url": url, "file": dst.name,
                                           "duration_s": probe_duration(dst), "node": node_name, "ref_node": ref_node,
                                           "bytes": dst.stat().st_size, "elapsed_s": round(time.time() - t0, 1),
                                           "resourceMeta": meta, "taskInfo": task, "reused_canvas_result": reused}
                save()
            print("%s %-9s %4.0fs  %s  %.2fs" % ("reuse" if reused else "ok", role, time.time() - t0, dst.name,
                                                 manifest["shots"][role]["duration_s"] or 0))
            return True
        except Exception as e:
            with lock:
                manifest["shots"].setdefault(role, {})["error"] = str(e)[-800:]
                save()
            print("FAILED %s: %s" % (role, str(e)[-500:]), file=sys.stderr)
            return False

    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
        results = list(pool.map(work, todo))
    failed = [item[0]["role"] for item, ok in zip(todo, results) if not ok]
    if failed:
        print("failed shots:", ", ".join(failed), file=sys.stderr)
        sys.exit(1)
    print("wrote", manifest_p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
