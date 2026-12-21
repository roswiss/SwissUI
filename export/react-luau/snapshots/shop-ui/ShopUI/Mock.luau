-- ShopUI/Mock.luau: Mock-Daten.
-- Erzeugt von swissui-studio React-Luau-Export 0.2.0 (jsdotlua/react 17).
-- Quelle: Roblox UI Document "ShopUI", Roblox API 0.749.0.7491426. Hash des Dokuments: Manifest.luau.
-- Nicht von Hand aendern: das Dokument bearbeiten und neu exportieren.

-- Beispieldaten fuer externe State-Variablen (Preview, Studio-Test). Nicht im Spiel verwenden.
return {
	coins = 1250,
	items = { { icon = "rbxassetid://0", id = "sword", name = "Flammenschwert", price = 450 }, { icon = "rbxassetid://0", id = "pet", name = "Drachenbaby", price = 1200 } },
	onPurchaseRequested = function(payload: { [string]: any })
		print("[ShopUI] PurchaseRequested", payload)
	end,
}
