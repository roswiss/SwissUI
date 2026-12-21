#!/usr/bin/env python3
"""API-Dump-Sync: holt die aktuelle Roblox-Version und baut die UI-Registry neu, wenn sie sich geändert hat.

Aufruf:
    python3 -I api-registry/sync.py [--force] [--summary PFAD]

Ablauf
  1. version.txt aus dem Roblox-Client-Tracker lesen und mit source-version.txt vergleichen.
  2. Bei neuer Version (oder --force) Full-API-Dump.json laden und build_registry.py ausführen.
  3. Unterschiede (Klassen, Properties, Enums) als Markdown nach --summary schreiben.
  4. In GitHub Actions wird changed=true|false und version=... nach $GITHUB_OUTPUT geschrieben.

Quelle: https://github.com/MaximumADHD/Roblox-Client-Tracker (Branch "roblox").
setup.rbxcdn.com ist aus manchen Cloud-Umgebungen blockiert, darum der Tracker als Quelle.
"""
import json
import os
import sys
import tempfile
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_registry  # noqa: E402

BASE = "https://raw.githubusercontent.com/MaximumADHD/Roblox-Client-Tracker/roblox/"
VERSION_FILE = os.path.join(HERE, "source-version.txt")
STATUS_FILE = os.path.join(HERE, "feature-status.json")
REGISTRY_FILE = os.path.join(HERE, "ui-registry.json")


def fetch(name, dest):
    req = urllib.request.Request(BASE + name, headers={"User-Agent": "swissui-studio-registry-sync"})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        f.write(r.read())


def prop_keys(reg):
    return {f"{c}.{p['name']}" for c, ci in reg["classes"].items() for p in ci["properties"]}


def diff(old, new):
    lines = []

    def section(title, a, b):
        added, removed = sorted(b - a), sorted(a - b)
        if added or removed:
            lines.append(f"### {title}")
            lines += [f"- neu: `{x}`" for x in added]
            lines += [f"- entfernt: `{x}`" for x in removed]
            lines.append("")

    section("Klassen", set(old["classes"]), set(new["classes"]))
    section("Properties", prop_keys(old), prop_keys(new))
    section("Enums", set(old["enums"]), set(new["enums"]))
    enum_items = lambda r: {f"{e}.{i['name']}" for e, items in r["enums"].items() for i in items}
    section("Enum-Werte", enum_items(old), enum_items(new))
    # Status, der nur aus Dump-Tags abgeleitet ist (NotBrowsable etc.), hat sich geändert
    changed = [
        f"- `{c}`: {old['classes'][c]['status']['status']} → {new['classes'][c]['status']['status']}"
        for c in sorted(set(old["classes"]) & set(new["classes"]))
        if old["classes"][c]["status"]["status"] != new["classes"][c]["status"]["status"]
    ]
    if changed:
        lines += ["### Klassen-Status", *changed, ""]
    return lines


def gh_output(**kv):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")


def main(argv):
    force = "--force" in argv
    summary = argv[argv.index("--summary") + 1] if "--summary" in argv else None
    old_version = open(VERSION_FILE, encoding="utf-8").read().strip()

    with tempfile.TemporaryDirectory() as tmp:
        ver_path = os.path.join(tmp, "version.txt")
        fetch("version.txt", ver_path)
        new_version = open(ver_path, encoding="utf-8").read().strip()
        print(f"Registry: {old_version}  Tracker: {new_version}")
        if new_version == old_version and not force:
            print("Keine neue Version, nichts zu tun.")
            gh_output(changed="false", version=new_version)
            return 0

        dump_path = os.path.join(tmp, "Full-API-Dump.json")
        fetch("Full-API-Dump.json", dump_path)
        out_path = os.path.join(tmp, "ui-registry.json")
        build_registry.main(dump_path, ver_path, STATUS_FILE, out_path)

        old = json.load(open(REGISTRY_FILE, encoding="utf-8"))
        new = json.load(open(out_path, encoding="utf-8"))
        lines = diff(old, new)
        os.replace(out_path, REGISTRY_FILE)
        with open(VERSION_FILE, "w", encoding="utf-8") as f:
            f.write(new_version)

    body = [f"## API-Dump-Sync {old_version} → {new_version}", ""]
    body += lines or ["Keine Änderungen an UI-Klassen, Properties oder Enums.", ""]
    body += [
        "Neue Features haben im Dump keinen Release-/Beta-Status. Vor dem Merge prüfen, ob "
        "`api-registry/feature-status.json` ergänzt werden muss (DevForum-Announcements).",
    ]
    text = "\n".join(body) + "\n"
    print(text)
    if summary:
        with open(summary, "w", encoding="utf-8") as f:
            f.write(text)
    gh_output(changed="true", version=new_version)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
