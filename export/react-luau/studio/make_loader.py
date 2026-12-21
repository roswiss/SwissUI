#!/usr/bin/env python3
"""Ladeskripte fuer einen React-Luau-Export in einer Studio-Testplace.

    python3 -I export/react-luau/studio/make_loader.py <export-ordner>/<Name> --out <ordner>

Schreibt:
    load-<Name>.luau   legt den Export als ModuleScripts unter ReplicatedStorage.RUI_Export.<Name> an
                       (vorhandene Kopie wird ersetzt, damit require nicht den alten Stand cached)
    mount-<Name>.luau  haengt die UI mit Mock-Daten in StarterGui ein (Edit-Modus, Device Simulator),
                       wartet auf das Rendern und gibt SelectorErrors und Messwerte aus
                       (Format wie e2e/fixtures/<lauf>/measure.txt, braucht Export mit --debug-ids)
    unmount-<Name>.luau entfernt die UI und die StyleSheets wieder

Voraussetzung: ReplicatedStorage.Packages mit React und ReactRoblox (Wally oder install-react-*.luau).
Nur in einer leeren Testplace ausfuehren, nie in einem produktiven Spiel.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from luau_writer import write_chunks  # noqa: E402

MOUNT = """-- {name}: React-Luau-Export in StarterGui einhaengen (Edit-Modus). Nur in einer Testplace ausfuehren.
local ReplicatedStorage = game:GetService("ReplicatedStorage")
local StarterGui = game:GetService("StarterGui")
local module = ReplicatedStorage:WaitForChild("RUI_Export"):WaitForChild({name_str})
local Export = require(module)
local Mock = require(module.Mock)

local previous = _G.RUI_EXPORT_HANDLES and _G.RUI_EXPORT_HANDLES[{name_str}]
if previous then
	pcall(previous.unmount)
end
_G.RUI_EXPORT_HANDLES = _G.RUI_EXPORT_HANDLES or {{}}
local ok, handle = pcall(Export.mount, StarterGui, table.clone(Mock), ReplicatedStorage)
if not ok then
	return "FEHLER mount: " .. tostring(handle)
end
_G.RUI_EXPORT_HANDLES[{name_str}] = handle
task.wait(0.5)

local out = {{}}
table.insert(out, "# React-Luau-Export " .. Export.name .. ", Edit-Modus, vp=" .. tostring(workspace.CurrentCamera.ViewportSize))
table.insert(out, "# theme=" .. tostring(handle.styles.getTheme()) .. " features=" .. table.concat(Export.features, ","))
for _, err in handle.styles.selectorErrors() do
	table.insert(out, "SelectorError " .. err)
end
local rows = {{}}
for _, d in StarterGui:GetDescendants() do
	local id = d:GetAttribute("rui_id")
	if id and d:IsA("GuiObject") then
		local row = string.format("%s|%.2f|%.2f|%.2f|%.2f|%s|%s", id, d.AbsolutePosition.X, d.AbsolutePosition.Y,
			d.AbsoluteSize.X, d.AbsoluteSize.Y, d:GetStyled("BackgroundColor3"):ToHex(), tostring(d:GetStyled("BackgroundTransparency")))
		if d:IsA("TextLabel") or d:IsA("TextButton") then
			row ..= string.format("|%s|%d|%d|%s", tostring(d:GetStyled("TextSize")), d.TextBounds.X, d.TextBounds.Y,
				d:GetStyled("TextColor3"):ToHex())
		else
			row ..= "||||"
		end
		local okC, cr = pcall(function()
			return d:GetStyled("CornerRadius", "::UICorner")
		end)
		row ..= "|" .. (if okC and cr then tostring(cr) else "")
		table.insert(rows, row)
	end
end
table.sort(rows)
table.insert(out, "# id|x|y|w|h|bg|bgT|textSize|tbW|tbH|textColor|corner (" .. #rows .. " Elemente)")
for _, r in rows do
	table.insert(out, r)
end
return table.concat(out, "\\n")
"""

UNMOUNT = """-- {name}: eingehaengten Export wieder entfernen.
local handles = _G.RUI_EXPORT_HANDLES
local handle = handles and handles[{name_str}]
if handle then
	handle.unmount()
	handles[{name_str}] = nil
	return "entfernt"
end
return "nichts eingehaengt"
"""


def main(argv):
    out, src = None, None
    it = iter(argv)
    for a in it:
        if a == "--out":
            out = next(it)
        else:
            src = a
    if not out or not src:
        print(__doc__)
        return 2
    name = os.path.basename(os.path.normpath(src))
    entries = [(("RUI_Export", name), "ModuleScript", open(os.path.join(src, "init.luau"), encoding="utf-8").read())]
    for fn in sorted(os.listdir(src)):
        if fn.endswith(".luau") and fn != "init.luau":
            entries.append((("RUI_Export", name, fn[:-5]), "ModuleScript", open(os.path.join(src, fn), encoding="utf-8").read()))
    setup = ('local ReplicatedStorage = game:GetService("ReplicatedStorage")\n'
             'local holder = ReplicatedStorage:FindFirstChild("RUI_Export")\n'
             'if holder == nil then\n\tholder = Instance.new("Folder")\n\tholder.Name = "RUI_Export"\n\tholder.Parent = ReplicatedStorage\nend\n'
             f'local old = holder:FindFirstChild("{name}")\n'
             'if old then\n\told:Destroy() -- neue Instances, sonst liefert require den alten Stand\nend\n')
    chunks = write_chunks(entries, "ReplicatedStorage", f"{name} laden", setup)
    if len(chunks) != 1:
        raise SystemExit("Export zu gross fuer ein Ladeskript")
    os.makedirs(out, exist_ok=True)
    name_str = '"' + name + '"'
    files = {
        f"load-{name}.luau": chunks[0],
        f"mount-{name}.luau": MOUNT.format(name=name, name_str=name_str),
        f"unmount-{name}.luau": UNMOUNT.format(name=name, name_str=name_str),
    }
    for fn, text in files.items():
        with open(os.path.join(out, fn), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    print("OK", ", ".join(files))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
