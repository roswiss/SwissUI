--!strict
-- Roblox UI Document v1 -> native Instances (Prototyp, E2E-Test)
-- Baut StyleSheets (Tokens als Attribute, StyleRules, StyleDerive), StyleLink,
-- den Instance Tree inkl. repeat (mit mock-Daten) und StyleQuery.
-- Jede GuiBase2d bekommt das Attribut "rui_id" fuer den Geometrie-Diff.

local Importer = {}
-- Replaced by the plugin builder and the two instances exporters, never by document data.
local FX_SOURCE = "" -- @SWISSUI_FX@

type Ctx = {
	doc: any,
	assets: { [string]: any },
	localImages: { [string]: any }?,
	state: { [string]: any },
	themeTokens: { [string]: any },
	sheetsById: { [string]: StyleSheet },
	log: { string },
}

local function hexToColor3(hex: string): Color3
	return Color3.fromHex(hex)
end

local function warnf(ctx: Ctx, fmt: string, ...: any)
	table.insert(ctx.log, string.format(fmt, ...))
end

-- Liest "$state"-Pfade wie "coins" oder "item.price" aus Scope + Mock-Daten
local function readState(ctx: Ctx, scope: { [string]: any }, path: string): any
	local parts = string.split(path, ".")
	local cur: any = scope[parts[1]]
	if cur == nil then
		local var = ctx.doc.state and ctx.doc.state.variables and ctx.doc.state.variables[parts[1]]
		if var then
			cur = if var.mock ~= nil then var.mock else var.default
		end
	end
	for i = 2, #parts do
		if type(cur) ~= "table" then return nil end
		cur = cur[parts[i]]
	end
	return cur
end

-- Wert eines Tokens aus dem aktiven Theme (statische Aufloesung fuer Instance-Properties)
local function resolveTokenStatic(ctx: Ctx, name: string, depth: number?): any
	local d = depth or 0
	if d > 8 then return nil end
	local raw = ctx.themeTokens[name]
	if raw == nil then return nil end
	if type(raw) == "table" and raw["$token"] then
		return resolveTokenStatic(ctx, raw["$token"], d + 1)
	end
	return raw
end

local decode: (ctx: Ctx, v: any, mode: string, scope: { [string]: any }?) -> any

-- mode: "instance" (Tokens statisch aufloesen) | "style" (Tokens als "$Name")
decode = function(ctx, v, mode, scope)
	if type(v) ~= "table" then return v end
	if v["$token"] then
		if mode == "style" then return "$" .. v["$token"] end
		local raw = resolveTokenStatic(ctx, v["$token"])
		if raw == nil then
			warnf(ctx, "Token %s not found", v["$token"])
			return nil
		end
		return decode(ctx, raw, mode, scope)
	end
	if v["$state"] then
		local val = readState(ctx, scope or {}, v["$state"])
		if v.map then
			local original = val
			val = v.map.default
			for _, case in v.map.cases or {} do
				if case.when == original then val = case.value; break end
			end
		end
		if type(val) == "table" and (val["$type"] or val["$token"]) then
			val = decode(ctx, val, mode, scope)
		end
		if v.format and val ~= nil then
			return (string.gsub(v.format, "{value}", function() return tostring(val) end, 1))
		end
		return val
	end
	local t = v["$type"]
	local a = v.value
	if t == "UDim2" then return UDim2.new(a[1], a[2], a[3], a[4])
	elseif t == "UDim" then return UDim.new(a[1], a[2])
	elseif t == "Vector2" then return Vector2.new(a[1], a[2])
	elseif t == "Color3" then return hexToColor3(a)
	elseif t == "NumberRange" then return NumberRange.new(a[1], a[2])
	elseif t == "Enum" then return (Enum :: any)[v.enum][v.value]
	elseif t == "Font" then
		local w = v.weight and (Enum.FontWeight :: any)[v.weight] or Enum.FontWeight.Regular
		local s = v.style and (Enum.FontStyle :: any)[v.style] or Enum.FontStyle.Normal
		return Font.new(v.family, w, s)
	elseif t == "Content" then
		if v.uri then return v.uri end
		if v.asset then
			local asset = ctx.assets[v.asset]
			if asset and asset.source and asset.source.uri then return asset.source.uri end
			warnf(ctx, "Asset %s has no uploaded URI (local file only), left blank", v.asset)
			return ""
		end
		return ""
	elseif t == "LocalizedString" then
		return v.source
	elseif t == "NumberSequence" then
		local kps = {}
		for _, k in v.keypoints do table.insert(kps, NumberSequenceKeypoint.new(k.time, k.value, k.envelope or 0)) end
		return NumberSequence.new(kps)
	elseif t == "ColorSequence" then
		local kps = {}
		for _, k in v.keypoints do table.insert(kps, ColorSequenceKeypoint.new(k.time, hexToColor3(k.color))) end
		return ColorSequence.new(kps)
	elseif t == "TweenInfo" then
		return TweenInfo.new(v.time or 1,
			v.easingStyle and (Enum.EasingStyle :: any)[v.easingStyle] or Enum.EasingStyle.Quad,
			v.easingDirection and (Enum.EasingDirection :: any)[v.easingDirection] or Enum.EasingDirection.Out)
	end
	warnf(ctx, "Unknown type %s", tostring(t))
	return nil
