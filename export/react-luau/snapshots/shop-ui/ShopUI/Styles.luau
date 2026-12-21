-- ShopUI/Styles.luau: StyleSheets, Tokens und StyleRules als native Instances.
-- Erzeugt von swissui-studio React-Luau-Export 0.2.0 (jsdotlua/react 17).
-- Quelle: Roblox UI Document "ShopUI", Roblox API 0.749.0.7491426. Hash des Dokuments: Manifest.luau.
-- Nicht von Hand aendern: das Dokument bearbeiten und neu exportieren.

local Runtime = require(script.Parent.Runtime)

local Styles = {}

export type Handle = {
	folder: Folder,
	sheets: { [string]: StyleSheet },
	setTheme: (themeId: string) -> (),
	getTheme: () -> string?,
	selectorErrors: () -> { string },
	destroy: () -> (),
}

Styles.themes = { "theme-dark", "theme-light" }
Styles.defaultTheme = "theme-dark"

function Styles.build(parent: Instance): Handle
	local folder = Instance.new("Folder")
	folder.Name = "ShopUI_Styles"
	local sheets: { [string]: StyleSheet } = {}
	local activeDerives: { StyleDerive } = {}
	local activeTheme: string? = Styles.defaultTheme

	-- Tokens (tokens)
	do
		local sheet = Instance.new("StyleSheet")
		sheet.Name = "Tokens"
		sheet:SetAttribute("Black", Color3.fromHex("#000000"))
		sheet:SetAttribute("FontBody", Font.new("rbxasset://fonts/families/GothamSSm.json", Enum.FontWeight.Medium, Enum.FontStyle.Normal))
		sheet:SetAttribute("FontHeading", Font.new("rbxasset://fonts/families/Montserrat.json", Enum.FontWeight.ExtraBold, Enum.FontStyle.Normal))
		sheet:SetAttribute("Green500", Color3.fromHex("#22C55E"))
		sheet:SetAttribute("Green700", Color3.fromHex("#15803D"))
		sheet:SetAttribute("Indigo500", Color3.fromHex("#6366F1"))
		sheet:SetAttribute("RadiusLg", UDim.new(0, 20))
		sheet:SetAttribute("RadiusMd", UDim.new(0, 12))
		sheet:SetAttribute("Red500", Color3.fromHex("#EF4444"))
		sheet:SetAttribute("Slate100", Color3.fromHex("#F1F5F9"))
		sheet:SetAttribute("Slate800", Color3.fromHex("#232838"))
		sheet:SetAttribute("Slate900", Color3.fromHex("#181C29"))
		sheet:SetAttribute("Space1", UDim.new(0, 4))
		sheet:SetAttribute("Space2", UDim.new(0, 8))
		sheet:SetAttribute("Space3", UDim.new(0, 12))
		sheet:SetAttribute("Space4", UDim.new(0, 16))
		sheet:SetAttribute("Space6", UDim.new(0, 24))
		sheet:SetAttribute("Space8", UDim.new(0, 32))
		sheet:SetAttribute("White", Color3.fromHex("#FFFFFF"))
		sheet.Parent = folder
		sheets["tokens"] = sheet
	end

	-- ThemeDark (theme)
	do
		local sheet = Instance.new("StyleSheet")
		sheet.Name = "ThemeDark"
		sheet:SetAttribute("Danger", "$Red500")
		sheet:SetAttribute("OnSuccess", "$White")
		sheet:SetAttribute("Primary", "$Indigo500")
		sheet:SetAttribute("Scrim", "$Black")
		sheet:SetAttribute("Success", "$Green500")
		sheet:SetAttribute("SuccessSurface", "$Green700")
		sheet:SetAttribute("Surface", "$Slate900")
		sheet:SetAttribute("SurfaceRaised", "$Slate800")
		sheet:SetAttribute("TextPrimary", "$White")
		sheet.Parent = folder
		sheets["theme-dark"] = sheet
	end

	-- ThemeLight (theme)
	do
		local sheet = Instance.new("StyleSheet")
		sheet.Name = "ThemeLight"
		sheet:SetAttribute("Danger", "$Red500")
		sheet:SetAttribute("OnSuccess", "$White")
		sheet:SetAttribute("Primary", "$Indigo500")
		sheet:SetAttribute("Scrim", "$Black")
		sheet:SetAttribute("Success", "$Green500")
		sheet:SetAttribute("SuccessSurface", "$Green700")
		sheet:SetAttribute("Surface", "$Slate100")
		sheet:SetAttribute("SurfaceRaised", "$White")
		sheet:SetAttribute("TextPrimary", "$Slate900")
		sheet.Parent = folder
		sheets["theme-light"] = sheet
	end

	-- ShopDesign (design)
	do
		local sheet = Instance.new("StyleSheet")
		sheet.Name = "ShopDesign"
		Runtime.rule(sheet, "rule-scrim", ".Scrim", 0, {
			BackgroundColor3 = "$Scrim",
			BackgroundTransparency = 0.45,
			BorderSizePixel = 0,
		})
		do
			local rule2 = Runtime.rule(sheet, "rule-panel", ".Panel", 0, {
				BackgroundColor3 = "$Surface",
				BorderSizePixel = 0,
			})
			Runtime.rule(rule2, "rule-panel-corner", "::UICorner", 0, {
				CornerRadius = "$RadiusLg",
			})
			Runtime.rule(rule2, "rule-panel-padding", "::UIPadding", 0, {
				PaddingBottom = "$Space6",
				PaddingLeft = "$Space6",
				PaddingRight = "$Space6",
				PaddingTop = "$Space6",
			})
		end
		Runtime.rule(sheet, "rule-shop-size", ".Shop", 0, {
			Size = UDim2.new(0.6, 0, 0.7, 0),
		})
		Runtime.rule(sheet, "rule-shop-touch", ".Shop@Touch", 10, {
			Size = UDim2.new(0.95, 0, 0.9, 0),
		})
		Runtime.rule(sheet, "rule-shop-list", ".Shop > UIListLayout", 0, {
			Padding = "$Space4",
		})
		Runtime.rule(sheet, "rule-heading", "TextLabel.Heading", 0, {
			BackgroundTransparency = 1,
			FontFace = "$FontHeading",
			TextColor3 = "$TextPrimary",
			TextSize = 36,
		})
		Runtime.rule(sheet, "rule-price", "TextLabel.Price", 0, {
			BackgroundTransparency = 1,
			FontFace = "$FontBody",
			TextColor3 = "$TextPrimary",
			TextSize = 20,
		})
		Runtime.rule(sheet, "rule-scroller", ".Shop > ScrollingFrame", 0, {
			Size = UDim2.new(1, 0, 1, -140),
		})
		Runtime.rule(sheet, "rule-grid", ".ItemGrid > UIGridLayout", 0, {
			CellPadding = UDim2.new(0, 12, 0, 12),
			CellSize = UDim2.new(0.25, -12, 0, 200),
		})
		do
			local rule2 = Runtime.rule(sheet, "rule-card", ".ItemCard", 0, {
				BackgroundColor3 = "$SurfaceRaised",
				BorderSizePixel = 0,
			})
			Runtime.rule(rule2, "rule-card-corner", "::UICorner", 0, {
				CornerRadius = "$RadiusMd",
			})
			Runtime.rule(rule2, "rule-card-hover", ":Hover", 0, {
				BackgroundColor3 = "$Primary",
			}, { BackgroundColor3 = TweenInfo.new(0.15, Enum.EasingStyle.Quad, Enum.EasingDirection.Out, 0, false, 0) })
		end
		do
			local rule2 = Runtime.rule(sheet, "rule-btn-primary", "TextButton.ButtonPrimary", 0, {
				AutoButtonColor = false,
				BackgroundColor3 = "$SuccessSurface",
				FontFace = "$FontHeading",
				TextColor3 = "$OnSuccess",
				TextSize = 24,
			})
			Runtime.rule(rule2, "rule-btn-corner", "::UICorner", 0, {
				CornerRadius = "$RadiusMd",
			})
			do
				local rule3 = Runtime.rule(rule2, "rule-btn-press", ":Press", 0, {})
				Runtime.rule(rule3, "rule-btn-press-scale", "::UIScale", 0, {
					Scale = 0.97,
				})
			end
			Runtime.rule(rule2, "rule-btn-stroke", "> UIStroke", 0, {
				Color = "$Success",
				Thickness = 2,
			})
		end
		Runtime.rule(sheet, "rule-buy-size", ".Shop > .BuyHolder", 0, {
			Size = UDim2.new(1, 0, 0, 64),
		})
		Runtime.rule(sheet, "rule-compact-grid", "@Compact >> UIGridLayout", 10, {
			CellSize = UDim2.new(0.5, -8, 0, 180),
		})
		Runtime.rule(sheet, "rule-compact-scroller", "@Compact >> .Shop > ScrollingFrame", 10, {
			Size = UDim2.new(1, 0, 1, -112),
		})
		Runtime.rule(sheet, "rule-compact-buy", "@Compact >> .BuyHolder", 10, {
			Size = UDim2.new(1, 0, 0, 48),
		})
		Runtime.rule(sheet, "rule-compact-buy-text", "@Compact >> TextButton.ButtonPrimary", 10, {
			TextSize = 20,
		})
		sheet.Parent = folder
		sheets["design"] = sheet
	end

	-- StyleDerive (Reihenfolge wie im Dokument)
	Runtime.derive(sheets["theme-dark"], "Derive1", sheets["tokens"], nil)
	Runtime.derive(sheets["theme-light"], "Derive1", sheets["tokens"], nil)
	Runtime.derive(sheets["design"], "Derive1", sheets["tokens"], nil)
	table.insert(activeDerives, Runtime.derive(sheets["design"], "ActiveTheme", sheets["theme-dark"], nil))

	folder.Parent = parent

	local handle = {} :: Handle
	handle.folder = folder
	handle.sheets = sheets
	function handle.setTheme(themeId: string)
		assert(table.find(Styles.themes, themeId), "Unbekanntes Theme: " .. themeId)
		activeTheme = themeId
		for _, derive in activeDerives do
			derive.StyleSheet = sheets[themeId]
		end
	end
	function handle.getTheme(): string?
		return activeTheme
	end
	function handle.selectorErrors(): { string }
		return Runtime.selectorErrors(folder)
	end
	function handle.destroy()
		folder:Destroy()
	end
	return handle
end

return Styles
