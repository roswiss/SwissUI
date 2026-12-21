"""Local editor API, tested with disposable project files and isolated subprocesses."""
import base64
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("canvas_bridge", ROOT / "app/server/canvas.py")
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge, "ROOT", tmp_path)
    monkeypatch.setattr(bridge.core, "approved_projects", lambda: [str(tmp_path)])
    monkeypatch.setattr(bridge.core, "OUT_DIR", str(tmp_path / "out"))
    return tmp_path


def call(action, **kwargs):
    return bridge.handle({"action": action, **kwargs})


def reject(status, action, **kwargs):
    with pytest.raises(bridge.RequestError) as result:
        call(action, **kwargs)
    assert result.value.response["status"] == status
    return result.value.response


def test_new_save_restore_and_conflicts(project):
    new = call("new", name="Neue UI")
    assert new["path"] == "documents/neue-ui.json"
    other = call("new", name="Neue UI")
    assert other["path"] == "documents/neue-ui-2.json"
    p = Path(new["id"])
    initial = p.read_bytes()
    assert call("open", id=str(p))["revision"] == new["revision"]
    assert new["editable"] and new["document"] == new["resolved"]
    ops = [{"op": "create", "type": "text", "id": "hello", "parent": "main-gui", "text": "Grüezi"}]
    reject(400, "save", id=str(p), ops=ops)
    saved = call("save", id=str(p), ops=ops, revision=new["revision"])
    assert saved["previous"] == new["revision"]
    assert saved["document"]["root"]["children"][0]["properties"]["Text"] == "Grüezi"
    current = p.read_bytes()
    reject(409, "save", id=str(p), ops=ops, revision=new["revision"])
    reject(409, "restore", id=str(p), version=new["revision"], revision=new["revision"])
    bad = [{"op": "edit", "id": "hello", "properties": {"Fake": 42}}]
    assert reject(400, "save", id=str(p), ops=bad, revision=saved["revision"])["errors"]
    assert current == p.read_bytes()
    restored = call("restore", id=str(p), version=new["revision"], revision=saved["revision"])
    assert restored["previous"] == saved["revision"] and p.read_bytes() == initial
    versions = bridge.canvas.history({"path": str(p), "action": "list"})
    assert {s["version"] for s in versions["versions"]} == {saved["revision"], new["revision"]}


def test_copy_detaches_library_from_nested_document(project):
    src = project / "documents/sub/ui.json"
    src.parent.mkdir(parents=True)
    kit = {"designVersion": 1, "name": "Kit", "stylesheets": [], "components": {
        "Primary": {"root": {"id": "btn", "name": "Button", "className": "TextButton",
                             "properties": {"Text": "Go"}}}}}
    (src.parent / "kit.design.json").write_text(json.dumps(kit))
    doc = json.loads((ROOT / "ai/templates/canvas.json").read_bytes())
    doc["imports"] = ["kit.design.json"]
    doc["root"]["children"] = [{"id": "play", "name": "Play", "className": "TextButton",
                                "component": {"name": "Primary"}}]
    src.write_text(json.dumps(doc))
    opened = call("open", id=str(src))
    assert opened["editable"] and "imports" in opened["document"]
    assert "imports" not in opened["resolved"]
    copy = call("copy", id=str(src), name="Spiel")
    assert copy["path"] == "documents/spiel.json"
    assert "imports" not in copy["document"] and "rui.design" not in copy["document"].get("extensions", {})
    assert copy["document"]["root"]["children"][0]["properties"]["Text"] == "Go"
    assert "component" not in copy["document"]["root"]["children"][0]
    assert json.loads(src.read_bytes()) == doc
    updated = call("save", id=str(src), revision=opened["revision"],
                   ops=[{"op": "create", "type": "frame", "parent": "main-gui", "id": "panel"}])
    assert updated["path"] == "documents/sub/ui.json" and updated["document"]["imports"] == ["kit.design.json"]


@pytest.mark.parametrize("filename", ["inventory-ui.json", "shop-ui.json"])
def test_examples_are_read_only_and_copyable(project, filename):
    src = project / "schema/examples" / filename
    src.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / "schema/examples" / filename, src)
    original = src.read_bytes()
    opened = call("open", id=str(src))
    assert not opened["editable"]
    reject(403, "save", id=str(src), revision=opened["revision"], ops=[{"op": "remove", "id": "test"}])
    reject(403, "restore", id=str(src), revision=opened["revision"], version=opened["revision"])
    copy = call("copy", id=str(src))
    assert copy["editable"] and copy["path"].startswith("documents/")
    assert src.read_bytes() == original


