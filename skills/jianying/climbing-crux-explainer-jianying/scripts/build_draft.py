# -*- coding: utf-8 -*-
"""build_draft.py — direction plan (plan.json) -> JianYing draft staging.

Zero transcoding: source videos enter by ABSOLUTE path + in/out points;
rendered animation MP4s are generated media and also link by path (that is
not transcoding — the source footage is never re-encoded). Narration /
speech captions land on the native text track so the user can edit every
line in JianYing.

Usage: python build_draft.py <project_dir> <work_dir> [draft_name]
Reads  <project>/plan.json       (schema: references/DIRECTION.md)
Writes <work>/draft-timeline.json + <work>/draft-test/  (staging; install
separately with climbing-collection-jianying/scripts/install_draft.py).
"""
import ctypes
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, r"C:\Users\anjing\.agents\skills\course-compose\scripts")
from jianying_writer import write_jianying_draft  # noqa: E402

FPS = 30
W, H = 1080, 1920
Y_FOOTAGE = 345.6   # 72% line (y-up px offset from default bottom slot)
# Native narration stays visible at the 88% line; plan.anim_subtitle_y can
# override it for a composition with a different HUD reservation.
Y_ANIM = 38.4


def retry_io(fn, tries=12, delay=0.5):
    """Retry a file probe that failed on a busy SMB share.

    While another handle on the NAS (indexer, thumbnailer, a render that is
    still closing) holds a byte-range lock, stat/open/ffprobe fail for a few
    seconds with "[WinError 33] 另一个程序已锁定文件的一部分". The media is
    fine; only the moment is bad.
    """
    import time
    last = None
    for _ in range(tries):
        try:
            return fn()
        except (OSError, subprocess.CalledProcessError) as exc:
            last = exc
            time.sleep(delay)
    raise last


def f(sec):
    return int(round(sec * FPS))


def attr_exists(p) -> bool:
    """Existence from directory metadata only (see resolve_media): never opens the file."""
    if os.name == 'nt':
        return ctypes.windll.kernel32.GetFileAttributesW(str(p)) != 0xFFFFFFFF
    return Path(p).exists()


def _ffprobe_json(path):
    r = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json",
                        "--show_format", "--show_streams", str(path)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise subprocess.CalledProcessError(r.returncode, "ffprobe", stderr=(r.stderr or "")[-300:])
    return r


def probe_media(path, cache):
    """duration + display size (rotation applied), ffprobe, cached."""
    key = str(path)
    if key in cache:
        return cache[key]
    r = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json",
                        "-show_format", "-show_streams", str(path)],
                       capture_output=True, text=True)
    j = json.loads(r.stdout or "{}")
    dur = float(j.get("format", {}).get("duration", 0))
    w = h = 0
    for st in j.get("streams", []):
        if st.get("codec_type") == "video":
            w, h = int(st.get("width", 0)), int(st.get("height", 0))
            rot = 0
            for sd in st.get("side_data_list", []) or []:
                rot = abs(int(sd.get("rotation", 0)))
            if rot in (90, 270):
                w, h = h, w
            break
    cache[key] = {"dur": dur, "w": w, "h": h}
    return cache[key]


def resolve_media(p, proj):
    """plan path -> ABSOLUTE file path (JianYing resolves nothing; a relative
    path shows up as missing media). A directory means 'newest mp4 inside'
    (hyperframes render output)."""
    p = Path(p)
    if not p.is_absolute():
        p = proj / p
    # Normalize without Path.resolve(): on a mapped network drive resolve()
    # rewrites the user's `Z:\...` into a UNC path (\\server\share\...) that
    # JianYing may not reopen; for local paths abspath is identical to the
    # resolved path, so the contract check (which resolves both sides) holds.
    p = Path(os.path.abspath(str(p)))
    # os.stat opens with an exclusive share mode and fails on a busy SMB share
    # ("[WinError 33] 另一个程序已锁定文件的一部分") while ffprobe/ffmpeg keep
    # working; GetFileAttributesW reads directory metadata only.
    attrs = ctypes.windll.kernel32.GetFileAttributesW(str(p)) if os.name == "nt" else 0xFFFFFFFF
    if attrs != 0xFFFFFFFF and attrs & 0x10:
        cands = sorted(p.glob("*.mp4"), key=lambda x: x.stat().st_mtime)
        if not cands:
            raise SystemExit("no mp4 in render dir %s" % p)
        return cands[-1].resolve()
    return p


def load_cues(file, proj):
    p = Path(file)
    if not p.is_absolute():
        p = proj / p
    cues = json.loads(p.read_text(encoding="utf-8"))
    return [{"start": float(c["start"]), "end": float(c["end"]),
             "text": c["text"]} for c in cues]


