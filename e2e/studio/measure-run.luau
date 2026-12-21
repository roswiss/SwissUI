-- Misst das importierte Dokument in allen Szenarien (nur in einer Testplace ausfuehren!).
-- Voraussetzung: ServerStorage.RUI.Importer (importer.luau), Dokument per Importer.import(...) gebaut,
-- Device Simulator Custom Devices RUI_1920x1080, RUI_1280x720, RUI_1024x768, RUI_844x390 (Form Desktop).
-- Ausgabe: Text im Format von fixtures/<lauf>/measure.txt. Screenshots je Szenario mit screen_capture.
local svc = game:GetService("StudioDeviceSimulatorService")
local Importer = require(game.ServerStorage.RUI.Importer:Clone())
local gui = game.StarterGui.ShopUI
local styles = game.ReplicatedStorage.ShopUI_Styles
local out = {}
local function dump(label)
	table.insert(out, "== " .. label .. " vp=" .. tostring(workspace.CurrentCamera.ViewportSize))
	for _, e in Importer.measure(gui) do
		table.insert(out, string.format("%s|%.2f|%.2f|%.2f|%.2f|%s|%s|%s|%s|%s|%s|%s",
			e.id, e.x, e.y, e.w, e.h, e.bg, tostring(e.bgT), tostring(e.textSize or ""), tostring(e.tbW or ""),
			tostring(e.tbH or ""), tostring(e.textColor or ""), tostring(e.corner or "")))
	end
end
for _, s in { { 1920, 1080 }, { 1280, 720 }, { 1024, 768 }, { 844, 390 } } do
	svc:SetDeviceAsync(string.format("RUI_%dx%d", s[1], s[2])); task.wait(0.6)
	dump(string.format("%dx%d", s[1], s[2]))
end
-- Touch: eingebautes Geraet setzt PreferredInput = Touch (Custom Devices mit Form Desktop nicht)
for _, id in svc:GetDeviceListAsync() do
	if svc:GetDeviceInfoAsync(id).Name == "iPhone 6 Plus" then svc:SetDeviceAsync(id); task.wait(0.8); dump("736x414-touch") end
end
svc:SetDeviceAsync("RUI_1280x720"); task.wait(0.6)
styles.ShopDesign.ActiveTheme.StyleSheet = styles.ThemeLight; task.wait(0.3)
dump("1280x720-light")
styles.ShopDesign.ActiveTheme.StyleSheet = styles.ThemeDark
-- Press braucht den Play-Modus und echte Maus-Eingabe (GuiState gibt es im Edit-Modus nicht);
-- Werte dort messen und um den Topbar-Inset (58 px) auf Edit-Lage korrigieren.
return table.concat(out, "\n")
