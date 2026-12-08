"""Contract-fixture builders for the public make_film.py CLI tests."""
import hashlib
import json
import wave
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
SKILL = REPO / "skills" / "entries" / "climbing-pose-analysis"
CAP = REPO / "skills" / "capabilities"
SCRIPT = SKILL / "scripts" / "make_film.py"


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, str):
        path.write_text(value, encoding="utf-8")
    else:
        path.write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def make_project(root):
    root = Path(root)
    assets = root / "assets"
    pose = root / "pose"
    holds_dir = root / "holds"
    subs = root / "subs"
    for directory in (assets, pose, holds_dir, subs):
        directory.mkdir(parents=True, exist_ok=True)

    video = assets / "source.mp4"
    video.write_bytes(b"contract-fixture-video")
    digest = hashlib.sha256(video.read_bytes()).hexdigest()
    identity = read(CAP / "climbing-media-prep/tests/fixtures/identity.valid.json")
    identity.update({
        "source": str(root / "original.mp4"),
        "local_copy": str(video.resolve()),
        "bytes": video.stat().st_size,
        "source_sha256": digest,
        "local_sha256": digest,
        "copy_tool": "python-stream",
    })
    identity["media"].update({
        "path": str(video.resolve()), "sha256": digest,
        "duration": 3.0, "width": 2160, "height": 3840, "fps": 30.0,
    })
    write(assets / "identity.json", [identity])

    biomech = read(CAP / "climbing-pose-tracking/tests/fixtures/biomech.good.json")
    techniques = read(CAP / "climbing-pose-tracking/tests/fixtures/techniques.good.json")
    write(pose / "biomech.json", biomech)
    write(pose / "techniques.json", techniques)

    holds = read(CAP / "climbing-grip-contact/tests/fixtures/holds.valid.json")
    holds["width"], holds["height"] = 2160, 3840
    holds["source"]["size"] = {"full": [2160, 3840], "analysis": [2160, 3840]}
    write(holds_dir / "holds.json", holds)
    contact_lines = [json.loads(line) for line in (
        CAP / "climbing-grip-contact/tests/fixtures/contacts.valid.jsonl"
    ).read_text(encoding="utf-8").splitlines() if line.strip()]
    meta = contact_lines[0]
    meta["n_frames"] = biomech["n_frames"]
    rows = [meta]
    template = contact_lines[1]
    for frame in biomech["frames"]:
        row = dict(template)
        row["i"], row["t"] = frame["i"], frame["t"]
        rows.append(row)
    write(holds_dir / "contacts.jsonl", "".join(
        json.dumps(row, ensure_ascii=False) + "\n" for row in rows))

    cues = read(CAP / "climbing-transcribe/tests/fixtures/cues.valid.json")
    terms = read(CAP / "climbing-transcribe/tests/fixtures/terms.valid.json")
    write(subs / "cues.json", cues)
    write(subs / "terms.json", terms)
    audio = subs / "narration_cut.wav"
    with wave.open(str(audio), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b"\0\0" * 16000 * 3)
    return {
        "project": root,
        "video": video,
        "identity": assets / "identity.json",
        "biomech": pose / "biomech.json",
        "techniques": pose / "techniques.json",
        "holds": holds_dir / "holds.json",
        "contacts": holds_dir / "contacts.jsonl",
        "cues": subs / "cues.json",
        "terms": subs / "terms.json",
        "audio": audio,
    }


def prepare_args(paths, window_end="2.0"):
    return [
        "prepare", "--project", str(paths["project"]),
        "--contracts-root", str(CAP),
        "--identity", str(paths["identity"]),
        "--biomech", str(paths["biomech"]),
        "--techniques", str(paths["techniques"]),
        "--holds", str(paths["holds"]),
        "--contacts", str(paths["contacts"]),
        "--cues", str(paths["cues"]),
        "--terms", str(paths["terms"]),
        "--audio", str(paths["audio"]),
        "--title", "黑 V3 · 三点平衡",
        "--window-end", window_end,
    ]
