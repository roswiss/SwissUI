-- ShopUI/App.luau: React-Komponente mit Instance Tree, State, Actions und Animationen.
-- Erzeugt von swissui-studio React-Luau-Export 0.2.0 (jsdotlua/react 17).
-- Quelle: Roblox UI Document "ShopUI", Roblox API 0.749.0.7491426. Hash des Dokuments: Manifest.luau.
-- Nicht von Hand aendern: das Dokument bearbeiten und neu exportieren.

local Packages = game:GetService("ReplicatedStorage"):WaitForChild("Packages")
local React = require(Packages.React)
local GuiService = game:GetService("GuiService")

local Runtime = require(script.Parent.Runtime)
local Assets = require(script.Parent.Assets)
local Styles = require(script.Parent.Styles)

local e = React.createElement

export type Item = { icon: string, id: string, name: string, price: number }

export type PurchaseRequestedPayload = { [string]: any }

-- Vertrag nach aussen: was das Spiel uebergibt (Variablen) und was die UI meldet (on<Signal>).
export type ExternalProps = {
	coins: number?,
	items: { Item }?,
	onPurchaseRequested: ((payload: PurchaseRequestedPayload) -> ())?,
}

-- Fuer handle.patch: nur die genannten Werte aendern sich.
export type ExternalPatch = {
	coins: number?,
	items: { Item }?,
	onPurchaseRequested: ((payload: PurchaseRequestedPayload) -> ())?,
}

export type Props = ExternalProps & {
	styles: Styles.Handle,
	localization: LocalizationTable?,
}

-- Animationen: Tweens setzen Properties direkt, deshalb nur auf Properties ohne StyleRule (Regel V8).
local ANIMATIONS: { [string]: Runtime.Animation } = {
	["anim-close"] = {
		target = "shop-scale",
		tween = TweenInfo.new(0.15, Enum.EasingStyle.Quad, Enum.EasingDirection.In, 0, false, 0),
		to = { Scale = 0.92 },
		reducedMotion = "skip",
	},
	["anim-open"] = {
		target = "shop-scale",
		tween = TweenInfo.new(0.25, Enum.EasingStyle.Back, Enum.EasingDirection.Out, 0, false, 0),
		from = { Scale = 0.92 },
		to = { Scale = 1 },
		reducedMotion = "instant",
	},
}

local function initQCompact(instance: Instance?)
	if instance then
		(instance :: any):SetConditions({ MaxSize = Vector2.new(1200, 100000) })
	end
end

local function initQTouch(instance: Instance?)
	if instance then
		(instance :: any):SetConditions({ PreferredInput = Enum.PreferredInput.Touch })
	end
end

