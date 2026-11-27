# -*- coding: utf-8 -*-
"""gen_composite.py — assemble the generated-angle explainer composition.

Reads shots.json, the real layer that climbing-pose-overlay-explainer's
gen_explainer.py produced (real/data.js + real/retimed.mp4 + real/narration_track.wav)
and the fitted shots (shots/<role>.mp4), then writes the hyperframes composition:

  index.html            generated shots (track 0) + narration (1) + PiP real footage (2) + HUD (3)
  data.js               window.__GEN = {real: <overlay data.js>, shots: [...], ...}
  narration_track.wav   the deterministic cue layout (same audio as the 2D explainer)
  narration.json        cues in anim-local time, for the director's native caption track
  meta.json             kind=gen_angle_explainer, shots, model, provenance

Render with hf_run.py (check / snapshot / render); nothing here opens a browser.

Usage:
  python gen_composite.py --shots anim/<id>/shots.json --out-dir anim/<id> [--pip-w 288]
"""
import argparse
import json
import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE.parent / "assets" / "gen_angle_template.html"
GSAP_CDN = "https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"
CANVAS_W, CANVAS_H = 1080, 1920


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def load_real_data(text):
    m = re.match(r"\s*window\.__EXPL\s*=\s*(.*?)\s*;?\s*$", text, re.S)
    if not m:
        raise SystemExit("real/data.js: expected `window.__EXPL = {...};`")
    return json.loads(m.group(1))


