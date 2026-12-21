-- Misst Schriftmetriken in Roblox Studio (nur in einer Testplace ausfuehren).
-- Ergebnis: ServerStorage.RUI.FontMetrics (JSON) -> e2e/calibration/font-metrics.json
-- Modell: Breite(s, text) = round( sum(a100[ch]*s/100 + hint[s]) + sum(kern100[paar]*s/100) )
--   a100   Advance je Zeichen bei TextSize 100 (Mittel aus 40 Wiederholungen, 1/40 px genau)
--   hint   Zuschlag je Glyph und Groesse 6..100 (Roblox rundet/hintet bei kleinen Groessen breiter)
--   kern100 Kerning-Paare bei TextSize 100 (|k| >= 0.75 px)

local TS = game:GetService("TextService")
local HS = game:GetService("HttpService")

local FONTS = {
	{ key = "Montserrat|ExtraBold", font = Font.new("rbxasset://fonts/families/Montserrat.json", Enum.FontWeight.ExtraBold) },
	{ key = "GothamSSm|Medium", font = Font.new("rbxasset://fonts/families/GothamSSm.json", Enum.FontWeight.Medium) },
	{ key = "GothamSSm|Regular", font = Font.new("rbxasset://fonts/families/GothamSSm.json", Enum.FontWeight.Regular) },
	{ key = "GothamSSm|SemiBold", font = Font.new("rbxasset://fonts/families/GothamSSm.json", Enum.FontWeight.SemiBold) },
	{ key = "GothamSSm|Bold", font = Font.new("rbxasset://fonts/families/GothamSSm.json", Enum.FontWeight.Bold) },
	{ key = "GothamSSm|ExtraBold", font = Font.new("rbxasset://fonts/families/GothamSSm.json", Enum.FontWeight.ExtraBold) },
	{ key = "GothamSSm|Heavy", font = Font.new("rbxasset://fonts/families/GothamSSm.json", Enum.FontWeight.Heavy) },
	{ key = "FredokaOne|Regular", font = Font.new("rbxasset://fonts/families/FredokaOne.json", Enum.FontWeight.Regular) },
}
-- Nur diese Fonts messen (leer = alle); bestehende Werte in font-metrics.json bleiben, neue werden ergaenzt
local ONLY: { [string]: boolean } = {}

local function w(font, size, text)
	local p = Instance.new("GetTextBoundsParams")
	p.Font = font; p.Size = size; p.Text = text; p.Width = 1e6
	return TS:GetTextBoundsAsync(p).X
end

local chars = {}
for c = 32, 126 do table.insert(chars, string.char(c)) end
for _, c in { "ä","ö","ü","Ä","Ö","Ü","ß","é","è","à","ç","€","·","–","—","„","“","”","‘","’","…","×","°","✓" } do
	table.insert(chars, c)
end
local sample = string.split("aeinorstSCKH0125M W.", "")
local letters = string.split("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789", "")
local others = string.split("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789/.,:!?-", "")

local pairList, seen = {}, {}
local function addPair(a, b)
	if a ~= b and not seen[a .. b] then seen[a .. b] = true; table.insert(pairList, { a, b }) end
end
for _, a in string.split("AVWYTLPFJKRXr1fvwy", "") do
	for _, b in letters do addPair(a, b); addPair(b, a) end
end
for _, a in string.split("rvwyfFPTVWY", "") do for _, b in { ".", ",", ":" } do addPair(a, b) end end
for _, sep in { " ", "/" } do for _, o in others do addPair(sep, o); addPair(o, sep) end end

local result = { measuredWith = version(), method = "adv(s,ch) = a100[ch]*s/100 + hint[s]; plus kern100[pair]*s/100", fonts = {} }
local calls = 0
local function tick() calls += 1; if calls % 50 == 0 then task.wait() end end

for _, f in FONTS do
	if next(ONLY) and not ONLY[f.key] then continue end
	local a100 = {}
	for _, ch in chars do
		a100[ch] = math.round(w(f.font, 100, string.rep(ch, 40)) / 40 * 100) / 100; tick()
	end
	local hint, space = {}, {}
	for s = 6, 100 do
		space[s - 5] = w(f.font, s, string.rep(" ", 100)) / 100; tick()
		local sum = 0
		for _, ch in sample do
			sum += w(f.font, s, string.rep(ch, 40)) / 40 - a100[ch] * s / 100; tick()
		end
		hint[s - 5] = math.round(sum / #sample * 1000) / 1000
	end
	local kern = {}
	for _, pr in pairList do
		local a, b = pr[1], pr[2]
		local k = w(f.font, 100, string.rep(a, 20) .. string.rep(b, 20)) - 20 * a100[a] - 20 * a100[b]; tick()
		if math.abs(k) >= 0.75 then kern[a .. b] = math.round(k * 10) / 10 end
	end
	result.fonts[f.key] = { a100 = a100, hintFrom = 6, hint = hint, space = space, kern100 = kern }
end

local folder = game:GetService("ServerStorage"):FindFirstChild("RUI") or Instance.new("Folder", game:GetService("ServerStorage"))
folder.Name = "RUI"
local sv = folder:FindFirstChild("FontMetrics") or Instance.new("StringValue")
sv.Name = "FontMetrics"; sv.Value = HS:JSONEncode(result); sv.Parent = folder
return "calls=" .. calls .. " bytes=" .. #sv.Value
