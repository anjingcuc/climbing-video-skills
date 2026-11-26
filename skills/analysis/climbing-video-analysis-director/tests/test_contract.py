import json
from pathlib import Path

import contract_check


SKILL_ROOT = Path(__file__).resolve().parents[1]


def make_hold(hold_id=1, on_route=True):
    return {
        "id": hold_id,
        "cluster": 2,
        "kind": "Colored",
        "x": 100.0,
        "y": 200.0,
        "r": 20.0,
        "bbox": [80.0, 180.0, 120.0, 220.0],
        "area": 400,
        "on_route": on_route,
        "n_contact_frames": 8 if on_route else 0,
        "limbs": ["lf"] if on_route else [],
        "status": "confirmed" if on_route else "unconfirmed",
    }


def make_route():
    return {
        "schema": "grip_route_v2",
        "color": "orange",
        "cluster": 2,
        "source": "GRIP + pose contact evidence",
        "image_size": [1080, 1920],
        "n_grip_color_holds": 2,
        "n": 1,
        "candidate_holds": [make_hold(1), make_hold(2, False)],
        "holds": [make_hold(1)],
        "contact_summary": {
            "on_frames": 8,
            "unknown_frames": 2,
            "velocity_on_frames": 1,
            "recovered_on_frames": 7,
        },
    }


def make_frame(i, lf="off", rf="off"):
    statuses = {"lh": "unknown", "rh": "unknown", "lf": lf, "rf": rf}
    evidence = {}
    contacts = {}
    for limb, status in statuses.items():
        evidence[limb] = {"status": status, "hold_id": 1 if status == "on" else None}
        contacts[limb] = status == "on"
    return {
        "i": i,
        "contacts": contacts,
        "n": sum(contacts.values()),
        "contact_evidence": evidence,
    }


def make_analysis(lf="off", rf="off"):
    return {
        "meta": {"contact_model": "grip_route_v1", "video": "source.mp4"},
        "stats": {"fps": 10},
        "frames": [make_frame(i, lf, rf) for i in range(3)],
    }


def dyno_entry():
    return {
        "id": "crux_01",
        "tech": "dyno",
        "t0": 0.0,
        "t1": 0.3,
        "origin": "candidate",
        "evidence": {"vision_check": "已查三帧", "pose_note": "逐帧接触复核"},
        "refine": {
            "dyno_evidence_sufficient": True,
            "both_off_frames": 3,
            "both_feet_off_s": 0.3,
        },
    }


def make_manifest(selected=None, directives=None):
    selected = [dyno_entry()] if selected is None else selected
    return {
        "schema": "climbing_crux_manifest_v1",
        "video": "source.mp4",
        "route_color": "orange",
        "route_file": "work/route.json",
        "candidates_file": "work/crux_candidates_refined.json",
        "user_directed": [] if directives is None else directives,
        "selected": selected,
        "confirmation": {
            "status": "confirmed",
            "selected_ids": [item["id"] for item in selected],
            "note": "用户已确认",
        },
    }


def make_plan():
    return {
        "series": "测试",
        "sources": [
            {"id": "v01", "path": "source.mp4", "kind": "source"},
            {"id": "a01", "path": "anim3d/dyno/final", "kind": "anim"},
        ],
        "segments": [
            {"id": "hook", "src": "v01", "in": 0.0, "out": 0.2, "role": "hook"},
            {"id": "hook_a", "src": "a01", "in": 0.0, "out": 0.2, "role": "hook_anim"},
            {"id": "title", "role": "title", "dur": 2.0, "png": "draft_assets/title.png"},
            {"id": "main1", "src": "v01", "in": 0.0, "out": 0.2, "role": "main"},
            {"id": "anim1", "src": "a01", "in": 0.0, "out": None, "role": "anim"},
            {"id": "replay", "src": "v01", "in": 0.0, "out": 0.2, "role": "replay"},
            {"id": "main2", "src": "v01", "in": 0.2, "out": None, "role": "main"},
        ],
        "captions": [
            {"src": "v01", "file": "work/caps.json"},
            {"src": "a01", "file": "anim3d/dyno/narration.json"},
        ],
        "breaths": {"v01": "work/words.json"},
    }


