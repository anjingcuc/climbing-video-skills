# -*- coding: utf-8 -*-
"""Unified CLI for the climbing technique narration skill."""
from __future__ import annotations

import argparse
import json
import sys

from audio_preview import AudioPreviewError, create_audio_preview
from engine_adapter import AdapterError, run_book_pages, run_tts
from narration_script import NarrationScriptError, write_narration_script


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    book = commands.add_parser("book-pages", help="extract legal climbing-book source pages")
    book.add_argument("books_dir", help="project-provided legal climbing-books directory")
    # action="extend": a repeated --keyword/--tech adds terms instead of
    # # replacing the previous ones (the last occurrence used to win silently)
    book.add_argument("--tech", nargs="*", default=[], action="extend",
                      help="technique ids understood by the shared engine (repeatable)")
    book.add_argument("--keyword", nargs="*", default=[], action="extend",
                      help="additional literal search terms (repeatable)")
    book.add_argument("-o", "--output", required=True, help="raw_extracts.md output")
    book.add_argument("--pages", type=int, default=1, help="context pages around each hit")
    book.add_argument("--max-hits-per-book", type=int, default=8)

    script = commands.add_parser("narration-script", help="build ordered cues without estimated timing")
    script.add_argument("principle", help="distilled principle.json")
    script.add_argument("-o", "--output", required=True, help="pre-TTS narration.json")

    tts = commands.add_parser("tts", help="synthesize all cues through shared IndexTTS2 engine")
    tts.add_argument("narration", help="pre-TTS narration.json")
    tts.add_argument("--repo", default=None, help="project IndexTTS repo; or CLIMBING_INDEX_TTS_REPO")
    tts.add_argument("--out-dir", required=True, help="ref.wav, cue WAVs and enriched manifest directory")
    tts.add_argument("--device", choices=["auto", "cpu", "cuda"], default="auto")
    tts.add_argument("--speed", type=float, default=None,
                     help="narration tempo >1 = faster (default CLIMBING_TTS_SPEED or 1.15)")
    tts.add_argument("--keep-silence", action="store_true",
                     help="keep the leading/trailing silence of every synthesized cue")

    preview = commands.add_parser("audio-preview", help="mix a complete standalone narration preview")
    preview.add_argument("enriched", help="TTS narration_enriched.json")
    preview.add_argument("--out-dir", default=None, help="default: enriched manifest directory")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "book-pages":
            run_book_pages(
                args.books_dir, args.output, args.tech, args.keyword,
                args.pages, args.max_hits_per_book,
            )
        elif args.command == "narration-script":
            cues = write_narration_script(args.principle, args.output)
            print(f"wrote {args.output} ({len(cues)} cues; no estimated timing)")
        elif args.command == "tts":
            enriched = run_tts(args.narration, args.repo, args.out_dir, args.device,
                               speed=args.speed, keep_silence=args.keep_silence)
            print(f"wrote and validated {enriched}")
        elif args.command == "audio-preview":
            timed, preview, timed_path = create_audio_preview(args.enriched, args.out_dir)
            print(f"wrote {timed_path} and {preview} ({len(timed)} cues, {timed[-1]['end']:.3f}s)")
        return 0
    except (AdapterError, AudioPreviewError, NarrationScriptError, json.JSONDecodeError, OSError) as exc:
        parser.exit(2, f"error: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
