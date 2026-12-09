#!/usr/bin/env python3
"""Sum provider-reported DSH assistant/message usage without estimating tokens."""

import argparse
from contextlib import contextmanager
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys


METRICS = (
    "uncachedInputTokens",
    "cacheReadTokens",
    "cacheWriteTokens",
    "outputTokens",
    "totalTokens",
)
LIMITATIONS = [
    "Coverage is limited to assistant/message provider usage records in the supplied files.",
    "Deduplication uses only (session id, event id); the first occurrence wins and conflicting duplicates are counted.",
    "No subagent or fork relationship is inferred; totals are not a workspace-wide bill.",
    "Missing ids fall back to path, sequence, or line identity, so fork deduplication can be incomplete; per-session coverage records unstable event ids.",
    "Missing usage fields contribute zero and are counted in per-session coverage; characters are never used to estimate tokens.",
]


def empty_totals():
    return {"calls": 0, **{metric: 0 for metric in METRICS}}


def empty_coverage():
    return {
        "turnsSeen": set(),
        "missingFields": {metric: 0 for metric in METRICS},
        "assistantMessageEvents": 0,
        "usageEvents": 0,
        "missingUsage": 0,
        "duplicatesSkipped": 0,
        "conflictingDuplicates": 0,
        "eventsWithoutStableId": 0,
        "sessionIdFallback": False,
        "sources": [],
    }


def normalize_usage(usage, source, line_number):
    normalized = {}
    missing = []
    for metric in METRICS:
        if metric == "uncachedInputTokens" and "uncachedInputTokens" not in usage:
            value = usage.get("inputTokens")
        else:
            value = usage.get(metric)
        if value is None:
            normalized[metric] = 0
            missing.append(metric)
            continue
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(
                f"{source}:{line_number}: {metric} must be a non-negative integer"
            )
        normalized[metric] = value
    return normalized, missing


def new_session(session_id, coverage):
    return {
        "sessionId": session_id,
        "totals": empty_totals(),
        "coverage": coverage,
    }


def scan_zstd_frames(path):
    """Return compressed frame ranges without implementing a decompressor."""
    frames = []
    file_size = path.stat().st_size
    with path.open("rb") as handle:
        def read_exact(size):
            offset = handle.tell()
            data = handle.read(size)
            if len(data) != size:
                raise ValueError(f"{path}: truncated zstd frame at byte {offset}")
            return data

        def skip_exact(size):
            offset = handle.tell()
            if offset + size > file_size:
                raise ValueError(f"{path}: truncated zstd frame at byte {offset}")
            handle.seek(size, io.SEEK_CUR)

        while handle.tell() < file_size:
            offset = handle.tell()
            magic = int.from_bytes(read_exact(4), "little")
            if 0x184D2A50 <= magic <= 0x184D2A5F:
                skip_size = int.from_bytes(read_exact(4), "little")
                skip_exact(skip_size)
            elif magic == 0xFD2FB528:
                descriptor = read_exact(1)[0]
                if descriptor & 0x08:
                    raise ValueError(f"{path}: reserved zstd frame header bit at byte {offset}")
                single_segment = bool(descriptor & 0x20)
                checksum = bool(descriptor & 0x04)
                dictionary_flag = descriptor & 0x03
                content_size_flag = descriptor >> 6
                if not single_segment:
                    read_exact(1)
                read_exact((0, 1, 2, 4)[dictionary_flag])
                content_size_bytes = (0, 2, 4, 8)[content_size_flag]
                if content_size_flag == 0 and single_segment:
                    content_size_bytes = 1
                read_exact(content_size_bytes)
                while True:
                    block_header = int.from_bytes(read_exact(3), "little")
                    last_block = bool(block_header & 1)
                    block_type = (block_header >> 1) & 0x03
                    block_size = block_header >> 3
                    if block_type in (0, 2):
                        skip_exact(block_size)
                    elif block_type == 1:
                        skip_exact(1)
                    else:
                        raise ValueError(f"{path}: reserved zstd block at byte {handle.tell() - 3}")
                    if last_block:
                        break
                if checksum:
                    read_exact(4)
            else:
                raise ValueError(f"{path}: invalid zstd frame magic at byte {offset}")
            frames.append(
                {
                    "offset": offset,
                    "size": handle.tell() - offset,
                    "skippable": magic != 0xFD2FB528,
                }
            )
    return frames


NODE_ZSTD_SCRIPT = r"""
const fs = require('node:fs');
const zlib = require('node:zlib');
const { once } = require('node:events');
if (typeof zlib.zstdDecompressSync !== 'function') {
  throw new Error('Node 24 with zstdDecompressSync is required');
}
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const fd = fs.openSync(input.path, 'r');
(async () => {
  try {
    for (const [offset, size] of input.frames) {
      const compressed = Buffer.allocUnsafe(size);
      fs.readSync(fd, compressed, 0, size, offset);
      const plain = zlib.zstdDecompressSync(compressed);
      if (!process.stdout.write(plain)) await once(process.stdout, 'drain');
    }
  } finally {
    fs.closeSync(fd);
  }
})().catch((error) => {
  console.error(error && error.message ? error.message : String(error));
  process.exitCode = 1;
});
"""