def test_unsafe_paths_and_assets(project):
    reject(403, "open", id=str(project / "out/hidden.json"))
    reject(403, "copy", id=str(project / "documents/../hidden.json"))
    new = call("new")
    reject(403, "save", id=new["id"], revision=new["revision"],
           ops=[{"op": "import", "file": "../../outside.design.json"}])
    reject(403, "save", id=new["id"], revision=new["revision"],
           ops=[{"op": "asset", "value": {"id": "unsafe", "kind": "image", "source": {"file": "../x.png"}}}])
    reject(400, "asset", dataUrl="data:image/svg+xml;base64,AA==")
    reject(400, "asset", dataUrl="data:image/png;base64,AA==")
    assert not (project / "assets").exists()


def test_limit_checked_before_writing(project, monkeypatch):
    new = call("new")
    file = Path(new["id"])
    raw = file.read_bytes()
    monkeypatch.setattr(bridge, "LIMIT", len(raw) + 1)
    with pytest.raises(bridge.core.RuiError, match="Grössenbegrenzung"):
        call("save", id=str(file), revision=new["revision"],
             ops=[{"op": "create", "type": "frame", "id": "too-large", "parent": "main-gui"}])
    assert file.read_bytes() == raw


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP"])
def test_asset_only_registered_after_explicit_save(project, fmt):
    Image = pytest.importorskip("PIL.Image")
    data = io.BytesIO()
    Image.new("RGB", (2, 1), "green").save(data, fmt)
    url = "data:image/" + fmt.lower() + ";base64," + base64.b64encode(data.getvalue()).decode()
    new = call("new")
    asset = call("asset", dataUrl=url)["asset"]
    assert asset == call("asset", dataUrl=url)["asset"]
    assert (project / asset["source"]["file"]).read_bytes() == data.getvalue()
    assert asset["size"]["value"] == [2, 1]
    assert call("open", id=new["id"])["revision"] == new["revision"]
    result = call("save", id=new["id"], revision=new["revision"], ops=[{"op": "asset", "value": asset}])
    assert result["document"]["assets"] == [asset]


def test_png_snapshot_checks_revision_and_cleans_up(project, monkeypatch):
    new = call("new")
    args = {"id": new["id"], "revision": new["revision"], "width": 2, "height": 3, "touch": True}
    reject(409, "png", **dict(args, revision="0" * 64))
    reject(400, "png", **dict(args, width=4097))
    reject(400, "png", **dict(args, height=True))

    def render(path, devices, theme, out_dir, *, transparent):
        assert transparent is True
        assert devices == ["2x3-touch"] and path != new["id"]
        assert json.loads(Path(path).read_bytes()) == new["resolved"]
        image = Path(out_dir) / "test.png"
        image.write_bytes(b"png")
        return {"images": [{"out": str(image)}]}

    monkeypatch.setattr(bridge.core, "render", render)
    assert call("png", **args)["dataUrl"] == "data:image/png;base64,cG5n"
    assert not list((project / "out/tmp").iterdir())


def test_canvas_png_keeps_transparent_corners_and_white_content(project):
    from PIL import Image

    new = call("new")
    saved = call("save", id=new["id"], revision=new["revision"], ops=[
        {"op": "edit", "id": "main-gui", "properties": {
            "ScreenInsets": {"$type": "Enum", "enum": "ScreenInsets", "value": "None"}}},
        {"op": "create", "id": "tile", "parent": "main-gui", "type": "frame",
         "size": [64, 64], "radius": 16, "fill": "#FFFFFF"},
    ])
    result = call("png", id=new["id"], revision=saved["revision"], width=64, height=64)
    with Image.open(io.BytesIO(base64.b64decode(result["dataUrl"].split(",")[1]))) as image:
        assert image.size == (64, 64) and image.mode == "RGBA"
        assert all(image.getpixel((x, y))[3] == 0 for x in (0, 63) for y in (0, 63))
        assert image.getpixel((32, 32)) == (255, 255, 255, 255)


