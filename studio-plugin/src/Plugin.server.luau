--!strict
-- SwissUI-Studio – Studio-Plugin
-- Holt Roblox UI Documents von der lokalen Web-App, baut sie als native Instances
-- (ScreenGuis in StarterGui, StyleSheets in ReplicatedStorage), haelt sie live aktuell,
-- folgt auf Wunsch der KI, die gerade arbeitet, und schreibt Aenderungen aus Studio
-- als Patch zurueck ins Dokument.
local ChangeHistoryService = game:GetService("ChangeHistoryService")
local ReplicatedStorage = game:GetService("ReplicatedStorage")
local RunService = game:GetService("RunService")
local Selection = game:GetService("Selection")
local StarterGui = game:GetService("StarterGui")

if not RunService:IsEdit() then return end -- nur im Bearbeiten-Modus, nicht in Play-DataModels

local plugin: Plugin = plugin
local Importer = require(script.Importer)
local Delta = require(script.Delta)
local LocalImages = require(script.LocalImages)
local Serializer = require(script.Serializer)
local Http = require(script.Http)

local VERSION = require(script.Version)
local MARK = "rui_doc" -- Attribut an allem, was das Plugin angelegt hat (Wert: Dokument-ID)

-- ---------------------------------------------------------------- Zustand

type DocEntry = { id: string, label: string, root: string, own: boolean, name: string, mtime: number }
type LiveEntry = { thread: string, doc: string?, focus: string?, note: string?, status: string, updatedAt: string }

local settingsKey = "swissui-standalone"
local saved = plugin:GetSetting(settingsKey) or {}
local S = {
	url = saved.url or "http://127.0.0.1:5178",
	liveSync = saved.liveSync == true,
	follow = saved.follow == true,
	connected = false,
	docs = {} :: { DocEntry },
	live = {} :: { LiveEntry },
	selected = saved.selected :: string?,
	imported = nil :: { id: string, mtime: number, doc: any, snapshot: any, structure: any, revision:string? }?,
	lastUpdate = nil :: any,
	busy = false,
	lastFocus = nil :: string?,
}
Http.base = S.url

local function save()
	plugin:SetSetting(settingsKey, { url = S.url, liveSync = S.liveSync, follow = S.follow, selected = S.selected })
end

-- Darf eine KI diese Place ueber rui_studio veraendern? Ungespeicherte Places (PlaceId 0) immer,
-- veroeffentlichte nur, wenn die Person es hier im Fenster erlaubt (pro Place gespeichert).
local function allowKey(): string return "swissui-standalone-allow-" .. tostring(game.PlaceId) end
local function aiAllowed(): boolean
	return game.PlaceId == 0 or plugin:GetSetting(allowKey()) == true
end

-- ---------------------------------------------------------------- UI

local toolbar = plugin:CreateToolbar("SwissUI-Studio")
local button = toolbar:CreateButton("RUI", "Import Roblox UI documents, sync changes and write edits back", "rbxasset://textures/ui/GuiImagePlaceholder.png", "UI Studio")
button.ClickableWhenViewportHidden = true

local widget = plugin:CreateDockWidgetPluginGui("AIRobloxUIStudio", DockWidgetPluginGuiInfo.new(
	Enum.InitialDockState.Right, false, false, 340, 560, 280, 380))
widget.Title = "SwissUI-Studio"
widget.Name = "AIRobloxUIStudio"
button:SetActive(widget.Enabled)
button.Click:Connect(function() widget.Enabled = not widget.Enabled end)
widget:GetPropertyChangedSignal("Enabled"):Connect(function() button:SetActive(widget.Enabled) end)

local function color(c: Enum.StudioStyleGuideColor, m: Enum.StudioStyleGuideModifier?): Color3
	return settings().Studio.Theme:GetColor(c, m)
end
local C = Enum.StudioStyleGuideColor

local themed: { () -> () } = {}
local function onTheme(f: () -> ()) table.insert(themed, f); f() end
settings().Studio.ThemeChanged:Connect(function() for _, f in themed do f() end end)

local function new(className: string, props: { [string]: any }, children: { Instance }?): any
	local i = Instance.new(className)
	for k, v in props do (i :: any)[k] = v end
	for _, c in children or {} do c.Parent = i end
	return i
