--!strict
-- Studio -> Roblox UI Document
-- * encode: Roblox-Werte -> Dokument-Werte ({"$type": ...})
-- * snapshot: Zustand aller importierten Instances (per rui_id) und StyleSheets, fuer den Diff
-- * diff: Snapshot nach dem Import gegen jetzt -> Patch-Ops fuer `rui.py patch`
-- * document: Auswahl als neues, vollstaendiges Dokument
local HttpService = game:GetService("HttpService")

local Registry = require(script.Parent.Registry)

local Serializer = {}

-- Diese Klassen sind kein eigener Knoten im Baum
local STYLE_CLASSES = { StyleSheet = true, StyleRule = true, StyleDerive = true, StyleLink = true }
local SKIP_PROPS = { Name = true, Parent = true, Archivable = true }

local function round(n: number): number
	if n == math.floor(n) then return n end
	local s = string.format("%.5f", n)
	return tonumber(s) :: number
end

local function hex(c: Color3): string
	return "#" .. string.upper(c:ToHex())
end

-- Wert -> Dokument-Wert. kind = Typ aus der Registry (fuer ContentId/Content), sonst nach typeof.
function Serializer.encode(v: any, kind: string?): any
	local t = typeof(v)
	if kind == "ContentId" or kind == "Content" or t == "Content" then
		local uri = if t == "Content" then (v :: any).Uri else v
		if type(uri) ~= "string" or uri == "" then return nil end
		return { ["$type"] = "Content", uri = uri }
	end
	if t == "boolean" then return v end
	if t == "number" then return round(v) end
	if t == "string" then
		-- Token-Verweise in StyleRules/Attributen
		if string.sub(v, 1, 1) == "$" and #v > 1 then return { ["$token"] = string.sub(v, 2) } end
		return v
	end
	if t == "Color3" then return { ["$type"] = "Color3", value = hex(v) } end
	if t == "UDim2" then
		return { ["$type"] = "UDim2", value = { round(v.X.Scale), v.X.Offset, round(v.Y.Scale), v.Y.Offset } }
	end
	if t == "UDim" then return { ["$type"] = "UDim", value = { round(v.Scale), v.Offset } } end
	if t == "Vector2" then return { ["$type"] = "Vector2", value = { round(v.X), round(v.Y) } } end
	if t == "Rect" then
		return { ["$type"] = "Rect", value = { round(v.Min.X), round(v.Min.Y), round(v.Max.X), round(v.Max.Y) } }
	end
	if t == "NumberRange" then return { ["$type"] = "NumberRange", value = { round(v.Min), round(v.Max) } } end
	if t == "EnumItem" then
		return { ["$type"] = "Enum", enum = tostring(v.EnumType), value = v.Name }
	end
	if t == "Font" then
		local f: any = { ["$type"] = "Font", family = v.Family }
		if v.Weight ~= Enum.FontWeight.Regular then f.weight = v.Weight.Name end
		if v.Style ~= Enum.FontStyle.Normal then f.style = v.Style.Name end
		return f
	end
	if t == "ColorSequence" then
		local kps = {}
		for _, k in v.Keypoints do table.insert(kps, { time = round(k.Time), color = hex(k.Value) }) end
		return { ["$type"] = "ColorSequence", keypoints = kps }
	end
	if t == "NumberSequence" then
		local kps = {}
		for _, k in v.Keypoints do
			local e: any = { time = round(k.Time), value = round(k.Value) }
			if k.Envelope ~= 0 then e.envelope = round(k.Envelope) end
			table.insert(kps, e)
		end
		return { ["$type"] = "NumberSequence", keypoints = kps }
	end
	return nil -- nicht unterstuetzt (Instance-Refs, CFrame, ...)
end

-- Stabile Textform fuer Vergleiche (Schluessel sortiert)
local function stable(v: any): string
	if type(v) ~= "table" then return HttpService:JSONEncode({ v }) end
	if #v > 0 or next(v) == nil then
		local parts = {}
		for _, x in v do table.insert(parts, stable(x)) end
		return "[" .. table.concat(parts, ",") .. "]"
	end
	local keys = {}
	for k in v do table.insert(keys, k) end
	table.sort(keys)
	local parts = {}
	for _, k in keys do table.insert(parts, k .. "=" .. stable(v[k])) end
	return "{" .. table.concat(parts, ",") .. "}"
