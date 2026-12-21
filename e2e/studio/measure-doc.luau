-- Misst ein importiertes Dokument in mehreren Device-Simulator-Szenarien (nur in einer Testplace!).
-- Allgemeine Variante von measure-run.luau: GUI-Name und Szenarien oben anpassen.
-- Voraussetzung: ServerStorage.RUI.Importer (importer.luau), Dokument per Importer.import(...) gebaut,
-- Custom Devices RUI_<w>x<h> (Form Desktop); Touch ueber ein eingebautes Geraet (setzt PreferredInput = Touch).
-- Ausgabe: Text im Format von fixtures/<lauf>/measure.txt. Screenshots je Szenario mit screen_capture.
local GUI_NAME = "InventoryUI"
local SCENARIOS = {
	{ label = "1920x1080", device = "RUI_1920x1080" },
	{ label = "1280x720", device = "RUI_1280x720" },
	{ label = "1024x768", device = "RUI_1024x768" },
	{ label = "844x390", device = "RUI_844x390" },
	{ label = "736x414-touch", builtin = "iPhone 6 Plus" },
}
local svc = game:GetService("StudioDeviceSimulatorService")
local Importer = require(game.ServerStorage.RUI.Importer:Clone())
local gui = game.StarterGui[GUI_NAME]
local out = {}
local builtin = {}
for _, id in svc:GetDeviceListAsync() do builtin[svc:GetDeviceInfoAsync(id).Name] = id end
for _, s in SCENARIOS do
	svc:SetDeviceAsync(s.device or builtin[s.builtin]); task.wait(0.8)
	table.insert(out, "== " .. s.label .. " vp=" .. tostring(workspace.CurrentCamera.ViewportSize))
	for _, e in Importer.measure(gui) do
		table.insert(out, string.format("%s|%.2f|%.2f|%.2f|%.2f|%s|%s|%s|%s|%s|%s|%s",
			e.id, e.x, e.y, e.w, e.h, e.bg, tostring(e.bgT), tostring(e.textSize or ""), tostring(e.tbW or ""),
			tostring(e.tbH or ""), tostring(e.textColor or ""), tostring(e.corner or "")))
	end
end
return table.concat(out, "\n")