end

local root = new("Frame", { Size = UDim2.fromScale(1, 1), BorderSizePixel = 0, Parent = widget }, {
	new("UIPadding", { PaddingTop = UDim.new(0, 8), PaddingBottom = UDim.new(0, 8), PaddingLeft = UDim.new(0, 8), PaddingRight = UDim.new(0, 8) }),
	new("UIListLayout", { SortOrder = Enum.SortOrder.LayoutOrder, Padding = UDim.new(0, 6) }),
})
onTheme(function() root.BackgroundColor3 = color(C.MainBackground) end)

local order = 0
local function row(h: number): Frame
	order += 1
	return new("Frame", { Size = UDim2.new(1, 0, 0, h), BackgroundTransparency = 1, LayoutOrder = order, Parent = root })
end

local function label(parent: Instance, text: string, props: { [string]: any }?): TextLabel
	local l = new("TextLabel", { Text = text, BackgroundTransparency = 1, Font = Enum.Font.SourceSans, TextSize = 15,
		TextXAlignment = Enum.TextXAlignment.Left, Size = UDim2.fromScale(1, 1), TextTruncate = Enum.TextTruncate.AtEnd, Parent = parent })
	for k, v in props or {} do (l :: any)[k] = v end
	onTheme(function() l.TextColor3 = color(C.MainText) end)
	return l
end

local function btn(parent: Instance, text: string, size: UDim2, pos: UDim2?): TextButton
	local b = new("TextButton", { Text = text, Size = size, Position = pos or UDim2.new(), Font = Enum.Font.SourceSansSemibold,
		TextSize = 15, AutoButtonColor = true, BorderSizePixel = 0, Parent = parent }, { new("UICorner", { CornerRadius = UDim.new(0, 4) }) })
	onTheme(function()
		b.BackgroundColor3 = color(C.Button)
		b.TextColor3 = color(C.ButtonText)
	end)
	return b
end

-- Kopf
local head = row(22)
label(head, "SwissUI-Studio", { Font = Enum.Font.SourceSansBold, TextSize = 17, Size = UDim2.new(0.55, 0, 1, 0) })
local status = label(head, "…", { Size = UDim2.new(0.45, 0, 1, 0), Position = UDim2.fromScale(0.55, 0), TextXAlignment = Enum.TextXAlignment.Right })

-- Server-Adresse
local urlRow = row(24)
local urlBox: TextBox = new("TextBox", { Text = S.url, PlaceholderText = "http://127.0.0.1:5178", Size = UDim2.fromScale(1, 1),
	Font = Enum.Font.Code, TextSize = 14, ClearTextOnFocus = false, TextXAlignment = Enum.TextXAlignment.Left, BorderSizePixel = 0, Parent = urlRow },
	{ new("UIPadding", { PaddingLeft = UDim.new(0, 6) }), new("UICorner", { CornerRadius = UDim.new(0, 4) }) })
onTheme(function()
	urlBox.BackgroundColor3 = color(C.InputFieldBackground)
	urlBox.TextColor3 = color(C.MainText)
	urlBox.PlaceholderColor3 = color(C.DimmedText)
end)

-- Dokumentliste
label(row(18), "Documents", { Font = Enum.Font.SourceSansBold })
order += 1
local list: ScrollingFrame = new("ScrollingFrame", { Size = UDim2.new(1, 0, 0, 190), CanvasSize = UDim2.new(), AutomaticCanvasSize = Enum.AutomaticSize.Y,
	ScrollBarThickness = 6, BorderSizePixel = 0, LayoutOrder = order, Parent = root },
	{ new("UIListLayout", { SortOrder = Enum.SortOrder.LayoutOrder, Padding = UDim.new(0, 2) }) })
onTheme(function() list.BackgroundColor3 = color(C.ViewPortBackground) end)

-- Schalter
local toggles = row(26)
local liveBtn = btn(toggles, "", UDim2.new(0.5, -3, 1, 0))
local followBtn = btn(toggles, "", UDim2.new(0.5, -3, 1, 0), UDim2.new(0.5, 3, 0, 0))

-- KI-Steuerung (MCP-Werkzeug rui_studio): Import/Entfernen nur in freigegebenen Places
local allowRow = row(26)
local allowBtn = btn(allowRow, "", UDim2.fromScale(1, 1))

