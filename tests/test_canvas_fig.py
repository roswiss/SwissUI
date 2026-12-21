"""Hand-authored Kiwi messages. No downloaded designs, API keys or network calls."""
import base64
import io
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import zipfile
import zlib

import pytest

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
import canvas_fig as fig  # noqa: E402
import fig_kiwi  # noqa: E402
import rui_core as core  # noqa: E402
import rui_mcp  # noqa: E402


def uint(v):
    return bytes([v]) if v < 128 else bytes([128 | (v & 127)]) + uint(v >> 7)


def string(s):
    return s.encode() + b"\0"


def number(n):
    if n == 0:
        return b"\0"
    value = struct.unpack("<I", struct.pack("<f", n))[0]
    return struct.pack("<I", (value << 9 & 0xffffffff) | (value >> 23))


def binary(zstd=False, stacked=False):
    # A deliberately different type order and field numbering from library encoders.
    schema = [
        ("Message", 2, [("ignored", -2, True), ("nodeChanges", 1, True)]),
        ("NodeChange", 2, [("guid", 2), ("type", 3), ("name", -6), ("size", 4), ("transform", 5),
                           ("parentIndex", 6), ("textData", 7), ("fontSize", -5), ("fillPaints", 8, True),
                           ("effects",11,True), ("blendMode",12)]),
        ("GUID", 1, [("sessionID", -4), ("localID", -4)]),
        ("NodeType", 0, [("DOCUMENT", 0), ("CANVAS", 0), ("FRAME", 0), ("TEXT", 0)]),
        ("Vector", 1, [("x",-5), ("y",-5)]),
        ("Matrix", 1, [(k,-5) for k in ("m00","m01","m02","m10","m11","m12")]),
        ("ParentIndex", 1, [("guid",2), ("position",-6)]),
        ("TextData", 2, [("characters",-6)]),
        ("Paint", 2, [("type",9), ("color",10)]),
        ("PaintType", 0, [("SOLID",0)]),
        ("Color", 1, [(k,-5) for k in "rgba"]),
        ("Effect", 2, [("type",13), ("offset",4), ("radius",-5), ("spread",-5), ("color",10)]),
        ("BlendMode", 0, [("NORMAL",0), ("MULTIPLY",0)]),
        ("EffectType", 0, [("DROP_SHADOW",0)]),
    ]
    encoded = uint(len(schema))
    for name, kind, fields in schema:
        encoded += string(name) + bytes([kind]) + uint(len(fields))
        for tag, (key, ref, *array) in enumerate(fields, 1):
            encoded += string(key) + uint(ref * 2 if ref >= 0 else -2 * ref - 1) + bytes([int(bool(array))]) + uint(tag)

    def node(i, label, size=None, local=None):
        body = b"\x01\x07" + uint(i) + b"\x02" + uint(i) + b"\x03" + string(label)
        if i > 1:
            body += b"\x06\x07" + uint(i-1) + string("a")
        if size:
            x, y = local
            body += b"\x04" + b"".join(map(number, size)) + b"\x05" + b"".join(map(number, [1,0,x,0,1,y]))
        if stacked and i == 3:
            body += b"\x09\x02"
            for rgba in ([1,0,0,1], [0,1,0,.5]):
                body += b"\x01\x01\x02" + b"".join(map(number,rgba)) + b"\0"
            body += b"\x0a\x01\x01\x01\x02" + number(-1) + number(5)
            body += b"\x03" + number(8) + b"\x04" + number(-3)
            body += b"\x05" + b"".join(map(number,[0,0,0,.25])) + b"\0\x0b\x02"
        if i == 4:
            body += b"\x07\x01" + string("Zürich · 08:33") + b"\0\x08" + number(18)
            body += b"\x09\x01\x01\x01\x02" + b"".join(map(number, [1,.5,0,1])) + b"\0"
        return body + b"\0"

    message = (b"\x01" + uint(160) + b"X"*160 + b"\x02\x04" + node(1,"Reisen") + node(2,"Seite")
               + node(3,"Bahn",(640,320),(130,45)) + node(4,"Titel",(220,30),(24,16)) + b"\0")

    def raw(data):
        return zlib.compress(data)[2:-4]

    if zstd:
        if not shutil.which("node"):
            pytest.skip("Node für Zstandard fehlt")
        script = ("const z=require('node:zlib'); if (!z.zstdCompressSync) process.exit(12);"
                  "process.stdout.write(z.zstdCompressSync(require('node:fs').readFileSync(0)));")
        proc = subprocess.run(["node","-e",script], input=message, capture_output=True, timeout=10)
        if proc.returncode == 12:
            pytest.skip("Node ohne Zstandard")
        proc.check_returncode()
        body = proc.stdout
    else:
        body = raw(message)
    return b"fig-kiwi" + struct.pack("<I",106) + b"".join(struct.pack("<I",len(p))+p for p in (raw(encoded),body))


