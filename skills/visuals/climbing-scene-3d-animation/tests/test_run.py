# -*- coding: utf-8 -*-
"""Adapter tests use temporary data only; no shared engine is executed."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import run  # noqa: E402
from build_scene import build_scene  # noqa: E402


def test_scene_command_forwards_raw_options_and_writes_scene(tmp_path):
    camera = json.loads((ROOT / "assets" / "camera.default.json").read_text(encoding="utf-8"))
    avatar = json.loads((ROOT / "assets" / "avatar.default.json").read_text(encoding="utf-8"))
    avatar["model_source"] = "procedural"  # explicitly preview-only
    values = {
        "route": {"image_size": [1080, 1920], "holds": [
            {"id": 1, "x": 540, "y": 960, "r": 20,
             "contact_pixel": [540, 960], "limbs": ["lh"]}]},
        "crux": {"tech": "side_on", "t0": 1, "t1": 2},
        "camera": camera,
        "avatar": avatar,
    }
    paths = {}
    for name, value in values.items():
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(value), encoding="utf-8")
        paths[name] = path
    out = tmp_path / "scene.json"
    code = run.main(["scene", "--route", str(paths["route"]),
                     "--crux", str(paths["crux"]), "--camera", str(paths["camera"]),
                     "--avatar", str(paths["avatar"]), "--out", str(out),
                     "--mode", "preview"])
    assert code == 0
    scene = json.loads(out.read_text(encoding="utf-8"))
    assert scene["delivery"]["mode"] == "preview"
    assert scene["routes"][0]["holds"][0]["source_pixel"] == [540, 960]


def test_shared_engine_missing_has_actionable_error(tmp_path):
    missing = tmp_path / "not-a-shared-engine"
    with pytest.raises(run.AdapterError) as caught:
        run.shared_script("gen_anim.py", missing)
    message = str(caught.value)
    assert "共享引擎缺失" in message
    assert str(missing / "gen_anim.py") in message
    assert "CLIMBING_CRUX_SCRIPTS" in message
    assert "不会复制旧实现" in message


def test_parser_exposes_all_four_subcommands():
    parser = run.make_parser()
    assert parser.parse_args(["scene"]).command == "scene"
    for argv in (["build-data"], ["build-three"], ["mux"]):
        with pytest.raises(SystemExit) as caught:
            parser.parse_args(argv)
        # Missing required arguments show parser help/error, never engine execution.
        assert caught.value.code == 2


def test_final_narration_gate_requires_real_wav_and_duration(tmp_path):
    with pytest.raises(run.AdapterError, match="narration_enriched"):
        run._narration_gate(None, "final")
    manifest = tmp_path / "narration_enriched.json"
    manifest.write_text(json.dumps([{"role": "hook", "text": "难点", "dur": 1.2}]),
                        encoding="utf-8")
    with pytest.raises(run.AdapterError, match="WAV"):
        run._narration_gate(manifest, "final")
    wav = tmp_path / "hook.wav"
    wav.write_bytes(b"RIFF-test")
    manifest.write_text(json.dumps([{"role": "hook", "text": "难点",
                                     "dur": 1.2, "wav": str(wav)}]), encoding="utf-8")
    assert run._narration_gate(manifest, "final") is True
    manifest.write_text(json.dumps([{"role": "hook", "text": "难点",
                                     "dur": float("nan"), "wav": str(wav)}]), encoding="utf-8")
    with pytest.raises(run.AdapterError, match="有限实测正时长"):
        run._narration_gate(manifest, "final")
    assert run._narration_gate(None, "preview") is False


def _write_final_scene(tmp_path: Path) -> Path:
    camera = json.loads((ROOT / "assets" / "camera.default.json").read_text(encoding="utf-8"))
    avatar = {"height_cm": 165, "arm_span_cm": 162, "weight_kg": 60,
              "model_file": "character.glb", "model_source": "prebuilt_glb",
              "generator": "CharacterCreator+MakeHuman/MPFB2",
              "rig": "makehuman_game_engine_53", "license_verified": True,
              "prebuilt_glb": {"path": "character.glb"}}
    route = {"image_size": [1080, 1920], "holds": [
        {"id": 1, "x": 540, "y": 960, "r": 20,
         "contact_pixel": [540, 960], "limbs": ["lh"]}]}
    scene = build_scene(route, {"tech": "side_on"}, camera, avatar, mode="final")
    (tmp_path / "character.glb").write_bytes(b"character")
    (tmp_path / "wall.glb").write_bytes(b"wall")
    (tmp_path / "holds.glb").write_bytes(b"holds")
    path = tmp_path / "scene.json"
    path.write_text(json.dumps(scene), encoding="utf-8")
    return path


def test_build_three_stages_separate_glb_assets(tmp_path):
    source = _write_final_scene(tmp_path)
    out = tmp_path / "three"
    staged_path = run._stage_scene(source, out, "final")
    staged = json.loads(staged_path.read_text(encoding="utf-8"))
    assert (out / "scene_assets" / "wall.glb").read_bytes() == b"wall"
    assert (out / "scene_assets" / "holds.glb").read_bytes() == b"holds"
    assert (out / "scene_assets" / "character.glb").read_bytes() == b"character"
    assert staged["assets"] == {"wall_glb": "scene_assets/wall.glb",
                                "holds_glb": "scene_assets/holds.glb",
                                "character_glb": "scene_assets/character.glb"}
    assert staged["avatar"]["model_file"] == "scene_assets/character.glb"
    run.validate_final_scene(staged, out, check_files=True)


def test_prebuilt_renderer_gate_rejects_procedural_html(tmp_path):
    assets = tmp_path / "scene_assets"
    assets.mkdir()
    (assets / "character.glb").write_bytes(b"character")
    index = tmp_path / "index.html"
    index.write_text("<script>function makeTorso() {}</script>", encoding="utf-8")
    with pytest.raises(run.AdapterError, match="procedural 主角色"):
        run._verify_prebuilt_renderer(tmp_path)
    index.write_text(
        "<script>window.__CLIMBING_PREBUILT_GLB__ = true; "
        "const loader = new GLTFLoader(); loader.load('scene_assets/character.glb'); "
        "fetch('scene.json');</script>", encoding="utf-8")
    run._verify_prebuilt_renderer(tmp_path)


def test_mux_rejects_preview_before_calling_shared_engine(tmp_path):
    delivery = {"mode": "preview", "narration_enriched": False}
    (tmp_path / run.DELIVERY_FILE).write_text(json.dumps(delivery), encoding="utf-8")
    args = argparse.Namespace(anim_dir=tmp_path, shared_scripts=tmp_path / "missing")
    with pytest.raises(run.AdapterError, match="preview"):
        run.mux(args)


def test_mux_requires_adapter_delivery_manifest(tmp_path):
    args = argparse.Namespace(anim_dir=tmp_path, shared_scripts=tmp_path / "missing")
    with pytest.raises(run.AdapterError, match=run.DELIVERY_FILE):
        run.mux(args)


def test_run_shared_invokes_existing_script_without_copying(monkeypatch, tmp_path):
    script = tmp_path / "gen_anim.py"
    script.write_text("# shared engine placeholder\n", encoding="utf-8")
    calls = []

    class Result:
        returncode = 0

    monkeypatch.setattr(run.subprocess, "run", lambda command, check: calls.append(command) or Result())
    run.run_shared("gen_anim.py", ["--help"], tmp_path)
    assert calls == [[sys.executable, str(script), "--help"]]
    assert not (ROOT / "scripts" / "gen_anim.py").exists()


def test_final_browser_evidence_is_required_and_checked(tmp_path):
    with pytest.raises(run.AdapterError, match="verification.json"):
        run._verify_browser_evidence(tmp_path)
    evidence = {"ok": True, "deterministicSeek": True, "consoleErrors": [],
                "samples": [{"sample": {"glb": {"depthModel": {"method": "declared"}, "grip": {"mode": "preset"}}},
                             "sceneGeometry": {"wallFrontZ": 0, "holds": [{"id": 1}]},
                             "sceneAssets": {"error": None}}]}
    (tmp_path / "verification.json").write_text(json.dumps(evidence), encoding="utf-8")
    run._verify_browser_evidence(tmp_path)
    evidence["samples"][0]["sceneGeometry"]["wallFrontZ"] = -20
    (tmp_path / "verification.json").write_text(json.dumps(evidence), encoding="utf-8")
    with pytest.raises(run.AdapterError, match="Z=0"):
        run._verify_browser_evidence(tmp_path)
