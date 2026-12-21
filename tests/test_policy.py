"""Ausbaustufe 15: Regel-Pruefungen P1-P7. Je Regel ein Dokument, das sie ausloest, und eines, das sie besteht."""
import copy
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "ai"))
import rui_core as core  # noqa: E402


def U2(sx, ox, sy, oy):
    return {"$type": "UDim2", "value": [sx, ox, sy, oy]}


def base(children, variables=None, actions=None):
    d = {"schemaVersion": 2, "target": "roblox", "meta": {"name": "PolicyTest"},
         "root": {"id": "sg", "className": "ScreenGui", "name": "PolicyTest",
                  "children": [{"id": "panel", "className": "Frame", "name": "Panel",
                                "properties": {"Size": U2(0, 400, 0, 300), "Position": U2(0.5, -200, 0, 80)},
                                "children": children}]},
         "safeAreas": {"disable": [{"zone": z, "reason": "Test der Regel-Pruefungen, kein Spiel-UI"}
                                   for z in ("touch-thumbstick", "touch-jump")]},
         "actions": actions or [{"id": "close-it", "kind": "setState", "variable": "open", "value": False}],
         "state": {"variables": {"open": {"type": "boolean", "default": True}, **(variables or {})}}}
    return d


@pytest.fixture
def check(tmp_path, monkeypatch):
    monkeypatch.setenv("SWISSUI_PROJECTS", str(tmp_path / "store.json"))
    g = tmp_path / "Game"
    g.mkdir()
    core.project_add(str(g))

    def run(doc, disable=None):
        if disable:
            cfg = json.loads((g / "rui.project.json").read_text(encoding="utf-8"))
            cfg["policy"] = {"disable": disable}
            (g / "rui.project.json").write_text(json.dumps(cfg), encoding="utf-8")
        p = g / "doc.json"
        p.write_text(json.dumps(doc), encoding="utf-8")
        r = core.validate(str(p), policy=True, into=str(g))
        assert r["ok"], r["errors"]
        return r["policy"]
    return run


def rules(rep):
    return sorted({f["rule"] for f in rep["findings"]})


def btn(id, role, text, extra=None, children=None):
    n = {"id": id, "className": "TextButton", "name": id.title().replace("-", ""), "role": role,
         "properties": {"Text": text, "Size": U2(0, 160, 0, 48)}, "events": {"Activated": ["close-it"]}}
    n["properties"].update(extra or {})
    if children:
        n["children"] = children
    return n


def test_p1_random_purchase(check):
    bad = base([btn("spin", "randomPurchase", "Drehen 100 R$")])
    assert rules(check(bad)) == ["P1"]
    good = base([btn("spin", "randomPurchase", "Drehen 100 R$",
                     {"Visible": {"$state": "restricted", "map": {"cases": [{"when": True, "value": False}], "default": True}}}),
                 {"id": "odds", "className": "TextLabel", "name": "Odds", "role": "odds",
                  "properties": {"Text": "Gewoehnlich 70 %, Selten 25 %, Episch 5 %", "Size": U2(0, 300, 0, 30)}}],
                variables={"restricted": {"type": "boolean", "default": False, "source": "external", "policy": "ArePaidRandomItemsRestricted"}})
    assert "P1" not in rules(check(good))


def test_p2_price(check):
    assert rules(check(base([btn("buy", "purchase", "Kaufen")]))) == ["P2"]
    rep = check(base([btn("buy", "purchase", "Kaufen")]))
    assert {f["message"] for f in rep["findings"]} == {"Kauf-Element zeigt keinen Preis", "Waehrung nicht erkennbar"}
    assert all(f["element"] == "buy" and f["suggestion"] for f in rep["findings"])
    good = base([btn("buy", "purchase", "Kaufen 250", children=[
        {"id": "coin", "className": "ImageLabel", "name": "Coin", "properties": {"Size": U2(0, 24, 0, 24)}}])])
    assert rules(check(good)) == []