def bundle(data, name="canvas.fig"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf,"w",zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(name, data)
        archive.writestr("meta.json", '{"name":"Reisen"}')
        archive.writestr("images/ignored", b"no raster preview")
    return buf.getvalue()


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "approved_projects", lambda:[str(tmp_path)])
    monkeypatch.setattr(core, "OUT_DIR", str(tmp_path/"out"))
    monkeypatch.setattr(core, "live", lambda *a,**kwargs:None)
    doc = tmp_path / "canvas.json"
    doc.write_bytes((AI / "templates/canvas.json").read_bytes())
    return doc


@pytest.mark.parametrize("encoding", ["deflate", "zip", "zstd"])
def test_binary_mcp_import_respects_dryrun_and_revisions(project, encoding):
    src = project.with_suffix(".fig")
    data = binary(encoding == "zstd")
    src.write_bytes(data if encoding == "deflate" else bundle(data))
    previous = project.read_bytes()
    session = rui_mcp.Session()
    overview = session.call("rui_fig_file", {"file":str(src)})[0]
    assert overview["format"] == "fig-kiwi · v106" and overview["total"] == 4
    choice, = overview["choices"]
    assert (choice["id"],choice["page"],choice["name"],choice["count"]) == ("7:3","Seite","Bahn",2)
    args = {"file":str(src), "parent":"main-gui", "path":str(project), "position":[12,20], "prefix":"bahn"}
    preview = session.call("rui_fig_file", {**args, "dryRun":True})[0]
    assert preview["ok"] and not preview["written"] and project.read_bytes() == previous
    result = session.call("rui_fig_file", {**args, "revision":preview["revision"]})[0]
    assert result["written"] and result["mapping"] == {"7:3":"bahn-1","7:4":"bahn-2"}
    frame, = json.loads(project.read_bytes())["root"]["children"]
    assert frame["properties"]["Position"]["value"] == [0,12,0,20]
    assert frame["properties"]["Size"]["value"] == [0,640,0,320]
    label = frame["children"][0]
    assert label["className"] == "TextLabel" and label["properties"]["Text"] == "Zürich · 08:33"
    assert label["properties"]["Position"]["value"] == [0,24,0,16]
    assert label["properties"]["TextColor3"]["value"] == "#FF8000"
    assert label["properties"]["TextSize"] == 18
    with pytest.raises(core.RuiError, match="Neuere Version"):
        session.call("rui_fig_file", {**args, "revision":preview["revision"]})


def test_web_plans_only_selected_rest_subtree(project):
    box = {"x":100,"y":20,"width":120,"height":70}
    inner = {"type":"FRAME","id":"2:1","name":"Karte","absoluteBoundingBox":box,
             "layoutMode":"HORIZONTAL", "children":[
                 {"type":"VECTOR","id":"2:2","name":"Pfad","absoluteBoundingBox":box},
                 {"type":"TEXT","id":"2:3","name":"Ohne Abmessungen"}]}
    root = {"type":"FRAME","id":"1:1","name":"Aussen","absoluteBoundingBox":box,"children":[inner]}
    data = json.dumps({"nodes":{"1:1":{"document":root}}}).encode()
    args = {"data":base64.b64encode(data).decode()}
    overview = fig.web(args)
    assert [node["id"] for node in overview["choices"]] == ["1:1","2:1"]
    original = project.read_bytes()
    req = {**args,"parent":"main-gui","nodeId":"2:1"}
    plan = fig.web(req)
    assert set(plan["mapping"]) == {"2:1","2:2"}
    assert {key for key,_ in plan["review"]} == {"2:2","2:3"}
    assert plan["ops"][0]["layout"]["mode"] == "row"
    assert "layout" not in fig.web({**req,"autoLayout":False})["ops"][0]
    assert project.read_bytes() == original
    with pytest.raises(core.RuiError):
        fig.web({"file":str(project)})  # Browser may not open arbitrary paths.


@pytest.mark.parametrize("data", [b"not fig", b"fig-kiwi"+bytes(20), binary()[:-4], bundle(binary(),"../canvas.fig"),
                                  b'{"document":{}}', b'{"document":{"type":"DOCUMENT","id":"0"}}'])
def test_reject_broken_or_inappropriate_files(data):
    with pytest.raises(core.RuiError):
        fig.prepare(data, {})


def test_bounds_and_unknown_selection():
    with pytest.raises(core.RuiError, match="8 MiB"):
        fig.prepare(b"a" * (fig_kiwi.MAX_FILE+1), {})
    with pytest.raises(core.RuiError, match="zu gross"):
        fig_kiwi.unpack(zlib.compress(b"X"*4000)[2:-4], 1024)
    with pytest.raises(core.RuiError, match="nicht gefunden"):
        fig.prepare(binary(), {"nodeId":"unknown","parent":"main-gui"})
    with pytest.raises(core.RuiError):
        fig.web({"data":"%%%bad%%%"})


