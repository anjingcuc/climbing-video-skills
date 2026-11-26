# -*- coding: utf-8 -*-
r"""gen_narration.py — IndexTTS2 zero-shot voice-clone narration for one
animation (run with the IndexTTS venv python, NOT the climb env).

Reads the narration manifest written by gen_anim.py, synthesizes every cue
with the cloned voice, and writes the enriched manifest (with per-cue wav +
measured duration). Re-run gen_anim.py with --narration <enriched> so the
animation timing stretches to fit the REAL audio (never tempo-fit audio).

Usage:
  <venv-tts>\Scripts\python.exe gen_narration.py <narration.json> \
      --repo <index-tts repo> --out-dir <anim>/narr \
      [--ref <ref.wav> | --make-ref <anjing.m4a>] [--device cuda]

Voice identity rule (course-voice): one fixed reference clip + fixed
params for the whole series — cut it once with --make-ref, reuse the wav.

Pace (--speed, default 1.0): IndexTTS2 has no native speed control, so the
synthesized cue_<role>.raw.wav is time-stretched with pitch and formants kept
(ffmpeg rubberband, atempo fallback) and its edge silence is trimmed (40 ms
kept). `dur` is measured on the delivered cue_<role>.wav. The raw take and the
speed used are kept next to it, so a later run with another speed re-stretches
the same take instead of re-synthesizing (voice stays identical).
"""
import argparse
import hashlib
import json
import shutil
import subprocess
import wave
from pathlib import Path

EDGE_SILENCE_DB = "-45dB"
EDGE_KEEP_S = 0.04


def cut_ref(src, out, want_s=10.0):
    """Cut a clean want_s speech segment from src via silencedetect."""
    r = subprocess.run(["ffmpeg", "-i", str(src), "-af", "silencedetect="
                        "n=-30dB:d=0.6", "-f", "null", "-"],
                       capture_output=True, text=True)
    import re
    sil = re.findall(r"silence_start: ([\d.]+)", r.stderr or "")
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)",
                                         r.stderr or "")]
    gaps = []
    prev = 0.0
    for s, e in zip([float(x) for x in sil], ends + [None]):
        if e is not None and e - prev >= want_s:
            gaps.append((prev, e))
        if e is not None:
            prev = e
    if not gaps:
        raise SystemExit("no %ss speech run found in %s" % (want_s, src))
    a = gaps[len(gaps) // 2][0]           # a middle run = steadier pacing
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "%.2f" % a,
                    "-t", "%.2f" % want_s, "-i", str(src),
                    "-ar", "22050", "-ac", "1", str(out)], check=True)
    return out


def wav_dur(p):
    with wave.open(str(p), "rb") as w:
        return w.getnframes() / w.getframerate()


def _has_rubberband():
    r = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    return " rubberband " in (r.stdout or "")


