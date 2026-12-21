--!strict
-- Plan completely before touching the live tree. Keep this module independent of Studio services.
local Delta = {}

function Delta.same(a: any, b: any): boolean
	if a == b then return true end
	if type(a) ~= "table" or type(b) ~= "table" then return false end
	for k, v in a do
		if not Delta.same(v, b[k]) then return false end
	end
	for k in b do
		if a[k] == nil then return false end
	end
	return true
end

function Delta.isSnapshot(id: string): boolean
	local path = string.lower((string.gsub(id, "\\", "/")))
	return string.match("/" .. path, "/%.rui%-studio/pages/[^/]+%.json$") ~= nil
end

-- Snapshot supplements Serializer.snapshot with identities, extra children, custom attributes,
-- tags and styles. A push is compared against a candidate tree without instance identity or rui_id.
function Delta.capture(roots: { Instance }, styles: { Instance }, serializer: any, candidate: boolean?): any
	local function encode(values: any): any
		local out = {}
		for k, v in values do
			local value = serializer.encode(v)
			out[k] = if value == nil then tostring(v) else value
		end
		return out
	end
	local function walk(inst: Instance): any
		local tags = inst:GetTags()
		table.sort(tags)
		local attrs = inst:GetAttributes()
		local item: any = {
			class = inst.ClassName, name = inst.Name, tags = tags, archivable = inst.Archivable,
			children = {},
		}
		if candidate then
			attrs.rui_id = nil
			item.properties = serializer.properties(inst, false)
		else
			item.ref = inst
			item.parent = inst.Parent
		end
		item.attributes = encode(attrs)
		if inst:IsA("StyleRule") then
			item.selector = inst.Selector
			item.priority = inst.Priority
			item.properties = encode(inst:GetProperties())
		elseif inst:IsA("StyleQuery") then
			item.conditions = encode((inst :: any):GetConditions())
		elseif inst:IsA("StyleLink") or inst:IsA("StyleDerive") then
			local sheet = (inst :: any).StyleSheet
			item.sheet = if candidate and sheet then sheet.Name else sheet
		elseif inst:IsA("LocalScript") then
			item.scriptSource = inst.Source
		end
		for _, child in inst:GetChildren() do table.insert(item.children, walk(child)) end
		return item
	end
	local result = {}
	for _, root in roots do table.insert(result, walk(root)) end
	for _, folder in styles do table.insert(result, walk(folder)) end
	return result
end

local safe: { [string]: boolean } = {
	Position=true, Size=true, AnchorPoint=true, Rotation=true, ZIndex=true, LayoutOrder=true,
	BackgroundColor3=true, BackgroundTransparency=true, BorderColor3=true, BorderSizePixel=true,
	Visible=true, Enabled=true, Interactable=true, ClipsDescendants=true, DisplayOrder=true,
	Text=true, TextSize=true, TextColor3=true, TextTransparency=true, TextWrapped=true,
	TextXAlignment=true, TextYAlignment=true, RichText=true, FontFace=true, LineHeight=true,
	TextStrokeColor3=true, TextStrokeTransparency=true, PlaceholderColor3=true, PlaceholderText=true,
	ImageColor3=true, ImageTransparency=true, GroupColor3=true, GroupTransparency=true,
	CornerRadius=true, Transparency=true, Color=true, Thickness=true, Scale=true, Offset=true,
	Padding=true, PaddingTop=true, PaddingBottom=true, PaddingLeft=true, PaddingRight=true,
	CellSize=true, CellPadding=true, CanvasSize=true, ScrollBarThickness=true,
}
local types: { [string]: boolean } = {
	UDim2=true, UDim=true, Vector2=true, Color3=true, Enum=true, Font=true,
	NumberSequence=true, ColorSequence=true,
}

