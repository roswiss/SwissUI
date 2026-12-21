import io
import json

import pytest
from PIL import Image

from app.server import scene


def test_ocr_merge():
    base = {"x": 10, "y": 20, "w": 24, "h": 16, "text": "ard", "line": 0}
    words = [base]
    scene.merge_words(words, [
        {**base, "text": "Edward", "w": 60},
        {**base, "text": "Edward", "w": 60},
        {**base, "text": "Sell", "y": 100},
    ])
    assert [(w["text"], w["line"]) for w in words] == [("Edward", 0), ("Sell", 1)]


def test_scene_cache(tmp_path, monkeypatch):
    image = Image.new("RGB", (1920, 128), (24, 55, 100))
    f = io.BytesIO()
    image.save(f, "PNG")
    key = scene.hashlib.sha256(f.getvalue()).hexdigest()
    cache = tmp_path / "ref2ui" / "cache"
    cache.mkdir(parents=True)
    (cache / (key + ".scene.json")).write_text(json.dumps({"version": 1}), encoding="utf8")
    monkeypatch.setattr(scene, "ROOT", tmp_path)
    monkeypatch.setattr(scene, "read_words", lambda _: pytest.fail("cache hit should skip OCR"))
    assert scene.extract(f.getvalue()) == {"hash": key, "scene": {"version": 1}}
    monkeypatch.setattr(scene, "read_words", lambda _: [])
    assert "scene" not in scene.extract(f.getvalue(), prefer_cache=False)


def test_reject_non_png():
    f = io.BytesIO()
    Image.new("RGB", (40, 30)).save(f, "JPEG")
    with pytest.raises(ValueError):
        scene.extract(f.getvalue())
