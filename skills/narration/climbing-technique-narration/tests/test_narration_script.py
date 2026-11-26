# -*- coding: utf-8 -*-
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from narration_script import (  # noqa: E402
    NarrationScriptError,
    build_narration_script,
    validate_script,
)


def principle():
    return {
        "id": "side_on",
        "hook": "为什么侧身更省力？",
        "principle": "转髋让重心进入支撑三角，缩短重力力臂。",
        "steps": [
            {"t": "转髋", "d": "踩点脚外旋，髋部贴墙", "focus": ["hips", "lf"], "zoom": 1.8},
            {"t": "内收", "d": "重心移进支撑三角", "focus": "com", "focus_at": "peak"},
            {"t": "锁定", "d": "右手稳定锁定，肩背保持张力"},
        ],
        "coach": {"cue": "肚脐找墙，不要只转肩"},
        "source": {"book": "legal.pdf", "page": 42},
    }


def test_fixed_order_and_focus_metadata_survive():
    cues = build_narration_script(principle())
    assert [cue["role"] for cue in cues] == [
        "hook", "step1", "step2", "zoom", "step3", "principle"
    ]
    assert cues[1]["focus"] == ["hips", "lf"]
    assert cues[1]["zoom"] == 1.8
    assert cues[2]["focus"] == "com"
    assert cues[2]["focus_at"] == "peak"
    assert cues[3]["text"] == principle()["coach"]["cue"]
    assert all(not ({"start", "end", "dur", "duration"} & set(cue)) for cue in cues)


def test_zoom_is_optional_and_does_not_disturb_step_order():
    value = principle()
    value["steps"] = value["steps"][:2]
    del value["coach"]
    assert [cue["role"] for cue in build_narration_script(value)] == [
        "hook", "step1", "step2", "principle"
    ]


def test_rejects_more_than_three_steps_and_empty_text():
    value = principle()
    value["steps"].append({"t": "额外", "d": "额外一步"})
    with pytest.raises(NarrationScriptError, match="at most 3"):
        build_narration_script(value)
    value = principle()
    value["steps"][0]["d"] = "  "
    with pytest.raises(NarrationScriptError, match="non-empty"):
        build_narration_script(value)


def test_rejects_duplicate_roles_and_pretss_estimates():
    with pytest.raises(NarrationScriptError, match="duplicate role"):
        validate_script([
            {"role": "hook", "text": "甲"},
            {"role": "hook", "text": "乙"},
        ])
    with pytest.raises(NarrationScriptError, match="must not contain timing"):
        validate_script([{"role": "hook", "text": "甲", "dur": 1.2}])