def test_mcp_and_editor_competing_commits(project):
    """Barrier immediately before the real commit lock, after both writers validated."""
    new = call("new")
    file = Path(new["id"])
    current = call("save", id=str(file), revision=new["revision"],
                   ops=[{"op": "create", "type": "frame", "parent": "main-gui", "id": "old"}])
    worker = """
from contextlib import contextmanager
from pathlib import Path
import sys, time
sys.path[:0] = ['app/server', 'ai']
import canvas as web, rui_canvas as c, rui_core as core, rui_mcp
root, p, revision, previous, role = sys.argv[1:]
core.live = lambda *a, **k: None
web.ROOT = Path(root)
core.OUT_DIR = str(Path(root) / 'out')
core.approved_projects = lambda: [root]
lock, save = c.commit_lock, c.save_version
@contextmanager
def barrier(path):
    (Path(root) / (role + '.ready')).touch()
    for i in range(500):
        if len(list(Path(root).glob('*.ready'))) == 2: break
        time.sleep(.01)
    else: raise RuntimeError('missing peer')
    with lock(path):
        yield
def slow_save(path, data):
    time.sleep(.25)
    return save(path, data)
c.commit_lock, c.save_version = barrier, slow_save
try:
    if role == 'editor':
        web.handle({'action':'save', 'id':p, 'revision':revision, 'ops':[{'op':'edit','id':'old','name':'Renamed'}]})
    else:
        rui_mcp.Session().call('rui_history', {'action':'restore', 'path':p, 'revision':revision, 'version':previous})
    print('saved')
except web.RequestError as e:
    assert e.response['status'] == 409
    print('conflict')
except core.RuiError as e:
    assert 'zwischenzeitlich' in str(e)
    print('conflict')
"""
    processes = [subprocess.Popen([sys.executable, "-B", "-c", worker, str(project), str(file),
                                   current["revision"], new["revision"], role], cwd=ROOT,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for role in ("editor", "mcp")]
    outputs = [proc.communicate(timeout=20) for proc in processes]
    assert all(proc.returncode == 0 for proc in processes), outputs
    assert sorted(out.strip() for out, _ in outputs) == ["conflict", "saved"], outputs


def test_plugin_http_origin_registry_and_polling():
    node = shutil.which("node")
    if not node or int(subprocess.check_output([node, "-p", "process.versions.node.split('.')[0]"])) < 24:
        pytest.skip("Node 24+ needed to load TypeScript directly")
    server = """
import {ruiPlugin} from './app/server/ruiPlugin.ts';
import {createServer} from 'node:http';
import {once} from 'node:events';
import assert from 'node:assert/strict';
const http = createServer();
ruiPlugin().configureServer({
  config:{logger:{info(){},warn(){}}}, ws:{send(){}}, httpServer:http,
  middlewares:{use(fn){ http.on('request',fn); }}
});
http.listen(0,'127.0.0.1');
await once(http,'listening');
const url = 'http://127.0.0.1:' + http.address().port;
const docs = await (await fetch(url+'/api/docs')).json();
const {id} = docs.find(d => d.label === 'schema/examples/inventory-ui.json');
const open = {action:'open', id};
async function test(status, data, headers = {}) {
  const response = await fetch(url+'/api/canvas', {method:'POST',
    headers:{origin:url, 'content-type':'application/json', 'x-swissui':'canvas', ...headers},
    body:JSON.stringify(data)});
  const json = await response.json();
  assert.equal(response.status,status, JSON.stringify(json).slice(0,200));
  assert.equal(json.ok, status === 200);
  return json;
}
assert.equal((await fetch(url+'/api/canvas')).status,405);
await test(403, open, {origin:'http://localhost:8888'});
await test(403, open, {'x-swissui':'wrong'});
await test(415, open, {'content-type':'text/plain'});
await test(404, {...open, id:id + '.other'});
await test(403, {action:'save', id});
const opened = await test(200,open);
assert.equal(opened.editable,false);
assert.deepEqual(await test(200,{...open,knownRevision:opened.revision}),{ok:true,unchanged:true});
http.close();
process.exit(0);
"""
    subprocess.run([node, "--input-type=module", "-e", server], cwd=ROOT, check=True,
                   env={**os.environ, "PYTHON": sys.executable, "RUI_WATCH": ""}, timeout=30)