-- Aktionen
local actions1 = row(28)
local importBtn = btn(actions1, "Import", UDim2.new(0.5, -3, 1, 0))
local removeBtn = btn(actions1, "Remove", UDim2.new(0.5, -3, 1, 0), UDim2.new(0.5, 3, 0, 0))
local pushBtn = btn(row(28), "Write changes to document", UDim2.fromScale(1, 1))
local newBtn = btn(row(28), "Save selection as new document", UDim2.fromScale(1, 1))

-- Protokoll
label(row(18), "Log", { Font = Enum.Font.SourceSansBold })
order += 1
local logFrame: ScrollingFrame = new("ScrollingFrame", { Size = UDim2.new(1, 0, 0, 150), CanvasSize = UDim2.new(), AutomaticCanvasSize = Enum.AutomaticSize.Y,
	ScrollBarThickness = 6, BorderSizePixel = 0, LayoutOrder = order, Parent = root },
	{ new("UIPadding", { PaddingLeft = UDim.new(0, 4), PaddingRight = UDim.new(0, 4) }) })
onTheme(function() logFrame.BackgroundColor3 = color(C.ViewPortBackground) end)
local logText = label(logFrame, "", { TextWrapped = true, TextYAlignment = Enum.TextYAlignment.Top, Size = UDim2.new(1, 0, 0, 0),
	AutomaticSize = Enum.AutomaticSize.Y, Font = Enum.Font.Code, TextSize = 13, TextTruncate = Enum.TextTruncate.None, RichText = false })

local lines: { string } = {}
local function log(msg: string)
	print("[RUI]", msg)
	table.insert(lines, 1, os.date("%H:%M:%S") .. "  " .. msg)
	while #lines > 60 do table.remove(lines) end
	logText.Text = table.concat(lines, "\n")
end

-- ---------------------------------------------------------------- Hilfen

local function docEntry(id: string?): DocEntry?
	for _, d in S.docs do if d.id == id then return d end end
	return nil
end

local function marked(parent: Instance, id: string): { Instance }
	local out = {}
	for _, c in parent:GetChildren() do
		if c:GetAttribute(MARK) == id then table.insert(out, c) end
	end
	return out
end

local function rootsOf(id: string): { Instance }
	return marked(StarterGui, id)
end

-- StyleSheets des Dokuments: sheetId -> Instance (im Styles-Ordner nach Name)
local function sheetsOf(doc: any, id: string): { [string]: Instance }
	local out = {}
	local folder = marked(ReplicatedStorage, id)[1]
	if not folder then return out end
	for _, s in doc.stylesheets or {} do
		local inst = folder:FindFirstChild(s.name or s.id)
		if inst and inst:IsA("StyleSheet") then out[s.id] = inst end
	end
	return out
end

local function ruleIds(doc: any): { [string]: boolean }
	local out = {}
	local function walk(rules: any)
		for _, r in rules or {} do
			if r.id then out[r.id] = true end
			walk(r.rules)
		end
	end
	for _, s in doc.stylesheets or {} do walk(s.rules) end
	return out
end

local function findByRuiId(id: string, roots: { Instance }): Instance?
	for _, r in roots do
		if r:GetAttribute("rui_id") == id then return r end
		for _, d in r:GetDescendants() do
			if d:GetAttribute("rui_id") == id then return d end
		end
	end
	return nil
end

local function removeImport(id: string)
	for _, inst in marked(StarterGui, id) do inst:Destroy() end
	for _, inst in marked(ReplicatedStorage, id) do inst:Destroy() end
end

local function recorded(name: string, f: () -> ()): (boolean, string?)
	local rec = ChangeHistoryService:TryBeginRecording(name)
	if not rec then return false, "Studio cannot record changes right now" end
	local ok, err = pcall(f)
	if rec then
		ChangeHistoryService:FinishRecording(rec, if ok then Enum.FinishRecordingOperation.Commit else Enum.FinishRecordingOperation.Cancel)
	end
	return ok, if ok then nil else tostring(err)
end

-- ---------------------------------------------------------------- Import

local refreshList: () -> ()