def write_staging(root, gap=False):
    root.mkdir(exist_ok=True)
    second_start = 61 if gap else 60
    content = {
        "name": "draft",
        "fps": 30,
        "duration": 100,
        "tracks": [
            {
                "name": "footage",
                "type": "video",
                "segments": [
                    {"target_timerange": {"start": 0, "duration": 60}},
                    {"target_timerange": {"start": second_start, "duration": 40}},
                ],
            },
            {
                "name": "Subtitles",
                "type": "text",
                "segments": [{"target_timerange": {"start": 0, "duration": 50}}],
            },
        ],
    }
    (root / "draft_content.json").write_text(json.dumps(content), encoding="utf-8")
    (root / "draft_info.json").write_text(json.dumps({"name": "draft"}), encoding="utf-8")
    (root / "draft_meta_info.json").write_text(
        json.dumps({"draft_name": "draft", "draft_materials": []}), encoding="utf-8")


def test_route_contract_accepts_candidates_and_confirmed_holds():
    assert contract_check.validate_route(make_route()) == []


def test_route_contract_rejects_unconfirmed_hold_in_confirmed_list():
    route = make_route()
    route["holds"] = [make_hold(2, False)]
    errors = contract_check.validate_route(route)
    assert any("确认点" in error or "status" in error for error in errors)


def test_analysis_contract_preserves_unknown_as_valid_non_contact():
    analysis = make_analysis(lf="unknown", rf="on")
    assert contract_check.validate_analysis(analysis) == []


def test_dyno_accepts_recomputed_double_explicit_off():
    errors = contract_check.validate_crux_manifest(make_manifest(), make_analysis())
    assert errors == []


def test_dyno_never_counts_unknown_or_legacy_false_as_flight():
    analysis = make_analysis(lf="unknown", rf="off")
    assert all(not frame["contacts"]["lf"] for frame in analysis["frames"])
    errors = contract_check.validate_crux_manifest(make_manifest(), analysis)
    assert any("逐帧证据不足" in error for error in errors)


def test_dyno_requires_both_feet_not_only_one():
    errors = contract_check.validate_crux_manifest(
        make_manifest(), make_analysis(lf="off", rf="on"))
    assert any("逐帧证据不足" in error for error in errors)


def test_dyno_requires_analysis_even_with_refine_summary():
    errors = contract_check.validate_crux_manifest(make_manifest())
    assert any("--analysis" in error for error in errors)


def test_user_directed_crux_must_be_selected_first():
    candidate = dyno_entry()
    candidate["tech"] = "high_step"
    candidate["refine"] = {"reviewed": True}
    user = {
        "id": "crux_user",
        "directive_id": "user_01",
        "tech": "undercling",
        "t0": 4.0,
        "t1": 6.0,
        "origin": "user",
        "evidence": {"vision_check": "已查", "pose_note": "反提接触"},
    }
    directives = [{"id": "user_01", "tech": "undercling", "t0": 4.0, "t1": 6.0}]
    manifest = make_manifest([candidate, user], directives)
    errors = contract_check.validate_crux_manifest(manifest, make_analysis())
    assert any("排在自动候选之前" in error for error in errors)

    manifest = make_manifest([user, candidate], directives)
    assert contract_check.validate_crux_manifest(manifest, make_analysis()) == []


def test_user_confirmation_is_mandatory():
    manifest = make_manifest()
    manifest["confirmation"]["status"] = "pending"
    assert any("confirmed" in error for error in
               contract_check.validate_crux_manifest(manifest, make_analysis()))


def test_plan_accepts_only_final_and_narration_for_animation(tmp_path):
    plan = make_plan()
    analysis = {"meta": {"video": str(tmp_path / "source.mp4")}}
    assert contract_check.validate_plan(plan, tmp_path, analysis) == []

    plan["sources"][1]["path"] = "anim/dyno/renders"
    plan["captions"][1]["file"] = "anim3d/dyno/narration.wav"
    errors = contract_check.validate_plan(plan, tmp_path, analysis)
    assert any("final" in error for error in errors)
    assert any("narration.json" in error for error in errors)


