--!strict
-- ref2ui: Figuren-Slots (ImageLabel mit Kind "Figure" = ViewportFrame) mit einem echten Roblox-Avatar füllen.
-- Nur in der Testplace (Place1) ausführen, nie im produktiven Spiel.
-- Ablauf je Slot: Avatar laden (eigene UserId oder HumanoidDescription), in den ViewportFrame setzen,
-- Kamera so ausrichten, dass die Figur den Slot wie im Referenzbild füllt (Ganzkörper oder Brustbild).
-- Pose/Licht: R15-Standardpose; Licht über ViewportFrame.Ambient/LightColor/LightDirection (vom Dokument gesetzt).

local Players = game:GetService("Players")

local Figure = {}

export type Options = { userId: number?, description: HumanoidDescription?, framing: string?, yaw: number? }

local function buildModel(opts: Options): Model
	if opts.description then
		return Players:CreateHumanoidModelFromDescription(opts.description, Enum.HumanoidRigType.R15)
	end
	return Players:CreateHumanoidModelFromUserId(opts.userId or 1)
end

-- framing: "full" (Ganzkörper, Figuren-Slot) oder "bust" (Kopf + Schultern, Porträt-Karte)
function Figure.fill(viewport: ViewportFrame, opts: Options)
	local world = Instance.new("WorldModel")
	world.Parent = viewport
	local model = buildModel(opts)
	model.Parent = world
	local root = model:FindFirstChild("HumanoidRootPart") :: BasePart
	model:PivotTo(CFrame.Angles(0, math.rad(180 + (opts.yaw or 0)), 0))
	local cf, size = model:GetBoundingBox()
	local cam = Instance.new("Camera")
	cam.FieldOfView = (viewport:GetAttribute("RuiCameraFov") :: number?) or 30
	cam.Parent = viewport
	viewport.CurrentCamera = cam
	local framing = opts.framing or "full"
	local targetH = framing == "bust" and size.Y * 0.42 or size.Y * 1.04
	local center = framing == "bust" and (cf.Position + Vector3.new(0, size.Y * 0.30, 0)) or cf.Position
	local dist = (targetH / 2) / math.tan(math.rad(cam.FieldOfView / 2))
	cam.CFrame = CFrame.lookAt(center + Vector3.new(0, 0, -dist), center)
	return model
end

-- Alle Figuren-Slots unter einer ScreenGui füllen
function Figure.fillAll(gui: Instance, opts: Options)
	for _, d in gui:GetDescendants() do
		if d:IsA("ViewportFrame") and d:GetAttribute("RuiFigure") then
			local slot = d.Parent
			local kind = slot and slot:GetAttribute("RuiSlot")
			Figure.fill(d, { userId = opts.userId, description = opts.description, framing = kind == "portrait" and "bust" or "full", yaw = opts.yaw })
			if slot and slot:IsA("ImageLabel") then
				slot.ImageTransparency = 1 -- Ersatzbild ausblenden, Avatar ist da
			end
		end
	end
end

return Figure