def test_rest_layers_shadows_alpha_and_locked_node():
    import rui_canvas as canvas
    base = {"type":"SOLID", "opacity":.5, "color":{"r":1,"g":0,"b":0,"a":.5}}
    layer = {"type":"SOLID", "color":{"r":.2,"g":.4,"b":.6,"a":.5}, "opacity":.4,
             "blendMode":"SOFT_LIGHT"}
    gradient = {"type":"GRADIENT_RADIAL", "opacity":.7, "blendMode":"MULTIPLY",
                "gradientHandlePositions":[{"x":.2,"y":.5},{"x":.5,"y":.5},{"x":.2,"y":.9}],
                "gradientStops":[{"position":p,"color":{"r":1,"g":0,"b":1,"a":a}}
                                 for p,a in [(0,.3),(.7,.5),(.7,.8),(1,1)]]}
    shadow = {"type":"DROP_SHADOW","color":{"r":0,"g":.2,"b":.4,"a":.6}, "radius":13,
              "offset":{"x":-4,"y":6}, "spread":-2}
    node = {"id":"f","type":"FRAME","absoluteBoundingBox":{"x":0,"y":0,"width":200,"height":100},
            "blendMode":"SCREEN", "opacity":.4, "locked":True,
            "fills":[base,layer,gradient,dict(layer,visible=False)],
            "effects":[shadow,dict(shadow,type="INNER_SHADOW",visible=False),
                       {"type":"LAYER_BLUR","radius":6},{"type":"BACKGROUND_BLUR","radius":15}]}
    plan = fig.prepare(json.dumps(node).encode(), {"parent":"main-gui"})
    create, stack, lock = plan["ops"]
    assert create["fill"] == "#FF0000" and create["opacity"] == .25
    assert stack["op"] == "paintStack" and stack["id"] == create["id"]
    assert stack["blend"] == "screen" and stack["opacity"] == .4
    assert lock["locked"] and lock["id"] == create["id"]
    solid, grad, hidden = stack["fills"]
    assert solid == {"type":"solid","color":"#336699","opacity":.2,"blend":"soft-light","visible":True}
    assert not hidden["visible"] and grad["blend"] == "multiply"
    assert grad["gradient"]["scale"] == pytest.approx([.6,.8])
    assert [s["opacity"] for s in grad["gradient"]["stops"]] == [.3,.5,.8,1]
    drop, inner, blur, background = stack["effects"]
    assert drop == {"type":"shadow","color":"#003366","x":-4,"y":6,"blur":13,
                    "opacity":.6,"spread":-2,"visible":True}
    assert inner["type"] == "innerShadow" and not inner["visible"]
    assert (blur["type"],blur["radius"],background["type"],background["radius"]) == ("blur",6,"backdropBlur",15)
    doc = json.loads((AI / "templates/canvas.json").read_bytes())
    for op in plan["ops"]:
        canvas.apply(doc, op)
    assert core.validate_document(doc,str(AI / "templates/canvas.json"))["ok"]
    assert doc["extensions"]["swissui.canvas"]["stacks"][create["id"]]["fills"] == stack["fills"]
    assert any("Roblox" in text for _,text in plan["review"])


def test_binary_layers_and_effects_are_decoded_in_memory():
    plan = fig.prepare(binary(stacked=True), {"parent":"main-gui"})
    stack, = [op for op in plan["ops"] if op["op"] == "paintStack"]
    assert stack["id"] == plan["mapping"]["7:3"] and stack["blend"] == "multiply"
    assert stack["fills"][0]["color"] == "#00FF00"
    assert stack["fills"][0]["opacity"] == .5
    assert stack["effects"][0] == {"type":"shadow","visible":True,"opacity":.25,
        "color":"#000000","blur":8,"spread":-3,"x":-1,"y":5}


def test_unsupported_paints_reported_instead_of_emitting_invalid_operations():
    base = {"type":"SOLID","color":{"r":1,"g":1,"b":1}}
    source = {"id":"fig","type":"RECTANGLE","fills":[base,dict(base,blendMode="UNKNOWN"),
              {"type":"IMAGE","imageRef":"photo","scaleMode":"FIT"},{"type":"VIDEO"}],
              "effects":[{"type":"LAYER_BLUR","radius":500},{"type":"NOISE"}],"isMask":True}
    notes = []
    op, = fig.extra_paints(source,"target",notes,images={"photo":"tile"})
    assert op["fills"][0]["blend"] == "normal"
    assert op["fills"][1]["fit"] == "contain" and op["fills"][1]["asset"] == "tile"
    assert "effects" not in op and any("Maske" in v for _,v in notes)
    notes = []
    assert fig.extra_paints(dict(source,type="TEXT",effects=[]),"target",notes) == []
    assert any("Text" in v for _,v in notes)
    limited, = fig.extra_paints(dict(source,fills=[base]*30,effects=[{"type":"LAYER_BLUR","radius":2}]*15),
                                "target",[])
    assert len(limited["fills"]) == 16 and len(limited["effects"]) == 12
