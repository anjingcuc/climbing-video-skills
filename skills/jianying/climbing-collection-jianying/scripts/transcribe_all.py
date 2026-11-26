# -*- coding: utf-8 -*-
"""transcribe_all.py — batch transcribe climbing videos (funasr text +
whisper timing via the climb repo), with the torch2.6/pyannote fix.

Usage: python transcribe_all.py <videos_dir> <work_dir> [--dict DICT.md]
Writes work_dir/words_<stem>.json (+ .raw.json cache). Skips done files.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(r"D:\workspace\climbing-videos\climbing-pose-analysis-repo\scripts")
PY = r"C:\Users\anjing\Miniconda3\envs\climb\python.exe"
ENV = dict(os.environ,
           HF_ENDPOINT="https://hf-mirror.com",
           TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD="1")


def main():
    vid, work = Path(sys.argv[1]), Path(sys.argv[2])
    dict_path = (Path(sys.argv[sys.argv.index("--dict") + 1])
                 if "--dict" in sys.argv else None)
    work.mkdir(parents=True, exist_ok=True)
    for f in sorted(vid.glob("*.mp4")):
        dst = work / ("words_%s.json" % f.stem)
        if dst.exists():
            print("skip", f.name)
            continue
        t0 = time.time()
        cmd = [PY, str(REPO / "transcribe.py"), str(f), "-o", str(dst)]
        if dict_path:
            cmd += ["--dict", str(dict_path)]
        r = subprocess.run(cmd, cwd=str(REPO), capture_output=True,
                           text=True, encoding="utf-8", env=ENV)
        status = "ok" if dst.exists() else "FAIL"
        tail = (r.stdout.strip().splitlines()[-1:] or
                [r.stderr.strip()[-150:]])
        print("[%s] %s %.0fs %s" % (status, f.name, time.time() - t0, tail),
              flush=True)


if __name__ == "__main__":
    main()