def load_words(file, proj):
    """Flat word spans [{start,end}] from a transcribe.py words json."""
    p = Path(file)
    if not p.is_absolute():
        p = proj / p
    j = json.loads(p.read_text(encoding="utf-8"))
    words = []
    for seg in j.get("segments", []):
        for w in seg.get("words", []):
            if w.get("start") is not None and w.get("end") is not None:
                words.append((float(w["start"]), float(w["end"])))
    words.sort()
    return words


def snap_breaths(segments, words_by_src, win=1.2, pad=0.04):
    """气口切换: snap the cut boundaries around animation inserts to speech
    breaths. Cut-OUT snaps to the nearest WORD END (the sentence completes,
    we cut into the pause); cut-IN snaps to the nearest WORD START (footage
    resumes as a new phrase begins). Replay/hook windows only move OUTWARD
    (never eat the action); main windows snap freely inside [t-win, t+win]
    but never cross their neighbouring replay/hook window."""
    words = words_by_src
    adj = []

    def ends(ws):
        return [e for _, e in ws]

    def starts(ws):
        return [s for s, _ in ws]

    def nearest(vals, lo, hi, ref):
        c = [v for v in vals if lo <= v <= hi]
        if not c:
            return None
        # nearest to the PLANNED cut (the window centre pulled a replay cut-in
        # 0.8 s back in dyno_1124 and the word before the animation played twice)
        return min(c, key=lambda v: (abs(v - ref), v))

    def last_out_before(i, src):
        """Out point of the latest earlier segment that plays the same source."""
        for prev in reversed(segments[:i]):
            if prev.get("src") == src and prev.get("out") is not None:
                return prev["out"]
        return None

    # adjacency is computed on the FULL segment list (an anim between two
    # source segments IS the cut); only source segments get snapped
    for i, s in enumerate(segments):
        if not s.get("src") or s["src"] not in words:
            continue
        if s.get("in") is None or s.get("out") is None:
            continue                      # out:null = play-to-end, no cut
        w = words[s["src"]]
        role = s.get("role", "main")
        nxt = segments[i + 1] if i + 1 < len(segments) else None
        prv = segments[i - 1] if i > 0 else None
        nxt_cut = nxt is not None and nxt.get("role") != "title" and (
            nxt.get("src") != s["src"])
        prv_cut = prv is not None and prv.get("role") != "title" and (
            prv.get("src") != s["src"])
        lo_o, hi_o = s["out"] - win, s["out"] + win
        if nxt is not None and nxt.get("src") == s["src"]:
            hi_o = min(hi_o, nxt.get("in", hi_o) - 0.1)
        if role in ("replay", "hook"):
            lo_o = s["out"]              # outward only
        if nxt_cut:
            v = nearest([e for _, e in w], lo_o, hi_o, s["out"])
            if v is not None and abs(v - s["out"]) > 0.05:
                adj.append((s["id"], "out", s["out"], round(v + pad, 3)))
                s["out"] = round(v + pad, 3)
        lo_i, hi_i = s["in"] - win, s["in"] + win
        if prv is not None and prv.get("src") == s["src"]:
            lo_i = max(lo_i, prv.get("out", lo_i) + 0.1)
        if role in ("replay", "hook"):
            hi_i = s["in"]               # outward only
        if prv_cut:
            # never jump back behind footage the viewer has just seen: a word
            # that already played before the animation must not play again
            seen_out = last_out_before(i, s["src"])
            if seen_out is not None:
                lo_i = max(lo_i, seen_out)
            v = nearest([st for st, _ in w], lo_i, hi_i, s["in"])
            if v is not None and abs(v - s["in"]) > 0.05:
                adj.append((s["id"], "in", s["in"], round(v - pad, 3)))
                s["in"] = round(v - pad, 3)
    return adj


