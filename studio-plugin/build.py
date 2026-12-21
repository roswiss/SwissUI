#!/usr/bin/env python3
"""Build the local Studio plugin. Pass --install to copy it into the Studio plugins directory."""
import json
import os
import shutil
import subprocess
import sys
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(HERE, "src")
OUT = os.path.join(HERE, "build", "AIRobloxUIStudio.rbxmx")
REGISTRY = os.path.join(ROOT, "api-registry", "ui-registry.json")
IMPORTER = os.path.join(ROOT, "e2e", "studio", "importer.luau")

# Typen, die der Serializer nicht ins Dokument schreiben kann
SKIP_TYPES = {"CFrame", "Vector3", "BrickColor", "BinaryString", "Path2DControlPoint"}


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def version():
    try:
        rev = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        rev = ""
    return "0.2.5" + (f"+{rev}" if rev else "")


def lua_str(s):
    return json.dumps(s, ensure_ascii=False)  # JSON-Strings sind gueltige Luau-Strings (ohne \u-Escapes bei ensure_ascii=False)


def registry_module():
    """Luau-Tabelle: Klasse -> Oberklasse, eigene schreibbare Properties (Name, Typ)."""
    reg = json.loads(read(REGISTRY))
    lines = [
        "--!strict",
        "-- Erzeugt von studio-plugin/build.py aus api-registry/ui-registry.json. Nicht von Hand aendern.",
        f"-- Roblox-Version der Registry: {reg.get('source', {}).get('robloxVersion', '?')}",
        "local C: { [string]: { s: string?, c: boolean, p: { { string } } } } = {",
    ]
    for name in sorted(reg["classes"]):
        k = reg["classes"][name]
        props = []
        for p in k.get("properties", []):
            if not p.get("scriptable") or p.get("readOnly") or p.get("deprecated"):
                continue
            if not p.get("editable") or not p.get("saves"):
                continue
            if p.get("typeCategory") == "Class" or p.get("type") in SKIP_TYPES:
                continue
            props.append(f"{{{lua_str(p['name'])},{lua_str(p['type'])}}}")
        sup = lua_str(k["superclass"]) if k.get("superclass") in reg["classes"] else "nil"
        lines.append(f"\t[{lua_str(name)}] = {{ s = {sup}, c = {str(bool(k.get('creatable'))).lower()}, p = {{ {', '.join(props)} }} }},")
    lines += [
        "}",
        "",
        "local Registry = {}",
        "local cache: { [string]: { { name: string, type: string } } } = {}",
        "",
        "-- Alle schreibbaren Properties einer Klasse inkl. Oberklassen",
        "function Registry.properties(className: string): { { name: string, type: string } }",
        "\tif cache[className] then return cache[className] end",
        "\tlocal out, seen = {}, {}",
        "\tlocal cls: string? = className",
        "\twhile cls and C[cls] do",
        "\t\tfor _, p in C[cls].p do",
        "\t\t\tif not seen[p[1]] then seen[p[1]] = true; table.insert(out, { name = p[1], type = p[2] }) end",
        "\t\tend",
        "\t\tcls = C[cls].s",
        "\tend",
        "\ttable.sort(out, function(a, b) return a.name < b.name end)",
        "\tcache[className] = out",
        "\treturn out",
        "end",
        "",
        "-- UI-Klasse, die das Dokument kennt (erzeugbar)",
        "function Registry.known(className: string): boolean",
        "\treturn C[className] ~= nil and C[className].c",
        "end",
        "",
        "return Registry",
        "",
    ]
    return "\n".join(lines)


def cdata(text):
    return "<![CDATA[" + text.replace("]]>", "]]]]><![CDATA[>") + "]]>"


def item(cls, name, source, ref, children=""):
    return (f'<Item class="{cls}" referent="{ref}"><Properties>'
            f'<string name="Name">{escape(name)}</string>'
            f'<ProtectedString name="Source">{cdata(source)}</ProtectedString>'
            f"</Properties>{children}</Item>")


def modules():
    return {
        "Importer": read(IMPORTER).replace('"" -- @SWISSUI_FX@',
            '[====['+read(os.path.join(ROOT,"export","react-luau","runtime","StudioFx.luau"))+']====]'),
        "Delta": read(os.path.join(SRC, "Delta.luau")),
        "LocalImages": read(os.path.join(SRC, "LocalImages.luau")),
        "Serializer": read(os.path.join(SRC, "Serializer.luau")),
        "Http": read(os.path.join(SRC, "Http.luau")),
        "Registry": registry_module(),
        "Version": f'return "{version()}"\n',
    }


def build(out=OUT):
    mods = modules()
    children = "".join(item("ModuleScript", n, src, f"RBX{i + 1}") for i, (n, src) in enumerate(sorted(mods.items())))
    main = read(os.path.join(SRC, "Plugin.server.luau"))
    xml = ('<roblox xmlns:xmime="http://www.w3.org/2005/05/xmlmime" version="4">'
           + item("Script", "AIRobloxUIStudio", main, "RBX0", children) + "</roblox>\n")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(xml)
    return out


def plugins_dir():
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/AppData/Local")
        return os.path.join(base, "Roblox", "Plugins")
    if sys.platform == "darwin":
        return os.path.expanduser("~/Documents/Roblox/Plugins")
    return None


def main(argv):
    out = build()
    print(f"Built {os.path.relpath(out, ROOT)}")
    if "--install" in argv:
        d = plugins_dir()
        if not d:
            print("Automatic plugin installation requires Windows or macOS. Copy the built file to the Studio plugins folder manually.")
            return 1
        os.makedirs(d, exist_ok=True)
        target = os.path.join(d, os.path.basename(out))
        if os.path.exists(target):
            if open(target, "rb").read() == open(out, "rb").read():
                print("Already installed.")
                return 0
            print("A different plugin is installed. Back it up outside the Plugins directory and move it before installing.")
            return 1
        shutil.copyfile(out, target)
        print(f"Installed {target}  (restart Studio or reload local plugins)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
