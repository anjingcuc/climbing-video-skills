#!/usr/bin/env python3
"""Prepare and verify a pose-analysis film; rendering stays in its own skill."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import jsonschema

SKILL = Path(__file__).resolve().parents[1]


def _find_capabilities_root():
    """Locate sibling capability skills in the source repo or installed copy."""
    env = os.environ.get("CLIMBING_SKILLS_ROOT")
    candidates = [Path(env)] if env else []
    candidates.append(SKILL.parent)
    candidates.extend(Path(__file__).resolve().parents)
    for root in candidates:
        for child in ("capabilities", "skills"):
            candidate = root / child
            if (candidate / "climbing-media-prep" / "contracts" / "identity.schema.json").is_file():
                return candidate
    raise FilmError("找不到能力技能契约目录；可设 CLIMBING_SKILLS_ROOT 为智能体技能目录")


PANELS = ("contacts", "technique", "events", "com_trail", "support_polygon", "captions")


class FilmError(Exception):
    pass


class VerificationError(Exception):
    pass


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def dump(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def schema(name):
    return load(SKILL / "contracts" / (name + ".schema.json"))


def producer_schema(skill, name):
    path = _find_capabilities_root() / skill / "contracts" / (name + ".schema.json")
    if not path.is_file():
        raise FilmError("缺少能力技能契约：%s / %s" % (skill, name))
    return load(path)


def validate(value, definition, label):
    try:
        jsonschema.Draft202012Validator(definition).validate(value)
    except jsonschema.ValidationError as exc:
        raise FilmError("%s 不合契约：%s" % (label, exc.message)) from exc


def project_path(project, value, label):
    path = Path(value).resolve()
    try:
        relative = path.relative_to(project.resolve())
    except ValueError as exc:
        raise FilmError("%s 必须位于项目目录内：%s" % (label, value)) from exc
    if not path.is_file():
        raise FilmError("%s 不存在：%s" % (label, value))
    return path, relative.as_posix()


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_jsonl(path, label, definition):
    rows = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise FilmError("%s 第 %d 行不是 JSON" % (label, number)) from exc
        validate(row, definition, "%s 第 %d 行" % (label, number))
        rows.append(row)
    return rows


def default_window_end(biomech, media, cues, tail_s):
    """End 1.5 s after the longest climbing run, capped by usable media."""
    states = [frame.get("state") for frame in biomech["frames"]]
    runs = []
    start = None
    for index, state in enumerate(states + [None]):
        climbing = state not in (None, "idle")
        if climbing and start is None:
            start = index
        if not climbing and start is not None:
            runs.append((index - start, index / float(biomech["fps"])))
            start = None
    climb_end = max(runs)[1] if runs else float(cues[-1]["end"])
    return min(float(media["duration"]) - tail_s, climb_end + 1.5)


def term_offsets(cue, terms):
    by_cue = [item for item in terms["terms"] if item.get("cue") == cue["id"]]
    found = []
    for item in by_cue:
        start = 0
        while True:
            offset = cue["text"].find(item["term"], start)
            if offset < 0:
                break
            found.append({"term": item["term"], "off": offset})
            start = offset + len(item["term"])
    return sorted(found, key=lambda item: (item["off"], item["term"]))


def role_for(index, count):
    if index == 0:
        return "r0"
    if index == count - 1:
        return "r9"
    return "g%d" % index


def prepare(args):
    project = Path(args.project).resolve()
    if not project.is_dir():
        raise FilmError("项目目录不存在：%s" % args.project)
    identity_path, _ = project_path(project, args.identity, "身份记录")
    identities = load(identity_path)
    if not isinstance(identities, list):
        raise FilmError("identity.json 必须是身份记录数组")
    identity_definition = producer_schema("climbing-media-prep", "identity")
    for item in identities:
        validate(item, identity_definition, "身份记录")

    source, source_rel = project_path(project, identities[0]["local_copy"], "本地副本")
    media = identities[0]["media"]
    if source.resolve() != Path(media["path"]).resolve():
        raise FilmError("身份记录的 local_copy 与 media.path 不一致")
    if sha256(source) != media["sha256"]:
        raise FilmError("本地副本 sha256 与身份记录不一致")

    names = ("biomech", "techniques", "holds", "contacts", "cues", "terms", "audio")
    resolved = {}
    relative = {}
    for name in names:
        resolved[name], relative[name] = project_path(project, getattr(args, name), name)

    biomech = load(resolved["biomech"])
    techniques = load(resolved["techniques"])
    holds = load(resolved["holds"])
    cues = load(resolved["cues"])
    terms = load(resolved["terms"])
    validate(biomech, producer_schema("climbing-pose-tracking", "biomech"), "biomech")
    validate(techniques, producer_schema("climbing-pose-tracking", "techniques"), "techniques")
    validate(holds, producer_schema("climbing-grip-contact", "holds"), "holds")
    validate(cues, producer_schema("climbing-transcribe", "cues"), "cues")
    validate(terms, producer_schema("climbing-transcribe", "terms"), "terms")
    contacts = load_jsonl(resolved["contacts"], "contacts",
                          producer_schema("climbing-grip-contact", "contacts"))
    if not contacts or contacts[0].get("kind") != "meta":
        raise FilmError("contacts.jsonl 首行必须是 meta")
    if len(contacts) - 1 != biomech["n_frames"]:
        raise FilmError("contacts 与 biomech 帧数不一致")
    if (holds["width"], holds["height"]) != (media["width"], media["height"]):
        raise FilmError("holds 与本地副本的显示宽高不一致")
    if (contacts[0]["width"], contacts[0]["height"]) != (holds["width"], holds["height"]):
        raise FilmError("contacts 与 holds 的显示宽高不一致")

    with wave.open(str(resolved["audio"]), "rb") as audio:
        audio_duration = audio.getnframes() / float(audio.getframerate())
    tail_s = 1.0
    window_start = float(args.window_start)
    window_end = (float(args.window_end) if args.window_end is not None else
                  default_window_end(biomech, media, cues, tail_s))
    if args.max_seconds is not None:
        window_end = min(window_end, window_start + float(args.max_seconds) - tail_s)
    window_end = min(window_end, audio_duration, float(media["duration"]) - tail_s)
    if not (0 <= window_start < window_end):
        raise FilmError("成片窗口无效：[%s, %s]" % (window_start, window_end))
    selected = [dict(cue) for cue in cues if float(cue["start"]) < window_end]
    if len(selected) < 2:
        raise FilmError("成片窗口内至少需要两条字幕")
    if float(selected[-1]["end"]) > window_end + 1e-6:
        raise FilmError("字幕越过成片窗口终点；请先调整窗口")
    caption_max_s = 7.0
    selected[-1]["end"] = window_end
    if window_end - float(selected[-1]["start"]) > caption_max_s + 1e-6:
        raise FilmError("末尾字幕延长后超过 7 秒；请缩短成片窗口")
    for previous, current in zip(selected, selected[1:]):
        if float(previous["end"]) > float(current["start"]) + 1e-6:
            raise FilmError("字幕倒序或重叠")
        if float(previous["start"]) < window_start - 1e-6:
            raise FilmError("当前版本要求窗口起点不晚于首条字幕")

    timed_cues = []
    beat_map = {}
    for index, cue in enumerate(selected):
        role = role_for(index, len(selected))
        start, end = float(cue["start"]), float(cue["end"])
        if end <= start:
            raise FilmError("字幕 %s 的 end 必须晚于 start" % cue["id"])
        timed_cues.append({
            "role": role, "text": cue["text"], "wav": "narration_preview.wav",
            "dur": end - start, "start": start, "end": end,
            "terms": term_offsets(cue, terms),
        })
        beat_map[role] = {"label": "教练原声", "source": "教练原声"}
    # A real-time window needs no narration anchor: flow then keeps one
    # continuous source piece instead of fanning ffmpeg out into 4K MCI chains.
    arrow_role = timed_cues[-1]["role"]
    arrow_track = [{
        "cue": arrow_role, "kind": "motion", "motion": "com", "label": "重心移动",
        "t0": timed_cues[-1]["start"], "t1": timed_cues[-1]["end"],
    }]
    panels = {name: True for name in PANELS}
    parameters = {
        "speed": 1.0, "tail_s": tail_s, "caption_max_s": caption_max_s,
        "com_trail_s": float(args.com_trail_s),
        "debounce": {"on_s": float(args.on_s), "off_s": float(args.off_s)},
        "technique_recent_s": 6.0, "event_min_s": 0.8, "event_max_s": 3.0,
    }
    spec = {
        "schema": "climbing_pose_analysis_film_v1", "title": args.title,
        "source": source_rel, "inputs": relative,
        "window": [window_start, window_end], "panels": panels,
        "parameters": parameters, "renderer": "climbing-explain-render",
        "output": "segments/pose_analysis",
    }
    validate(spec, schema("film_spec"), "成片规格")
    crux = {
        "id": "pose_analysis", "tech": args.title,
        "t0": window_start, "t1": window_end,
        "evidence": {"route_hold_ids": []},
    }
    beats = {
        "schema": "climbing_explain_beats_v1", "crux_id": "pose_analysis",
        "kind": "review", "style": "analysis", "timing": "flow",
        "window": [window_start, window_end],
        "window_limits": [window_start, window_end],
        "speed": {"min": 1.0, "max": 1.0}, "tiles": "hidden",
        "beats": beat_map, "arrows": [],
        "analysis": {
            "panels": panels, "debounce": parameters["debounce"],
            "com_trail_s": parameters["com_trail_s"], "arrow_track": arrow_track,
        },
    }
    validate(beats, producer_schema("climbing-explain-render", "beats"), "beats")
    timed = {
        "schema": "climbing_narration_timed_v1", "kind": "review", "speed": 1.0,
        "total": window_end, "cues": timed_cues,
    }

    work = project / "work" / "pose-analysis"
    render = work / "render"
    dump(work / "film.json", spec)
    dump(render / "beats.json", beats)
    dump(render / "crux.json", crux)
    dump(render / "narration_timed.json", timed)
    shutil.copyfile(resolved["audio"], render / "narration_preview.wav")
    summary = {
        "status": "prepared", "spec": "work/pose-analysis/film.json",
        "render_inputs": "work/pose-analysis/render", "output": spec["output"],
        "window": spec["window"], "cue_count": len(timed_cues),
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0


def probe(executable, final):
    result = subprocess.run([
        executable, "-v", "error", "-show_entries",
        "stream=index,codec_type,codec_name,width,height,avg_frame_rate,nb_frames,duration:format=duration",
        "-of", "json", str(final),
    ], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise VerificationError("ffprobe 失败：%s" % result.stderr.strip())
    return json.loads(result.stdout)


def fps_value(value):
    numerator, denominator = (value.split("/", 1) + ["1"])[:2] if "/" in value else (value, "1")
    return float(numerator) / float(denominator)


def check(args):
    project = Path(args.project).resolve()
    spec_path, _ = project_path(project, args.spec, "成片规格")
    segment = Path(args.segment).resolve()
    try:
        segment_rel = segment.relative_to(project).as_posix()
    except ValueError as exc:
        raise FilmError("段目录必须位于项目目录内") from exc
    if not segment.is_dir():
        raise FilmError("段目录不存在：%s" % args.segment)
    verification_path = segment / "verification.json"
    verification_path.unlink(missing_ok=True)
    spec = load(spec_path)
    validate(spec, schema("film_spec"), "成片规格")
    if segment_rel != spec["output"]:
        raise VerificationError("段目录与成片规格 output 不一致")
    beats = load(segment / "beats.json")
    meta = load(segment / "meta.json")
    validate(beats, producer_schema("climbing-explain-render", "beats"), "beats")
    validate(meta, producer_schema("climbing-explain-render", "segment"), "segment")
    if beats["style"] != "analysis" or meta["style"] != "analysis":
        raise VerificationError("只接受 analysis 样式成片")
    final = segment / "final.mp4"
    if not final.is_file():
        raise VerificationError("缺少 final.mp4")
    text = (segment / "data.js").read_text(encoding="utf-8")
    prefix = "window.__EXPL = "
    if not text.startswith(prefix) or not text.rstrip().endswith(";"):
        raise VerificationError("data.js 不是分析样式产物")
    data = json.loads(text.rstrip()[len(prefix):-1])
    analysis = data.get("analysis") or {}
    for name, enabled in spec["panels"].items():
        if not (analysis.get("panels") or {}).get(name) is enabled:
            raise VerificationError("面板 %s 未按成片规格出现" % name)
    if not analysis.get("captions"):
        raise VerificationError(" captions 面板没有字幕数据")
    if not isinstance(analysis.get("events"), list):
        raise VerificationError("缺少重心转移事件队列")
    frames = data.get("frames") or []
    if len(frames) != meta["n_frames"]:
        raise VerificationError("data.js 帧数与 meta 不一致")
    source_times = [float(frame["t"]) for frame in frames]
    if source_times != sorted(source_times):
        raise VerificationError("源时间发生回退")

    media = probe(args.ffprobe, final)
    videos = [stream for stream in media.get("streams", []) if stream.get("codec_type") == "video"]
    audios = [stream for stream in media.get("streams", []) if stream.get("codec_type") == "audio"]
    if len(videos) != 1:
        raise VerificationError("成片必须恰有一条视频流")
    if not audios:
        raise VerificationError("成片缺少语音音轨")
    video = videos[0]
    duration = float(media.get("format", {}).get("duration") or video["duration"])
    fps = fps_value(video["avg_frame_rate"])
    measured = {
        "path": "final.mp4", "sha256": sha256(final), "duration": duration,
        "width": int(video["width"]), "height": int(video["height"]), "fps": fps,
    }
    if (measured["width"], measured["height"]) != (1080, 1920):
        raise VerificationError("成片不是 1080×1920 的 9:16 画布")
    if abs(fps - 30.0) > 1e-6:
        raise VerificationError("成片帧率不是 30 fps")
    if measured["sha256"] != meta["video"]["sha256"]:
        raise VerificationError("final.mp4 sha256 与 meta 不一致")
    if abs(duration - float(meta["video"]["duration"])) > 2.0 / 30:
        raise VerificationError("final.mp4 时长与 meta 不一致")
    expected = spec["window"][1] - spec["window"][0] + spec["parameters"]["tail_s"]
    if abs(duration - expected) > 2.0 / 30:
        raise VerificationError("成片时长 %.4f 与规格 %.4f 不一致" % (duration, expected))
    decoded = subprocess.run([
        args.ffmpeg, "-v", "error", "-i", str(final), "-f", "null", "-",
    ], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if decoded.returncode:
        raise VerificationError("成片完整解码失败：%s" % decoded.stderr.strip())
    report = {
        "status": "verified", "schema": "climbing_pose_analysis_verification_v1",
        "final": (segment_rel + "/final.mp4"), "video": measured,
        "checks": {
            "contracts": True, "decode": True, "audio": True, "panels": True,
            "source_time_monotonic": True, "duration_matches_spec": True,
        },
    }
    dump(verification_path, report)
    print(json.dumps(report, ensure_ascii=False))
    return 0


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    sub = result.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare", help="write film.json and analysis-render inputs")
    prep.add_argument("--project", required=True)
    prep.add_argument("--identity", required=True)
    for name in ("biomech", "techniques", "holds", "contacts", "cues", "terms", "audio"):
        prep.add_argument("--" + name, required=True)
    prep.add_argument("--title", required=True)
    prep.add_argument("--window-start", type=float, default=0.0)
    prep.add_argument("--window-end", type=float)
    prep.add_argument("--max-seconds", type=float)
    prep.add_argument("--com-trail-s", type=float, default=2.5)
    prep.add_argument("--on-s", type=float, default=0.2)
    prep.add_argument("--off-s", type=float, default=0.2)
    prep.set_defaults(func=prepare)
    verify = sub.add_parser("check", help="verify final.mp4, contracts, panels and audio")
    verify.add_argument("--project", required=True)
    verify.add_argument("--spec", required=True)
    verify.add_argument("--segment", required=True)
    verify.add_argument("--ffprobe", default="ffprobe")
    verify.add_argument("--ffmpeg", default="ffmpeg")
    verify.set_defaults(func=check)
    return result


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except VerificationError as exc:
        print("make_film.py: %s" % exc, file=sys.stderr)
        return 3
    except (FilmError, OSError, ValueError, json.JSONDecodeError, wave.Error) as exc:
        print("make_film.py: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
