"""Konsistenz zwischen ui-registry.json, feature-status.json und source-version.txt."""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1] / "api-registry"
REG = json.loads((ROOT / "ui-registry.json").read_text(encoding="utf-8"))
STATUS = json.loads((ROOT / "feature-status.json").read_text(encoding="utf-8"))


def test_registry_version_matches_source_version():
    assert REG["source"]["robloxVersion"] == (ROOT / "source-version.txt").read_text(encoding="utf-8").strip()


def test_feature_status_values_are_known():
    for fid, f in STATUS["features"].items():
        assert f["status"] in STATUS["statusValues"], fid


def test_feature_classes_and_members_exist_in_registry():
    missing = []
    for fid, f in STATUS["features"].items():
        for c in f.get("classes", []):
            if c not in REG["classes"]:
                missing.append(f"{fid}: Klasse {c}")
        for m in f.get("members", []):
            cls, _, prop = m.partition(".")
            props = {p["name"] for p in REG["classes"].get(cls, {}).get("properties", [])}
            if prop not in props:
                missing.append(f"{fid}: {m}")
    assert not missing, "In feature-status.json, aber nicht in der Registry:\n" + "\n".join(missing)


def test_property_enums_are_present():
    for cname, c in REG["classes"].items():
        for p in c["properties"]:
            if p["typeCategory"] == "Enum":
                assert p["type"] in REG["enums"], f"{cname}.{p['name']}: Enum {p['type']} fehlt"
