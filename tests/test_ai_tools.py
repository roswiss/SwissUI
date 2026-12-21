"""Tests fuer die KI-Schnittstelle (ai/): Kern, CLI-Funktionen und MCP-Protokoll."""
import json
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "ai"))
import rui_core as core  # noqa: E402
import rui_mcp  # noqa: E402


@pytest.fixture
def doc_path():
    name = "pytest-ai-tools"
    p = os.path.join(core.DOCS_DIR, name + ".json")
    if os.path.exists(p):
        os.remove(p)
    yield core.new(name)["path"]
    os.remove(p)



def test_blank_template_is_valid(doc_path):
    r = core.validate(doc_path)
    assert r["ok"], r["errors"]
    assert r["warnings"] == []


def test_patch_set_add_remove(doc_path):
    r = core.patch(doc_path, [
        {"op": "set", "id": "title", "property": "Text", "value": "Inventar"},
        {"op": "set", "id": "theme-dark", "field": "tokens", "property": "Surface", "value": {"$token": "Slate800"}},
        {"op": "add", "parent": "panel", "node": {"id": "sub", "className": "TextLabel", "name": "Sub",
                                                  "properties": {"LayoutOrder": 3, "BackgroundTransparency": 1}}},
        {"op": "json", "pointer": "/themes/default", "value": "theme-light"},
    ])
    assert r["ok"], r["errors"]
    d = core.read(doc_path)["document"]
    panel = d["screens"][0]["children"][0]
    assert panel["children"][2]["properties"]["Text"] == "Inventar"
    assert panel["children"][-1]["id"] == "sub"
    assert d["themes"]["default"] == "theme-light"
    core.patch(doc_path, [{"op": "remove", "id": "sub"}])
    assert "sub" not in json.dumps(core.read(doc_path)["document"])


def test_patch_failure_saves_nothing(doc_path):
    before = core.read(doc_path)["document"]
    with pytest.raises(core.RuiError):
        core.patch(doc_path, [{"op": "set", "id": "title", "property": "Text", "value": "X"},
                              {"op": "remove", "id": "gibt-es-nicht"}])
    assert core.read(doc_path)["document"] == before


def test_validator_reports_invented_property(doc_path):
    r = core.patch(doc_path, [{"op": "set", "id": "title", "property": "FontColor", "value": 1}])
    assert not r["ok"]
    assert any("FontColor" in e for e in r["errors"])


def test_paths_must_stay_in_repo():
    with pytest.raises(core.RuiError):
        core.read("../outside.json")


def test_lookup_class_and_enum():
    c = core.lookup("UIListLayout")
    names = {p["name"] for p in c["properties"]}
    assert {"FillDirection", "Padding", "SortOrder"} <= names
    assert core.lookup("ScreenInsets")["items"][:1] == ["None"]
    assert core.lookup("Fram")["kind"] == "unknown"


def test_export_instances(doc_path, tmp_path):
    out = os.path.relpath(os.path.join(core.OUT_DIR, "pytest"), core.ROOT)
    r = core.export(doc_path, "instances", out)
    text = open(os.path.join(core.ROOT, r["out"]), encoding="utf-8").read()
    assert "Importer.import(doc" in text
    shutil.rmtree(os.path.join(core.ROOT, out))


def test_live_heartbeat(doc_path):
    r = core.live("pytest ki", doc_path, focus="title", note="test")
    f = os.path.join(core.LIVE_DIR, "pytest-ki.json")
    hb = json.load(open(f, encoding="utf-8"))
    assert hb["status"] == "working" and hb["focus"] == "title" and hb["doc"].endswith(".json")
    core.live("pytest ki", done=True)
    assert json.load(open(f, encoding="utf-8"))["status"] == "done"
    os.remove(f)


def test_mcp_stdio_roundtrip():
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18", "clientInfo": {"name": "cursor"}, "capabilities": {}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "rui_lookup", "arguments": {"name": "FillDirection"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "rui_validate", "arguments": {}}},
    ]
    inp = "".join(json.dumps(m) + "\n" for m in msgs)
    r = subprocess.run([sys.executable, os.path.join(ROOT, "ai", "rui_mcp.py")], input=inp.encode(),
                       capture_output=True, timeout=60)
    out = [json.loads(line) for line in r.stdout.decode().splitlines()]
    assert [m["id"] for m in out] == [1, 2, 3, 4]
    assert out[0]["result"]["protocolVersion"] == "2025-06-18"
    assert len(out[1]["result"]["tools"]) == len(rui_mcp.TOOLS)
    assert "Vertical" in out[2]["result"]["content"][0]["text"]
    assert out[3]["result"]["isError"] is True


def test_client_configs_point_to_server():
    for f in (".mcp.json", ".cursor/mcp.json", ".gemini/settings.json"):
        cfg = json.load(open(os.path.join(ROOT, f), encoding="utf-8"))
        assert cfg["mcpServers"]["swissui-studio"]["args"][-1].endswith("mcp_stdio.py")
    vs = json.load(open(os.path.join(ROOT, ".vscode/mcp.json"), encoding="utf-8"))
    assert vs["servers"]["swissui-studio"]["args"][-1].endswith("mcp_stdio.py")
