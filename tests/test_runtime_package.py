"""Ausbaustufe 8: Runtime als Wally-Paket, Wahl beim Export, Versionspruefung."""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
RT = ROOT / "export" / "react-luau" / "runtime"
sys.path.insert(0, str(ROOT / "tests"))
from test_react_luau_export import doc, ex, export  # noqa: E402


def test_version_matches_wally_toml():
    v = ex.runtime_version()
    toml = (RT / "wally.toml").read_text(encoding="utf-8")
    assert re.search(r'^version = "' + re.escape(v) + '"', toml, re.M), "Runtime.version und wally.toml weichen ab"
    assert json.loads((RT / "default.project.json").read_text(encoding="utf-8"))["tree"]["$path"] == "Runtime.luau"


def test_embedded_is_default_copy():
    _, files, _ = export(doc())
    assert files["Runtime.luau"] == (RT / "Runtime.luau").read_text(encoding="utf-8")
    assert 'mode = "embedded"' in files["Manifest.luau"]


def test_package_mode_references_package_with_check():
    _, files, _ = export(doc(), runtime="package")
    rt = files["Runtime.luau"]
    assert 'require(Packages:WaitForChild("SwissUIRuntime"))' in rt
    assert f'Runtime.check("{ex.runtime_version()}", "ShopUI")' in rt
    assert "export type Animation = Runtime.Animation" in rt
    assert len(rt) < 1200
    assert 'mode = "package"' in files["Manifest.luau"]


def test_runtime_check_reports_both_versions():
    src = (RT / "Runtime.luau").read_text(encoding="utf-8")
    assert "function Runtime.check(min: string, uiName: string)" in src
    assert "braucht die Runtime %s" in src and "geladen ist %s" in src
