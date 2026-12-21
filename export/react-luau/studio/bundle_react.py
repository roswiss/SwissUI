#!/usr/bin/env python3
"""Baut Installations-Skripte fuer jsdotlua/react 17 in einer Studio-Testplace.

    python3 -I export/react-luau/studio/bundle_react.py --out <ordner> [--cache <ordner>]

Laedt die in react-lua.lock.json gepinnten npm-Pakete (Integritaet sha512 wird geprueft),
baut daraus den ModuleScript-Baum ReplicatedStorage.Packages (_Index/<paket>/..., dazu
Packages.React und Packages.ReactRoblox wie bei Wally) und schreibt ihn als
install-react-<n>.luau in Teilen von hoechstens ~180 KB.

Die npm-Pakete benutzen String-Requires ("./Datei", "@pkg/@jsdotlua/x"). Sie werden beim
Bundeln in Instance-Pfade umgeschrieben (script.Parent:FindFirstChild(...)).
Im Spiel stattdessen Wally verwenden: jsdotlua/react und jsdotlua/react-roblox.
"""
import base64
import hashlib
import io
import json
import os
import posixpath
import re
import sys
import tarfile
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from luau_writer import write_chunks  # noqa: E402

REQ = re.compile(r"""require\(\s*(["'])([^"']+)\1\s*\)""")
ALIASES = {"React": "react", "ReactRoblox": "react-roblox"}


def fetch(name, info, cache):
    fn = os.path.join(cache, f"{name.replace('/', '_')}-{info['version']}.tgz")
    if os.path.exists(fn):
        data = open(fn, "rb").read()
    else:
        data = urllib.request.urlopen(info["tarball"]).read()
    algo, b64 = info["integrity"].split("-", 1)
    if base64.b64encode(hashlib.new(algo, data).digest()).decode() != b64:
        raise SystemExit(f"Integritaet falsch: {name}")
    os.makedirs(cache, exist_ok=True)
    with open(fn, "wb") as f:
        f.write(data)
    return data


def short(name):
    return name.split("/")[-1]


def main(argv):
    out, cache = None, os.path.join(HERE, ".cache")
    it = iter(argv)
    for a in it:
        if a == "--out":
            out = next(it)
        elif a == "--cache":
            cache = next(it)
    if not out:
        print(__doc__)
        return 2
    lock = json.load(open(os.path.join(HERE, "react-lua.lock.json"), encoding="utf-8"))["packages"]
    files = {}      # (paket, relpfad ab src-root) -> text
    roots = {}      # paket -> src-root im Tarball
    for name in sorted(lock):
        info = lock[name]
        tar = tarfile.open(fileobj=io.BytesIO(fetch(name, info, cache)), mode="r:gz")
        root = posixpath.join("package", posixpath.dirname(info["main"]))
        roots[name] = root
        for m in sorted(tar.getmembers(), key=lambda m: m.name):
            if not m.isfile() or not m.name.startswith(root + "/"):
                continue
            rel = m.name[len(root) + 1:]
            if not rel.endswith((".lua", ".luau")) or "__tests__" in rel or ".spec." in rel or ".test." in rel:
                continue
            files[(name, rel)] = tar.extractfile(m).read().decode("utf-8")

    def inst_path(pkg, rel):
        parts = rel.split("/")
        base = re.sub(r"\.luau?$", "", parts[-1])
        if base == "init":
            parts = parts[:-1]
        else:
            parts = parts[:-1] + [base]
        return ("_Index", short(pkg), *parts)

    def resolve(pkg, rel, spec):
        if spec.startswith("@pkg/"):
            target = spec[5:]
            if target not in lock:
                return None
            main = posixpath.basename(lock[target]["main"])
            return (target, main)
        if spec.startswith("./") or spec.startswith("../"):
            p = posixpath.normpath(posixpath.join(posixpath.dirname(rel), spec))
            for cand in (p, p + ".luau", p + ".lua", p + "/init.luau", p + "/init.lua"):
                if (pkg, cand) in files:
                    return (pkg, cand)
        return None

    def rel_expr(src, dst):
        k = 0
        while k < min(len(src), len(dst)) and src[k] == dst[k]:
            k += 1
        expr = "script" + ".Parent" * (len(src) - k)
        for n in dst[k:]:
            expr += f':FindFirstChild("{n}")'
        return expr

    entries = {}
    unresolved = []
    for (pkg, rel), text in sorted(files.items()):
        me = inst_path(pkg, rel)

        def sub(m):
            tgt = resolve(pkg, rel, m.group(2))
            if tgt is None:
                unresolved.append(f"{pkg}/{rel}: {m.group(2)}")
                return m.group(0)
            return f"require({rel_expr(me, inst_path(*tgt))})"

        entries[me] = ("ModuleScript", REQ.sub(sub, text))
    # Ordner ohne init-Datei
    for path in list(entries):
        for i in range(1, len(path)):
            entries.setdefault(path[:i], ("Folder", None))
    for alias, pkg in ALIASES.items():
        entries[(alias,)] = ("ModuleScript", f'return require(script.Parent._Index:FindFirstChild("{pkg}"))\n')
    ordered = [(p, c, s) for p, (c, s) in sorted(entries.items(), key=lambda kv: (len(kv[0]), kv[0]))]
    setup = ('local ReplicatedStorage = game:GetService("ReplicatedStorage")\n'
             'if ReplicatedStorage:FindFirstChild("Packages") == nil then\n'
             '\tlocal folder = Instance.new("Folder")\n\tfolder.Name = "Packages"\n\tfolder.Parent = ReplicatedStorage\nend\n')
    chunks = write_chunks(ordered, "ReplicatedStorage.Packages", "jsdotlua/react 17 installieren", setup)
    os.makedirs(out, exist_ok=True)
    for i, text in enumerate(chunks, 1):
        with open(os.path.join(out, f"install-react-{i}.luau"), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    code_unresolved = [u for u in unresolved if "upstream" not in u]
    print(f"OK {len(chunks)} Teile, {len(entries)} Instances, {sum(len(t) for t in chunks)} Bytes")
    for u in sorted(set(code_unresolved)):
        print("NICHT AUFGELOEST", u)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
