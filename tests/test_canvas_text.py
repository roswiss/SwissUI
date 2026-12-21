"""Rich text is stored entirely in native Text and RichText properties."""
import json
from pathlib import Path
import sys

import pytest

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
import rui_canvas as canvas  # noqa: E402
import canvas_text  # noqa: E402


def make(value, rich=False, cls="TextLabel"):
    doc = json.loads((AI / "templates" / "canvas.json").read_bytes())
    canvas.apply(doc, {"op": "create", "id": "label", "parent": "main-gui", "className": cls,
                       "properties": {"Text": value, "RichText": rich}})
    return doc


def edit(doc, *ranges, **kwargs):
    canvas.apply(doc, {"op": "richText", "id": "label", "ranges": list(ranges), **kwargs})
    return canvas.locate(doc, "label")[0]["properties"]


@pytest.mark.parametrize("cls", ["TextLabel", "TextButton", "TextBox"])
def test_unicode_native_roundtrip_and_clear(cls):
    text = "🚀 Heute & <i>morgen</i>"
    doc = make(text, cls=cls)
    props = edit(doc, {"start": 2, "end": 7, "bold": True, "color": "#ff3300", "size": 25},
                 {"start": 3, "end": 5, "italic": True})
    assert props["RichText"] and "&amp; &lt;i&gt;" in props["Text"]
    plain, runs = canvas_text.parse(props["Text"])
    assert plain == text and runs[1] == {} and runs[7] == {}
    assert runs[4] == {"bold": True, "italic": True, "color": "#FF3300", "size": 25}
    result = canvas.core.validate_document(doc, str(AI / "templates" / "canvas.json"))
    assert result["ok"], result["errors"]
    props = edit(doc, {"start": 0, "end": len(text), "clear": True})
    assert props["Text"] == text and props["RichText"] is False


def test_existing_tags_entities_and_replacements_preserve_untouched_styles():
    doc = make('<u>A &amp; B</u><br/><font color="rgb(255,2,0)" size="32"><b>42</b></font>', True)
    props = edit(doc, {"start": 6, "end": 8, "size": None}, text="A & B\n99")
    assert props["Text"] == '<u>A &amp; B</u>\n<b><font color="#FF0200">99</font></b>'
    assert canvas_text.parse("&amp;lt;")[0] == "&lt;"


@pytest.mark.parametrize("raw", [
    "<script>alert(1)</script>", '<font face="Arial">A</font>', '<font color="url(bad)">A</font>',
    '<font size="17" onclick="bad()">A</font>', "<i><b>X</i></b>", "<b>X", "<b>"*33+"X"+"</b>"*33,
    {"$state": "balance"},
])
def test_unrecognised_or_bound_text_cannot_be_overwritten(raw):
    doc = make(raw, True)
    before = json.dumps(doc)
    with pytest.raises(canvas.Error):
        edit(doc, text="replacement")
    assert json.dumps(doc) == before


@pytest.mark.parametrize("patch", [{"start": 2, "end": 1, "bold": True}, {"size": 0}, {"bold": 1},
                                  {"color": "url(script)"}, {"html": "<s>"}, {"end": 100, "clear": True}])
def test_bad_ranges_are_atomic(patch):
    doc = make("ABC")
    before = json.dumps(doc)
    with pytest.raises(canvas.Error):
        edit(doc, {"start": 0, "end": 1, "italic": True}, {"start": 0, "end": 1, **patch})
    assert json.dumps(doc) == before


def test_existing_layer_lock_applies_to_rich_text():
    doc = make("ABC")
    canvas.apply(doc, {"op": "edit", "id": "label", "locked": True})
    with pytest.raises(canvas.Error, match="gesperrt"):
        edit(doc, {"start": 0, "end": 1, "bold": True})