def test_p3_close(check):
    small = base([btn("x", "close", "X", {"Size": U2(0, 24, 0, 24)})])
    rep = check(small)
    assert rules(rep) == ["P3"] and "kleiner als 44 px" in rep["findings"][0]["message"]
    assert rules(check(base([btn("x", "close", "X", {"Size": U2(0, 48, 0, 48)})]))) == []


def test_p4_timer(check):
    timer = {"id": "timer", "className": "TextLabel", "name": "Timer", "role": "timer",
             "properties": {"Text": {"$state": "left", "format": "Noch {value} s"}, "Size": U2(0, 200, 0, 30)}}
    assert rules(check(base([timer], {"left": {"type": "number", "default": 60}}))) == ["P4"]
    assert rules(check(base([timer], {"left": {"type": "number", "default": 60, "source": "external"}}))) == []


def test_p5_external(check):
    lbl = {"id": "hint", "className": "TextLabel", "name": "Hint", "properties": {"Text": "Join our Discord!", "Size": U2(0, 200, 0, 30)}}
    assert rules(check(base([lbl]))) == ["P5"]
    lbl["properties"]["Text"] = "Viel Glueck!"
    assert rules(check(base([lbl]))) == []


def test_p6_trade(check):
    ok_btn = btn("confirm", "tradeConfirm", "Bestaetigen")
    assert rules(check(base([ok_btn]))) == ["P6"]
    item = {"type": "list", "default": [], "itemShape": {"name": "string"}, "source": "external"}
    lists = [{"id": f"{side}-list", "className": "Frame", "name": f"{side.title()}List", "properties": {"Size": U2(0, 150, 0, 200)},
              "children": [{"id": f"{side}-item", "className": "TextLabel", "name": "Item",
                            "repeat": {"$state": f"{side}Items", "as": "it"},
                            "properties": {"Text": {"$state": "it.name"}, "Size": U2(1, 0, 0, 24)}}]}
             for side in ("mine", "theirs")]
    good_btn = btn("confirm", "tradeConfirm", "Bestaetigen", {"Interactable": {"$state": "confirmReady"}})
    good = base(lists + [good_btn], {"mineItems": dict(item), "theirsItems": dict(item),
                                     "confirmReady": {"type": "boolean", "default": False, "source": "external"},
                                     "tradeAllowed": {"type": "boolean", "default": True, "source": "external", "policy": "IsPaidItemTradingAllowed"}})
    assert rules(check(good)) == []


def test_p7_textbox_and_contract(check, tmp_path):
    box = {"id": "name-box", "className": "TextBox", "name": "NameBox", "properties": {"Size": U2(0, 200, 0, 40)}}
    assert rules(check(base([box]))) == ["P7"]
    private = dict(box, role="privateInput")
    assert rules(check(base([private]))) == []
    x = core._exporter()
    ex = x.Exporter(base([box]), core._registry())
    assert ex.contract()["filterText"] == ["NameBox"]
    assert "filterText" not in x.Exporter(base([private]), core._registry()).contract()


def test_disable_with_reason_visible(check):
    lbl = {"id": "hint", "className": "TextLabel", "name": "Hint", "properties": {"Text": "www.example.com", "Size": U2(0, 200, 0, 30)}}
    rep = check(base([lbl]), disable=[{"rule": "P5", "reason": "Nur im Studio-Testmodus sichtbar"}])
    assert rep["findings"] == []
    assert rep["disabled"] == [{"rule": "P5", "reason": "Nur im Studio-Testmodus sichtbar", "suppressed": 1}]
    assert rep["rules"]["P5"]["checked"] and rep["rules"]["P1"]["source"].startswith("https://create.roblox.com")


def test_without_policy_flag_no_report():
    r = core.validate("schema/examples/shop-ui.json")
    assert "policy" not in r
