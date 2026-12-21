-- Laufzeit-Hilfen fuer den React-Luau-Export von swissui-studio.
-- Wird in jeden Export kopiert (runtime "embedded") oder einmal als Wally-Paket roswiss/swissui-runtime
-- geladen (runtime "package"). Kein React noetig: nur native Instances.

local GuiService = game:GetService("GuiService")
local TweenService = game:GetService("TweenService")

local Runtime = {}

-- Version der Runtime (SemVer). Exporte nennen die Mindestversion, die sie brauchen (Runtime.check).
-- Gleiche Nummer in wally.toml. Neue Funktionen: Minor erhoehen; geaenderte Schnittstelle: Major.
Runtime.version = "1.0.0"

local function parseVersion(text: string): { number }
	local out = {}
	for part in string.gmatch(text, "%d+") do
		table.insert(out, tonumber(part) :: number)
	end
	return out
end

-- Prueft beim Laden, ob diese Runtime fuer einen Export reicht. Gleiche Major-Version, sonst mindestens min.
function Runtime.check(min: string, uiName: string)
	local have, need = parseVersion(Runtime.version), parseVersion(min)
	local ok = (have[1] or 0) == (need[1] or 0)
	if ok then
		for i = 2, 3 do
			local h, n = have[i] or 0, need[i] or 0
			if h ~= n then
				ok = h > n
				break
			end
		end
	end
	if not ok then
		error(string.format(
			"[SwissUI-Studio] %s braucht die Runtime %s (gleiche Hauptversion, mindestens diese), geladen ist %s. Paket aktualisieren (wally install) oder neu exportieren.",
			uiName,
			min,
			Runtime.version
		), 2)
	end
end

export type Animation = {
	target: string,
	tween: TweenInfo,
	from: { [string]: any }?,
	to: { [string]: any },
	reducedMotion: string,
	andThen: string?,
}

-- Ersetzt {value} im Template, ohne Muster-Sonderzeichen zu interpretieren.
function Runtime.format(template: string, value: any): string
	local text = tostring(value)
	local out = {}
	local pos = 1
	while true do
		local s, e = string.find(template, "{value}", pos, true)
		if not s then
			break
		end
		table.insert(out, string.sub(template, pos, s - 1))
		table.insert(out, text)
		pos = e + 1
	end
	table.insert(out, string.sub(template, pos))
	return table.concat(out)
end

-- Content-Wert fuer Properties vom Typ Content (z. B. ImageContent, TextureContent).
function Runtime.content(uri: string?): Content
	if uri == nil or uri == "" then
		return Content.none
	end
	return Content.fromUri(uri)
end

-- Tags mit Bindungen: feste Tags plus Werte aus dem State (String oder Liste von Strings), leere fallen weg.
function Runtime.tags(parts: { any }): string
	local out = {}
	for _, p in parts do
		for _, t in (if type(p) == "table" then p else { p }) do
			if type(t) == "string" and t ~= "" then
				table.insert(out, t)
			end
		end
	end
	return table.concat(out, " ")
end

-- Kinder-Listen in Reihenfolge aneinanderhaengen (feste Kinder und wiederholte Kinder).
-- Kinder sind Listen, keine Tabellen mit Namen als Schluessel: nur so legt React die Instances
-- in Dokument-Reihenfolge an, und Roblox stapelt Geschwister mit gleichem ZIndex danach (Issue #7).
-- Jedes Element traegt seinen React-Key als Prop `key`, React Roblox setzt ihn als Instance-Namen.
function Runtime.children(...: { any }): { any }
	local out = {}
	for i = 1, select("#", ...) do
		local part = select(i, ...)
		for _, child in part do
			table.insert(out, child)
		end
	end
	return out
end

-- Wiederholt ein Element pro Listeneintrag, in Listen-Reihenfolge. render gibt das Element mit `key` zurueck.
function Runtime.list(items: { any }?, render: (item: any, index: number) -> any): { any }
	local out = {}
	for index, item in items or {} do
		table.insert(out, render(item, index))
	end
	return out
end

-- StyleRule als native Instance (Selector, Priority, Properties, Transitions).
function Runtime.rule(
	parent: Instance,
	name: string,
	selector: string,
	priority: number,
	properties: { [string]: any },
	transitions: { [string]: TweenInfo }?,
	defaultTransition: TweenInfo?
): StyleRule
	local rule = Instance.new("StyleRule")
	rule.Name = name
	rule.Selector = selector
	if priority ~= 0 then
		rule.Priority = priority
	end
	rule:SetProperties(properties)
	if transitions then
		for property, info in transitions do
			rule:SetPropertyTransition(property, info)
		end
	end
	if defaultTransition then
		rule:SetDefaultPropertyTransition(defaultTransition)
	end
	rule.Parent = parent
	return rule
end

-- StyleDerive als Kind eines StyleSheets.
function Runtime.derive(sheet: StyleSheet, name: string, source: StyleSheet, priority: number?): StyleDerive
	local derive = Instance.new("StyleDerive")
	derive.Name = name
	derive.StyleSheet = source
	if priority ~= nil then
		derive.Priority = priority
	end
	derive.Parent = sheet
	return derive
end

-- Sammelt SelectorError aller StyleRules (erst nach dem Einhaengen aussagekraeftig).
function Runtime.selectorErrors(root: Instance): { string }
	local out = {}
	for _, d in root:GetDescendants() do
		if d:IsA("StyleRule") and d.SelectorError ~= "" then
			table.insert(out, string.format("%s (%s): %s", d.Name, d.Selector, d.SelectorError))
		end
	end
	table.sort(out)
	return out
end

-- Setzt eine Service-Property und gibt den vorherigen Wert zurueck (pcall: z. B. im Edit-Modus gesperrt).
function Runtime.setService(service: Instance, property: string, value: any): (boolean, any)
	local okGet, previous = pcall(function()
		return (service :: any)[property]
	end)
	local okSet = pcall(function()
		(service :: any)[property] = value
	end)
	return okGet and okSet, previous
end

-- Spielt eine Animation auf einer Instance. Beachtet GuiService.ReducedMotionEnabled:
-- skip = nichts tun, instant = Zielwerte sofort setzen, keep = trotzdem animieren.
function Runtime.animate(instance: Instance?, animation: Animation): Tween?
	if instance == nil then
		return nil
	end
	local reduced = GuiService.ReducedMotionEnabled
	if reduced and animation.reducedMotion == "skip" then
		return nil
	end
	if animation.from then
		for property, value in animation.from do
			(instance :: any)[property] = value
		end
	end
	if reduced and animation.reducedMotion == "instant" then
		for property, value in animation.to do
			(instance :: any)[property] = value
		end
		return nil
	end
	local tween = TweenService:Create(instance, animation.tween, animation.to)
	tween:Play()
	return tween
end

return Runtime
