"""The comparison is local and consumes simulated Studio data; no Studio actions."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
import canvas_parity as parity
import rui_core as core


def record(key, cls="Frame", **attrs):
    return {"id": key, "class": cls, "screen": "main", "x": 10, "y": 20, "w": 200, "h": 60,
            "bg": "55aaee", "bgT": 0, **attrs}


@pytest.fixture
def sample(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "approved_projects", lambda: [str(tmp_path)])
    monkeypatch.setattr(core, "OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(core, "studio", lambda *a, **kw: pytest.fail("Studio must never be called"))
    records = [
        record("base", corner="0, 12"),
        record("caption", "TextLabel", text="Preis", font="rbxasset://fonts/families/GothamSSm.json",
               weight="Bold", textColor="FFAA88", bgT=1, textSize=24, tbW=78, tbH=24, tbSource="studio-metrics"),
        record("list", "ScrollingFrame", canvasH=460),
        record("disabled"),
    ]
    children = [{"id": r["id"], "className": r["class"]} for r in records]
    children[0]["children"] = [{"id": "base-corner", "className": "UICorner"}]
    doc = {"schemaVersion": 2, "root": {"id": "main", "className": "ScreenGui", "children": children}}
    shot = {"out": "out/browser.png", "w": 804, "h": 421, "errors": [], "layout": records,
            "visible": ["base", "caption", "list", "base-corner"]}
    studio = {"action": "measure", "ok": True, "playing": False, "targetId": "import-1",
              "expectedTargetId": "import-1", "screenIds": ["main"], "viewport": [804, 421],
              "elements": [{**r, "visible": True, "effectiveVisible": r["id"] in shot["visible"]}
                           for r in records]}
    studio["elements"][0].update(bg="#55AAEE", x=11, corner="{0.000, 12.0}")
    studio["elements"][1].update(bg="000000", textColor="#ffaa88", tbW=77, fits=True)
    studio["elements"][3]["x"] = 999  # Both disabled through ancestors.
    calls = []

    def render(path, *, devices, measure, out_dir):
        assert devices == ["804x421"] and measure is True
        assert Path(out_dir).is_dir() and Path(out_dir).is_relative_to(tmp_path)
        saved = json.loads(Path(path).read_bytes())
        assert "imports" not in saved and saved["schemaVersion"] == 2
        calls.append(Path(path))
        return {"images": [shot]}

    monkeypatch.setattr(core, "render", render)
    return doc, studio, shot, calls


def test_visible_image_tint_alpha_and_z_index(sample):
    doc, studio, shot, _ = sample
    doc["root"]["children"][0]["className"] = "ImageLabel"
    shot["layout"][0].update({"class":"ImageLabel","zIndex":3,"imageT":0,"imageColor":"ffffff"})
    studio["elements"][0].update({"class":"ImageLabel","zIndex":2,"imageT":0.3,"imageColor":"f011ee"})
    result = parity.compare(doc,studio)
    assert {r["field"] for r in result["differences"]} == {"zIndex","imageColor","imageT"}


def test_viewport_pixel_report_distinguishes_lossy_and_resized_samples(tmp_path,sample):
    from PIL import Image
    a,b = tmp_path/"ref.png", tmp_path/"shot.png"
    ref=Image.new("RGB",(32,16))
    ref.save(a)
    assert parity.pixel_report(str(a),str(a))["identical"]
    ref.putpixel((1,2),(0,17,0))
    ref.save(b)
    result=parity.pixel_report(str(a),str(b))
    assert result["overThreshold"]==1 and not result["identical"]
    ref.resize((16,8)).save(b,format="JPEG")
    result=parity.pixel_report(str(a),str(b))
    assert result["resized"] and result["lossy"] and not result["identical"]
    ref.resize((16,15)).save(b)
    with pytest.raises(core.RuiError,match="Seitenverhältnis"):
        parity.pixel_report(str(a),str(b))


def test_matched_screens_hidden_descendants_transparent_background_and_tolerance(sample):
    doc, studio, shot, calls = sample
    before = deepcopy(sample[:3])
    result = parity.compare(doc, studio)
    assert result["ok"] and result["status"] == "passed"
    assert result["compared"] == 4 and result["visibleCompared"] == 3
    assert result["image"] == shot["out"] and result["hidden"] == ["disabled"]
    assert result["textBoundsSources"] == {"studio-metrics": 1}
    assert result["differenceCount"] == 0 and not result["skipped"] and result["checkedFields"] > 30
    assert not calls[0].exists()
    assert sample[:3] == before
    strict = parity.compare(doc, studio, tolerance=0)
    assert {row["field"] for row in strict["differences"]} == {"x", "tbW"}


@pytest.mark.parametrize("patch", [
    {"ok": False}, {"action": "import"}, {"playing": True}, {"playing": None},
    {"targetId": "other"}, {"targetId": None}, {"expectedTargetId": None},
    {"viewport": [800, 0]}, {"viewport": [True, 200]}, {"viewport": [800, 2.5]},
    {"viewport": [8192, 8192]}, {"viewport": [810]}, {"viewport": "800x600"},
    {"screenIds": ["other"]}, {"screenIds": ["main", "main"]}, {"screenIds": None}, {"elements": []},
])
def test_unknown_target_or_bad_measurement_never_renders(sample, patch):
    doc, studio, _, calls = sample
    result = parity.compare(doc, {**studio, **patch})
    assert result["status"] == "unavailable" and not result["ok"] and not calls


@pytest.mark.parametrize("tolerance", [-1, True, float("inf"), float("nan")])
def test_invalid_tolerance_cannot_mask_a_failure(sample, tolerance):
    doc, studio, _, calls = sample
    result = parity.compare(doc, studio, tolerance=tolerance)
    assert not result["ok"] and not calls


def test_numeric_color_and_text_differences(sample):
    doc, studio, shot, _ = sample
    studio["elements"][0].update(bg="55AAEF", bgT=.25, corner="0.5, 8", y=16)
    studio["elements"][1].update(text="Kosten", textSize=25, textColor="111111", tbW=109, fits=False)
    studio["elements"][2]["canvasH"] = 480
    shot["layout"][1]["tbSource"] = "browser"
    r = parity.compare(doc, studio)
    assert r["status"] == "different" and not r["ok"]
    assert {d["field"] for d in r["differences"]} == {
        "y", "bg", "bgT", "corner.scale", "corner.offset", "text", "textSize", "textColor", "tbW", "canvasH"}
    assert next(d for d in r["differences"] if d["field"] == "y")["delta"] == -4
    assert r["studioTextOverflow"] == ["caption"] and r["textBoundsSources"] == {"browser": 1}


def test_missing_in_both_directions_repeats_and_modifiers(sample):
    doc, studio, shot, _ = sample
    studio["elements"].pop(0)
    shot["layout"].pop(1)
    doc["root"]["children"] += [{"id":"ignored", "className":"Frame", "repeat":{"$state":"items"}},
                                {"id":"absent", "className":"Frame"}]
    r = parity.compare(doc, studio)
    assert not r["ok"] and r["status"] == "incomplete"
    assert r["missingInStudio"] == ["absent", "base"]
    assert r["missingInBrowser"] == ["absent", "caption"]
    assert r["missingInBoth"] == ["absent"]


def test_untrusted_rows_do_not_silently_match(sample):
    doc, studio, shot, _ = sample
    studio["elements"].append(deepcopy(studio["elements"][0]))
    studio["elements"].append({"bad": True})
    shot["layout"].append(deepcopy(shot["layout"][2]))
    studio["elements"][1].pop("effectiveVisible")
    result = parity.compare(doc, studio)
    assert result["status"] == "incomplete" and result["duplicateIds"] == ["base", "list"]
    assert result["invalidRecords"]["studio"] == 1 and result["visibleCompared"] == 0
    assert result["skipped"][0]["fields"] == ["effectiveVisible"]


@pytest.mark.parametrize("field,value", [("x", float("nan")), ("bg", "#0011zz"), ("screen", "unknown"),
                                         ("corner", "invalid"), ("h", True), ("bgT", 1.5)])
def test_malformed_data_prevent_false_pass(sample, field, value):
    doc, studio, *_ = sample
    studio["elements"][0][field] = value
    r = parity.compare(doc, studio)
    assert r["status"] == "incomplete" and not r["ok"] and r["skippedCount"]
    json.dumps(r, allow_nan=False)


def test_wrong_screen_and_wrong_class_are_differences(sample):
    doc, studio, _, _ = sample
    doc["screens"] = [doc.pop("root"), {"id":"overlay", "className":"ScreenGui"}]
    studio["screenIds"].insert(0, "overlay")
    studio["elements"][0].update(screen="overlay")
    studio["elements"][1]["class"] = "TextBox"
    studio["elements"][2]["effectiveVisible"] = False
    r = parity.compare(doc, studio)
    assert r["status"] == "different"
    assert {d["field"] for d in r["differences"]} == {"screen", "class", "effectiveVisible"}


def test_no_visible_objects_does_not_pass(sample):
    doc, studio, shot, _ = sample
    for row in studio["elements"]:
        row["effectiveVisible"] = False
    shot["visible"] = []
    r = parity.compare(doc, studio)
    assert not r["ok"] and r["visibleCompared"] == 0 and r["status"] == "incomplete"


def test_renderer_failure_wrong_dimensions_and_unmeasured_text(sample, monkeypatch):
    doc, studio, shot, _ = sample
    shot["layout"][1]["tbSource"] = "layout (nicht gezeichnet)"
    assert parity.compare(doc, studio)["status"] == "incomplete"
    shot["w"] = 803
    assert parity.compare(doc, studio)["status"] == "unavailable"
    shot.update(w=804, errors=["Browserfehler"])
    assert parity.compare(doc, studio)["status"] == "unavailable"

    def fail(*a, **kw):
        raise core.RuiError("Renderer fehlt")
    monkeypatch.setattr(core, "render", fail)
    r = parity.compare(doc, studio)
    assert r["status"] == "unavailable" and "Renderer fehlt" in r["reason"]


def test_result_details_are_bounded_without_hiding_failure(sample, monkeypatch):
    doc, studio, *_ = sample
    monkeypatch.setattr(parity, "DETAIL_LIMIT", 1)
    studio["elements"][0].update(x=80, y=30, w=350)
    result = parity.compare(doc, studio)
    assert not result["ok"] and len(result["differences"]) == 1 and result["differenceCount"] == 3


def test_windows_path_identity_and_opaque_ids(sample):
    doc, studio, _, calls = sample
    studio.update(targetId="C:/Demo/Panel.json", expectedTargetId=r"c:\demo\panel.json")
    assert parity.compare(doc, studio)["ok"]
    studio.update(targetId="Panel", expectedTargetId="panel")
    assert parity.compare(doc, studio)["status"] == "unavailable"
    assert len(calls) == 1


def test_unresolved_imports_and_components_never_render(sample):
    doc, studio, _, calls = sample
    assert not parity.compare({**doc, "imports":["styles.json"]}, studio)["ok"]
    doc["root"]["children"].append({"id":"c", "component": {"name":"Card"}})
    assert not parity.compare(doc, studio)["ok"] and not calls
