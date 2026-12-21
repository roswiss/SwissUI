-- Temporary compositing for a menu transition. React retains the actual controls.
local TweenService = game:GetService("TweenService")
local current = {}
local vectors = {
    slideLeft=Vector2.new(1,0), slideRight=Vector2.new(-1,0),
    slideUp=Vector2.new(0,1), slideDown=Vector2.new(0,-1),
}
local directions = {
    ["ease-in"]=Enum.EasingDirection.In, ["ease-out"]=Enum.EasingDirection.Out,
    ["ease-in-out"]=Enum.EasingDirection.InOut,
}

local function composite(name, z)
    local group = Instance.new("CanvasGroup")
    group.Name = name
    group.BackgroundTransparency = 1
    group.AnchorPoint = Vector2.new(0.5,0.5)
    group.Position = UDim2.fromScale(0.5,0.5)
    group.Size = UDim2.fromScale(1,1)
    group.ZIndex = z
    return group
end

return function(button, kind, duration, easing)
    local screen = button:FindFirstAncestorWhichIsA("ScreenGui")
    if not screen then return end
    if current[screen] then current[screen]() end
    local roots = {}
    for _, child in screen:GetChildren() do
        if child:IsA("GuiObject") then table.insert(roots,child) end
    end
    if #roots == 0 then return end

    local old = composite("SwissUI_Exit", 2)
    local live = composite("SwissUI_Enter", 1)
    old.Interactable = false
    local delta = vectors[kind] or Vector2.zero
    local centre = UDim2.fromScale(0.5,0.5)
    local offset = UDim2.fromScale(delta.X,delta.Y)
    live.Position = centre + offset
    live.GroupTransparency = 1
    live:SetAttribute("Motion",kind)
    live:SetAttribute("Duration",duration)
    local tweens, connections = {}, {}
    local function finish()
        if current[screen] ~= finish then return end
        current[screen] = nil
        for _,conn in connections do conn:Disconnect() end
        for _,tween in tweens do tween:Cancel() end
        for _,child in roots do
            if child.Parent == live and screen.Parent then child.Parent = screen end
        end
        live:Destroy()
        old:Destroy()
    end
    current[screen] = finish
    local ok, message = pcall(function()
        for _,child in roots do
            if child:GetStyled("Visible") and child.Archivable then
                local snapshot = child:Clone()
                snapshot:SetAttribute("rui_id",nil)
                for _,n in snapshot:GetDescendants() do
                    if n:IsA("LuaSourceContainer") then n:Destroy()
                    else n:SetAttribute("rui_id",nil) end
                end
                snapshot.Parent = old
            end
        end
        old.Parent = screen
        live.Parent = screen
        for _,child in roots do child.Parent = live end
        table.insert(connections,screen.Destroying:Connect(finish))
        local style = if easing=="linear" then Enum.EasingStyle.Linear elseif easing=="spring" then Enum.EasingStyle.Back else Enum.EasingStyle.Quad
        local info = TweenInfo.new(duration/1000,style,directions[easing] or Enum.EasingDirection.Out)
        if kind == "scale" then
            local scale = Instance.new("UIScale")
            scale.Scale = 0.88
            scale.Parent = live
            table.insert(tweens,TweenService:Create(scale,info,{Scale=1}))
        end
        table.insert(tweens,TweenService:Create(old,info,{GroupTransparency=1,Position=centre-offset}))
        local incoming = TweenService:Create(live,info,{GroupTransparency=0,Position=centre})
        table.insert(tweens,incoming)
        table.insert(connections,incoming.Completed:Connect(finish))
        for _,tween in tweens do tween:Play() end
    end)
    if not ok then
        finish()
        warn("SwissUI transition: "..tostring(message))
    end
end
