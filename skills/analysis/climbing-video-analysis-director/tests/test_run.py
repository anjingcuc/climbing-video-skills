import engine_adapter
import run


def test_forwards_every_argument_and_original_exit_code(tmp_path):
    (tmp_path / "grip_route.py").write_text("# test double\n", encoding="utf-8")
    env = {
        "CLIMBING_DIRECTOR_CRUX_SCRIPTS": str(tmp_path),
        "CLIMBING_DIRECTOR_PYTHON": r"C:\Python\python.exe",
    }
    args = ["input file.json", "--route", "橙色", "--flag=value", "--", "-x"]
    seen = []

    def fake_call(argv):
        seen.append(argv)
        return 37

    rc = engine_adapter.run_engine("grip-route", args, environ=env, runner=fake_call)

    assert rc == 37
    assert seen == [[
        r"C:\Python\python.exe",
        str(tmp_path / "grip_route.py"),
        *args,
    ]]


def test_main_forwards_help_and_exit_code_without_parsing(monkeypatch):
    seen = []

    def fake_run(command, args):
        seen.append((command, args))
        return 19

    monkeypatch.setattr(run, "run_engine", fake_run)
    rc = run.main(["extract_pose", "video.mp4", "-o", "a b.json", "--help"])

    assert rc == 19
    assert seen == [("extract-pose", ["video.mp4", "-o", "a b.json", "--help"])]


def test_missing_engine_has_actionable_error(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CLIMBING_DIRECTOR_CRUX_SCRIPTS", str(tmp_path))

    rc = run.main(["grip-route", "anything"])

    assert rc == engine_adapter.EXIT_MISSING_ENGINE
    err = capsys.readouterr().err
    assert "CLIMBING_DIRECTOR_CRUX_SCRIPTS" in err
    assert "climbing-crux-explainer-jianying" in err
    assert "grip_route.py" in err
    assert "不会复制" in err


def test_each_required_engine_has_an_adapter():
    required = {"grip-route", "mine-cruxes", "refine-tech", "build-draft", "title-card"}
    assert required <= set(engine_adapter.ENGINES)
    assert engine_adapter.ENGINES["grip-route"].script == "grip_route.py"
    assert engine_adapter.ENGINES["mine-cruxes"].script == "mine_cruxes.py"
    assert engine_adapter.ENGINES["refine-tech"].script == "refine_tech.py"
    assert engine_adapter.ENGINES["build-draft"].script == "build_draft.py"
    assert engine_adapter.ENGINES["title-card"].script == "gen_title_card.py"


def test_pose_and_install_adapters_point_to_upstream_scripts():
    expected = {
        "transcribe": "transcribe.py",
        "caption": "caption_fix.py",
        "extract-pose": "extract_pose.py",
        "biomech": "biomech.py",
        "tech-moves": "tech_moves.py",
        "validate": "validate.py",
        "install-draft": "install_draft.py",
    }
    for command, filename in expected.items():
        assert engine_adapter.ENGINES[command].script == filename


def test_unknown_command_is_usage_error(capsys):
    assert run.main(["not-a-command"]) == 2
    assert "未知子命令" in capsys.readouterr().err


def test_launch_error_is_actionable(tmp_path, monkeypatch, capsys):
    (tmp_path / "grip_route.py").write_text("# test double\n", encoding="utf-8")
    monkeypatch.setenv("CLIMBING_DIRECTOR_CRUX_SCRIPTS", str(tmp_path))
    monkeypatch.setattr(
        engine_adapter.subprocess,
        "call",
        lambda argv: (_ for _ in ()).throw(OSError("python missing")),
    )

    assert run.main(["grip-route"]) == engine_adapter.EXIT_LAUNCH_ERROR
    assert "CLIMBING_DIRECTOR_PYTHON" in capsys.readouterr().err