end
Serializer.stable = stable

local defaultsCache: { [string]: Instance } = {}
local function defaultInstance(className: string): Instance?
	if defaultsCache[className] == nil then
		local ok, inst = pcall(Instance.new, className)
		if not ok then return nil end
		defaultsCache[className] = inst
	end
	return defaultsCache[className]
end

-- Alle schreibbaren Properties einer Instance (Registry), kodiert.
-- onlyChanged: nur Werte, die vom Klassen-Default abweichen (fuer neue Knoten).
function Serializer.properties(inst: Instance, onlyChanged: boolean?): { [string]: any }
	local out = {}
	local def = if onlyChanged then defaultInstance(inst.ClassName) else nil
	for _, p in Registry.properties(inst.ClassName) do
		if SKIP_PROPS[p.name] then continue end
		local ok, v = pcall(function() return (inst :: any)[p.name] end)
		if not ok then continue end
		if def then
			local okD, dv = pcall(function() return (def :: any)[p.name] end)
			if okD and dv == v then continue end
		end
		local enc = Serializer.encode(v, p.type)
		if enc ~= nil then out[p.name] = enc end
	end
	return out
end

local function tags(inst: Instance): { string }?
	local t = {}
	for _, tag in inst:GetTags() do
		if string.match(tag, "^[A-Za-z_][A-Za-z0-9_%-]*$") then table.insert(t, tag) end
	end
	table.sort(t)
	return if #t > 0 then t else nil
end

local function conditions(inst: Instance): any
	local ok, c = pcall(function() return (inst :: any):GetConditions() end)
	if not ok or type(c) ~= "table" then return nil end
	local out = {}
	for k, v in c do out[k] = Serializer.encode(v) end
	return if next(out) then out else nil
end

-- ---------------------------------------------------------------- IDs

local function kebab(s: string): string
	s = string.gsub(s, "(%l)(%u)", "%1-%2")
	s = string.gsub(s, "(%u)(%u%l)", "%1-%2")
	s = string.lower(s)
	s = string.gsub(s, "[^a-z0-9]+", "-")
	s = string.gsub(s, "^%-+", "")
	s = string.gsub(s, "%-+$", "")
	if s == "" then s = "node" end
	if not string.match(s, "^[a-z]") then s = "n-" .. s end
	return string.sub(s, 1, 56)
end
Serializer.kebab = kebab

function Serializer.newIdMaker(used: { [string]: boolean })
	return function(name: string): string
		local base = kebab(name)
		local id, i = base, 2
		while used[id] do
			id = base .. "-" .. i
			i += 1
		end
		used[id] = true
		return id
	end
end

-- Alle "id"-Werte eines Dokuments
function Serializer.collectIds(doc: any): { [string]: any }
	local ids = {}
	local function walk(o: any)
		if type(o) ~= "table" then return end
		if type(o.id) == "string" then ids[o.id] = o end
		for k, v in o do
			if k ~= "properties" and k ~= "tokens" and k ~= "mock" then walk(v) end
		end
	end
	walk(doc)
	return ids
end

-- ---------------------------------------------------------------- Knoten (vollstaendig)

-- sheetIdOf: StyleSheet-Instance -> Dokument-ID (fuer styleLink)
function Serializer.node(inst: Instance, makeId: (string) -> string, sheetIdOf: (StyleSheet) -> string?, log: { string }): any?
	if STYLE_CLASSES[inst.ClassName] then return nil end
	if not Registry.known(inst.ClassName) then
		table.insert(log, string.format("%s (%s) skipped: not a UI class", inst:GetFullName(), inst.ClassName))
		return nil
	end
	local nd: any = { id = makeId(inst.Name), className = inst.ClassName, name = inst.Name }
	nd.tags = tags(inst)
	local props = Serializer.properties(inst, true)
	if next(props) then nd.properties = props end
	if inst.ClassName == "StyleQuery" then nd.conditions = conditions(inst) end
	local children = {}
	for _, c in inst:GetChildren() do
		if c:IsA("StyleLink") then
			local sheet = (c :: StyleLink).StyleSheet
			local sid = sheet and sheetIdOf(sheet :: StyleSheet)
			if sid then nd.styleLink = sid end
		else
			local cn = Serializer.node(c, makeId, sheetIdOf, log)
			if cn then table.insert(children, cn) end
		end
	end
	if #children > 0 then nd.children = children end
	return nd