def cues_of(doc):
    return doc if isinstance(doc, list) else doc.get("cues") or doc.get("narration") or doc.get("items")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--pip-w", type=int, default=288)
    a = ap.parse_args()

    shots_p = Path(a.shots)
    out = Path(a.out_dir)
    real_dir = shots_p.parent / "real"
    doc = load(shots_p)
    R = load_real_data((real_dir / "data.js").read_text(encoding="utf-8"))
    if not (real_dir / "retimed.mp4").is_file():
        raise SystemExit("missing real/retimed.mp4 (run the overlay generator first)")
    fit = load(out / "shots" / "fit.json")
    dur = float(R["dur"])

    # shots: playback window = [start, next start) ; the first covers from 0 (no black lead-in)
    beats = doc["beats"]["beats"]
    shots = []
    for i, s in enumerate(doc["shots"]):
        start = 0.0 if i == 0 else float(s["start"])
        end = doc["shots"][i + 1]["start"] if i + 1 < len(doc["shots"]) else dur
        fit_shot = next((f for f in fit["shots"] if f["role"] == s["role"]), None)
        if fit_shot is None:
            raise SystemExit("shot %s not fitted (run fit_shots.py)" % s["role"])
        b = beats.get(s["role"]) or {}
        shots.append({"role": s["role"], "text": s["text"], "start": float(s["start"]), "end": float(s["end"]),
                      "window": [round(start, 3), round(end, 3)], "clip": "shots/%s.mp4" % s["role"],
                      "angle": s["angle"], "angle_name": s["angle_name"], "label": b.get("label") or "",
                      "kicker": b.get("kicker"), "hud": s["hud"], "fit": fit_shot})
    # every media element needs an id: the renderer discovers clips by id (no id -> frozen video)
    clips = "\n        ".join(
        '<video id="shot-%s" class="clip shot" src="%s" muted playsinline data-start="%.3f" data-duration="%.3f" data-track-index="0"></video>'
        % (s["role"], s["clip"], s["window"][0], s["window"][1] - s["window"][0]) for s in shots)

    pip_w = int(a.pip_w)
    pip_h = int(round(pip_w * CANVAS_H / CANVAS_W))
    crop = R["crop"]
    html = TEMPLATE.read_text(encoding="utf-8")
    rep = {
        "{{DUR}}": "%.3f" % dur, "{{ADUR}}": "%.3f" % float(doc["shots"][-1]["end"]),
        "{{PIP_W}}": str(pip_w), "{{PIP_H}}": str(pip_h),
        "{{TILES_TOP}}": str(108 + pip_h + 44 + 14),
        "{{CX}}": str(crop[0]), "{{CY}}": str(crop[1]),
        "{{CW}}": str(crop[2] - crop[0]), "{{CH}}": str(crop[3] - crop[1]),
        "{{SERIES}}": doc.get("series") or "", "{{LABEL}}": doc.get("label") or doc.get("tech") or "",
        "{{SHOT_CLIPS}}": clips,
    }
    for k_, v_ in rep.items():
        html = html.replace(k_, v_)
    (out / "index.html").write_text(html, encoding="utf-8")
    gsap = HERE.parent.parent / "climbing-pose-analysis" / "workspace" / "gsap.min.js"
    if gsap.exists():
        shutil.copyfile(gsap, out / "gsap.min.js")
    else:
        (out / "index.html").write_text(html.replace('src="gsap.min.js"', 'src="%s"' % GSAP_CDN), encoding="utf-8")

    gen_doc = {"kind": "gen_angle_explainer", "crux_id": doc["crux_id"], "tech": doc.get("tech"),
               "dur": round(dur, 3), "fps": R["fps"], "canvas": [CANVAS_W, CANVAS_H],
               "series": doc.get("series"), "label": doc.get("label"),
               "pip": {"w": pip_w, "h": pip_h, "anchor": [R.get("anchor_x", 0.54), R.get("anchor_y", 0.47)]},
               "shots": shots, "real": R}
    (out / "data.js").write_text("window.__GEN = " + json.dumps(gen_doc, ensure_ascii=False, separators=(",", ":")) + ";",
                                 encoding="utf-8")
    shutil.copyfile(real_dir / "narration_track.wav", out / "narration_track.wav")
    if (real_dir / "narration.json").is_file():
        shutil.copyfile(real_dir / "narration.json", out / "narration.json")
    gen = load(shots_p.parent.parent.parent / "gen" / doc["crux_id"] / "gen.json") \
        if (shots_p.parent.parent.parent / "gen" / doc["crux_id"] / "gen.json").is_file() else {}
    meta = {"kind": "gen_angle_explainer", "crux_id": doc["crux_id"], "tech": doc.get("tech"),
            "label": doc.get("label"), "duration_s": round(dur, 3), "fps": R["fps"], "n_frames": R["n"],
            "canvas": [CANVAS_W, CANVAS_H],
            "notice": "generated alternate-angle shots are reconstructions for illustration; the real "
                      "footage PiP and the narration numbers are the evidence",
            "model": doc.get("model"), "appearance": doc.get("appearance"),
            "shots": [{k: s[k] for k in ("role", "text", "start", "end", "window", "clip", "angle", "angle_name", "label")}
                      | {"hud": s["hud"], "fit": s["fit"]} for s in shots],
            "generation": gen.get("shots", {}), "canvas_url": (gen.get("canvas") or {}).get("url"),
            "pip": gen_doc["pip"], "cues": R.get("cues"), "principle": R.get("principle"),
            "real_layer": {"retimed": "real/retimed.mp4", "crop_source_px": R["crop"],
                           "flow_anchors": R.get("flow_anchors"), "segments": R.get("seg")},
            "narration_timed": (load(real_dir / "meta.json").get("narration_timed")
                                if (real_dir / "meta.json").is_file() else None),
            # opening highlight for the director's hook_anim slice: centred on the last narrated
            # instant of the real layer (same timeline as this composition)
            "hook_window": (load(real_dir / "meta.json").get("hook_window")
                            if (real_dir / "meta.json").is_file() else None)}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote", out / "index.html", "data.js, narration_track.wav, narration.json, meta.json")
    print("shots:", " | ".join("%s %.1f-%.1fs %s" % (s["role"], s["window"][0], s["window"][1], s["angle_name"]) for s in shots))


if __name__ == "__main__":
    main()
