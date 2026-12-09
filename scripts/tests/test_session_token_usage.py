import base64
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "session_token_usage.py"
ZSTD_FRAMES = (
    "KLUv/SDbTQQAsogaGnBL22Dye9XUWjN1I3drBVYl7VgkeTzpB/9MR2uNgIl26l+v9BsY3cIiEEV+Acwz2kQy9FrQOcv1a0+S+h0VlkitPstrq/lhXrH8+x6UeRVAI20+zHo0Qapd/I6N5835HaXDvPz8Low+CwoARBEmKV7CIefgpRs8XMMZjaIAmrcwVRl3zSc=",
    "KLUv/SDPPQQAUogaHXBFbQOAoE0rDY1sg+aQbd4rwlcP5iBaSROgErAIgdbaQUiyU/96pZ/RRipROKmH38DgeZWREL2WNRxdIInsOsP1a0+S+t0oAccfdIa/A79q9Rk+O8/P4BvKv6simVUR9GYzYs7jdQHoswkARBHGK15wEr2ZGU7K6JxzsNUbfJYZQkEB",
)


def session_event(session_id):
    return {"type": "session", "id": session_id, "version": 4}


def usage_event(event_id, turn, usage, seq):
    return {
        "type": "assistant/message",
        "seq": seq,
        "data": {
            "turn": turn,
            "message": {"id": event_id, "role": "assistant"},
            "usage": usage,
        },
    }


class SessionTokenUsageCliTest(unittest.TestCase):
    def run_cli(self, *arguments):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *map(str, arguments)],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def write_jsonl(self, path, events):
        path.write_text(
            "".join(json.dumps(event) + "\n" for event in events), encoding="utf-8"
        )

    def write_zstd(self, path):
        path.write_bytes(b"".join(base64.b64decode(frame) for frame in ZSTD_FRAMES))

    def test_plain_jsonl_normalizes_usage_and_filters_turn(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "one.jsonl"
            self.write_jsonl(
                path,
                [
                    session_event("s1"),
                    usage_event(
                        "m1",
                        1,
                        {
                            "inputTokens": 10,
                            "cacheReadTokens": 20,
                            "outputTokens": 3,
                            "totalTokens": 33,
                        },
                        1,
                    ),
                    usage_event(
                        "m2",
                        2,
                        {
                            "uncachedInputTokens": 4,
                            "cacheReadTokens": 6,
                            "cacheWriteTokens": 8,
                            "outputTokens": 2,
                            "totalTokens": 20,
                        },
                        2,
                    ),
                ],
            )

            result = self.run_cli(path, "--turn", 1)

            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(
                report["totals"],
                {
                    "calls": 1,
                    "uncachedInputTokens": 10,
                    "cacheReadTokens": 20,
                    "cacheWriteTokens": 0,
                    "outputTokens": 3,
                    "totalTokens": 33,
                },
            )
            self.assertEqual(report["sessions"][0]["sessionId"], "s1")
            self.assertEqual(report["sessions"][0]["totals"], report["totals"])
            coverage = report["sessions"][0]["coverage"]
            self.assertEqual(coverage["turnsSeen"], [1, 2])
            self.assertEqual(coverage["missingFields"]["cacheWriteTokens"], 1)
            self.assertEqual(coverage["sources"][0]["format"], "jsonl")

    def test_multiple_sessions_deduplicate_fork_events_by_session_and_event_id(self):
        def usage(value):
            return {
                "inputTokens": value,
                "outputTokens": value // 10,
                "totalTokens": value + value // 10,
            }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "original.jsonl"
            fork = root / "fork.jsonl"
            other = root / "other.jsonl"
            self.write_jsonl(
                original,
                [
                    session_event("shared"),
                    usage_event("m1", 1, usage(10), 1),
                    usage_event("ma", 1, usage(20), 2),
                ],
            )
            self.write_jsonl(
                fork,
                [
                    session_event("shared"),
                    usage_event("m1", 1, usage(10), 1),
                    usage_event("m2", 1, usage(30), 2),
                ],
            )
            self.write_jsonl(
                other,
                [session_event("other"), usage_event("m1", 1, usage(40), 1)],
            )

            result = self.run_cli(original, fork, original, other)

            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["totals"]["calls"], 4)
            self.assertEqual(report["totals"]["uncachedInputTokens"], 100)
            self.assertEqual(report["totals"]["outputTokens"], 10)
            self.assertEqual(report["totals"]["totalTokens"], 110)
            self.assertEqual(report["coverage"]["duplicateEventsSkipped"], 3)
            by_id = {item["sessionId"]: item for item in report["sessions"]}
            self.assertEqual(by_id["shared"]["totals"]["calls"], 3)
            self.assertEqual(by_id["other"]["totals"]["calls"], 1)
            self.assertEqual(len(by_id["shared"]["coverage"]["sources"]), 3)
            self.assertEqual(by_id["shared"]["coverage"]["duplicatesSkipped"], 3)

    def test_standard_concatenated_zstd_frames_are_all_read(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "session.v4.jsonl.zstd"
            self.write_zstd(path)

            result = self.run_cli(path)

            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["totals"]["calls"], 2)
            self.assertEqual(report["totals"]["uncachedInputTokens"], 30)
            self.assertEqual(report["totals"]["cacheReadTokens"], 12)
            self.assertEqual(report["totals"]["cacheWriteTokens"], 2)
            self.assertEqual(report["totals"]["outputTokens"], 3)
            self.assertEqual(report["totals"]["totalTokens"], 47)
            source = report["sessions"][0]["coverage"]["sources"][0]
            self.assertEqual(source["format"], "zstd")
            self.assertEqual(source["frames"], 2)

    def test_session_without_provider_calls_is_retained_with_zero_totals(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "empty.jsonl"
            self.write_jsonl(path, [session_event("empty")])

            result = self.run_cli(path)

            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["totals"]["calls"], 0)
            self.assertEqual(len(report["sessions"]), 1)
            self.assertEqual(report["sessions"][0]["sessionId"], "empty")
            self.assertEqual(report["sessions"][0]["totals"]["calls"], 0)
            self.assertEqual(len(report["sessions"][0]["coverage"]["sources"]), 1)

    @unittest.skipUnless(shutil.which("node"), "Node.js is not on PATH")
    def test_node24_backend_decodes_python_scanned_concatenated_frames(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "session.v4.jsonl.zstd"
            self.write_zstd(path)

            result = self.run_cli(path, "--zstd-backend", "node")

            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["totals"]["calls"], 2)
            self.assertEqual(report["totals"]["totalTokens"], 47)
            source = report["sessions"][0]["coverage"]["sources"][0]
            self.assertEqual(source["backend"], "node")
            self.assertEqual(source["frames"], 2)


if __name__ == "__main__":
    unittest.main()