end

-- ---------------------------------------------------------------- StyleSheets

local function encodeRule(rule: StyleRule, makeId: (string) -> string, idOf: (StyleRule) -> string?): any
	local rd: any = { id = idOf(rule) or makeId(rule.Name), selector = rule.Selector }
	if rule.Priority ~= 0 then rd.priority = rule.Priority end
	local props = {}
	for k, v in rule:GetProperties() do
		local enc = Serializer.encode(v)
		if enc ~= nil then props[k] = enc end
	end
	if next(props) then rd.properties = props end
	local sub = {}
	for _, c in rule:GetChildren() do
		if c:IsA("StyleRule") then table.insert(sub, encodeRule(c, makeId, idOf)) end
	end
	if #sub > 0 then rd.rules = sub end
	return rd
end

function Serializer.tokens(sheet: Instance): { [string]: any }
	local out = {}
	for k, v in sheet:GetAttributes() do
		local enc = Serializer.encode(v)
		if enc ~= nil then out[k] = enc end
	end
	return out
end

function Serializer.sheet(sheet: StyleSheet, id: string, makeId: (string) -> string, sheetIdOf: (StyleSheet) -> string?): any
	local sd: any = { id = id, name = sheet.Name }
	local tk = Serializer.tokens(sheet)
	local rules, derives = {}, {}
	for _, c in sheet:GetChildren() do
		if c:IsA("StyleRule") then
			table.insert(rules, encodeRule(c, makeId, function(_r) return nil end))
		elseif c:IsA("StyleDerive") then
			local target = (c :: StyleDerive).StyleSheet
			local tid = target and sheetIdOf(target :: StyleSheet)
			if tid then table.insert(derives, { stylesheet = tid }) end
		end
	end
	sd.role = if #rules > 0 then "design" else "tokens"
	if next(tk) then sd.tokens = tk end
	if #derives > 0 then sd.derives = derives end
	if #rules > 0 then sd.rules = rules end
	return sd
end

-- ---------------------------------------------------------------- Neues Dokument aus einer Auswahl

function Serializer.document(selection: { Instance }, name: string, log: { string }): any
	local used = {}
	local makeId = Serializer.newIdMaker(used)
	local sheetIds: { [StyleSheet]: string } = {}
	local sheetOrder: { StyleSheet } = {}
	local function sheetIdOf(s: StyleSheet): string?
		if not sheetIds[s] then
			sheetIds[s] = makeId(s.Name)
			table.insert(sheetOrder, s)
			-- abgeleitete Sheets mitnehmen
			for _, c in s:GetChildren() do
				if c:IsA("StyleDerive") and (c :: StyleDerive).StyleSheet then sheetIdOf((c :: StyleDerive).StyleSheet :: StyleSheet) end
			end
		end
		return sheetIds[s]
	end

	local screens = {}
	for _, inst in selection do
		local nd = Serializer.node(inst, makeId, sheetIdOf, log)
		if not nd then continue end
		if not (inst:IsA("LayerCollector")) then
			-- GuiObject ohne eigene ScreenGui: in eine ScreenGui legen
			nd = { id = makeId(inst.Name .. "Gui"), className = "ScreenGui", name = inst.Name .. "Gui", children = { nd },
				properties = { ZIndexBehavior = { ["$type"] = "Enum", enum = "ZIndexBehavior", value = "Sibling" } } }
		end
		table.insert(screens, nd)
	end
	local sheets = {}
	local i = 1
	while i <= #sheetOrder do -- sheetIdOf kann waehrend der Schleife weitere anhaengen
		local s = sheetOrder[i]
		table.insert(sheets, Serializer.sheet(s, sheetIds[s], makeId, sheetIdOf))
		i += 1
	end
	local cam = workspace.CurrentCamera
	local vp = if cam then cam.ViewportSize else Vector2.new(1920, 1080)
	local doc: any = {
		schemaVersion = 2,
		target = "roblox",
		meta = {
			name = (string.gsub(name, "[^%w_]", "")),
			description = "Imported from Roblox Studio.",
			generator = "ai-roblox-ui-studio/studio-plugin",
			designViewport = { ["$type"] = "Vector2", value = { math.floor(vp.X), math.floor(vp.Y) } },
		},
		screens = screens,
	}
	if #sheets > 0 then doc.stylesheets = sheets end
	return doc
