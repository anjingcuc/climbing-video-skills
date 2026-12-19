"""The suite's shared HyperFrames launcher.

Default: 0.10.45. Override with --version or HF_VERSION. A cached package is
called through node; npx is only the installation fallback. Render jobs can use
a remote node from the local environment file; check and snapshot stay local.
A browser-startup failure gets one bounded retry with an installed browser and
software ANGLE. Composition/layout errors return immediately.
"""
import argparse
import glob
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

DEFAULT_HF_VERSION = "0.10.45"
STARTUP_MARKERS = (
    "0x800700e8", "windows refused to start the browser", "networkservice",
    "failed to launch chrome", "chrome exited before", "browser process exited",
    "checking browser",
)


def parse_env_file(path):
    values = {}
    for raw in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def local_environ(environ=None, explicit_file=None, cwd=None):
    process = dict(os.environ if environ is None else environ)
    files = []
    selected = explicit_file or process.get("CLIMBING_HF_ENV")
    if selected and selected == os.devnull:
        files = []
    elif selected:
        files = [Path(selected)]
        if not files[0].is_file():
            raise ValueError("CLIMBING_HF_ENV 文件不存在：%s" % files[0])
    elif process.get("CLIMBING_WORKSPACE"):
        workspace = Path(process["CLIMBING_WORKSPACE"])
        files = [workspace / ".env", workspace / "hf-render.env"]
    else:
        start = Path(cwd or os.getcwd()).resolve()
        for candidate in (start, *start.parents):
            if (candidate / "hf-render.env").is_file():
                files = [candidate / ".env", candidate / "hf-render.env"]
                break
            if (candidate / "runs").is_dir() and (candidate / ".env").is_file():
                files = [candidate / ".env"]
                break
    values = {}
    for path in files:
        if path.is_file():
            values.update(parse_env_file(path))
    values.update(process)
    return values


def selected_version(environ=None, explicit=None):
    env = local_environ() if environ is None else environ
    version = explicit or env.get("HF_VERSION") or DEFAULT_HF_VERSION
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("HyperFrames version must be x.y.z: %r" % version)
    return version


def cached_bin(version, environ=None):
    env = local_environ() if environ is None else environ
    override = env.get("HYPERFRAMES_BIN")
    if override and Path(override).is_file():
        return Path(override)
    local = env.get("LOCALAPPDATA")
    if not local:
        return None
    pattern = str(Path(local) / "npm-cache" / "_npx" / "*" / "node_modules" / "hyperframes" / "package.json")
    for package_json in glob.glob(pattern):
        try:
            package = Path(package_json)
            if json.loads(package.read_text(encoding="utf-8")).get("version") != version:
                continue
            binary = package.parent / "bin" / "hyperframes.mjs"
            if binary.is_file():
                return binary
        except (OSError, ValueError):
            continue
    return None


def system_browser(explicit=None, environ=None):
    env = local_environ() if environ is None else environ
    candidates = [explicit, env.get("HYPERFRAMES_BROWSER_PATH")]
    roots = [env.get("PROGRAMFILES"), env.get("PROGRAMFILES(X86)"), env.get("LOCALAPPDATA")]
    relatives = (
        ("Google", "Chrome", "Application", "chrome.exe"),
        ("Microsoft", "Edge", "Application", "msedge.exe"),
        ("Chromium", "Application", "chrome.exe"),
    )
    for root in roots:
        if root:
            candidates.extend(str(Path(root).joinpath(*parts)) for parts in relatives)
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate))
    for name in ("chrome", "chrome.exe", "msedge", "msedge.exe", "chromium"):
        found = shutil.which(name)
        if found:
            return found
    return None


def is_startup_failure(returncode, log_text):
    if returncode == 0:
        return False
    text = log_text.lower()
    return any(marker in text for marker in STARTUP_MARKERS)


def command_for(binary, version, hf_args, software=False, environ=None, node_bin=None):
    env = os.environ if environ is None else environ
    suffix_args = hf_args + (["--browser-gpu=software"] if software and "--gpu" not in hf_args else [])
    if binary is not None:
        node = node_bin or shutil.which("node") or "node"
        return [node, str(binary), *suffix_args]
    npx = shutil.which("npx") or "npx"
    command = [npx, "--yes", "hyperframes@%s" % version, *suffix_args]
    if os.name == "nt":
        return [env.get("COMSPEC", "cmd.exe"), "/d", "/s", "/c", subprocess.list2cmdline(command)]
    return command


