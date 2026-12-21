"""Issue #11: Vertrag zwischen UI und Spiel (signals, V11/W11, ExternalProps, Contract.luau, Aenderungen, binding)."""
import copy
import importlib.util
import json
import os
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ai"))
import rui_core as core  # noqa: E402

spec = importlib.util.spec_from_file_location("export_react_luau", ROOT / "export" / "react-luau" / "export_react_luau.py")
ex = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ex)
SCHEMA = json.loads((ROOT / "schema" / "roblox-ui-document.schema.json").read_text(encoding="utf-8"))
REGISTRY = json.loads((ROOT / "api-registry" / "ui-registry.json").read_text(encoding="utf-8"))
SHOP = ROOT / "schema" / "examples" / "shop-ui.json"


def shop():
    return json.loads(SHOP.read_text(encoding="utf-8"))


def typed_shop():
    d = shop()
    d["signals"] = {"PurchaseRequested": {"fields": {"itemId": "string"}}}
    d["state"]["variables"]["coins"]["required"] = True
    return d


def validate(d, tmp_path):
    p = tmp_path / "d.json"
    p.write_text(json.dumps(d), encoding="utf-8")
    r = subprocess.run([sys.executable, "-I", str(ROOT / "schema" / "validate.py"), str(p)], capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout


def payload_of(d):
    return next(a for a in d["actions"] if a["kind"] == "fireSignal")["payload"]


def test_w11_without_signals(tmp_path):
    code, out = validate(shop(), tmp_path)
    assert code == 0 and "W11 " in out and "PurchaseRequested" in out


def test_typed_shop_is_valid(tmp_path):
    d = typed_shop()
    assert set(payload_of(d)) == {"itemId"}, "Beispiel hat andere Nutzdaten als erwartet"
    code, out = validate(d, tmp_path)
    assert code == 0, out
    assert "W11" not in out


def test_v11_undeclared_signal(tmp_path):
    d = typed_shop()
    d["signals"] = {"Other": {"fields": {}}}
    code, out = validate(d, tmp_path)
    assert code == 1 and "V11 " in out and "PurchaseRequested ist nicht in signals deklariert" in out


def test_v11_payload_fields(tmp_path):
    d = typed_shop()
    d["signals"]["PurchaseRequested"]["fields"] = {"itemId": "string", "amount": "number"}
    code, out = validate(d, tmp_path)
    assert code == 1 and "Feld amount" in out


def test_v11_required_only_external(tmp_path):
    d = typed_shop()
    d["state"]["variables"]["shopOpen"]["required"] = True
    code, out = validate(d, tmp_path)
    assert code == 1 and "required gilt nur fuer source external" in out


def test_typed_export():
    _, files, _ = ex.export_document(typed_shop(), REGISTRY, SCHEMA)
    app, init = files["App.luau"], files["init.luau"]
    assert "export type PurchaseRequestedPayload = { itemId: string }" in app
    assert "\tcoins: number,\n" in app  # Pflicht: ohne ?
    assert "onPurchaseRequested: ((payload: PurchaseRequestedPayload) -> ())?," in app
    assert "function ShopUI.mount(target: Instance, props: ExternalProps, styleParent: Instance?): Handle" in init
    assert 'local REQUIRED = { "coins" }' in init
    assert "function handle.patch(changes: ExternalPatch)" in init


def test_contract_hash_ignores_layout():
    _, a, _ = ex.export_document(typed_shop(), REGISTRY, SCHEMA)
    d = typed_shop()
    d["screens"][1]["children"][-1]["properties"]["Position"] = {"$type": "UDim2", "value": [0.5, 0, 0.45, 0]}
    _, b, _ = ex.export_document(d, REGISTRY, SCHEMA)
    assert a["App.luau"] != b["App.luau"]
    assert ex.parse_contract(a["Contract.luau"])["hash"] == ex.parse_contract(b["Contract.luau"])["hash"]


def test_contract_diff_reports_rename(tmp_path):
    _, a, _ = ex.export_document(typed_shop(), REGISTRY, SCHEMA)
    ex.write_export(str(tmp_path / "ShopUI"), a)
    d = typed_shop()
    d["signals"] = {"BuyRequested": d["signals"].pop("PurchaseRequested")}
    next(x for x in d["actions"] if x["kind"] == "fireSignal")["signal"] = "BuyRequested"
    _, b, _ = ex.export_document(d, REGISTRY, SCHEMA)
    diff = ex.contract_changes(str(tmp_path / "ShopUI"), b)
    assert diff["changed"] and diff["signals"]["renamed"] == [{"from": "PurchaseRequested", "to": "BuyRequested"}]
    assert "Signal umbenannt? PurchaseRequested -> BuyRequested" in ex.format_contract_changes(diff)


def test_fail_on_contract_change(tmp_path, monkeypatch):
    monkeypatch.setenv("SWISSUI_PROJECTS", str(tmp_path / "store.json"))
    game = tmp_path / "Game"
    game.mkdir()
    core.project_add(str(game))
    src = game / "shop.json"
    src.write_text(json.dumps(typed_shop()), encoding="utf-8")
    assert core.export(str(src), into=str(game))["contract"] is None
    d = typed_shop()
    d["state"]["variables"]["coins"]["required"] = False
    src.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(core.RuiError, match="Vertrag geaendert"):
        core.export(str(src), into=str(game), fail_on_contract_change=True)
    r = core.export(str(src), into=str(game))
    assert r["contract"]["changes"] == ["Variable geaendert: coins"]


def test_binding_scaffold_never_overwrites(tmp_path, monkeypatch):
    monkeypatch.setenv("SWISSUI_PROJECTS", str(tmp_path / "store.json"))
    game = tmp_path / "Game"
    game.mkdir()
    core.project_add(str(game))
    src = game / "shop.json"
    src.write_text(json.dumps(typed_shop()), encoding="utf-8")
    r = core.binding(str(src), str(game))
    assert r["created"]
    f = game / "src" / "client" / "UI" / "ShopUIBinding.luau"
    text = f.read_text(encoding="utf-8")
    assert "require(script.Parent.ShopUI)" in text
    assert "coins = 0, -- TODO number (Pflicht)" in text
    assert "onPurchaseRequested = function(payload: UI.PurchaseRequestedPayload)" in text
    f.write_text("-- eigene Anpassung\n", encoding="utf-8")
    assert core.binding(str(src), str(game))["created"] is False
    assert f.read_text(encoding="utf-8") == "-- eigene Anpassung\n"