def repace(raw, out, speed, trim=True):
    """Pitch/formant-preserving tempo change (+ edge-silence trim) of one take.

    speed > 1 speaks faster. ffmpeg rubberband is preferred (formant=preserved);
    plain WSOLA `atempo` is the fallback. Returns the ffmpeg tempo chain used.
    """
    if abs(speed - 1.0) < 1e-6 and not trim:
        shutil.copyfile(raw, out)
        return "copy"
    if abs(speed - 1.0) < 1e-6:
        chain = []
    elif _has_rubberband():
        chain = ["rubberband=tempo=%.4f:pitch=1:formant=preserved" % speed]
    else:
        chain = ["atempo=%.4f" % speed]
    if trim:
        # keep EDGE_KEEP_S of silence on both sides so soft onsets survive
        chain += ["silenceremove=start_periods=1:start_threshold=%s:start_silence=%.3f"
                  % (EDGE_SILENCE_DB, EDGE_KEEP_S), "areverse",
                  "silenceremove=start_periods=1:start_threshold=%s:start_silence=%.3f"
                  % (EDGE_SILENCE_DB, EDGE_KEEP_S), "areverse"]
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw),
                        "-af", ",".join(chain), "-ac", "1", "-c:a", "pcm_s16le", str(out)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise SystemExit("repace failed: %s" % r.stderr[-600:])
    return ",".join(chain)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("narration")
    ap.add_argument("--repo", required=True,
                    help="index-tts repo root (contains checkpoints/)")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--ref", default=None)
    ap.add_argument("--make-ref", default=None,
                    help="source voice file (e.g. anjing.m4a) to cut a "
                         "reference clip from once")
    ap.add_argument("--device", default="auto",
                    choices=["auto", "cpu", "cuda"])
    ap.add_argument("--speed", type=float, default=1.0,
                    help="narration tempo, >1 faster (pitch/formants preserved)")
    ap.add_argument("--keep-silence", action="store_true",
                    help="do not trim leading/trailing silence of each cue")
    a = ap.parse_args()
    if not 0.5 <= a.speed <= 2.0:
        raise SystemExit("--speed must be within [0.5, 2.0]")

    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    ref = Path(a.ref) if a.ref else out / "ref.wav"
    if not ref.exists():
        if not a.make_ref:
            raise SystemExit("need --ref or --make-ref")
        cut_ref(a.make_ref, ref)
        print("ref cut -> %s (%.1fs)" % (ref, wav_dur(ref)))

    cues = json.loads(Path(a.narration).read_text(encoding="utf-8"))
    todo = [c for c in cues if c.get("text")]
    pace_file = out / "pace.json"
    pace = json.loads(pace_file.read_text(encoding="utf-8")) if pace_file.exists() else {}
    takes = pace.get("takes") or {}

    def take_id(c):
        return hashlib.sha1((c.get("text") or "").encode("utf-8")).hexdigest()[:16]

    def has_take(k, c):
        """A raw take exists AND was synthesized from this exact text."""
        role = c.get("role") or ("cue%02d" % k)
        return (out / ("cue_%s.raw.wav" % role)).exists() and takes.get(role) == take_id(c)

    same_pace = (abs(float(pace.get("speed", 0)) - a.speed) < 1e-9
                 and bool(pace.get("trim")) == (not a.keep_silence))
    # A finished, identically paced set is reused; raw takes are reused for a
    # new speed so the voice never changes between re-runs.
    if same_pace and all(c.get("wav") and Path(c["wav"]).exists() for c in todo):
        print("all cues already synthesized at speed %.2f" % a.speed)
        return

    needs_engine = any(not has_take(k, c) for k, c in enumerate(todo))
    if needs_engine:
        import os
        import sys
        repo = Path(a.repo).resolve()
        if not (repo / "checkpoints").is_dir():
            raise SystemExit("no checkpoints under %s" % repo)
        os.chdir(repo)
        sys.path.insert(0, str(repo))
        from indextts.infer_v2 import IndexTTS2     # noqa: E402
        engine = IndexTTS2(cfg_path="checkpoints/config.yaml",
                           model_dir="checkpoints",
                           use_fp16=(a.device != "cpu"),
                           device=None if a.device == "auto" else a.device,
                           use_cuda_kernel=False)
        print("engine ready: %s fp16=%s" % (engine.device, engine.use_fp16))
    else:
        engine = None
    chains = set()
    for k, c in enumerate(todo):
        role = c.get("role") or ("cue%02d" % k)
        raw = out / ("cue_%s.raw.wav" % role)
        wav = out / ("cue_%s.wav" % role)
        if not has_take(k, c):
            if raw.exists() and same_pace and c.get("wav") and Path(c["wav"]).exists():
                # legacy output synthesized before pace files existed: keep it as the raw take
                pass
            elif raw.exists() and not takes.get(role):
                shutil.copyfile(raw, raw.with_suffix(".prev.wav"))   # unknown provenance: re-synthesize
                engine.infer(str(ref), c["text"], str(raw))          # (ref, text, out)
            else:
                engine.infer(str(ref), c["text"], str(raw))          # (ref, text, out)
            takes[role] = take_id(c)
        if not (same_pace and wav.exists() and c.get("wav") == str(wav.resolve())):
            chains.add(repace(raw, wav, a.speed, trim=not a.keep_silence))
        c["wav"] = str(wav.resolve())
        c["dur"] = round(wav_dur(wav), 2)
        print("cue %s %.2fs (raw %.2fs @%.2fx): %s" % (role, c["dur"], wav_dur(raw), a.speed, c["text"][:30]))
    pace_file.write_text(json.dumps({"speed": a.speed, "trim": not a.keep_silence,
                                     "chain": sorted(chains), "takes": takes},
                                    ensure_ascii=False, indent=1),
                         encoding="utf-8")
    enriched = out / "narration_enriched.json"
    enriched.write_text(json.dumps(cues, ensure_ascii=False, indent=1),
                        encoding="utf-8")
    print("wrote %s — re-run gen_anim.py with --narration %s"
          % (enriched, enriched))


if __name__ == "__main__":
    main()