local function App(props: Props)
	-- Lokaler State
	local selectedItem, setSelectedItem = React.useState("")
	local shopOpen, setShopOpen = React.useState(true)
	-- Externer State (vom Spiel uebergeben, sonst Default)
	local coins: number = if props.coins ~= nil then props.coins else 0
	local items: { Item } = if props.items ~= nil then props.items else {}

	-- Referenzen auf Instances (Animationsziele, Ref-Werte)
	local refShopScale = React.useRef(nil :: Instance?)

	local targets: { [string]: { current: Instance? } } = {
		["shop-scale"] = refShopScale,
	}

	-- Spielt eine Animation; wait = true wartet auf das Ende (fuer Action-Ketten).
	local function playAnimation(id: string, wait: boolean?)
		local animation = ANIMATIONS[id]
		local tween = Runtime.animate(targets[animation.target].current, animation)
		local andThen = animation.andThen
		if andThen then
			if tween then
				tween.Completed:Once(function()
					playAnimation(andThen)
				end)
			else
				playAnimation(andThen)
			end
		end
		if wait and tween then
			tween.Completed:Wait()
		end
	end

	-- Animationen beim Ein- und Aushaengen
	React.useLayoutEffect(function()
		playAnimation("anim-open")
		return nil
	end, {})

	-- GuiService.TouchControlsEnabled folgt dem State, beim Aushaengen wird der alte Wert wiederhergestellt
	React.useEffect(function()
		local changed, previous = Runtime.setService(GuiService, "TouchControlsEnabled", (if shopOpen == true then false else true))
		return function()
			if changed then
				Runtime.setService(GuiService, "TouchControlsEnabled", previous)
			end
		end
	end, { shopOpen })

	return e(React.Fragment, nil, {
		e("ScreenGui", {
			key = "ShopBackdrop",
			DisplayOrder = 0,
			Enabled = shopOpen,
			ResetOnSpawn = false,
			RootLocalizationTable = props.localization,
			ScreenInsets = Enum.ScreenInsets.None,
		}, {
			e("StyleLink", { key = "StyleLink", StyleSheet = props.styles.sheets["design"] }),
			e("Frame", {
				key = "Scrim",
				Active = true,
				Size = UDim2.new(1, 0, 1, 0),
				[React.Tag] = "Scrim",
			}),
		}),
		e("ScreenGui", {
			key = "ShopUI",
			DisplayOrder = 1,
			Enabled = shopOpen,
			ResetOnSpawn = false,
			RootLocalizationTable = props.localization,
			ScreenInsets = Enum.ScreenInsets.CoreUISafeInsets,
			ZIndexBehavior = Enum.ZIndexBehavior.Sibling,
		}, {
			e("StyleLink", { key = "StyleLink", StyleSheet = props.styles.sheets["design"] }),
			e("StyleQuery", {
				key = "Compact",
				ref = initQCompact,
			}),
			e("Frame", {
				key = "ShopContainer",
				AnchorPoint = Vector2.new(0.5, 0.5),
				Position = UDim2.new(0.5, 0, 0.5, 0),
				[React.Tag] = "Panel Shop",
			}, {
				e("StyleQuery", {
					key = "Touch",
					ref = initQTouch,
				}),
				e("UIScale", {
					key = "OpenScale",
					ref = refShopScale,
				}),
				e("UISizeConstraint", {
					key = "SizeLimit",
					MaxSize = Vector2.new(1100, 800),
				}),
				e("UIListLayout", {
					key = "Layout",
					FillDirection = Enum.FillDirection.Vertical,
					SortOrder = Enum.SortOrder.LayoutOrder,
				}),
				e("Frame", {
					key = "Header",
					BackgroundTransparency = 1,
					LayoutOrder = 1,
					Size = UDim2.new(1, 0, 0, 48),
				}, {
					e("TextLabel", {
						key = "Title",
						Size = UDim2.new(0.5, 0, 1, 0),
						Text = "Shop",
						TextXAlignment = Enum.TextXAlignment.Left,
						[React.Tag] = "Heading",
					}),
					e("TextLabel", {
						key = "CoinBalance",
						Position = UDim2.new(0.62, 0, 0, 0),
						Size = UDim2.new(0.3, 0, 1, 0),
						Text = Runtime.format("{value} Coins", coins),
						TextXAlignment = Enum.TextXAlignment.Right,
						[React.Tag] = "Heading",
					}),
					e("ImageButton", {
						key = "CloseButton",
						AnchorPoint = Vector2.new(1, 0),
						BackgroundTransparency = 1,
						Image = Assets["icon-close"],
						Position = UDim2.new(1, 0, 0, 0),
						Size = UDim2.new(0, 40, 0, 40),
						[React.Event.Activated] = function()
							task.spawn(function()
								playAnimation("anim-close", true)
								setShopOpen(false)
							end)
						end,
					}),
				}),
				e("ScrollingFrame", {
					key = "ItemScroller",
					AutomaticCanvasSize = Enum.AutomaticSize.Y,
					BackgroundTransparency = 1,
					CanvasSize = UDim2.new(0, 0, 0, 0),
					LayoutOrder = 2,
					ScrollBarThickness = 6,
				}, {
					e("Frame", {
						key = "ItemGrid",
						AutomaticSize = Enum.AutomaticSize.Y,
						BackgroundTransparency = 1,
						Size = UDim2.new(1, 0, 0, 0),
						[React.Tag] = "ItemGrid",
					}, Runtime.children(
						{
							e("UIGridLayout", {
								key = "UIGridLayout",
								SortOrder = Enum.SortOrder.LayoutOrder,
							}),
						},
						Runtime.list(items, function(item: Item, index: number)
							return e("TextButton", {
								key = "ItemCard_" .. tostring(item.id),
								AutoButtonColor = false,
								LayoutOrder = index,
								Name = "ItemCard",
								Text = "",
								[React.Tag] = "ItemCard",
								[React.Event.Activated] = function()
									setSelectedItem(item.id)
								end,
							}, {
								e("ImageLabel", {
									key = "Icon",
									AnchorPoint = Vector2.new(0.5, 0),
									BackgroundTransparency = 1,
									Image = item.icon,
									Position = UDim2.new(0.5, 0, 0.08, 0),
									ScaleType = Enum.ScaleType.Fit,
									Size = UDim2.new(0.7, 0, 0.6, 0),
								}),
								e("TextLabel", {
									key = "Price",
									Position = UDim2.new(0, 0, 1, -36),
									Size = UDim2.new(1, 0, 0, 28),
									Text = tostring(item.price),
									[React.Tag] = "Price",
								}, {
									e("UITextSizeConstraint", {
										key = "TextLimit",
										MaxTextSize = 24,
										MinTextSize = 14,
									}),
								}),
							})
						end)
					)),
				}),
				e("Frame", {
					key = "BuyHolder",
					BackgroundTransparency = 1,
					LayoutOrder = 3,
					[React.Tag] = "BuyHolder",
				}, {
					e("TextButton", {
						key = "BuyButton",
						AnchorPoint = Vector2.new(0.5, 0.5),
						Position = UDim2.new(0.5, 0, 0.5, 0),
						Size = UDim2.new(1, 0, 1, 0),
						Text = "Kaufen",
						[React.Tag] = "ButtonPrimary",
						[React.Event.Activated] = function()
							if props.onPurchaseRequested then
								props.onPurchaseRequested({ itemId = selectedItem })
							end
						end,
					}, {
						e("UIStroke", {
							key = "Glow",
							ApplyStrokeMode = Enum.ApplyStrokeMode.Border,
						}, {
							e("UIGradient", {
								key = "Shine",
								Color = ColorSequence.new({ ColorSequenceKeypoint.new(0, Color3.fromHex("#22C55E")), ColorSequenceKeypoint.new(0.5, Color3.fromHex("#FFFFFF")), ColorSequenceKeypoint.new(1, Color3.fromHex("#22C55E")) }),
							}),
						}),
						e("ParticleEmitter2D", {
							key = "Sparkles",
							Lifetime = NumberRange.new(0.4, 0.8),
							Rate = 12,
							TextureContent = Runtime.content(Assets["spark"]),
							Transparency = NumberSequence.new({ NumberSequenceKeypoint.new(0, 0, 0), NumberSequenceKeypoint.new(1, 1, 0) }),
						}),
					}),
				}),
			}),
		}),
	})
end

return App
