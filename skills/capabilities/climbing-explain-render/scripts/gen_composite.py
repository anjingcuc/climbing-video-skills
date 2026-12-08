# -*- coding: utf-8 -*-
"""Assemble generated shots + synchronized real PiP + token-driven HUD."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil

import jsonschema


HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
TEMPLATE = SKILL / "assets" / "gen_angle_template.html"
GSAP = SKILL / "assets" / "gsap.min.js"
TOKENS = json.loads((SKILL / "assets" / "tokens.json").read_text(encoding="utf-8"))
CANVAS_W, CANVAS_H = TOKENS["layout"]["canvas"]


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def validate(value, schema_name):
    schema = load(SKILL / "contracts" / schema_name)
    jsonschema.Draft202012Validator(schema).validate(value)


def load_real_data(path):
    text = Path(path).read_text(encoding="utf-8-sig")
    match = re.match(r"\s*window\.__EXPL\s*=\s*(.*?)\s*;?\s*$", text, re.S)
    if not match:
        raise SystemExit("real/data.js 必须是 window.__EXPL = {...}")
    return json.loads(match.group(1))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shots", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--pip-w", type=int, default=288)
    args = parser.parse_args(argv)

    doc = load(args.shots)
    validate(doc, "shots.schema.json")
    beats_doc = load(args.shots.with_name("beats.json"))
    validate(beats_doc, "beats.schema.json")
    if beats_doc.get("style") != "gen" or beats_doc.get("crux_id") != doc["crux_id"]:
        raise SystemExit("beats.json 必须是同 crux 的 style=gen")
    out = args.out_dir
    real_dir = args.shots.parent / "real"
    real = load_real_data(real_dir / "data.js")
    for name in ("retimed.mp4", "narration_track.wav"):
        if not (real_dir / name).is_file():
            raise SystemExit("缺少真实层 real/%s；先运行 run.py gen real" % name)
    fit = load(out / "shots" / "fit.json")
    duration = float(real["dur"])
    beat_values = beats_doc["beats"]
    shots = []
    for index, shot in enumerate(doc["shots"]):
        start = 0.0 if index == 0 else float(shot["start"])
        end = doc["shots"][index + 1]["start"] if index + 1 < len(doc["shots"]) else duration
        if end <= start:
            raise SystemExit("镜头播放窗口非正：" + shot["role"])
        fitted = next((item for item in fit["shots"] if item["role"] == shot["role"]), None)
        if fitted is None or not (out / "shots" / (shot["role"] + ".mp4")).is_file():
            raise SystemExit("镜头尚未 fit：" + shot["role"])
        beat = beat_values.get(shot["role"]) or {}
        shots.append({"role": shot["role"], "text": shot["text"], "start": float(shot["start"]),
                      "end": float(shot["end"]), "window": [round(start, 3), round(end, 3)],
                      "clip": "shots/%s.mp4" % shot["role"], "angle": shot["angle"],
                      "angle_name": shot["angle_name"], "label": beat.get("label") or "",
                      "kicker": beat.get("kicker"), "hud": shot["hud"], "fit": fitted})

    clips = "\n        ".join(
        '<video id="shot-%s" class="clip shot" src="%s" muted playsinline data-start="%.3f" data-duration="%.3f" data-track-index="0"></video>'
        % (shot["role"], shot["clip"], shot["window"][0], shot["window"][1] - shot["window"][0])
        for shot in shots)
    pip_w = int(args.pip_w)
    pip_h = int(round(pip_w * CANVAS_H / CANVAS_W))
    crop = real["crop"]
    replacements = {
        "{{DUR}}": "%.3f" % duration,
        "{{ADUR}}": "%.3f" % float(doc["shots"][-1]["end"]),
        "{{PIP_W}}": str(pip_w), "{{PIP_H}}": str(pip_h),
        "{{TILES_TOP}}": str(108 + pip_h + 44 + 14),
        "{{CX}}": str(crop[0]), "{{CY}}": str(crop[1]),
        "{{CW}}": str(crop[2] - crop[0]), "{{CH}}": str(crop[3] - crop[1]),
        "{{SERIES}}": doc.get("series") or "", "{{LABEL}}": doc.get("label") or doc.get("tech") or "",
        "{{SHOT_CLIPS}}": clips,
    }
    html = TEMPLATE.read_text(encoding="utf-8")
    for key, value in replacements.items():
        html = html.replace(key, value)
    if "{{" in html:
        raise SystemExit("换机位模板仍有未替换占位符")
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(html, encoding="utf-8")
    if not GSAP.is_file():
        raise SystemExit("技能内 assets/gsap.min.js 缺失")
    shutil.copyfile(GSAP, out / "gsap.min.js")
    composition = {"kind": "gen_angle_explainer", "crux_id": doc["crux_id"], "tech": doc.get("tech"),
                   "dur": round(duration, 3), "fps": real["fps"], "canvas": [CANVAS_W, CANVAS_H],
                   "series": doc.get("series"), "label": doc.get("label"), "tokens": TOKENS,
                   "pip": {"w": pip_w, "h": pip_h,
                           "anchor": [real.get("anchor_x", TOKENS["layout"]["anchor"][0]),
                                      real.get("anchor_y", TOKENS["layout"]["anchor"][1])]},
                   "shots": shots, "real": real}
    (out / "data.js").write_text("window.__GEN = " + json.dumps(composition, ensure_ascii=False, separators=(",", ":")) + ";",
                                 encoding="utf-8")
    shutil.copyfile(real_dir / "narration_track.wav", out / "narration_track.wav")
    if (real_dir / "narration.json").is_file():
        shutil.copyfile(real_dir / "narration.json", out / "narration.json")
    generation_path = out / "generation" / "gen.json"
    generation = load(generation_path) if generation_path.is_file() else {}
    real_meta = load(real_dir / "meta.draft.json") if (real_dir / "meta.draft.json").is_file() else {}
    draft = {"kind": "gen_angle_explainer", "crux_id": doc["crux_id"], "tech": doc.get("tech"),
             "label": doc.get("label"), "duration_s": round(duration, 3), "fps": real["fps"], "n_frames": real["n"],
             "canvas": [CANVAS_W, CANVAS_H], "notice": "AI 生成 · 示意",
             "model": doc.get("model"), "appearance": doc.get("appearance"), "shots": shots,
             "generation": generation.get("shots", {}), "canvas_url": (generation.get("canvas") or {}).get("url"),
             "pip": composition["pip"], "cues": real.get("cues"), "principle": real.get("principle"),
             "real_layer": {"retimed": "real/retimed.mp4", "crop_source_px": real["crop"],
                            "flow_anchors": real.get("flow_anchors"), "segments": real.get("segment_contract", real.get("seg"))},
             "narration_timed": real_meta.get("narration_timed"), "hook_window": real_meta.get("hook_window")}
    (out / "meta.draft.json").write_text(json.dumps(draft, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("wrote", out / "index.html", "data.js / narration_track.wav / meta.draft.json（非 ready meta）")


if __name__ == "__main__":
    main()