def test_plan_accepts_a_coach_review_right_after_the_replay(tmp_path):
    # 教练点评段是讲解片的姊妹片：接在难点回放之后，点评完回到真实片
    plan = make_plan()
    analysis = {"meta": {"video": str(tmp_path / "source.mp4")}}
    plan["sources"].append({"id": "r01", "path": "anim3d/review/final", "kind": "anim"})
    plan["captions"].append({"src": "r01", "file": "anim3d/review/narration.json"})
    review = {"id": "review1", "src": "r01", "in": 0.0, "out": None, "role": "review"}
    segs = plan["segments"]
    segs.insert(segs.index(next(s for s in segs if s["id"] == "main2")), review)
    assert contract_check.validate_plan(plan, tmp_path, analysis) == []

    segs.remove(review)                                   # before the replay instead: rejected
    segs.insert(segs.index(next(s for s in segs if s["id"] == "replay")), review)
    errors = contract_check.validate_plan(plan, tmp_path, analysis)
    assert any("replay 之后" in error for error in errors)

    segs.remove(review)                                   # another anim right after the review: rejected
    segs.insert(segs.index(next(s for s in segs if s["id"] == "main2")), review)
    segs.remove(next(s for s in segs if s["id"] == "main2"))
    segs.append({"id": "anim2", "src": "a01", "in": 0.0, "out": None, "role": "anim"})
    assert any("review 之后" in error for error in contract_check.validate_plan(plan, tmp_path, analysis))


def test_plan_source_must_equal_analysis_video(tmp_path):
    analysis = {"meta": {"video": str(tmp_path / "other.mp4")}}
    errors = contract_check.validate_plan(make_plan(), tmp_path, analysis)
    assert any("同一源片" in error for error in errors)


def test_plan_with_source_captions_requires_breath_words(tmp_path):
    plan = make_plan()
    plan["breaths"] = {}
    errors = contract_check.validate_plan(plan, tmp_path)
    assert any("词级 words" in error for error in errors)


def test_staging_contract_checks_contiguous_video_track(tmp_path):
    write_staging(tmp_path)
    assert contract_check.validate_staging(tmp_path) == []

    gap_dir = tmp_path / "gap"
    write_staging(gap_dir, gap=True)
    errors = contract_check.validate_staging(gap_dir)
    assert any("间隙或重叠" in error or "末端" in error for error in errors)


def test_malformed_nested_containers_return_errors_not_exceptions(tmp_path):
    manifest = make_manifest()
    manifest["selected"] = [{"id": "bad", "tech": "high_step", "origin": "candidate",
                             "t_peak": 1.0}]
    manifest["confirmation"]["selected_ids"] = ["bad"]
    assert contract_check.validate_crux_manifest(manifest)

    plan = make_plan()
    plan["segments"] = [None, {"id": [], "role": "main", "src": []}]
    plan["captions"] = [None]
    assert contract_check.validate_plan(plan, tmp_path, require_assets=True)

    write_staging(tmp_path)
    content_path = tmp_path / "draft_content.json"
    content = json.loads(content_path.read_text(encoding="utf-8"))
    content["tracks"][0]["segments"].append(None)
    content_path.write_text(json.dumps(content), encoding="utf-8")
    assert contract_check.validate_staging(tmp_path)


def test_skill_frontmatter_references_and_size():
    text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\n")
    frontmatter = text.split("---", 2)[1]
    keys = [line.split(":", 1)[0] for line in frontmatter.splitlines() if line.strip()]
    assert keys == ["name", "description"]
    assert "不适用" in frontmatter or "不负责" in frontmatter
    assert len(text.splitlines()) < 500
    assert (SKILL_ROOT / "references" / "ANALYSIS-CONTRACT.md").is_file()
    assert (SKILL_ROOT / "references" / "DIRECTION.md").is_file()
    assert not (SKILL_ROOT / "scripts" / "example.py").exists()
    assert not (SKILL_ROOT / "references" / "api_reference.md").exists()
    assert not (SKILL_ROOT / "assets" / "example_asset.txt").exists()
