"""W3 measures the painted part of a frame, not the white UIGradient tint."""
import importlib.util
from pathlib import Path

import pytest


spec = importlib.util.spec_from_file_location("canvas_validate", Path(__file__).parents[1] / "schema" / "validate.py")
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)


def typed(kind, value):
    return {"$type": kind, "value": value}


def paint(*stops, **geometry):
    return {"type": "linear", "stops": [{"at": t, "color": color} for t, color in stops], **geometry}


def check(gradient, x=0, y=0, width=40, height=20, fg="#FFFFFF", frame=None, text=None, extra=None):
    label = {"className": "TextLabel", "name": "Label", "id": "label", "properties": {
        "TextColor3": typed("Color3", fg), "TextSize": 16, "BackgroundTransparency": 1,
        "Size": typed("UDim2", [0, width, 0, height]), "Position": typed("UDim2", [0, x, 0, y]),
        **(text or {})}}
    panel = {"className": "Frame", "name": "Panel", "id": "panel", "properties": {
        "BackgroundColor3": typed("Color3", "#FFFFFF"), "Size": typed("UDim2", [0, 200, 0, 100]),
        **(frame or {})}, "children": [label, {"className": "UIGradient", "name": "Gradient", "id": "native"},
                                      *(extra or [])]}
    doc = {"root": {"className": "ScreenGui", "id": "main", "name": "Main", "children": [panel]}}
    if gradient is not None:
        doc["extensions"] = {"swissui.canvas": {"paints": {"panel": gradient}}}
    ctx = validator.Ctx(doc, None)
    validator.design_checks(ctx, [], [None])
    return [warning for warning in ctx.warnings if warning.startswith("W3 ")]


def test_only_local_area_counts_even_with_other_bright_stops():
    gradient = paint((0, "#080912"), (.6, "#181820"), (.8, "#FFFFFF"), (1, "#080912"))
    assert check(gradient, x=20) == []
    # The light stop lies inside the rectangle, away from its centre and edges.
    warning, = check(gradient, x=80, width=120)
    assert "Kontrast 1.00:1" in warning and "Verlauf von panel" in warning


def test_full_color_range_crosses_foreground_but_hard_transition_does_not():
    ramp = paint((0, "#000000"), (1, "#FFFFFF"))
    edge = paint((.5, "#000000"), (.5, "#FFFFFF"))
    assert "1.00:1" in check(ramp, width=200, fg="#767676")[0]
    assert check(edge, width=200, fg="#767676") == []
    assert check(edge, width=100) == []
    assert "1.00:1" in check(edge, x=100)[0]


def test_darkest_mixed_channel_color_is_inside_the_segment():
    gradient = paint((0, "#FF0000"), (1, "#00AA00"))
    assert all(validator.contrast("#000000", stop["color"]) > 4.5 for stop in gradient["stops"])
    warning, = check(gradient, width=200, fg="#000000")
    assert "unter 4.5:1" in warning


def test_rotated_axis_center_scale_and_anchor():
    gradient = paint((0, "#000000"), (1, "#FFFFFF"), angle=-90, center=[.5, .25], scale=[.25, 1])
    assert check(gradient, y=60) == []
    assert "1.00:1" in check(gradient, y=0)[0]
    edge = paint((.5, "#151515"), (.5, "#FFFFFF"))
    assert check(edge, text={"AnchorPoint": typed("Vector2", [1, 0]), "Position": typed("UDim2", [.5, 0, 0, 0])}) == []
    assert "1.00:1" in check(edge, text={"Position": typed("UDim2", [.5, 0, 0, 0])})[0]


def test_diagonal_offset_and_boundary_ratio_are_not_rounded_up():
    gradient = paint((0, "#332277"), (.39, "#5D38BF"), (.72, "#AE67EB"), (1, "#FFB484"), angle=22)
    params = dict(frame={"Size": typed("UDim2", [0, 1028, 0, 361])}, fg="#F9EFFF",
                  x=45, y=183, height=44, text={"TextSize": 23})
    assert "4.49910:1" in check(gradient, width=525, **params)[0]
    assert not check(gradient, width=518, **params)


@pytest.mark.parametrize("change", ["alpha", "parent", "other_shape", "dynamic", "text", "overshoot", "malformed"])
def test_uncertain_background_requests_visual_review(change):
    gradient = paint((0, "#000000"), (1, "#151515"))
    kwargs = {}
    if change == "alpha":
        gradient["stops"][0]["opacity"] = .4
    elif change == "parent":
        kwargs["frame"] = {"BackgroundTransparency": .5}
    elif change == "other_shape":
        gradient["type"] = "radial"
    elif change == "dynamic":
        kwargs["frame"] = {"Size": typed("UDim2", [1, 0, 0, 100])}
    elif change == "text":
        kwargs["text"] = {"TextTransparency": .2}
    elif change == "overshoot":
        kwargs["x"] = -1
    else:
        gradient["center"] = None
    warning, = check(gradient, **kwargs)
    assert "manuell prüfen" in warning and "#FFFFFF" not in warning


def test_unchanged_legacy_warning_and_opaque_text_background():
    assert check(None) == ["W3 label: Kontrast 1.00:1 (#FFFFFF auf #FFFFFF) unter 4.5:1"]
    assert check(paint((0, "#FFFFFF"), (1, "#FFFFFF")), text={
        "BackgroundColor3": typed("Color3", "#080808"), "BackgroundTransparency": 0}) == []