end

-- ---------------------------------------------------------------- Snapshot und Diff

export type Snapshot = {
	nodes: { [string]: { className: string, name: string, parent: string?, props: { [string]: string }, raw: { [string]: any } } },
	order: { string },
	tokens: { [string]: { [string]: string } }, -- sheetId -> token -> stable
	tokenRaw: { [string]: { [string]: any } },
	rules: { [string]: { [string]: string } }, -- ruleId -> prop -> stable
	ruleRaw: { [string]: { [string]: any } },
}

-- roots: importierte ScreenGuis; sheets: sheetId -> StyleSheet-Instance; ruleIds: im Dokument bekannte Regel-IDs
function Serializer.snapshot(roots: { Instance }, sheets: { [string]: Instance }, ruleIds: { [string]: boolean }): Snapshot
	local snap: Snapshot = { nodes = {}, order = {}, tokens = {}, tokenRaw = {}, rules = {}, ruleRaw = {} }
	local function walk(inst: Instance, parentId: string?)
		local id = inst:GetAttribute("rui_id")
		if type(id) == "string" and snap.nodes[id] == nil then
			local raw = Serializer.properties(inst, false)
			local st = {}
			for k, v in raw do st[k] = stable(v) end
			snap.nodes[id] = { className = inst.ClassName, name = inst.Name, parent = parentId, props = st, raw = raw }
			table.insert(snap.order, id)
			for _, c in inst:GetChildren() do walk(c, id) end
		end
	end
	for _, r in roots do walk(r, nil) end
	for sid, sheet in sheets do
		local raw = Serializer.tokens(sheet)
		snap.tokenRaw[sid] = raw
		local st = {}
		for k, v in raw do st[k] = stable(v) end
		snap.tokens[sid] = st
		for _, r in sheet:GetDescendants() do
			if r:IsA("StyleRule") and ruleIds[r.Name] then
				local rr = {}
				for k, v in (r :: StyleRule):GetProperties() do rr[k] = Serializer.encode(v) end
				local rs = {}
				for k, v in rr do rs[k] = stable(v) end
				snap.rules[r.Name] = rs
				snap.ruleRaw[r.Name] = rr
			end
		end
	end
	return snap
end

local function isRepeat(id: string): boolean
	return string.find(id, "[", 1, true) ~= nil
end

local function isBinding(v: any): boolean
	return type(v) == "table" and (v["$token"] ~= nil or v["$state"] ~= nil)
end