@contextmanager
def open_session_text(path, backend_choice):
    if path.suffix != ".zstd":
        with path.open("r", encoding="utf-8") as handle:
            yield handle, {"path": str(path), "format": "jsonl"}
        return

    frames = scan_zstd_frames(path)
    selected = backend_choice
    if selected in ("auto", "python"):
        try:
            import zstandard
        except ImportError:
            if selected == "python":
                raise ValueError(
                    f"{path}: Python zstandard is unavailable; no dependency was installed"
                )
            selected = "node"
        else:
            selected = "python"
            with path.open("rb") as raw:
                reader = zstandard.ZstdDecompressor().stream_reader(
                    raw, read_across_frames=True
                )
                with io.TextIOWrapper(reader, encoding="utf-8") as handle:
                    yield handle, {
                        "path": str(path),
                        "format": "zstd",
                        "frames": len(frames),
                        "backend": "python:zstandard",
                    }
            return

    node = shutil.which("node")
    if node is None:
        raise ValueError(
            f"{path}: no Python zstandard and no Node.js backend on PATH; "
            "decompression failed without installing dependencies"
        )
    compressed_frames = [
        [frame["offset"], frame["size"]] for frame in frames if not frame["skippable"]
    ]
    process = subprocess.Popen(
        [node, "-e", NODE_ZSTD_SCRIPT],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    payload = json.dumps(
        {"path": str(path.resolve()), "frames": compressed_frames}
    ).encode("utf-8")
    process.stdin.write(payload)
    process.stdin.close()
    handle = io.TextIOWrapper(process.stdout, encoding="utf-8")
    try:
        yield handle, {
            "path": str(path),
            "format": "zstd",
            "frames": len(frames),
            "backend": "node",
        }
    finally:
        handle.close()
        stderr = process.stderr.read().decode("utf-8", errors="replace").strip()
        return_code = process.wait()
        if return_code != 0:
            raise ValueError(
                f"{path}: Node zstd backend exited {return_code}: "
                f"{stderr or 'unknown decompression error'}"
            )


def process_jsonl(path, args, sessions, seen):
    fallback_id = None
    session = None
    session_key = None
    with open_session_text(path, args.zstd_backend) as (handle, source_coverage):
        source_coverage.update(
            {"records": 0, "usageEvents": 0, "duplicatesSkipped": 0}
        )
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            event = json.loads(line)
            source_coverage["records"] += 1
            if event.get("type") == "session":
                fallback_id = event.get("id")
                session_key = fallback_id or f"path:{path.resolve()}"
                if session_key not in sessions:
                    sessions[session_key] = new_session(fallback_id, empty_coverage())
                session = sessions[session_key]
                session["coverage"]["sessionIdFallback"] = not bool(fallback_id)
                continue
            if event.get("type") != "assistant/message":
                continue
            if session is None:
                session_key = fallback_id or f"path:{path.resolve()}"
                if session_key not in sessions:
                    sessions[session_key] = new_session(fallback_id, empty_coverage())
                session = sessions[session_key]
                session["coverage"]["sessionIdFallback"] = not bool(fallback_id)
            coverage = session["coverage"]
            coverage["assistantMessageEvents"] += 1
            data = event.get("data")
            if not isinstance(data, dict):
                coverage["missingUsage"] += 1
                continue
            turn = data.get("turn")
            if isinstance(turn, int):
                coverage["turnsSeen"].add(turn)
            if args.turn is not None and turn != args.turn:
                continue
            usage = data.get("usage")
            if not isinstance(usage, dict):
                coverage["missingUsage"] += 1
                continue
            normalized, missing = normalize_usage(usage, path, line_number)
            message = data.get("message")
            if not isinstance(message, dict):
                message = {}
            event_id = event.get("id") or data.get("eventId") or message.get("id")
            if event_id is None and event.get("seq") is not None:
                event_id = f"seq:{event['seq']}"
            if event_id is None:
                event_id = f"unstable:{path.resolve()}:{line_number}"
                coverage["eventsWithoutStableId"] += 1
            dedup_key = (session_key, str(event_id))
            previous = seen.get(dedup_key)
            if previous is not None:
                coverage["duplicatesSkipped"] += 1
                source_coverage["duplicatesSkipped"] += 1
                if previous != (turn, normalized):
                    coverage["conflictingDuplicates"] += 1
                continue
            seen[dedup_key] = (turn, normalized)
            session["totals"]["calls"] += 1
            for metric in METRICS:
                session["totals"][metric] += normalized[metric]
            for metric in missing:
                coverage["missingFields"][metric] += 1
            coverage["usageEvents"] += 1
            source_coverage["usageEvents"] += 1
    if session is not None:
        session["coverage"]["sources"].append(source_coverage)


def finalize(sessions, input_files):
    session_reports = []
    totals = empty_totals()
    for session in sessions.values():
        coverage = session["coverage"]
        coverage["turnsSeen"] = sorted(coverage["turnsSeen"])
        session_reports.append(session)
        for key in totals:
            totals[key] += session["totals"][key]
    return {
        "totals": totals,
        "sessions": session_reports,
        "coverage": {
            "inputFiles": input_files,
            "duplicateEventsSkipped": sum(
                item["coverage"]["duplicatesSkipped"] for item in session_reports
            ),
            "conflictingDuplicateEvents": sum(
                item["coverage"]["conflictingDuplicates"] for item in session_reports
            ),
            "limitations": LIMITATIONS,
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--turn", type=int, help="only sum data.turn equal to this value")
    parser.add_argument(
        "--zstd-backend",
        choices=("auto", "python", "node"),
        default="auto",
        help="zstd decompressor: existing Python zstandard or local Node 24 (default: auto)",
    )
    args = parser.parse_args(argv)
    sessions = {}
    seen = {}
    try:
        for path in args.paths:
            process_jsonl(path, args, sessions, seen)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
        parser.exit(2, f"session_token_usage: {error}\n")
    json.dump(finalize(sessions, len(args.paths)), sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
