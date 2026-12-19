"""Remote HyperFrames render nodes configured by the local runtime environment."""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import posixpath
import subprocess
import tarfile
import time
import uuid


SSH_OPTIONS = [
    "-o", "BatchMode=yes", "-o", "ServerAliveInterval=30",
    "-o", "ServerAliveCountMax=20", "-o", "ConnectTimeout=20",
]
EXCLUDED_PARTS = {".hyperframes", "renders", "snapshots", "verify", "frames"}
EXCLUDED_FILES = {"final.mp4", "hf_last.log", "hf_last_attempt1.log", "hf_last_attempt2.log"}


def selected_node(environ=None):
    env = os.environ if environ is None else environ
    return env.get("CLIMBING_HF_NODE", "local").strip() or "local"


def remote_enabled(environ=None):
    return selected_node(environ) != "local"


def identity(environ=None, version=None):
    env = os.environ if environ is None else environ
    return "%s@%s" % (selected_node(env), version or env.get("HF_VERSION", "unknown"))


def project_root(cwd):
    path = Path(cwd).resolve()
    if path.parent.name in ("segments", "work"):
        return path.parent.parent
    for candidate in (path, *path.parents):
        if (candidate / "assets" / "identity.json").is_file():
            return candidate
    return path


def pin_render_context(cwd, node, version):
    root = project_root(cwd)
    context = root / "work" / "hf-render-context.json"
    expected = {"schema": "climbing_hf_render_context_v1", "node": node, "version": version}
    if context.is_file():
        try:
            actual = json.loads(context.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise RuntimeError("HF 渲染节点记录不可读：%s" % context) from exc
        if actual != expected:
            raise RuntimeError(
                "同一项目已固定 %s@%s，本次请求 %s@%s；另建项目目录后再换节点或版本"
                % (actual.get("node"), actual.get("version"), node, version))
        return context
    previous_versions = set()
    for meta in root.glob("segments/*/meta.json"):
        try:
            document = json.loads(meta.read_text(encoding="utf-8"))
            previous = document.get("hyperframes", {}).get("version")
            if previous:
                previous_versions.add(previous)
        except (OSError, ValueError, AttributeError):
            continue
    if previous_versions and (node != "local" or previous_versions != {version}):
        raise RuntimeError(
            "旧项目已有本机 ready 段（HF %s），本次请求 %s@%s；另建项目目录后再换节点或版本"
            % (", ".join(sorted(previous_versions)), node, version))
    context.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(str(context), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return pin_render_context(cwd, node, version)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(expected, handle, ensure_ascii=False, separators=(",", ":"))
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    return context


def node_config(environ=None):
    env = os.environ if environ is None else environ
    name = selected_node(env)
    if name == "local":
        raise ValueError("local 节点没有远程配置")
    prefix = "CLIMBING_HF_" + re.sub(r"[^A-Za-z0-9]", "_", name).upper() + "_"
    host = env.get(prefix + "SSH", "").strip()
    browser = env.get(prefix + "BROWSER", "").strip()
    if not host or not browser:
        raise ValueError("节点 %s 缺少 %sSSH / %sBROWSER" % (name, prefix, prefix))
    try:
        lanes = int(env.get(prefix + "LANES", "2"))
    except ValueError as exc:
        raise ValueError("%sLANES 必须是正整数" % prefix) from exc
    if not 1 <= lanes <= 32:
        raise ValueError("%sLANES 必须在 1–32" % prefix)
    gpu = env.get(prefix + "GPU", "gpu").strip().lower()
    if gpu not in ("gpu", "none"):
        raise ValueError("%sGPU 只接受 gpu 或 none" % prefix)
    max_load1 = env.get(prefix + "MAX_LOAD1", "").strip()
    max_gpu = env.get(prefix + "MAX_GPU", "").strip()
    try:
        if max_load1:
            max_load1 = str(float(max_load1))
        if max_gpu:
            gpu_limit = int(max_gpu)
            if not 0 <= gpu_limit <= 100:
                raise ValueError
            max_gpu = str(gpu_limit)
    except ValueError as exc:
        raise ValueError("节点负载阈值必须是数字，GPU 阈值须为 0–100 的整数") from exc
    return {
        "name": name, "host": host, "browser": browser,
        "root": env.get(prefix + "ROOT", "~/.climbing-hf").strip() or "~/.climbing-hf",
        "home": env.get(prefix + "HOME", "").strip(),
        "npx": env.get(prefix + "NPX", "npx").strip() or "npx",
        "path": env.get(prefix + "PATH", "").strip(),
        "lanes": lanes, "gpu": gpu,
        "max_load1": max_load1, "max_gpu": max_gpu,
    }


def _ssh(host, command, timeout=60, stdin=None):
    data = stdin.encode("utf-8") if isinstance(stdin, str) else stdin
    result = subprocess.run(
        ["ssh", *SSH_OPTIONS, host, command], input=data, capture_output=True,
        timeout=timeout, check=False,
    )
    return subprocess.CompletedProcess(
        result.args, result.returncode,
        (result.stdout or b"").decode("utf-8", "replace"),
        (result.stderr or b"").decode("utf-8", "replace"),
    )


def remote_home(config):
    result = _ssh(config["host"], 'printf %s "$HOME"')
    home = result.stdout.strip()
    if result.returncode or not home.startswith("/"):
        raise RuntimeError("无法解析远程 HOME：%s" % result.stderr[-500:])
    return home


def remote_root(config):
    home = remote_home(config)
    root = config["root"]
    if root == "~":
        return home
    if root.startswith("~/"):
        return home + root[1:]
    if not root.startswith("/"):
        raise ValueError("远程 ROOT 必须是绝对路径或 ~/ 路径")
    return root


def prepare_output(cwd, hf_args, job_id):
    args = list(hf_args)
    if not args or args[0] != "render":
        raise ValueError("只有 render 子命令可以路由到远程节点")
    local_output = None
    cleaned = [args[0]]
    index = 1
    while index < len(args):
        item = args[index]
        if item in ("-o", "--output"):
            if index + 1 >= len(args):
                raise ValueError("render 的 %s 缺输出路径" % item)
            value = Path(args[index + 1])
            local_output = value.resolve() if value.is_absolute() else (Path(cwd) / value).resolve()
            index += 2
            continue
        cleaned.append(item)
        index += 1
    if local_output is None:
        if "--format" in cleaned and cleaned[cleaned.index("--format") + 1] != "mp4":
            raise ValueError("远程非 MP4 渲染必须显式传 -o")
        local_output = Path(cwd).resolve() / "renders" / ("remote-%s.mp4" % job_id)
    flags = []
    for item in cleaned:
        if item in ("--gpu", "--no-gpu", "--browser-gpu") or item.startswith("--browser-gpu="):
            continue
        flags.append(item)
    return local_output, flags


def node_gpu_args(config):
    return ["--gpu", "--browser-gpu"] if config["gpu"] == "gpu" else ["--no-gpu"]


def load_guard(config):
    if not config["max_load1"] and not config["max_gpu"]:
        return ""
    lines = ["for attempt in $(seq 1 240); do", "  READY=1"]
    if config["max_load1"]:
        lines.append(
            "  awk 'BEGIN{exit !($1 < %s)}' /proc/loadavg || READY=0" % config["max_load1"])
    if config["max_gpu"]:
        lines.extend([
            "  GPU=$(nvidia-smi --query-gpu=utilization.gpu --format=csv,noheader,nounits | head -1)",
            "  [ \"${GPU:-100}\" -lt %s ] || READY=0" % config["max_gpu"],
        ])
    lines.extend([
        "  [ \"$READY\" -eq 1 ] && break",
        "  [ \"$attempt\" -lt 240 ] || { echo 'render node remained busy' >&2; exit 75; }",
        "  sleep 15", "done",
    ])
    return "\n".join(lines)


def remote_script(config, version, job_root, remote_cwd, remote_out, hf_args, cache, lock, timeout):
    job = shlex.quote(job_root)
    env_lines = [
        "umask 022",
        "export HYPERFRAMES_CACHE_DIR=%s HYPERFRAMES_RENDER_LOCK=off" % shlex.quote(cache),
        "export HYPERFRAMES_BROWSER_PATH=%s PRODUCER_HEADLESS_SHELL_PATH=%s" % (
            shlex.quote(config["browser"]), shlex.quote(config["browser"])),
        "export DO_NOT_TRACK=1 NO_TELEMETRY=1 PRODUCER_PAGE_NAVIGATION_TIMEOUT_MS=120000",
    ]
    if config["home"]:
        env_lines.insert(1, "export HOME=%s" % shlex.quote(config["home"]))
    if config["path"]:
        env_lines.append("export PATH=%s:\"$PATH\"" % shlex.quote(config["path"]))
    command = [config["npx"], "--yes", "hyperframes@%s" % version, *hf_args, "-o", remote_out]
    quoted_command = " ".join(shlex.quote(str(item)) for item in command)
    return """set -u
umask 022
mkdir -p {job}/out {cache_parent} {lock_parent}
chmod go-w {cache_parent} 2>/dev/null || true
cat > {job}/run.sh <<'EOS'
#!/bin/bash
umask 022
{env_lines}
cd {remote_cwd}
echo "start $(date -Is)" > {job}/status
S=$(date +%s)
finish() {{ RC=$?; echo "end $(date -Is) rc=$RC wall=$(( $(date +%s) - S ))s" >> {job}/status; }}
trap finish EXIT
{guard}
flock -w {wait} {lock} timeout {timeout}s nice -n 10 {command} < /dev/null > {job}/render.log 2>&1
EOS
chmod +x {job}/run.sh
setsid -f bash {job}/run.sh < /dev/null > /dev/null 2>&1 && echo LAUNCHED
""".format(
        job=job, cache_parent=shlex.quote(posixpath.dirname(cache)),
        lock_parent=shlex.quote(posixpath.dirname(lock)), env_lines="\n".join(env_lines),
        remote_cwd=shlex.quote(remote_cwd), guard=load_guard(config), wait=timeout + 3600,
        lock=shlex.quote(lock), timeout=timeout, command=quoted_command,
    )


def upload(cwd, config, remote_cwd):
    host = config["host"]
    made = _ssh(host, "mkdir -p %s" % shlex.quote(remote_cwd), timeout=120)
    if made.returncode:
        raise RuntimeError("无法创建远程渲染目录：%s" % made.stderr[-800:])
    process = subprocess.Popen(
        ["ssh", *SSH_OPTIONS, host, "tar -C %s -xf -" % shlex.quote(remote_cwd)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        with tarfile.open(fileobj=process.stdin, mode="w|") as archive:
            for item in sorted(Path(cwd).rglob("*")):
                relative = item.relative_to(cwd)
                if any(part in EXCLUDED_PARTS for part in relative.parts):
                    continue
                if item.name in EXCLUDED_FILES or item.is_symlink() or not item.is_file():
                    continue
                archive.add(str(item), arcname=relative.as_posix(), recursive=False)
        process.stdin.close()
        stderr = process.stderr.read().decode("utf-8", "replace")
        process.stdout.read()
        code = process.wait(timeout=120)
    except Exception:
        process.kill()
        process.wait()
        raise
    if code:
        raise RuntimeError("上传渲染合成失败：%s" % stderr[-800:])


def pull_output(config, remote_out, local_output):
    local_output = Path(local_output)
    local_output.parent.mkdir(parents=True, exist_ok=True)
    partial = local_output.with_name(local_output.name + ".remote-partial")
    partial.unlink(missing_ok=True)
    result = subprocess.run(
        ["scp", "-q", *SSH_OPTIONS, "%s:%s" % (config["host"], shlex.quote(remote_out)), str(partial)],
        capture_output=True, timeout=600, check=False,
    )
    if result.returncode or not partial.is_file() or partial.stat().st_size == 0:
        partial.unlink(missing_ok=True)
        raise RuntimeError("回传渲染产物失败：%s" % result.stderr.decode("utf-8", "replace")[-800:])
    partial.replace(local_output)


def render_remote(cwd, hf_args, version, timeout=900, environ=None):
    env = os.environ if environ is None else environ
    config = node_config(env)
    pin_render_context(cwd, config["name"], version)
    job_id = uuid.uuid4().hex[:16]
    root = remote_root(config)
    job_root = "%s/jobs/%s" % (root, job_id)
    remote_cwd = job_root + "/work"
    local_output, clean_args = prepare_output(cwd, hf_args, job_id)
    remote_out = job_root + "/out/render" + local_output.suffix
    remote_args = [*clean_args, *node_gpu_args(config)]
    lane = int(hashlib.sha1(job_id.encode("ascii")).hexdigest(), 16) % config["lanes"]
    cache = "%s/cache/lane-%d" % (root, lane)
    lock = "%s/lanes/lane-%d.lock" % (root, lane)
    started = time.monotonic()
    try:
        upload(cwd, config, remote_cwd)
        script = remote_script(
            config, version, job_root, remote_cwd, remote_out, remote_args,
            cache, lock, timeout,
        )
        launched = _ssh(config["host"], "bash -s", timeout=120, stdin=script)
        if launched.returncode or "LAUNCHED" not in launched.stdout:
            return 1, "远程渲染启动失败：%s%s" % (launched.stdout[-500:], launched.stderr[-1000:])
        status = job_root + "/status"
        while time.monotonic() - started < timeout + 3700:
            time.sleep(5)
            probe = _ssh(config["host"], "tail -1 %s 2>/dev/null || true" % shlex.quote(status))
            line = probe.stdout.strip()
            if not line.startswith("end "):
                continue
            log_result = _ssh(config["host"], "cat %s 2>/dev/null || true" % shlex.quote(job_root + "/render.log"))
            match = re.search(r"rc=(\d+)", line)
            code = int(match.group(1)) if match else 1
            text = "[hf-node] %s@%s %s\n%s" % (config["name"], version, line, log_result.stdout)
            if code == 0:
                pull_output(config, remote_out, local_output)
                text += "\n[hf-node] output=%s wall=%.1fs" % (local_output, time.monotonic() - started)
            return code, text
        return 124, "[hf-node] 远程渲染轮询超时（%ss）" % (timeout + 3700)
    finally:
        _ssh(config["host"], "rm -rf %s" % shlex.quote(job_root), timeout=120)
