import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from grip_route import grip_hold_contours, state_holds  # noqa: E402


def test_own_pixels_become_scaled_ordered_contour():
    # 2x2 mask square in a 4x4 GRIP analysis image.
    raw = {"id": 1, "own_pixels": [5, 6, 9, 10]}
    outlines = grip_hold_contours(raw, 4, 4, 2.0, 3.0)
    assert len(outlines) == 1
    assert len(outlines[0]) >= 4
    xs = [p[0] for p in outlines[0]]
    ys = [p[1] for p in outlines[0]]
    assert min(xs) >= 2 and max(xs) <= 6
    assert min(ys) >= 3 and max(ys) <= 9


def test_state_holds_retains_outline_and_explicit_fallback():
    state = {"fw": 8, "fh": 12, "aw": 4, "ah": 4, "excluded": [],
             "holds": [
                 {"id": 1, "cluster": 1, "kind": "Colored", "area": 4,
                  "centroid": [1.5, 1.5], "bbox": [1, 1, 3, 3],
                  "own_pixels": [5, 6, 9, 10]},
                 {"id": 2, "cluster": 1, "kind": "Colored", "area": 4,
                  "centroid": [1, 1], "bbox": [0, 0, 2, 2]},
             ]}
    holds = state_holds(state)
    assert holds[0]["contour"] and holds[0]["contours"]
    assert holds[0]["outline_source"].startswith("GRIP own_pixels")
    assert holds[1]["contour"] is None
    assert holds[1]["outline_source"] == "bbox_fallback"