def build(plan, proj, cache):
    """Pure assembly+validation. Returns (timeline, report)."""
    srcs = {s["id"]: s for s in plan["sources"]}
    breath_adj = []
    if plan.get("breaths"):
        words_by = {sid: load_words(f, proj)
                    for sid, f in plan["breaths"].items() if sid in srcs}
        breath_adj = snap_breaths(plan["segments"], words_by)
    files, clips = [], []

    def add_file(fid, path, dur_f, w, h, still=False):
        files.append({"id": fid, "path": str(path),
                      "duration_frames": int(dur_f),
                      "video": {"w": w, "h": h, "still": still}})

    media = {}
    for sid, s in srcs.items():
        p = resolve_media(s["path"], proj)
        if not attr_exists(p):
            raise SystemExit("source %s missing: %s" % (sid, p))
        m = probe_media(p, cache)
        media[sid] = dict(s, file=p, dur=m["dur"], w=m["w"], h=m["h"])
        add_file(sid, p, f(m["dur"]), m["w"], m["h"])

    title_png = None
    at = 0
    for seg in plan["segments"]:
        role = seg.get("role", "main")
        if role == "title":
            png = Path(seg["png"])
            if not png.is_absolute():
                png = proj / png
            png = png.resolve()
            if not attr_exists(png):
                raise SystemExit("title png missing: %s" % png)
            if title_png is None:
                add_file("titlecard", png, f(seg["dur"]), W, H, still=True)
                title_png = png
            clips.append({"id": seg.get("id", "title"), "name": "titlecard",
                          "file_id": "titlecard", "start": at,
                          "end": at + f(seg["dur"]), "in": 0,
                          "out": f(seg["dur"]), "enabled": True, "volume": 0,
                          "transform": {"x": 0.0, "y": 0.0, "scale": 1.0}})
            at += f(seg["dur"])
            continue
        sid = seg["src"]
        if sid not in media:
            raise SystemExit("segment %s references unknown src %s"
                             % (seg.get("id"), sid))
        md = media[sid]
        i_ = max(0.0, float(seg["in"]))
        o_ = md["dur"] if seg.get("out") is None else min(float(seg["out"]),
                                                          md["dur"])
        if o_ - i_ < 0.4:
            raise SystemExit("segment %s too short (%.2fs)"
                             % (seg.get("id"), o_ - i_))
        vol = 0 if md.get("kind") == "still" else 1   # anim carries TTS VO
        clips.append({"id": seg.get("id", sid), "name": sid, "file_id": sid,
                      "start": at, "end": at + f(o_ - i_), "in": f(i_),
                      "out": f(o_), "enabled": True, "volume": vol,
                      "transform": {"x": 0.0, "y": 0.0, "scale": 1.0}})
        at += f(o_ - i_)
    total = at

    # butt-join check (single footage track -> no same-track overlap by
    # construction; verify anyway)
    bad = []
    for a, b in zip(clips, clips[1:]):
        if b["start"] - (a["start"] + (a["end"] - a["start"])) != 0:
            bad.append((a["id"], b["id"]))

    # captions -> film time
    texts = []
    for cap in plan.get("captions", []):
        sid = cap["src"]
        if sid not in media:
            raise SystemExit("captions reference unknown src %s" % sid)
        kind = media[sid].get("kind", "source")
        # Both animation branches keep complete narration on the native track.
        # The default is the 88% line; plan.anim_subtitle_y remains an explicit
        # per-project override for a different HUD reservation.
        y = (float(plan.get("anim_subtitle_y", Y_ANIM)) if kind == "anim"
             else Y_FOOTAGE)
        for cue in load_cues(cap["file"], proj):
            for c in clips:
                if c.get("file_id") != sid or c["name"] == "titlecard":
                    continue
                i_s, o_s = c["in"] / FPS, c["out"] / FPS
                cs, ce = max(cue["start"], i_s), min(cue["end"], o_s)
                if ce - cs < 0.3:
                    continue
                fs = c["start"] + f(cs - i_s)
                fe = c["start"] + f(ce - i_s)
                if fe <= fs:
                    fe = fs + 1
                texts.append({"text": cue["text"], "start": fs, "end": fe,
                              "transform": {"x": 0.0, "y": y}})
    texts.sort(key=lambda t: (t["start"], t["end"]))

    timeline = {"fps": FPS, "width": W, "height": H,
                "duration_frames": total, "files": files,
                "video": [{"name": "footage", "enabled": True,
                           "clips": clips}],
                "audio": [], "texts": texts}
    report = {"clips": len(clips), "total_s": round(total / FPS, 2),
              "texts": len(texts), "gap_violations": bad,
              "roles": [c["id"] for c in clips],
              "breath_snaps": [f"{i}:{k} {a}->{b}" for i, k, a, b in
                               breath_adj]}
    return timeline, report


def main():
    proj, work = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    name = sys.argv[3] if len(sys.argv) > 3 else "难点讲解草稿"
    plan = json.loads((proj / "plan.json").read_text(encoding="utf-8"))
    work.mkdir(parents=True, exist_ok=True)
    cache_f = work / "probe_draft.json"
    cache = (json.loads(cache_f.read_text(encoding="utf-8"))
             if cache_f.exists() else {})
    timeline, report = build(plan, proj, cache)
    cache_f.write_text(json.dumps(cache, ensure_ascii=False, indent=1),
                       encoding="utf-8")
    (work / "draft-timeline.json").write_text(
        json.dumps(timeline, ensure_ascii=False, indent=1), encoding="utf-8")
    out = work / "draft-test"
    out.mkdir(parents=True, exist_ok=True)
    write_jianying_draft(timeline, name, out, out)
    print("staging draft: %s" % out)
    print("clips=%d total=%.1fs texts=%d gaps=%s"
          % (report["clips"], report["total_s"], report["texts"],
             report["gap_violations"] or "OK"))
    for b in report["breath_snaps"]:
        print("  breath: %s" % b)
    print("roles: %s" % " > ".join(report["roles"]))


if __name__ == "__main__":
    main()
