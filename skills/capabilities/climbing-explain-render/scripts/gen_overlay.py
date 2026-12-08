"""Public analysis-style renderer; shares the base flow, tokens and hf launcher."""
import sys

from gen_explainer import finalize_segment, main as _main


def main():
    if "--style" not in sys.argv:
        sys.argv.extend(["--style", "analysis"])
    elif sys.argv[sys.argv.index("--style") + 1] != "analysis":
        raise SystemExit("gen_overlay.py only renders --style analysis")
    _main()


if __name__ == "__main__":
    main()