local function capture(id: string, doc: any, mtime: number): any
	local roots = rootsOf(id)
	return {
		id = id, doc = doc, mtime = mtime,
		snapshot = Serializer.snapshot(roots, sheetsOf(doc, id), ruleIds(doc)),
		structure = Delta.capture(roots, marked(ReplicatedStorage, id), Serializer),
	}
end

local function clean(imp: any): boolean
	local now = capture(imp.id, imp.doc, imp.mtime)
	return Delta.same(now.structure, imp.structure) and Delta.same(now.snapshot, imp.snapshot)
end

local UNSAVED = "Local Studio edits protected. Save, write back or undo them first."

local function blocked(message: string): any
	if not S.lastUpdate or S.lastUpdate.reason ~= message then log(message) end
	S.lastUpdate = { mode = "blocked", changed = 0, reason = message }
	return { update = S.lastUpdate }
end

local function importCore(id: string, reason: string?, pushed: boolean?, expectedRevision: string?): (string, any)
	local entry = docEntry(id)
	local mtime = if entry then entry.mtime else 0
	local ok, response = Http.get("/api/doc", { id = id, versioned = "1" })
	if not ok then error("Load failed: " .. tostring(response), 0) end
	if expectedRevision and response.revision ~= expectedRevision then
		error("Page changed during transfer. Check it again in Canvas.", 0)
	end
	local doc = response.document or response
	local manifest = (doc.extensions or {})["swissui.localPreview"]
	if manifest and (game.PlaceId ~= 0 or not Delta.isSnapshot(id) or not expectedRevision) then
		error("Local images require a validated test preview.",0)
	end
	if RunService:IsRunning() then error("Studio is in Play mode", 0) end
	local imp = S.imported
	local same = imp ~= nil and imp.id == id
	if not same and (#rootsOf(id) > 0 or #marked(ReplicatedStorage,id) > 0) then
		error("Existing import has no baseline. Inspect and save it in Studio first.", 0)
	end
	if imp and not pushed and not clean(imp) then error(UNSAVED, 0) end
	local name = (doc.meta and doc.meta.name) or (entry and entry.name) or "Document"
	local plan, fallback = nil :: {any}?, nil :: string?
	if imp and same and not pushed then
		plan, fallback = Delta.plan(imp.doc, doc, rootsOf(id), Importer.decodeDelta)
	elseif pushed then
		fallback = "Verified local edits"
	elseif imp then
		fallback = "Document changed"
	end
	local importLog: { string } = {}
	local update: any = { changed=0 }
	local nextImport: any = nil
	if plan then
		local changes = plan
		update.mode = if #changes > 0 then "delta" else "unchanged"
		update.changed = #changes
		if #changes > 0 then
			local success, err = recorded("RUI: " .. name, function()
				Delta.apply(changes, function() nextImport = capture(id, doc, mtime) end)
			end)
			if not success then error(tostring(err), 0) end
		else
			nextImport = capture(id, doc, mtime)
		end
	else
		-- Erst vollständig ausserhalb der Place bauen. Kein Löschen vor einem fehlgeschlagenen Import.
		local pixels = if manifest then LocalImages.load(manifest, Http) else nil
		if RunService:IsRunning() or (manifest and game.PlaceId ~= 0) then error("Studio mode changed",0) end
		if manifest and imp and not clean(imp) then error(UNSAVED,0) end
		local stagedGui, stagedStyles, notes = Delta.stage(doc, id, Importer, imp ~= nil, pixels)
		importLog = notes
		update.mode = if imp then "rebuild" else "initial"
		update.reason = fallback
		local old: { [Instance]: Instance } = {}
		if imp then
			for _, inst in rootsOf(imp.id) do old[inst] = StarterGui end
			for _, inst in marked(ReplicatedStorage, imp.id) do old[inst] = ReplicatedStorage end
		end
		if pushed then
			local actual = Delta.capture(rootsOf(id), marked(ReplicatedStorage, id), Serializer, true)
			local expected = Delta.capture(stagedGui:GetChildren(), stagedStyles:GetChildren(), Serializer, true)
			if not Delta.same(actual, expected) then
				stagedGui:Destroy()
				stagedStyles:Destroy()
				error("Document saved. Additional local edits preserved. Import left in place.", 0)
			end
		end
		local keep = Selection:Get()
		local selectedIds: { [Instance]: string } = {}
		for _, selected in keep do
			local rid = selected:GetAttribute("rui_id")
			if type(rid) == "string" then
				for inst in old do
					if selected == inst or selected:IsDescendantOf(inst) then selectedIds[selected] = rid end
				end
			end
		end
		local added: { Instance } = {}
		local success, err = recorded("RUI: " .. name, function()
			local attached, issue = pcall(function()
				for inst in old do inst.Parent = nil end
				for _, folder in {stagedStyles, stagedGui} do
					for _, inst in folder:GetChildren() do
						table.insert(added, inst)
						inst.Parent = if folder == stagedGui then StarterGui else ReplicatedStorage
					end
				end
				nextImport = capture(id, doc, mtime)
			end)
			if not attached then
				for _, inst in added do inst.Parent = nil end
				for inst, parent in old do inst.Parent = parent end
				error(tostring(issue))
			end
		end)
		stagedGui:Destroy()
		stagedStyles:Destroy()
		if not success then error(tostring(err), 0) end
		if next(selectedIds) then
			local sel = {}
			for _, prior in keep do
				local rid = selectedIds[prior]
				local target = if rid then findByRuiId(rid, rootsOf(id)) else prior
				if target and target:IsDescendantOf(game) then table.insert(sel, target) end
			end
			pcall(function() Selection:Set(sel) end)
		end
	end
	nextImport.revision = response.revision
	S.imported = nextImport
	S.lastUpdate = update
	S.selected = id
	local guis = {}
	for _, r in rootsOf(id) do table.insert(guis, r:GetFullName()) end
	local what = if update.mode == "delta" then tostring(update.changed) .. " properties updated"
		elseif update.mode == "unchanged" then "unchanged"
		elseif update.mode == "rebuild" then "rebuilt · " .. tostring(fallback)
		else reason or "imported"
	local message = name .. " · " .. what
	log(message)
	for _, l in importLog do log("  " .. l) end
	refreshList()
	return message, {screens=guis, log=importLog, update=update}
end

local function importDoc(id: string, reason: string?, expectedRevision: string?): (boolean, string, any)
	if S.busy then return false, "Plugin busy", nil end
	S.busy = true
	local ok, msg, info = pcall(importCore, id, reason, false, expectedRevision)
	S.busy = false
	if not ok then return false, tostring(msg), blocked(tostring(msg)) end
	return true, msg, info
end

-- ---------------------------------------------------------------- Zurueckschreiben

local function pushCore(): any
	local imp = S.imported
	if not imp then
		log("Import a document first.")
		return { ok = false, error = "No document imported" }
	end
	if Delta.isSnapshot(imp.id) then
		error("This page copy is read-only. Open the original page in Canvas.", 0)
	end
	local read, latest = Http.get("/api/doc", {id=imp.id})
	if not read or not Delta.same(imp.doc, latest) then
		error("Source unavailable or changed. Save Studio edits separately.", 0)
	end
	local roots = rootsOf(imp.id)
	if #roots == 0 then
		log("Imported UI is no longer in StarterGui.")
		return { ok = false, error = "Imported UI is no longer in StarterGui" }
	end
	local ops, notes = Serializer.diff(imp.doc, imp.snapshot, roots, sheetsOf(imp.doc, imp.id))
	for _, n in notes do log("  " .. n) end
	if #ops == 0 then
		log("No changes since import.")
		return { ok = true, ops = {}, notes = notes, message = "No changes" }
	end
	local ok, res = Http.post("/api/studio/patch", { id = imp.id }, { ops = ops })
	if not ok then
		log("Write-back failed: " .. tostring(res))
		return { ok = false, error = tostring(res), ops = ops, notes = notes }
	end
	if res.ok == false then
		local issue = res.error or "Validation failed"
		log("Not saved: " .. tostring(issue))
		return { ok = false, error = issue, ops = ops, notes = notes }
	end
	log(string.format("Wrote %d change(s) to the document (%s)", #ops, tostring(res.path)))
	for _, e in res.errors or {} do log("  Error: " .. (if type(e) == "table" then (e.message or e.rule or "?") else tostring(e))) end
	for _, w in res.warnings or {} do log("  Warning: " .. (if type(w) == "table" then (w.message or w.rule or "?") else tostring(w))) end
	-- Nach dem HTTP-Aufruf kann es weitere lokale Änderungen geben.
	local synced, message = pcall(importCore, imp.id, "rebuilt", true)
	if not synced then
		table.insert(notes, tostring(message))
		blocked(tostring(message))
	end
	return { ok = true, ops = ops, notes = notes, path = res.path, errors = res.errors, warnings = res.warnings, update = S.lastUpdate }
end

local function pushChanges(): any
	if S.busy then return { ok=false, error="Plugin busy" } end
	S.busy = true
	local ok, result = pcall(pushCore)
	S.busy = false
	if not ok then
		log(tostring(result))
		return { ok=false, error=tostring(result) }
	end
	return result
end

local function saveSelectionAsNew()
	local sel = Selection:Get()
	local picked = {}
	for _, s in sel do
		if s:IsA("LayerCollector") or s:IsA("GuiObject") then table.insert(picked, s) end
	end
	if #picked == 0 then
		log("Select a ScreenGui or GuiObject in Explorer.")
		return
	end
	local notes = {}
	local name = picked[1].Name
	local doc = Serializer.document(picked, name, notes)
	for _, n in notes do log("  " .. n) end
	local ok, res = Http.post("/api/studio/new", nil, { name = name, document = doc })
	if not ok then
		log("Save failed: " .. tostring(res))
		return
	end
	if res.ok == false and res.error then
		log("Not saved: " .. tostring(res.error))
		return
	end
	log(string.format("Saved as %s (%d errors, %d warnings)", tostring(res.path), #(res.errors or {}), #(res.warnings or {})))
	for _, e in res.errors or {} do log("  Error: " .. (if type(e) == "table" then (e.message or e.rule or "?") else tostring(e))) end
end

-- ---------------------------------------------------------------- Liste

local function liveFor(id: string): LiveEntry?
	for _, l in S.live do
		if l.doc == id and l.status == "working" then return l end
	end
	return nil
end

refreshList = function()
	for _, c in list:GetChildren() do if c:IsA("GuiButton") then c:Destroy() end end
	for i, d in S.docs do
		local isSel = d.id == S.selected
		local isImp = S.imported ~= nil and S.imported.id == d.id
		local l = liveFor(d.id)
		local text = (if isImp then "● " else "   ") .. d.label .. (if l then "   ✦ " .. l.thread else "")
		local b: TextButton = new("TextButton", { Text = text, Size = UDim2.new(1, -8, 0, 22), LayoutOrder = i, BorderSizePixel = 0,
			Font = Enum.Font.SourceSans, TextSize = 14, TextXAlignment = Enum.TextXAlignment.Left, TextTruncate = Enum.TextTruncate.AtEnd,
			AutoButtonColor = true, Parent = list }, { new("UIPadding", { PaddingLeft = UDim.new(0, 6) }) })
		b.BackgroundColor3 = if isSel then color(C.Item, Enum.StudioStyleGuideModifier.Selected) else color(C.Item)
		b.TextColor3 = if isSel then color(C.MainText, Enum.StudioStyleGuideModifier.Selected) else color(C.MainText)
		b.Activated:Connect(function()
			S.selected = d.id
			save()
			refreshList()
		end)
	end
	liveBtn.Text = (if S.liveSync then "☑ " else "☐ ") .. "Live-Sync"
	followBtn.Text = (if S.follow then "☑ " else "☐ ") .. "Follow AI"
	allowBtn.Text = (if aiAllowed() then "☑ " else "☐ ") .. "Allow AI edits in this place" .. (if game.PlaceId == 0 then " (unsaved)" else "")
	status.Text = if S.connected then "connected" else "disconnected"
	status.TextColor3 = if S.connected then Color3.fromRGB(34, 197, 94) else Color3.fromRGB(239, 68, 68)
end

-- ---------------------------------------------------------------- Ereignisse

importBtn.Activated:Connect(function()
	if not S.selected then
		log("Select a document.")
		return
	end
	importDoc(S.selected :: string)
end)

removeBtn.Activated:Connect(function()
	if S.busy or RunService:IsRunning() then return end
	local id = (S.imported and S.imported.id) or S.selected
	if not id then return end
	local ok, issue = recorded("RUI: remove", function() removeImport(id :: string) end)
	if not ok then log(tostring(issue)); return end
	S.imported = nil
	S.lastUpdate = nil
	log("Removed imported UI.")
	refreshList()
end)

pushBtn.Activated:Connect(function() pushChanges() end)
newBtn.Activated:Connect(saveSelectionAsNew)

liveBtn.Activated:Connect(function()
	S.liveSync = not S.liveSync
	save()
	refreshList()
end)
followBtn.Activated:Connect(function()
	S.follow = not S.follow
	save()
	refreshList()
end)

allowBtn.Activated:Connect(function()
	if game.PlaceId == 0 then return end
	plugin:SetSetting(allowKey(), not aiAllowed())
	log(if aiAllowed() then "AI edits enabled for this place." else "AI edits disabled for this place.")
	refreshList()
end)

urlBox.FocusLost:Connect(function()
	local u = string.gsub(urlBox.Text, "/+$", "")
	S.url = u
	Http.base = u
	urlBox.Text = u
	save()
	S.connected = false
	refreshList()
end)

-- ---------------------------------------------------------------- KI-Befehle (rui_studio)

local function statusInfo(): any
	local imp = S.imported
	return {
		version = VERSION,
		capabilities = { incrementalImport = true, localEditProtection = true, pageSnapshots = true, versionedImport = true, localImages = true, studioFx = true, modelRig = true, modelPbr = true, stateDeltas = true },
		session = Http.session,
		lastUpdate = S.lastUpdate,
		placeId = game.PlaceId,
		placeName = game.Name,
		aiAllowed = aiAllowed(),
		playing = RunService:IsRunning(),
		imported = if imp then { id = imp.id, name = imp.doc.meta and imp.doc.meta.name, screens = #rootsOf(imp.id),
			lastUpdate = S.lastUpdate, revision = imp.revision, readOnly = Delta.isSnapshot(imp.id) } else nil,
		liveSync = S.liveSync,
		follow = S.follow,
		window = widget.Enabled,
	}
end

local MODIFIES = { import = true, remove = true }

local function runCommand(cmd: any): any
	local action = cmd.action
	if cmd.session and cmd.session ~= Http.session then return {ok=false,error="Wrong Studio session."} end
	if cmd.testPlaceOnly and game.PlaceId ~= 0 then return {ok=false,error="Open an empty test place."} end
	if MODIFIES[action] and not aiAllowed() then
		return { ok = false, error = string.format("AI edits are off for '%s' (PlaceId %d). Ask the operator to enable 'Allow AI edits in this place' or open an unsaved test place.", game.Name, game.PlaceId) }
	end
	if MODIFIES[action] and RunService:IsRunning() then
		return { ok = false, error = "Studio is in Play mode" }
	end
	if action == "import" then
		local ok, msg, info = importDoc(cmd.doc, "imported (AI)", cmd.expectedRevision)
		return { ok = ok, message = msg, error = if not ok then msg else nil, screens = info and info.screens,
			log = info and info.log, update = info and info.update }
	elseif action == "push" then
		return pushChanges()
	elseif action == "remove" then
		if S.busy then return {ok=false, error="Plugin busy"} end
		if S.imported and not clean(S.imported) then return {ok=false, error=UNSAVED} end
		local id = S.imported and S.imported.id
		if not id then return { ok = true, message = "Nothing imported" } end
		local ok, issue = recorded("RUI: remove", function() removeImport(id :: string) end)
		if not ok then return {ok=false, error=issue} end
		S.imported = nil
		S.lastUpdate = nil
		refreshList()
		return { ok = true, message = "removed" }
	elseif action == "measure" then
		local imp = S.imported
		if not imp then return { ok = false, error = "No document imported" } end
		if cmd.expectedRevision and cmd.expectedRevision ~= imp.revision then
			return {ok=false,error="Different Studio version. Send the current page."}
		end
		local out, screenIds = {}, {}
		for _, r in rootsOf(imp.id) do
			table.insert(screenIds, r:GetAttribute("rui_id"))
			for _, e in Importer.measure(r) do table.insert(out, e) end
		end
		local cam = workspace.CurrentCamera
		return { ok = true, targetId = imp.id, revision = imp.revision, playing = RunService:IsRunning(), screenIds = screenIds,
			viewport = cam and { math.floor(cam.ViewportSize.X), math.floor(cam.ViewportSize.Y) }, elements = out }
	elseif action == "select" then
		local imp = S.imported
		local inst = imp and findByRuiId(cmd.target, rootsOf(imp.id))
		if not inst then return { ok = false, error = "Object " .. tostring(cmd.target) .. " not found" } end
		Selection:Set({ inst })
		return { ok = true, selected = inst:GetFullName() }
	end
	return { ok = false, error = "Unknown action " .. tostring(action) }
end

local function pollCommands()
	local ok, res = Http.post("/api/studio/poll", nil, { status = statusInfo() })
	if not ok or type(res) ~= "table" then return end
	for _, cmd in res.commands or {} do
		log("AI command: " .. tostring(cmd.action) .. (if cmd.label then " " .. cmd.label else ""))
		local okR, result = pcall(runCommand, cmd)
		if not okR then result = { ok = false, error = tostring(result) } end
		if result.ok == false then log("  " .. tostring(result.error)) end
		Http.post("/api/studio/result", nil, { id = cmd.id, result = result })
	end
end

-- ---------------------------------------------------------------- Abfrage

local function poll()
	local ok, docs = Http.get("/api/docs")
	if not ok then
		if S.connected then log("Connection lost: " .. tostring(docs)) end
		S.connected = false
		refreshList()
		return false
	end
	if not S.connected then log("Connected to " .. S.url) end
	S.connected = true
	local changed = #docs ~= #S.docs
	if not changed then
		for i, d in docs do
			local o = S.docs[i]
			if o.id ~= d.id or o.mtime ~= d.mtime then changed = true break end
		end
	end
	S.docs = docs
	local okL, live = Http.get("/api/live")
	if okL then
		local before = Serializer.stable(S.live)
		S.live = live
		if Serializer.stable(live) ~= before then changed = true end
	end
	if changed then refreshList() end
	pollCommands()

	if RunService:IsRunning() then return true end -- waehrend Play nichts umbauen

	-- KI folgen: neuestes aktives Dokument importieren und Fokus auswaehlen
	if S.follow and okL and not (S.imported and Delta.isSnapshot(S.imported.id)) then
		for _, l in S.live do
			if l.status == "working" and l.doc and docEntry(l.doc) then
				if not S.imported or S.imported.id ~= l.doc then
					importDoc(l.doc :: string, "imported (AI: " .. l.thread .. ")")
				end
				if l.focus and l.focus ~= S.lastFocus and S.imported and S.imported.id == l.doc then
					S.lastFocus = l.focus
					local inst = findByRuiId(l.focus :: string, rootsOf(S.imported.id))
					if inst then Selection:Set({ inst }) end
				end
				if l.note and l.note ~= "" then status.Text = "AI: " .. l.note end
				break
			end
		end
	end

	-- Live-Sync: gleiche IDs inkrementell aktualisieren, bei Strukturwechsel geprüft neu aufbauen
	if S.liveSync and S.imported then
		local e = docEntry(S.imported.id)
		if e and e.mtime ~= S.imported.mtime then
			importDoc(S.imported.id, "updated")
		elseif not e and not Delta.isSnapshot(S.imported.id) and S.imported.mtime ~= -1 then
			-- Interne Seitenkopien werden gezielt per cmd.doc geladen und fehlen bewusst in /api/docs.
			log("Document unavailable. Import left in place.")
			S.imported.mtime = -1
		end
	end
	return true
end

local alive = true
plugin.Unloading:Connect(function() alive = false end)

refreshList()
log("Ready (" .. VERSION .. "). Start the app with start.cmd or ./start.sh")
task.spawn(function()
	while alive do
		-- nur abfragen, wenn das Fenster offen ist oder ein Import live gehalten wird
		-- (sonst fragt Studio in jeder geoeffneten Place nach der HTTP-Erlaubnis).
		-- Fuer KI-Befehle wird auch bei geschlossenem Fenster abgefragt, sobald die Place freigegeben ist.
		local active = widget.Enabled or (S.imported ~= nil and S.liveSync) or aiAllowed()
		local ok = true
		if active and not S.busy then ok = poll() end
		task.wait(if not active then 2 elseif ok then 1 else 5)
	end
end)