-- Vergleicht den Snapshot nach dem Import mit dem aktuellen Zustand in Studio.
-- Gibt Patch-Ops (Format von ai/rui_core.patch) und Hinweise zurueck.
function Serializer.diff(doc: any, before: Snapshot, roots: { Instance }, sheets: { [string]: Instance }): ({ any }, { string })
	local ops, notes = {}, {}
	local docIds = Serializer.collectIds(doc)
	local used = {}
	for id in docIds do used[id] = true end
	local makeId = Serializer.newIdMaker(used)
	local ruleIds = {}
	for id, o in docIds do if type(o) == "table" and o.selector then ruleIds[id] = true end end
	local sheetIdByInst: { [Instance]: string } = {}
	for sid, s in sheets do sheetIdByInst[s] = sid end
	local sheetIdOf = function(s: StyleSheet): string? return sheetIdByInst[s] end

	local seen: { [string]: boolean } = {}
	local function walk(inst: Instance, parentId: string?)
		if STYLE_CLASSES[inst.ClassName] then return end
		local id = inst:GetAttribute("rui_id")
		if type(id) ~= "string" or seen[id] or before.nodes[id] == nil then
			-- neu (oder Duplikat mit kopierter rui_id)
			if parentId and not isRepeat(parentId) and docIds[parentId] then
				local nd = Serializer.node(inst, makeId, sheetIdOf, notes)
				if nd then
					table.insert(ops, { op = "add", parent = parentId, node = nd })
					table.insert(notes, string.format("new: %s (%s) under %s", inst.Name, inst.ClassName, parentId))
				end
			elseif parentId then
				table.insert(notes, string.format("new node under %s skipped (repeat or unknown): %s", parentId, inst.Name))
			end
			return
		end
		seen[id] = true
		local b = before.nodes[id]
		local now = Serializer.properties(inst, false)
		local repeatCopy = isRepeat(id)
		if repeatCopy then
			local changed = inst.Name ~= b.name
			for k, v in now do if stable(v) ~= b.props[k] then changed = true break end end
			if changed then
				table.insert(notes, string.format("%s is repeated. Edit its template instead. Change skipped.", id))
			end
		else
			local docNode = docIds[id]
			if b.parent ~= parentId then
				table.insert(notes, string.format("%s moved. Reparent it in the document. Change skipped.", id))
			end
			if inst.Name ~= b.name then
				table.insert(ops, { op = "attr", id = id, key = "name", value = inst.Name })
			end
			local keys = {}
			for k in now do table.insert(keys, k) end
			table.sort(keys)
			for _, k in keys do
				local v = now[k]
				if stable(v) ~= b.props[k] then
					table.insert(ops, { op = "set", id = id, property = k, value = v })
					local old = docNode and docNode.properties and docNode.properties[k]
					if isBinding(old) then
						table.insert(notes, string.format("%s.%s: binding %s replaced with fixed value", id, k, stable(old)))
					end
				end
			end
		end
		for _, c in inst:GetChildren() do walk(c, id) end
	end
	for _, r in roots do walk(r, nil) end

	-- geloeschte Knoten (nur oberste, Kinder fallen mit)
	for _, id in before.order do
		local b = before.nodes[id]
		if not seen[id] and not isRepeat(id) and (b.parent == nil or seen[b.parent]) and docIds[id] then
			table.insert(ops, { op = "remove", id = id })
			table.insert(notes, "deleted: " .. id)
		elseif not seen[id] and isRepeat(id) and b.parent and seen[b.parent] then
			table.insert(notes, id .. " deleted: repeat skipped")
		end
	end

	-- Tokens und Regeln
	for sid, sheet in sheets do
		local beforeT = before.tokens[sid] or {}
		local now = Serializer.tokens(sheet)
		local keys = {}
		for k in now do table.insert(keys, k) end
		table.sort(keys)
		for _, k in keys do
			if stable(now[k]) ~= beforeT[k] then
				table.insert(ops, { op = "set", id = sid, field = "tokens", property = k, value = now[k] })
			end
		end
		for k in beforeT do
			if now[k] == nil then table.insert(ops, { op = "unset", id = sid, field = "tokens", property = k }) end
		end
		for _, r in sheet:GetDescendants() do
			if r:IsA("StyleRule") and before.rules[r.Name] then
				local bR = before.rules[r.Name]
				local nowR = {}
				for k, v in (r :: StyleRule):GetProperties() do nowR[k] = Serializer.encode(v) end
				local rk = {}
				for k in nowR do table.insert(rk, k) end
				table.sort(rk)
				for _, k in rk do
					if stable(nowR[k]) ~= bR[k] then
						table.insert(ops, { op = "set", id = r.Name, property = k, value = nowR[k] })
					end
				end
				for k in bR do
					if nowR[k] == nil then table.insert(ops, { op = "unset", id = r.Name, property = k }) end
				end
			end
		end
	end
	return ops, notes
end

return Serializer
