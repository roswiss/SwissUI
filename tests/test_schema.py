"""Tests für Schema, Beispiel-Dokumente und Validator-Regeln."""
import copy
import json
import pathlib
import subprocess
import sys

import jsonschema
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "schema" / "roblox-ui-document.schema.json"
VALIDATE = ROOT / "schema" / "validate.py"
REGISTRY = ROOT / "api-registry" / "ui-registry.json"
EXAMPLES = sorted((ROOT / "schema" / "examples").glob("*.json"))


def load(p):
    return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))


def run_validator(doc_path, *extra):
    r = subprocess.run([sys.executable, "-I", str(VALIDATE), str(doc_path), *extra],
                       capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


@pytest.mark.parametrize("schema_path", [SCHEMA, ROOT / "schema" / "v1" / "roblox-ui-document.schema.json"])
def test_schema_is_valid_draft_2020_12(schema_path):
    jsonschema.Draft202012Validator.check_schema(load(schema_path))


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda p: p.name)
def test_examples_pass_validator(example):
    code, out = run_validator(example)
    assert code == 0, out
    assert "OK" in out


def test_v1_example_valid_against_v1_schema():
    doc = load(ROOT / "schema" / "v1" / "shop-ui.v1.json")
    jsonschema.Draft202012Validator(load(ROOT / "schema" / "v1" / "roblox-ui-document.schema.json")).validate(doc)


def test_v1_example_fails_v2_rules():
    """Das v1-Beispiel verletzt bekannte v2-Regeln; der Validator muss sie finden."""
    code, out = run_validator(ROOT / "schema" / "v1" / "shop-ui.v1.json",
                              "--schema", str(ROOT / "schema" / "v1" / "roblox-ui-document.schema.json"))
    assert code == 1
    for rule in ("V5", "V8", "V4b"):
        assert f"FEHLER  {rule} " in out, f"{rule} nicht gemeldet:\n{out}"


def _mutated(tmp_path, mutate):
    doc = copy.deepcopy(load(ROOT / "schema" / "examples" / "shop-ui.json"))
    mutate(doc)
    p = tmp_path / "doc.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    return run_validator(p)


def test_duplicate_id_is_v1_error(tmp_path):
    def m(doc):
        kids = doc["screens"][1]["children"]
        kids[1]["id"] = kids[0]["id"]
    code, out = _mutated(tmp_path, m)
    assert code == 1 and "V1 " in out, out


def test_unknown_class_is_v2_error(tmp_path):
    def m(doc):
        doc["screens"][1]["children"][1]["className"] = "NoSuchGuiClass"
    code, out = _mutated(tmp_path, m)
    assert code == 1 and "V2 " in out, out


def test_undeclared_beta_feature_is_v5_error(tmp_path):
    def m(doc):
        doc["features"] = []
    code, out = _mutated(tmp_path, m)
    assert code == 1 and "V5 " in out, out


def _inventory_with(tmp_path, mutate=None):
    doc = copy.deepcopy(load(ROOT / "schema" / "examples" / "inventory-ui.json"))
    if mutate:
        mutate(doc)
    p = tmp_path / "inv.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    return run_validator(p)


def test_w10_backdrop_covering_content(tmp_path):
    """Issue #7/#9: deckender Backdrop und Inhalt ohne Layout mit gleichem ZIndex -> W10."""
    code, out = _inventory_with(tmp_path)
    assert code == 0, out
    assert "W10 inventory-gui: backdrop deckt safe" in out, out


def test_w10_gone_with_explicit_zindex(tmp_path):
    def m(doc):
        for s in doc["stylesheets"]:
            for r in s.get("rules", []):
                if r["id"] in ("r-backdrop", "r-glow"):
                    r["properties"]["ZIndex"] = 0
    code, out = _inventory_with(tmp_path, m)
    assert code == 0, out
    assert "backdrop deckt" not in out and "glow deckt" not in out, out


def test_w10_not_for_layout_children(tmp_path):
    code, out = _mutated(tmp_path, lambda d: None)
    assert "W10" not in out, out
