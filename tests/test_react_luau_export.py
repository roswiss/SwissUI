"""Tests fuer den React-Luau-Export: Snapshot, Determinismus, Prop-Validierung, Ladeskripte."""
import copy
import importlib.util
import json
import pathlib
import random
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
EXPORT_DIR = ROOT / "export" / "react-luau"
SNAPSHOT = EXPORT_DIR / "snapshots" / "shop-ui" / "ShopUI"
EXAMPLE = ROOT / "schema" / "examples" / "shop-ui.json"


def load_module():
    spec = importlib.util.spec_from_file_location("export_react_luau", EXPORT_DIR / "export_react_luau.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ex = load_module()
SCHEMA = json.loads((ROOT / "schema" / "roblox-ui-document.schema.json").read_text(encoding="utf-8"))
REGISTRY = json.loads((ROOT / "api-registry" / "ui-registry.json").read_text(encoding="utf-8"))


def doc():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def export(d, **opts):
    return ex.export_document(d, REGISTRY, SCHEMA, **opts)


def shuffle_keys(v, rng):
    if isinstance(v, dict):
        items = list(v.items())
        rng.shuffle(items)
        return {k: shuffle_keys(x, rng) for k, x in items}
    if isinstance(v, list):
        return [shuffle_keys(x, rng) for x in v]
    return v


def test_snapshot_matches():
    module, files, _ = export(doc())
    assert module == "ShopUI"
    on_disk = {p.name: p.read_text(encoding="utf-8") for p in SNAPSHOT.glob("*.luau")}
    assert sorted(files) == sorted(on_disk), "Dateiliste weicht ab"
    for name, text in files.items():
        assert text == on_disk[name], f"{name} weicht vom Snapshot ab. Neu erzeugen: python3 -I export/react-luau/export_react_luau.py schema/examples/shop-ui.json --out export/react-luau/snapshots/shop-ui"


def test_deterministic_and_key_order_independent():
    _, a, _ = export(doc())
    _, b, _ = export(doc())
    assert a == b
    for seed in range(3):
        _, c, _ = export(shuffle_keys(doc(), random.Random(seed)))
        assert c == a


def test_cli_writes_byte_identical_files(tmp_path):
    r = subprocess.run([sys.executable, "-I", str(EXPORT_DIR / "export_react_luau.py"), str(EXAMPLE), "--out", str(tmp_path)],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr
    for p in SNAPSHOT.glob("*.luau"):
        assert (tmp_path / "ShopUI" / p.name).read_bytes() == p.read_bytes()


def test_stylesheets_are_native_instances_not_props():
    _, files, _ = export(doc())
    app, styles = files["App.luau"], files["Styles.luau"]
    assert 'Instance.new("StyleSheet")' in styles and "Runtime.rule(" in styles
    assert 'BackgroundColor3 = "$Surface"' in styles
    # Keine Token-Verweise und keine Regel-Werte als direkte Props im React-Baum
    body = app.split("local function App", 1)[1]
    assert '"$' not in body
    assert "BackgroundColor3" not in body  # kommt nur aus StyleRules
    assert 'e("StyleLink", { key = "StyleLink"' in body


def test_unknown_property_rejected():
    d = doc()
    d["screens"][1]["children"][1]["properties"]["NoSuchProp"] = 1
    with pytest.raises(ex.ExportError, match="V2|existiert nicht"):
        export(d)


def test_not_scriptable_property_rejected():
    d = doc()
    exporter = ex.Exporter(d, REGISTRY)
    with pytest.raises(ex.ExportError, match="NotScriptable"):
        exporter.settable("TextLabel", "Confidential", "test")


def test_unknown_event_rejected():
    d = doc()
    d["screens"][1]["children"][1]["events"] = {"NoSuchEvent": ["close-shop"]}
    with pytest.raises(ex.ExportError, match="Event"):
        export(d)


def test_debug_ids_mark_repeat_items():
    _, files, _ = export(doc(), debug_ids=True)
    app = files["App.luau"]
    assert 'SetAttribute("rui_id", "shop-container")' in app
    assert '"item-price" .. "[" .. tostring(item.id) .. "]"' in app


def test_loader_scripts(tmp_path):
    r = subprocess.run([sys.executable, "-I", str(EXPORT_DIR / "studio" / "make_loader.py"), str(SNAPSHOT), "--out", str(tmp_path)],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr
    load = (tmp_path / "load-ShopUI.luau").read_text(encoding="utf-8")
    assert load.count("put({") == len(list(SNAPSHOT.glob("*.luau")))
    assert (tmp_path / "mount-ShopUI.luau").exists()


def _grid(d):
    stack = list(d["screens"])
    while stack:
        n = stack.pop()
        if n["id"] == "grid-layout":
            return n
        stack += n.get("children", [])


def test_repeat_under_sortorder_name_warns():
    d = doc()
    del _grid(d)["properties"]["SortOrder"]
    _, _, warnings = export(d)
    assert any(w.startswith("W7 ") and "item-card" in w for w in warnings), warnings
    _, _, warnings = export(doc())
    assert not any(w.startswith("W7 ") for w in warnings)


def test_repeat_items_get_layout_order():
    _, files, _ = export(doc())
    assert "LayoutOrder = index," in files["App.luau"]
    assert "SortOrder = Enum.SortOrder.LayoutOrder" in files["App.luau"]


INVENTORY = ROOT / "schema" / "examples" / "inventory-ui.json"


def _children_open_lines(app):
    """Zeilen, die eine Kinder-Tabelle als Dictionary mit Namen als Schluessel oeffnen (Issue #7)."""
    import re
    return [ln for ln in app.splitlines() if re.match(r"^\s*[A-Za-z_][A-Za-z0-9_]* = e\(", ln)]


@pytest.mark.parametrize("example", [EXAMPLE, INVENTORY], ids=["shop", "inventory"])
def test_children_are_lists_in_document_order(example):
    """Issue #7: Kinder als Liste in Dokument-Reihenfolge, jedes Element mit key, keine Namens-Schluessel."""
    d = json.loads(example.read_text(encoding="utf-8"))
    _, files, _ = export(d)
    app = files["App.luau"]
    assert _children_open_lines(app) == []
    assert "return e(React.Fragment, nil, {" in app
    # Reihenfolge der keys im Code = Reihenfolge der Knoten im Dokument (repeat-Knoten: key "<Name>_" .. key)
    keys = [m for m in __import__("re").findall(r'key = "([^"]+)"', app)]

    def names(n):
        yield n["name"]
        for c in n.get("children", []):
            yield from names(c)
    expected = [x for s in (d.get("screens") or [d["root"]]) for x in names(s)]
    got = [k for k in keys if k != "StyleLink"]
    # doppelte Namen haben key <Name>_<id>
    got = [k.split("_", 1)[0] if k not in expected else k for k in got]
    assert got == expected


def test_inventory_backdrop_before_content():
    """Der Backdrop des Inventars steht vor dem Inhalt (Safe) und wird damit zuerst geparentet."""
    _, files, _ = export(json.loads(INVENTORY.read_text(encoding="utf-8")))
    app = files["App.luau"]
    assert app.index('key = "Backdrop"') < app.index('key = "Safe"')


def test_runtime_children_and_list_return_arrays():
    rt = (EXPORT_DIR / "runtime" / "Runtime.luau").read_text(encoding="utf-8")
    assert "table.insert(out, child)" in rt
    assert "table.insert(out, render(item, index))" in rt
    assert "out[key]" not in rt