def run_once(cwd, command, log_path, browser_path=None, timeout=900, environ=None):
    env = dict(os.environ if environ is None else environ)
    if os.name == "nt":
        env.setdefault("PRODUCER_WINDOWS_BEGINFRAME", "true")
    if browser_path:
        env["HYPERFRAMES_BROWSER_PATH"] = browser_path
    try:
        result = subprocess.run(
            command, cwd=str(cwd), env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
        )
        text = (result.stdout or "") + (("\n" + result.stderr) if result.stderr else "")
        code = result.returncode
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        text = stdout + "\n" + stderr + "\nHyperFrames attempt timed out after %ss" % timeout
        code = 124
    log_path.write_text(text, encoding="utf-8")
    return code, text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cwd", default=".")
    parser.add_argument("--version", default=None, help="x.y.z; otherwise HF_VERSION or 0.10.45")
    parser.add_argument("--bin", dest="binary", default=None, help="explicit hyperframes.mjs")
    parser.add_argument("--node-bin", default=None, help="local Node.js executable")
    parser.add_argument("--env-file", default=None, help="local HF environment file")
    parser.add_argument("--browser", default=None, help="browser used on the startup retry")
    parser.add_argument("--timeout", type=int, default=900, help="seconds per attempt")
    parser.add_argument("--tail", type=int, default=60)
    parser.add_argument("args", nargs=argparse.REMAINDER, help="HyperFrames args after --")
    args = parser.parse_args()
    try:
        env = local_environ(explicit_file=args.env_file, cwd=args.cwd)
        version = selected_version(env, args.version)
    except ValueError as exc:
        parser.error(str(exc))
    hf_args = [item for item in args.args if item != "--"] or ["check"]
    cwd = Path(args.cwd).resolve()
    if not cwd.is_dir():
        parser.error("--cwd is not a directory: %s" % cwd)
    binary = Path(args.binary) if args.binary else cached_bin(version, env)
    if binary is not None and not binary.is_file():
        parser.error("--bin is not a file: %s" % binary)
    browser = system_browser(args.browser, env)
    logs = []
    final_code = 1
    if hf_args[0] == "render":
        import hf_node
        if hf_node.remote_enabled(env):
            try:
                code, text = hf_node.render_remote(
                    cwd, hf_args, version, timeout=args.timeout, environ=env)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                code, text = 1, "[hf-node] %s: %s" % (type(exc).__name__, exc)
            logs.append("[hf.py] version=%s node=%s exit=%d\n%s" % (
                version, hf_node.selected_node(env), code, text))
            final_code = code
            combined = "\n[hf.py] retry log boundary\n".join(logs)
            (cwd / "hf_last_attempt1.log").write_text(text, encoding="utf-8")
            (cwd / "hf_last.log").write_text(combined, encoding="utf-8")
            print("\n".join(combined.splitlines()[-args.tail:]))
            raise SystemExit(final_code)
        try:
            hf_node.pin_render_context(cwd, "local", version)
        except RuntimeError as exc:
            text = "[hf-node] %s" % exc
            combined = "[hf.py] version=%s node=local exit=1\n%s" % (version, text)
            (cwd / "hf_last_attempt1.log").write_text(text, encoding="utf-8")
            (cwd / "hf_last.log").write_text(combined, encoding="utf-8")
            print(combined)
            raise SystemExit(1)
    for attempt in (1, 2):
        command = command_for(
            binary, version, hf_args, software=(attempt == 2), environ=env,
            node_bin=args.node_bin)
        code, text = run_once(
            cwd, command, cwd / ("hf_last_attempt%d.log" % attempt),
            browser_path=(browser if attempt == 2 else None), timeout=args.timeout,
            environ=env)
        logs.append("[hf.py] version=%s attempt=%d exit=%d\n%s" % (version, attempt, code, text))
        final_code = code
        if attempt == 1 and is_startup_failure(code, text):
            print("[hf.py] browser startup failed; retry once with installed browser + software ANGLE")
            continue
        break
    combined = "\n[hf.py] retry log boundary\n".join(logs)
    (cwd / "hf_last.log").write_text(combined, encoding="utf-8")
    print("\n".join(combined.splitlines()[-args.tail:]))
    raise SystemExit(final_code)


if __name__ == "__main__":
    main()