function Delta.plan(old: any, doc: any, roots: { Instance }, decode: (any, any?) -> any): ({ any }?, string?)
	if not Delta.same(((old.extensions or {})["swissui.canvas"] or {}).fx,
		((doc.extensions or {})["swissui.canvas"] or {}).fx) then
		return nil, "Studio FX changed"
	end
	if not Delta.same((old.extensions or {})["swissui.localPreview"], (doc.extensions or {})["swissui.localPreview"]) then
		return nil, "Local images changed"
	end
	local stateChanged = not Delta.same(old.state, doc.state)
	for _, key in {"stylesheets","themes","features","assets","schemaVersion","target"} do
		if not Delta.same(old[key], doc[key]) then return nil, key .. " changed" end
	end
	if (old.meta or {}).name ~= (doc.meta or {}).name then return nil, "Document name changed" end
	if not Delta.same((old.extensions or {})["rui.coregui"], (doc.extensions or {})["rui.coregui"]) then
		return nil, "CoreGui settings changed"
	end
	local byId: { [string]: Instance } = {}
	local function add(inst: Instance)
		local id = inst:GetAttribute("rui_id")
		if type(id) ~= "string" then return end
		assert(not byId[id], "Duplicate rui_id " .. id)
		byId[id] = inst
	end
	for _, root in roots do
		add(root)
		for _, inst in root:GetDescendants() do add(inst) end
	end
	local plan: { any } = {}
	local function visit(left: any, right: any, parent: Instance?): string?
		if #left ~= #right then return "Layers added or removed" end
		for i, node in right do
			local prev = left[i]
			if prev.id ~= node.id or prev.className ~= node.className then
				return "Order, ID or class changed"
			end
			if node["repeat"] or prev["repeat"] then
				if stateChanged or not Delta.same(node, prev) then return "Repeat changed" end
				continue
			end
			local inst = byId[node.id]
			if not inst or inst.ClassName ~= node.className or (parent ~= nil and inst.Parent ~= parent) then
				return "Missing or moved layer " .. node.id
			end
			for _, key in {"tags","styleLink","conditions"} do
				if not Delta.same(prev[key],node[key]) then return node.id .. "." .. key .. " changed" end
			end
			if stateChanged then
				for _, tag in node.tags or {} do
					if type(tag) ~= "string" then return "Dynamic tags changed" end
				end
				for _, condition in node.conditions or {} do
					if type(condition) == "table" and condition["$state"] then
						return "Dynamic conditions changed"
					end
				end
			end
			local function set(key: string, value: any)
				assert(value ~= nil, node.id .. "." .. key .. " is empty")
				table.insert(plan, {inst=inst, field=key, value=value, before=(inst :: any)[key]})
			end
			if prev.name ~= node.name then set("Name", node.name or node.className) end
			local before, after = prev.properties or {}, node.properties or {}
			for key in before do
				if after[key] == nil then return node.id .. "." .. key .. " reset" end
			end
			for key, value in after do
				if Delta.same(before[key],value) then
					if stateChanged and type(value) == "table" and value["$state"] then
						if key ~= "Visible" and key ~= "Enabled" and key ~= "Text" then
							return "Dynamic property " .. key
						end
						local ok, resolved = pcall(decode, value, doc)
						if not ok then return "Binding requires a rebuild" end
						if key == "Text" and type(resolved) == "number" then resolved = tostring(resolved) end
						if type(resolved) ~= (if key == "Text" then "string" else "boolean") then
							return "Non-scalar state"
						end
						if (inst :: any)[key] ~= resolved then set(key, resolved) end
					end
					continue
				end
				if not safe[key] or (type(value) == "table" and not types[value["$type"]]) then
					return node.id .. "." .. key .. " requires a rebuild"
				end
				set(key, decode(value, nil))
			end
			local reason = visit(prev.children or {}, node.children or {}, inst)
			if reason then return reason end
		end
		return nil
	end
	local reason = visit(old.screens or {old.root}, doc.screens or {doc.root}, nil)
	if reason then return nil, reason end
	return plan, nil
end

-- Never use a destructive rebuild as a retry for a failed assignment.
function Delta.apply(plan: { any }, finish: () -> ())
	local applied = 0
	local ok, err = pcall(function()
		for i, change in plan do
			change.inst[change.field] = change.value
			applied = i
		end
		finish()
	end)
	if ok then return end
	local complete = true
	for i = applied, 1, -1 do
		local change = plan[i]
		if not pcall(function() change.inst[change.field] = change.before end) then complete = false end
	end
	error(tostring(err) .. (if complete then "" else " · Incomplete rollback. Check Undo in Studio."))
end

-- Stage under detached folders. A failed construction cannot remove the existing document.
function Delta.stage(doc: any, id: string, importer: any, protect: boolean?, localImages: any?): (Instance, Instance, { string })
	local gui, styles = Instance.new("Folder"), Instance.new("Folder")
	local ok, result = pcall(function()
		local notes = importer.import(doc, gui, styles, localImages)
		local roots = gui:GetChildren()
		local expected = doc.screens or {doc.root}
		assert(#roots > 0 and #roots == #expected, "Some ScreenGuis could not be built")
		for _, note in notes do
			assert(not string.find(note, "cannot create", 1, true), note)
			if protect and not string.match(note, "^Beta feature declared:")
				and not string.match(note, "^Asset .+ %(local file only%), left blank$") then
				error("Rebuild canceled. Importer reported " .. note)
			end
		end
		local ids = {}
		local function verify(node: Instance)
			local rid = node:GetAttribute("rui_id")
			if rid ~= nil then
				assert(type(rid) == "string" and not ids[rid], "Invalid or duplicate rui_id")
				ids[rid] = true
			end
		end
		for i, root in roots do
			assert(root:GetAttribute("rui_id") == expected[i].id, "Incorrect ScreenGui ID")
			verify(root)
			for _, inst in root:GetDescendants() do verify(inst) end
			root:SetAttribute("rui_doc", id)
		end
		for _, folder in styles:GetChildren() do folder:SetAttribute("rui_doc", id) end
		return notes
	end)
	if not ok then
		gui:Destroy()
		styles:Destroy()
		error(tostring(result))
	end
	return gui, styles, result
end

return Delta
