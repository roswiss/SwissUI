"""OpenAI-Bild-Baustein ohne echte API: Schlüssel, Kostenlimit, Stilvorlagen, Anfrageform."""
import base64
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "assets" / "tools"))
import openai_images as oai  # noqa: E402
import generate as gen  # noqa: E402

FAKE_KEY = "sk-test-" + "x" * 40
PNG = base64.b64encode(b"\x89PNG fake").decode()


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def calls(monkeypatch):
    seen = []

    def fake_urlopen(req, timeout=0):
        seen.append(req)
        usage = {"input_tokens": 3400, "input_tokens_details": {"image_tokens": 3000, "text_tokens": 400},
                 "output_tokens": 1800, "total_tokens": 5200}
        return FakeResp(json.dumps({"data": [{"b64_json": PNG}], "usage": usage}).encode())

    monkeypatch.setattr(oai.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(oai.time, "sleep", lambda s: None)
    return seen


def test_key_from_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(oai, "ENV_FILE", tmp_path / ".env.local")
    assert oai.load_key() is None
    oai.save_key(FAKE_KEY)
    oai.save_key(FAKE_KEY)  # ersetzt, verdoppelt nicht
    assert (tmp_path / ".env.local").read_text().count("OPENAI_API_KEY") == 1
    assert oai.load_key() == FAKE_KEY
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env-" + "y" * 30)
    assert oai.load_key().startswith("sk-env-")


def test_env_local_is_gitignored():
    r = subprocess.run(["git", "check-ignore", ".env.local"], cwd=REPO, capture_output=True, text=True)
    assert r.returncode == 0


def test_redact():
    assert FAKE_KEY not in oai.redact(f"boom {FAKE_KEY} boom")


def test_generations_without_refs(calls):
    raw, meta = oai.generate_image("a sword", key=FAKE_KEY)
    assert raw.startswith(b"\x89PNG")
    req = calls[0]
    assert req.full_url.endswith("/images/generations")
    body = json.loads(req.data)
    assert body["background"] == "transparent" and body["output_format"] == "png"
    assert FAKE_KEY not in json.dumps(meta)
    # 1800*30 + 3000*8 + 400*5 = 80'000 / 1e6
    assert meta["usd"] == pytest.approx(0.08)
    assert meta["usd_is_estimate"] is False


def test_edits_with_style_refs(calls, tmp_path):
    ref = tmp_path / "icon-spd.png"
    ref.write_bytes(b"\x89PNG ref")
    _, meta = oai.generate_image("a sword", key=FAKE_KEY, refs=[ref])
    req = calls[0]
    assert req.full_url.endswith("/images/edits")
    assert b'name="image[]"; filename="icon-spd.png"' in req.data
    assert b"style references" in req.data
    assert meta["references"] == ["icon-spd.png"]


def test_budget_stops_before_overspend(calls):
    budget = oai.Budget(0.10)
    oai.generate_image("x", key=FAKE_KEY, quality="low", budget=budget)
    with pytest.raises(oai.CostLimitReached):
        oai.generate_image("x", key=FAKE_KEY, quality="high", budget=budget)
    assert len(calls) == 1


def test_style_refs_same_kind(tmp_path):
    manifest = {"assets": [{"id": "a", "kind": "icon"}, {"id": "b", "kind": "icon"},
                           {"id": "c", "kind": "frame"}, {"id": "d", "kind": "icon"}]}
    for i in "bcd":
        (tmp_path / f"{i}.png").write_bytes(b"x")
    refs = gen.style_refs(manifest, manifest["assets"][0], tmp_path, 2)
    assert [r.stem for r in refs] == ["b", "d"]
    assert gen.style_refs(manifest, manifest["assets"][0], tmp_path, 0) == []


def test_dry_run_needs_no_key(monkeypatch):
    env = {k: v for k, v in __import__("os").environ.items() if k != "OPENAI_API_KEY"}
    r = subprocess.run([sys.executable, str(REPO / "assets/tools/generate.py"), "--dry-run", "--force",
                        "--only", "icon-atk"], cwd=REPO, capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    assert "USD" in r.stdout


def test_backend_setting_in_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("SWISSUI_IMAGE_BACKEND", raising=False)
    monkeypatch.setattr(oai, "ENV_FILE", tmp_path / ".env.local")
    oai.save_key(FAKE_KEY)
    oai.write_setting("SWISSUI_IMAGE_BACKEND", "manual")
    oai.write_setting("SWISSUI_IMAGE_BACKEND", "openai")
    text = (tmp_path / ".env.local").read_text()
    assert text.count("SWISSUI_IMAGE_BACKEND") == 1 and FAKE_KEY in text
    assert oai.read_setting("SWISSUI_IMAGE_BACKEND") == "openai"