end

-- Simple local state values have the same mapping as a full import. Assets and
-- themed values still need a complete import context.
function Importer.decodeDelta(value: any, doc: any?): any
	local ctx: Ctx = { doc = doc or {}, assets = {}, state = {}, themeTokens = {}, sheetsById = {}, log = {} }
	local result = decode(ctx, value, "instance", {})
	assert(result ~= nil and #ctx.log == 0, ctx.log[1] or "Cannot read property")
	return result
end

local function buildRule(ctx: Ctx, rd: any, parent: Instance, index: number)
	local rule = Instance.new("StyleRule")
	rule.Name = rd.id or ("Rule" .. index)
	rule.Selector = rd.selector
	if rd.priority then rule.Priority = rd.priority end
	local props = {}
	for k, v in rd.properties or {} do
		props[k] = decode(ctx, v, "style")
	end
	rule:SetProperties(props)
	for k, v in rd.transitions or {} do
		local ok, err = pcall(function() rule:SetPropertyTransition(k, decode(ctx, v, "style")) end)
		if not ok then warnf(ctx, "Transition %s on %s: %s", k, rd.id, tostring(err)) end
	end
	rule.Parent = parent
	for i, child in rd.rules or {} do
		buildRule(ctx, child, rule, i)
	end
	return rule
end

local function setProp(ctx: Ctx, inst: Instance, k: string, v: any)
	if v == nil then return end
	if k == "Text" and type(v) == "number" then v = tostring(v) end
	local ok, err = pcall(function() (inst :: any)[k] = v end)
	if not ok and type(v) == "string" then
		ok, err = pcall(function() (inst :: any)[k] = Content.fromUri(v) end)
	end
	if not ok then warnf(ctx, "%s.%s: %s", inst:GetFullName(), k, tostring(err)) end
end

local buildNode: (ctx: Ctx, nd: any, parent: Instance, scope: { [string]: any }, idSuffix: string) -> ()

buildNode = function(ctx, nd, parent, scope, idSuffix)
	if nd["repeat"] then
		local r = nd["repeat"]
		local list = readState(ctx, scope, r["$state"]) or {}
		for i, item in list do
			local sub = table.clone(scope)
			sub[r.as] = item
			local key = r.key and item[r.key] or tostring(i)
			local copy = table.clone(nd)
			copy["repeat"] = nil
			-- Reihenfolge der Daten = LayoutOrder (sonst ist die Sortierung gleicher Werte in Roblox nicht festgelegt)
			copy.properties = table.clone(nd.properties or {})
			if copy.properties.LayoutOrder == nil then copy.properties.LayoutOrder = i end
			buildNode(ctx, copy, parent, sub, idSuffix .. "[" .. tostring(key) .. "]")
		end
		return
	end
	local ok, inst = pcall(Instance.new, nd.className)
	if not ok then
		warnf(ctx, "Class %s cannot create: %s", nd.className, tostring(inst))
		return
	end
	inst.Name = nd.name or nd.className
	inst:SetAttribute("rui_id", nd.id .. idSuffix)
	-- The canvas paints a complete subtree before the next sibling. Global would
	-- put child icons behind an opaque button with a higher ZIndex.
	if nd.className == "ScreenGui" and not (nd.properties and nd.properties.ZIndexBehavior) then
		(inst :: ScreenGui).ZIndexBehavior = Enum.ZIndexBehavior.Sibling
	end
	for _, tag in nd.tags or {} do
		if type(tag) == "string" then
			inst:AddTag(tag)
		else
			-- Tag-Bindung: String oder Liste aus den (Mock-)Daten
			local v = decode(ctx, tag, "instance", scope)
			for _, t in (if type(v) == "table" then v else { v }) do
				if type(t) == "string" and t ~= "" then inst:AddTag(t) end
			end
		end
	end
	if nd.className == "StyleQuery" then
		local conds = {}
		for k, v in nd.conditions or {} do conds[k] = decode(ctx, v, "instance", scope) end
		;(inst :: any):SetConditions(conds)
	end
	for k, v in nd.properties or {} do
		local pixels = if k == "Image" and ctx.localImages and type(v) == "table" and v.asset then ctx.localImages[v.asset] else nil
		if pixels then
			(inst :: any).ImageContent = pixels
		else
			setProp(ctx, inst, k, decode(ctx, v, "instance", scope))
		end
	end
	if nd.styleLink then
		local link = Instance.new("StyleLink")
		link.StyleSheet = ctx.sheetsById[nd.styleLink]
		link.Parent = inst
	end
	for _, c in nd.children or {} do
		buildNode(ctx, c, inst, scope, idSuffix)
	end
    local canvas = ctx.doc.extensions and ctx.doc.extensions["swissui.canvas"]
    if inst:IsA("ScreenGui") and canvas and canvas.fx and next(canvas.fx) and FX_SOURCE ~= "" then
        local runner = Instance.new("LocalScript")
        runner.Name = "SwissUI_StudioFx"
        runner.Source = "local mount = (function()\n" .. FX_SOURCE .. "\nend)()\n"
            .. "local chunks={} for i=1,script:GetAttribute('ChunkCount') do local part=script:WaitForChild(tostring(i),15) if not part then warn('SwissUI FX: missing data') return end chunks[i]=part.Value end\n"
            .. "local stop=mount(script.Parent,game:GetService('HttpService'):JSONDecode(table.concat(chunks)))\n"
            .. "script.Destroying:Connect(stop)"
        local json = game:GetService("HttpService"):JSONEncode(canvas.fx)
        local i, start = 1, 1
        while start <= #json do
            local nextStart = math.min(start+80000,#json+1)
            -- Split only between UTF-8 codepoints, including non-ASCII chart labels.
            while nextStart <= #json and bit32.band(string.byte(json,nextStart),192)==128 do
                nextStart-=1
            end
            local data = Instance.new("StringValue")
            data.Name = tostring(i)
            data.Value = string.sub(json,start,nextStart-1)
            data.Parent = runner
            i+=1
            start=nextStart
        end
        runner:SetAttribute("ChunkCount",i-1)
        runner.Parent = inst
    end
	inst.Parent = parent
end

function Importer.import(doc: any, guiParent: Instance, styleParent: Instance, localImages: {[string]:any}?): { string }
	local ctx: Ctx = { doc = doc, assets = {}, localImages = localImages, state = {}, themeTokens = {}, sheetsById = {}, log = {} }
	for _, a in doc.assets or {} do ctx.assets[a.id] = a end

	-- Feature-Flags: Beta-Klassen nur, wenn deklariert
	local declared = {}
	for _, f in doc.features or {} do declared[f.id] = f.status end

	-- Token-Tabelle des aktiven Themes (fuer statische Aufloesung)
	local byId = {}
	for _, s in doc.stylesheets or {} do byId[s.id] = s end
	local function collect(sheetId: string)
		local s = byId[sheetId]
		if not s then return end
		for _, d in s.derives or {} do
			if d.stylesheet then collect(d.stylesheet) end
		end
		for k, v in s.tokens or {} do ctx.themeTokens[k] = v end
	end
	local activeTheme = doc.themes and doc.themes.default
	if activeTheme then collect(activeTheme) end

	-- 1. StyleSheets
	local folder = Instance.new("Folder")
	folder.Name = (doc.meta and doc.meta.name or "UI") .. "_Styles"
	for _, s in doc.stylesheets or {} do
		local sheet = Instance.new("StyleSheet")
		sheet.Name = s.name or s.id
		for k, v in s.tokens or {} do
			local val = decode(ctx, v, "style")
			local okA, errA = pcall(function() sheet:SetAttribute(k, val) end)
			if not okA then warnf(ctx, "Token %s.%s: %s", s.id, k, tostring(errA)) end
		end
		for i, rd in s.rules or {} do buildRule(ctx, rd, sheet, i) end
		sheet.Parent = folder
		ctx.sheetsById[s.id] = sheet
	end
	-- 2. Derives
	for _, s in doc.stylesheets or {} do
		for i, d in s.derives or {} do
			local target = if d.activeTheme then ctx.sheetsById[activeTheme] else ctx.sheetsById[d.stylesheet]
			local der = Instance.new("StyleDerive")
			der.Name = if d.activeTheme then "ActiveTheme" else ("Derive" .. i)
			der.StyleSheet = target
			der.Parent = ctx.sheetsById[s.id]
		end
	end
	folder.Parent = styleParent

	-- 3. Instance Tree
	-- Schema v2.0.2: mehrere ScreenGuis in screens[] statt einer Wurzel
	if doc.screens then
		for _, sg in doc.screens do buildNode(ctx, sg, guiParent, {}, "") end
	else
		buildNode(ctx, doc.root, guiParent, {}, "")
	end

	-- 3b. Erweiterung rui.coregui (Vollbild-Menue): LocalScript blendet CoreGui aus, solange die ScreenGui aktiv ist
	local cg = doc.extensions and doc.extensions["rui.coregui"]
	local rootGui = doc.root and guiParent:FindFirstChild(doc.root.name or doc.root.className)
	if cg and rootGui then
		local types = {}
		for _, t in cg.disableCoreGui or {} do
			if (Enum.CoreGuiType :: any)[t] then table.insert(types, "Enum.CoreGuiType." .. t) else warnf(ctx, "rui.coregui: unknown CoreGuiType %s", t) end
		end
		local ls = Instance.new("LocalScript")
		ls.Name = "RUI_CoreGui"
		ls.Source = table.concat({
			"-- Generated from extensions[\"rui.coregui\"]: hide the specified CoreGui elements while this screen is active.",
			"local StarterGui = game:GetService(\"StarterGui\")",
			"local GuiService = game:GetService(\"GuiService\")",
			"local gui = script.Parent",
			"local DISABLE = { " .. table.concat(types, ", ") .. " }",
			"local HIDE_TOUCH = " .. tostring(cg.touchControls == false),
			"local function apply(open: boolean)",
			"\tfor _, t in DISABLE do pcall(StarterGui.SetCoreGuiEnabled, StarterGui, t, not open) end",
			"\tif HIDE_TOUCH then GuiService.TouchControlsEnabled = not open end",
			"end",
			"gui:GetPropertyChangedSignal(\"Enabled\"):Connect(function() apply(gui.Enabled) end)",
			"apply(gui.Enabled)",
		}, "\n")
		ls.Parent = rootGui
	end

	-- 4. Selektor-Fehler einsammeln (jetzt eingehaengt)
	for _, r in folder:GetDescendants() do
		if r:IsA("StyleRule") and r.SelectorError ~= "" then
			warnf(ctx, "SelectorError %s (%s): %s", r.Name, r.Selector, r.SelectorError)
		end
	end
	for id, status in declared do
		table.insert(ctx.log, string.format("Beta feature declared: %s (%s)", id, status))
	end
	return ctx.log
end

-- Misst Geometrie und einige aufgeloeste Style-Werte aller Objekte mit rui_id
function Importer.measure(root: Instance): { any }
	local out = {}
	for _, d in root:GetDescendants() do
		local id = d:GetAttribute("rui_id")
		if id and d:IsA("GuiObject") then
			local e: any = {
				id = id, class = d.ClassName,
				x = d.AbsolutePosition.X, y = d.AbsolutePosition.Y,
				w = d.AbsoluteSize.X, h = d.AbsoluteSize.Y,
				visible = d:GetStyled("Visible"), zIndex = d:GetStyled("ZIndex"),
				bg = d:GetStyled("BackgroundColor3"):ToHex(), bgT = d:GetStyled("BackgroundTransparency"),
			}
			e.screen = root:GetAttribute("rui_id")
			e.effectiveVisible = e.visible
			local parent = d.Parent
			while parent do
				if parent:IsA("GuiObject") and not parent:GetStyled("Visible") then e.effectiveVisible = false end
				if parent:IsA("LayerCollector") and not parent:GetStyled("Enabled") then e.effectiveVisible = false end
				if parent == root then break end
				parent = parent.Parent
			end
			if d:IsA("TextLabel") or d:IsA("TextButton") or d:IsA("TextBox") then
				e.text = d.Text; e.textSize = d:GetStyled("TextSize"); e.textColor = d:GetStyled("TextColor3"):ToHex()
				e.tbW = d.TextBounds.X; e.tbH = d.TextBounds.Y; local ff = d:GetStyled("FontFace"); e.font = ff.Family; e.weight = ff.Weight.Name
				e.fits = d.TextFits
			end
			if d:IsA("ScrollingFrame") then e.canvasH = d.AbsoluteCanvasSize.Y end
			if d:IsA("ImageLabel") or d:IsA("ImageButton") then
				e.imageColor = d:GetStyled("ImageColor3"):ToHex()
				e.imageT = d:GetStyled("ImageTransparency")
			end
			local okC, cr = pcall(function()
				local c = d:FindFirstChildOfClass("UICorner")
				if c then return c:GetStyled("CornerRadius") end
				return d:GetStyled("CornerRadius", "::UICorner")
			end)
			if okC and cr then e.corner = tostring(cr) end
			table.insert(out, e)
		end
	end
	return out
end

return Importer
