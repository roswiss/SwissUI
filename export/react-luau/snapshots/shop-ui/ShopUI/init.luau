-- ShopUI/init.luau: Einstieg: mount(), App, Styles, Contract.
-- Erzeugt von swissui-studio React-Luau-Export 0.2.0 (jsdotlua/react 17).
-- Quelle: Roblox UI Document "ShopUI", Roblox API 0.749.0.7491426. Hash des Dokuments: Manifest.luau.
-- Nicht von Hand aendern: das Dokument bearbeiten und neu exportieren.

local Packages = game:GetService("ReplicatedStorage"):WaitForChild("Packages")
local React = require(Packages.React)
local ReactRoblox = require(Packages.ReactRoblox)

local App = require(script.App)
local Styles = require(script.Styles)
local Contract = require(script.Contract)
local Assets = require(script.Assets)
local Localization = require(script.Localization)

local ShopUI = {}
ShopUI.App = App
ShopUI.Styles = Styles
ShopUI.Contract = Contract
ShopUI.Assets = Assets
ShopUI.name = "ShopUI"
ShopUI.features = { "particle-emitter-2d:studio-beta" }

export type ExternalProps = App.ExternalProps
export type ExternalPatch = App.ExternalPatch
export type PurchaseRequestedPayload = App.PurchaseRequestedPayload

export type Handle = {
	styles: Styles.Handle,
	update: (props: ExternalProps?) -> (),
	patch: (changes: ExternalPatch) -> (),
	setTheme: (themeId: string) -> (),
	unmount: () -> (),
}

-- Pflichtwerte (required im Dokument): fehlt einer, warnt mount/update einmal pro Name.
local REQUIRED: { string } = {}
local warned: { [string]: boolean } = {}
local function checkRequired(values: { [string]: any })
	for _, name in REQUIRED do
		if values[name] == nil and not warned[name] then
			warned[name] = true
			warn(string.format("[ShopUI] Pflichtwert '%s' fehlt, die UI zeigt den Vorgabewert", name))
		end
	end
end

-- Laedt alle hochgeladenen Bilder der UI vor, damit sie beim ersten Oeffnen nicht nachtraeglich aufploppen.
-- Vor dem ersten mount aufrufen (blockiert, bis die Bilder da sind).
function ShopUI.preload()
	local list = {}
	for _, uri in Assets do
		if string.sub(uri, 1, 13) == "rbxassetid://" then
			table.insert(list, uri)
		end
	end
	if #list > 0 then
		game:GetService("ContentProvider"):PreloadAsync(list)
	end
end

-- Haengt die UI in target ein (im Spiel: PlayerGui). props = externe State-Werte und on<Signal>-Callbacks.
-- StyleSheets landen in styleParent (Standard: ReplicatedStorage), damit StyleLinks sie finden.
function ShopUI.mount(target: Instance, props: ExternalProps?, styleParent: Instance?): Handle
	local styles = Styles.build(styleParent or game:GetService("ReplicatedStorage"))
	local localization = Localization.build()
	local root = ReactRoblox.createRoot(Instance.new("Folder"))
	local current: { [string]: any } = table.clone((props or {}) :: any)
	local function render()
		checkRequired(current)
		local appProps = table.clone(current)
		appProps.styles = styles
		appProps.localization = localization
		root:render(ReactRoblox.createPortal(React.createElement(App, appProps), target))
	end
	render()
	local handle = {} :: Handle
	handle.styles = styles
	-- Ersetzt alle Props.
	function handle.update(newProps: ExternalProps?)
		current = table.clone((newProps or {}) :: any)
		render()
	end
	-- Aendert nur die genannten Werte, alle anderen bleiben.
	function handle.patch(changes: ExternalPatch)
		for key, value in changes :: any do
			current[key] = value
		end
		render()
	end
	function handle.setTheme(themeId: string)
		styles.setTheme(themeId)
	end
	function handle.unmount()
		root:unmount()
		styles.destroy()
		if localization then
			localization:Destroy()
		end
	end
	return handle
end

return ShopUI
