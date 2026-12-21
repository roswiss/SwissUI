-- Misst CoreGui-Sperrzonen im Play-Modus (Client), nur in einer Testplace ausfuehren.
-- Geraet vorher im Edit-Modus per StudioDeviceSimulatorService:SetDeviceAsync waehlen, dann Play starten.
-- Ausgabe-Format: fixtures/studio-coregui/measure.txt (Abschnitt "#### <geraet>" davor setzen).
-- Liefert Bildschirmkoordinaten (y inkl. Inset), damit der Browser-Renderer sie 1:1 nachbilden kann.
local GS = game:GetService("GuiService")
local CG = game:GetService("CoreGui")
local pg = game.Players.LocalPlayer:WaitForChild("PlayerGui")
local out = {}
local vp = workspace.CurrentCamera.ViewportSize
local inset = GS:GetGuiInset()
local function r(o) -- Bildschirm-Rechteck eines GuiObjects
	return string.format("%.1f,%.1f,%.1f,%.1f", o.AbsolutePosition.X + inset.X, o.AbsolutePosition.Y + inset.Y, o.AbsoluteSize.X, o.AbsoluteSize.Y)
end
table.insert(out, string.format("device|%s|vp=%dx%d|guiInset=%s|topbarInset=%s-%s|touch=%s|preferred=%s",
	game:GetService("StudioDeviceSimulatorService"):GetDeviceAsync(), vp.X, vp.Y, tostring(inset),
	tostring(GS.TopbarInset.Min), tostring(GS.TopbarInset.Max),
	tostring(game:GetService("UserInputService").TouchEnabled), tostring(game:GetService("UserInputService").PreferredInput)))
for _, si in Enum.ScreenInsets:GetEnumItems() do
	local g = pg:FindFirstChild("Probe_" .. si.Name)
	if not g then
		g = Instance.new("ScreenGui"); g.Name = "Probe_" .. si.Name; g.ScreenInsets = si; g.ResetOnSpawn = false
		local f = Instance.new("Frame"); f.Size = UDim2.fromScale(1, 1); f.BackgroundTransparency = 1; f.Parent = g
		g.Parent = pg
	end
end
task.wait(0.3)
for _, si in Enum.ScreenInsets:GetEnumItems() do
	table.insert(out, "insets|" .. si.Name .. "|" .. r(pg["Probe_" .. si.Name].Frame))
end
local tb = CG:FindFirstChild("TopBarApp")
local function find(root, name)
	for _, d in root:GetDescendants() do if d.Name == name and d:IsA("GuiObject") then return d end end
end
if tb then
	local menu = find(tb, "IconHitArea"); if menu then table.insert(out, "topbar|menu|" .. r(menu)) end
	local uni = find(tb, "Unibar"); if uni then table.insert(out, "topbar|unibar|" .. r(uni)) end
	local hb = find(tb, "HealthBar"); if hb then table.insert(out, "topbar|healthbar(visible=" .. tostring(hb.Visible) .. ")|" .. r(hb)) end
end
local chat = CG:FindFirstChild("ExperienceChat") and find(CG.ExperienceChat, "appLayout")
if chat then table.insert(out, "chat|appLayout|" .. r(chat)) end
local touch = pg:FindFirstChild("TouchGui")
if touch then
	for _, d in touch:GetDescendants() do
		if d:IsA("GuiObject") and (d.Name == "ThumbstickFrame" or d.Name == "DynamicThumbstickFrame" or d.Name == "JumpButton") then
			table.insert(out, string.format("touch|%s(visible=%s)|%s", d.Name, tostring(d.Visible), r(d)))
		end
	end
else
	table.insert(out, "touch|none")
end
-- Gemessenes UI (rui_id) in Bildschirmkoordinaten
local gui = pg:FindFirstChild("ShopUI")
if gui then
	table.insert(out, "== shop ScreenInsets=" .. gui.ScreenInsets.Name)
	for _, d in gui:GetDescendants() do
		local id = d:GetAttribute("rui_id")
		if id and d:IsA("GuiObject") then
			table.insert(out, string.format("%s|%.2f|%.2f|%.2f|%.2f", id, d.AbsolutePosition.X + inset.X, d.AbsolutePosition.Y + inset.Y, d.AbsoluteSize.X, d.AbsoluteSize.Y))
		end
	end
end
return table.concat(out, "\n")
