--!nonstrict
-- SwissUI client FX. Settings are pure data. All generated instances belong to a mount.
local RunService = game:GetService("RunService")
local AssetService = game:GetService("AssetService")
local HttpService = game:GetService("HttpService")
local tau = math.pi * 2
local white = Color3.new(1,1,1)
local function color(c) return Color3.fromHex(c) end
local function new(class,parent,name,props)
    local it=Instance.new(class)
    it.Name=name
    for k,v in props or {} do it[k]=v end
    it.Parent=parent
    return it
end
local function box(parent,name,fill,z,size,position)
    return new("Frame",parent,name,{BackgroundTransparency=if fill then 0 else 1,BackgroundColor3=fill or white,
        Size=size or UDim2.fromScale(1,1),Position=position or UDim2.new(),BorderSizePixel=0,ZIndex=z or 0})
end
local function round(it,r) new("UICorner",it,"Radius",{CornerRadius=r or UDim.new(.5,0)}) end
local function visible(node)
    while node do
        if node:IsA("GuiObject") and not node.Visible then return false end
        if node:IsA("ScreenGui") then return node.Enabled end
        node=node.Parent
    end
    return false
end
local function gradient(parent,stops,angle)
    local keys={}
    for i,v in stops do table.insert(keys,ColorSequenceKeypoint.new((i-1)/(#stops-1),v)) end
    return new("UIGradient",parent,"Light",{Rotation=angle,Color=ColorSequence.new(keys)})
end
local function tint(c,k)
    return if k>0 then c:Lerp(white,k) else c:Lerp(Color3.new(),-k)
end

-- Rasterise a repeatable pattern into a bounded texture. No network or image ID.
local function raster(layer,p,own,size)
    local w,h=math.clamp(math.round(size.X),8,512),math.clamp(math.round(size.Y),8,512)
    local random=Random.new(p.seed)
    local rgb=color(p.color)
    local angle=math.rad(p.angle)
    local sn,cs=math.sin(angle),math.cos(angle)
    local spacing=p.spacing
    local d=math.min(spacing,p.size)
    local function ink(x,y)
        local u,v=x*cs+y*sn,-x*sn+y*cs
        local a,b=math.abs(u%spacing-spacing/2),math.abs(v%spacing-spacing/2)
        if p.pattern=="dots" then return a*a+b*b<=d*d*.25
        elseif p.pattern=="grid" then return math.min(a,b)<=d*.5
        elseif p.pattern=="crosses" then return math.min(a,b)<=d*.5 and math.max(a,b)<spacing*.35
        elseif p.pattern=="checker" then return (math.floor(u/spacing)+math.floor(v/spacing))%2==0
        elseif p.pattern=="noise" then return random:NextNumber()<math.min(1,3/spacing) end
        return b<=d*.5
    end
    local ok,err=pcall(function()
        local img=AssetService:CreateEditableImage({Size=Vector2.new(w,h)})
        assert(img,"Image memory budget")
        own(img)
        local pixels=buffer.create(w*h*4)
        local step=if p.pattern=="noise" then math.max(1,math.floor(d)) else 1
        for y=0,h-1,step do
            for x=0,w-1,step do
                if ink((x-w/2)*size.X/w,(y-h/2)*size.Y/h) then
                    local alpha=math.floor(255*p.opacity*(if p.pattern=="noise" then random:NextNumber() else 1))
                    for j=y,math.min(h-1,y+step-1) do
                        for i=x,math.min(w-1,x+step-1) do
                            local offset=(j*w+i)*4
                            buffer.writeu8(pixels,offset,math.round(rgb.R*255))
                            buffer.writeu8(pixels,offset+1,math.round(rgb.G*255))
                            buffer.writeu8(pixels,offset+2,math.round(rgb.B*255))
                            buffer.writeu8(pixels,offset+3,alpha)
                        end
                    end
                end
            end
        end
        img:WritePixelsBuffer(Vector2.zero,Vector2.new(w,h),pixels)
        local label=new("ImageLabel",layer,"Pattern",{Size=UDim2.fromScale(1,1),BackgroundTransparency=1,
            ImageContent=Content.fromObject(img),ZIndex=0})
        local corner=layer:FindFirstChildWhichIsA("UICorner")
        if corner then round(label,corner.CornerRadius) end
    end)
    if not ok then
        layer:SetAttribute("Fallback",tostring(err):sub(1,160))
        -- Bound the instance count even on a large panel. Keep fine patterns
        -- recognisable when image creation is unavailable or out of memory.
        layer.ClipsDescendants=true
        local width,height=math.max(1,size.X),math.max(1,size.Y)
        local step=math.max(spacing,math.sqrt(width*height/140),width/42,height/42)
        local thick=math.max(1,math.min(step,d*step/spacing))
        local function draw(x,y,w,h,rotation,alpha)
            local cell=box(layer,"Sample",rgb,0,UDim2.fromOffset(w,h),UDim2.fromOffset(x,y))
            cell.AnchorPoint=Vector2.new(.5,.5)
            cell.Rotation=rotation or 0
            cell.BackgroundTransparency=1-p.opacity*(alpha or 1)
            return cell
        end
        local function lines(a,b)
            local span=math.abs(a)*width+math.abs(b)*height
            local delta=math.max(spacing,span/100)
            for offset=-span/2,span/2,delta do
                local lo,hi=-math.huge,math.huge
                local function clip(origin,v,extent)
                    if math.abs(v)<1e-6 then
                        if math.abs(origin)>extent then hi=-math.huge end
                        return
                    end
                    local q,r=(-extent-origin)/v,(extent-origin)/v
                    lo,hi=math.max(lo,math.min(q,r)),math.min(hi,math.max(q,r))
                end
                clip(a*offset,-b,width/2);clip(b*offset,a,height/2)
                if hi>lo then
                    local mid=(lo+hi)/2
                    draw(width/2+a*offset-b*mid,height/2+b*offset+a*mid,hi-lo,d,math.deg(math.atan2(a,-b)))
                end
            end
        end
        if p.pattern=="stripes" or p.pattern=="grid" then
            lines(-sn,cs)
            if p.pattern=="grid" then lines(cs,sn) end
        elseif p.pattern=="noise" then
            for i=1,140 do
                draw(random:NextNumber()*width,random:NextNumber()*height,d,d,0,random:NextNumber())
            end
        else
            for i=0,math.ceil(width/step)-1 do for j=0,math.ceil(height/step)-1 do
                local x,y=(i+.5)*step,(j+.5)*step
                if p.pattern=="dots" then round(draw(x,y,thick,thick))
                elseif p.pattern=="crosses" then
                    draw(x,y,.7*step,thick,p.angle);draw(x,y,thick,.7*step,p.angle)
                elseif (i+j)%2==0 then draw(x,y,step,step) end
            end end
        end
    end
end
local function pattern(layer,p,own)
    local image, generation=nil,0
    local function refresh()
        generation+=1
        local rev=generation
        task.delay(.07,function()
            if not layer.Parent or rev~=generation then return end
            local size=layer.AbsoluteSize
            if math.min(size.X,size.Y)<1 then return end
            if image then image:Destroy();image=nil end
            local tile=layer:FindFirstChild("Tile")
            if tile then tile:Destroy() end
            local surface=box(layer,"Tile",nil,0)
            local corner=layer:FindFirstChildWhichIsA("UICorner")
            if corner then round(surface,corner.CornerRadius) end
            raster(surface,p,function(img) image=img end,size)
        end)
    end
    -- Keep overlapping fabric patterns in independent containers.
    local holder=box(layer,"PatternLayer",nil,0)
    local corner=layer:FindFirstChildWhichIsA("UICorner")
    if corner then round(holder,corner.CornerRadius) end
    layer=holder
    holder.Destroying:Connect(function() if image then image:Destroy() end end)
    holder:GetPropertyChangedSignal("AbsoluteSize"):Connect(refresh)
    refresh()
end
local function material(layer,m,own)
    local base=color(m.color)
    local gloss=1-.78*m.roughness
    local palettes={
        glass={.65,.18,-.12,.18},metal={-.55,.6,-.21,.96,.12,-.46,.42},
        fabric={.08,-.1,.04},plastic={.72,.08,0,-.08,-.45}
    }
    local stops={}
    for _,k in palettes[m.preset] do table.insert(stops,tint(base,k*gloss)) end
    layer.BackgroundColor3=white
    layer.BackgroundTransparency=1-m.opacity*(if m.preset=="glass" then .35+.009*m.blur else 1)
    gradient(layer,stops,m.light-90)
    new("UIStroke",layer,"Rim",{Color=tint(base,.8),Thickness=if m.preset=="glass" then 1+m.blur/24 else 1,
        Transparency=1-gloss*m.opacity*.72})
    if m.preset=="fabric" then
        for _,a in {-45,45} do
            pattern(layer,{pattern="stripes",color=if a<0 then "#FFFFFF" else "#10121D",angle=a,seed=1,
                spacing=4,size=1,opacity=.25*m.opacity},own)
        end
    end
end
local function particles(layer,p)
    layer.ClipsDescendants=true
    local random=Random.new(p.seed)
    local atoms={}
    for i=1,p.count do
        local z=random:NextNumber(.28,1)
        local r=math.max(1,math.round(p.size*z))
        local spark,leaf,star=p.preset=="sparks",p.preset=="leaves",p.preset=="glitter"
        local w,h=r,r
        if spark then w,h=math.max(1,r*.4),r*3.4 elseif leaf then w,h=r,r*2 elseif star then w,h=r*.36,r*2 end
        local part=box(layer,"Particle",color(p.color),0,UDim2.fromOffset(w,h))
        part.AnchorPoint=Vector2.new(.5,.5)
        round(part)
        local cross
        if star then
            cross=box(part,"Cross",color(p.color),0,UDim2.fromOffset(h,w),UDim2.fromScale(.5,.5))
            cross.AnchorPoint=Vector2.new(.5,.5)
            round(cross)
        end
        atoms[i]={part=part,cross=cross,z=z,x=random:NextNumber(),y=random:NextNumber(),phase=random:NextNumber()*tau}
    end
    return function(ms)
        local t=ms*p.speed*.001
        local kind=p.preset
        for _,a in atoms do
            local cycle=(a.y+t*a.z*(if kind=="sparks" then .48 else .12))%1
            local y=if kind=="sparks" then 1-cycle elseif kind=="glitter" then a.y else cycle
            local x=(a.x+t*p.wind*.09+math.sin(t+a.phase)*.015)%1
            local blink=if a.cross then .5+.5*math.cos(a.phase+t*(2+a.z)) else math.min(1,math.sin(cycle*math.pi)*4)
            local alpha=1-p.opacity*a.z*blink
            a.part.Position=UDim2.fromScale(x,y)
            a.part.BackgroundTransparency=alpha
            if a.cross then a.cross.BackgroundTransparency=alpha end
            if kind~="snow" then
                a.part.Rotation=math.deg(if kind=="sparks" then p.wind else a.phase+t*(if a.cross then .35 else 2))
            end
        end
    end
end
local function ease(x,c)
    if x<=0 or x>=1 then return x end
    local function bez(t,a,b) return 3*t*(1-t)*((1-t)*a+t*b)+t*t*t end
    local lo,hi=0,1
    for _=1,14 do
        local t=(lo+hi)/2
        if bez(t,c[1],c[3])<x then lo=t else hi=t end
    end
    return bez((lo+hi)/2,c[2],c[4])
end
local function timeline(node,p,own,onCleanup)
    local frames=p.frames
    local length=frames[#frames].ms
    local pos,rotation=node.Position,node.Rotation
    local scale=node:FindFirstChildWhichIsA("UIScale")
    if not scale then scale=new("UIScale",node,"SwissUI_FxScale");own(scale) end
    local startScale=scale.Scale
    local alpha={}
    local function collect(child)
        if child:IsA("CanvasGroup") then
            table.insert(alpha,{child,"GroupTransparency",child.GroupTransparency})
            return
        end
        local function prop(key) table.insert(alpha,{child,key,child[key]}) end
        if child:IsA("GuiObject") then prop("BackgroundTransparency") end
        if child:IsA("ImageLabel") or child:IsA("ImageButton") or child:IsA("ViewportFrame") then prop("ImageTransparency") end
        if child:IsA("TextLabel") or child:IsA("TextButton") or child:IsA("TextBox") then prop("TextTransparency");prop("TextStrokeTransparency") end
        if child:IsA("UIStroke") then prop("Transparency") end
        for _,v in child:GetChildren() do collect(v) end
    end
    for _,frame in frames do
        if frame.opacity and frame.opacity~=1 then collect(node);break end
    end
    onCleanup(function()
        if not node.Parent then return end
        node.Position=pos;node.Rotation=rotation;scale.Scale=startScale
        for _,a in alpha do if a[1].Parent then a[1][a[2]]=a[3] end end
    end)
    return function(ms)
        local t=math.min(ms,length)
        if p.loop then
            t=ms%length
            if p.alternate and math.floor(ms/length)%2==1 then t=length-t end
        end
        local i=2
        while i<#frames and t>frames[i].ms do i+=1 end
        local a,b=frames[i-1],frames[i]
        local r=ease((t-a.ms)/(b.ms-a.ms),p.curve)
        local function get(k,d) return (a[k] or d)*(1-r)+(b[k] or d)*r end
        local factor=math.max(0,get("scale",1))
        local delta=Vector2.new(.5,.5)-node.AnchorPoint
        local rel=delta*(1-factor)
        local size=node.Size
        node.Position=pos+UDim2.new(size.X.Scale*rel.X,get("x",0)+size.X.Offset*rel.X,
            size.Y.Scale*rel.Y,get("y",0)+size.Y.Offset*rel.Y)
        node.Rotation=rotation+get("rotation",0)
        scale.Scale=startScale*factor
        local opacity=math.clamp(get("opacity",1),0,1)
        for _,a in alpha do if a[1].Parent then a[1][a[2]]=1-(1-a[3])*opacity end end
        return not p.loop and ms>=length
    end
end
local function chart(layer,p,connect)
    local vals=p.values
    local count=#vals
    local rgb,track=color(p.color),color(p.track)
    local bar,segments={},{}
    local function line(parent,col,z)
        local it=box(parent,"Line",col,z)
        it.AnchorPoint=Vector2.new(.5,.5)
        round(it)
        return it
    end
    local function segment(it,a,b,width)
        local middle=(a+b)/2
        local delta=b-a
        it.Position=UDim2.fromScale(middle.X,middle.Y)
        local pixels=delta*layer.AbsoluteSize
        it.Rotation=math.deg(math.atan2(pixels.Y,pixels.X))
        it.Size=UDim2.fromOffset(pixels.Magnitude+width,width)
    end
    if p.type=="bars" then
        for i=1,count do
            local rail=box(layer,"Bar",track,0,UDim2.fromScale(.68/count,1),UDim2.fromScale((i-.84)/count,0))
            round(rail)
            local fill=box(rail,"Value",rgb,1,UDim2.fromScale(1,0),UDim2.fromScale(0,1))
            fill.AnchorPoint=Vector2.new(0,1)
            round(fill)
            bar[i]=fill
        end
    elseif p.type=="line" then
        for i=1,count-1 do segments[i]=line(layer,rgb,1) end
    elseif p.type=="progress" then
        local rail=box(layer,"Rail",track,0,UDim2.new(1,0,0,p.stroke),UDim2.fromScale(0,.5))
        rail.AnchorPoint=Vector2.new(0,.5);round(rail)
        bar[1]=box(rail,"Value",rgb,1);round(bar[1])
    else
        for i=1,90 do segments[i]=line(layer,track,0) end
    end
    local current=0
    local function update(t)
        local w,h=math.max(1,layer.AbsoluteSize.X),math.max(1,layer.AbsoluteSize.Y)
        local pen=math.min(p.stroke,w*.4,h*.4)
        local function value(i) return vals[i]*t/p.max end
        if p.type=="bars" then
            for i,fill in bar do fill.Size=UDim2.fromScale(1,value(i)) end
        elseif p.type=="progress" then
            bar[1].Parent.Size=UDim2.new(1,0,0,pen)
            bar[1].Size=UDim2.fromScale(value(1),1)
        elseif p.type=="line" then
            local function point(i)
                return Vector2.new((pen*.5+(w-pen)*(i-1)/(count-1))/w,(h-pen*.5-(h-pen)*value(i))/h)
            end
            for i,part in segments do segment(part,point(i),point(i+1),pen) end
        else
            local radius=(math.min(w,h)-pen)/2
            local function point(i)
                local a=tau*i/#segments
                return Vector2.new(.5+math.sin(a)*radius/w,.5-math.cos(a)*radius/h)
            end
            for i,part in segments do
                local filled=i-.5<=#segments*value(1)
                part.BackgroundColor3=if filled then rgb else track
                part.ZIndex=if filled then 1 else 0
                segment(part,point(i-1),point(i),pen)
            end
        end
    end
    connect(layer:GetPropertyChangedSignal("AbsoluteSize"),function() update(current) end)
    if p.interactive then
        local tip=new("TextLabel",layer,"Tooltip",{TextColor3=white,BackgroundColor3=color("#09142e"),
            TextSize=13,Font=Enum.Font.GothamBold,Size=UDim2.new(0,96,0,23),Visible=false,TextTruncate=Enum.TextTruncate.AtEnd,
            ZIndex=5,AnchorPoint=Vector2.new(.5,0),BorderSizePixel=0})
        round(tip,UDim.new(0,6))
        local selected=nil
        local function highlight(x)
            local w=math.max(layer.AbsoluteSize.X,1)
            local u=math.clamp((x-layer.AbsolutePosition.X)/w,0,1)
            local index=if p.type=="line" then math.round(u*(count-1))+1 elseif p.type=="bars" then math.min(count,math.floor(u*count)+1) else 1
            if p.type=="bars" then
                if selected then bar[selected].BackgroundColor3=rgb end
                bar[index].BackgroundColor3=white
            end
            selected=index
            tip.Text=(if p.labels and p.labels[index] then p.labels[index].."  " else "")..tostring(vals[index])
            local size=math.min(96,w)
            tip.Size=UDim2.fromOffset(size,23)
            tip.Position=UDim2.fromScale(math.clamp(u,size/(2*w),1-size/(2*w)),0)
            tip.Visible=true
        end
        local function clear()
            if p.type=="bars" and selected then bar[selected].BackgroundColor3=rgb end
            tip.Visible=false
        end
        connect(layer.MouseMoved,highlight)
        connect(layer.MouseLeave,clear)
        connect(layer.InputBegan,function(input)
            if input.UserInputType==Enum.UserInputType.Touch then highlight(input.Position.X) end
        end)
        connect(layer.InputEnded,function(input)
            if input.UserInputType==Enum.UserInputType.Touch then clear() end
        end)
    end
    return function(ms)
        current=if p.duration==0 then 1 else 1-(1-math.min(1,ms/p.duration))^3
        update(current)
        return ms>=p.duration
    end
end

local function wedge(world,a,b,c,col)
    -- Two right triangles cover an arbitrary triangle, including oblique faces.
    local ab,bc,ca=b-a,c-b,a-c
    if ab.Magnitude>bc.Magnitude and ab.Magnitude>ca.Magnitude then a,c=c,a
    elseif ca.Magnitude>bc.Magnitude then a,b=b,a end
    local normal=(c-a):Cross(b-a)
    if normal.Magnitude<1e-7 then return end
    normal=normal.Unit
    local back=(c-b).Unit
    local up=back:Cross(normal)
    local height=math.abs((b-a):Dot(up))
    for i,v in {b,c} do
        local length=math.abs((v-a):Dot(back))
        if length>.001 then
            local dir=if i==1 then 1 else -1
            new("WedgePart",world,"Face",{Anchored=true,CanCollide=false,Color=col,Material=Enum.Material.SmoothPlastic,
                Size=Vector3.new(.001,height,length),CFrame=CFrame.fromMatrix((v+a)/2,normal*dir,up,back*dir)})
        end
    end
end
-- Begin SwissUI Player
-- Mount the bind rig in Workspace or in a WorldModel. Destroy the returned rig after use.
local function makePlayer(data,parent,animationId)
    local rig=Instance.new("Model")
    rig.Name="SwissUI_Animation"
    local parts,motors={},{}
    local function part(name,root)
        local p=Instance.new("Part")
        p.Size=Vector3.new(.1,.1,.1)
        p.Name=name
        p.Anchored=root
        p.CanCollide=false
        p.CanTouch=false
        p.CanQuery=false
        p.Massless=true
        p.Transparency=1
        p.Parent=rig
        return p
    end
    parts[0]=part(data.root,true)
    rig.PrimaryPart=parts[0]
    for i,name in data.bones do parts[i]=part(name,false) end
    for i,parentIndex in data.parents do
        local motor=Instance.new("Motor6D")
        motor.Name=data.bones[i]
        motor.Part0=parts[parentIndex]
        motor.Part1=parts[i]
        motor.C0=CFrame.new(table.unpack(data.offsets[i]))
        motor.Parent=motor.Part0
        motors[i]=motor
    end
    local controller=Instance.new("AnimationController",rig)
    local animator=Instance.new("Animator",controller)
    local animation=Instance.new("Animation",controller)
    rig.Parent=parent
    local ok,track=pcall(function()
        animation.AnimationId=animationId
        return animator:LoadAnimation(animation)
    end)
    if not ok then rig:Destroy();error(track) end
    track:Play(0)
    return rig,track,motors
end
-- End SwissUI Player

-- Reconstruct skin matrices from the exact Motor6D hierarchy used by the exporter.
local function trackDriver(world,rig,id)
    local rest={[0]=CFrame.identity}
    for i,v in rig.bind do
        rest[i]=CFrame.new(v[4],v[8],v[12],v[1],v[2],v[3],v[5],v[6],v[7],v[9],v[10],v[11])
    end
    local offsets={}
    for i,parent in rig.parents do offsets[i]={rest[parent]:ToObjectSpace(rest[i]):GetComponents()} end
    local data={root="SwissUI_Root",bones=rig.bones,parents=rig.parents,offsets=offsets}
    local model,track,motors=makePlayer(data,world,id)
    world:SetAttribute("AnimationId",id)
    local start=os.clock()
    local active,rate=false,nil
    local current={}
    local function pose(i)
        if not current[i] then
            local motor=motors[i]
            current[i]=pose(rig.parents[i])*motor.C0*motor.Transform
        end
        return current[i]
    end
    return function(palette,elapsed,playing,speed,loop,reset,selected)
        if not model.Parent then return false end
        if track.Length==0 then
            if os.clock()-start>10 then
                world:SetAttribute("AnimationError","Animation nicht geladen. Berechtigung prüfen.")
                model:Destroy()
            end
            return false
        end
        if not selected then
            if active then track:AdjustSpeed(0);active=false;rate=nil end
            return false
        end
        if not active or reset then
            if not track.IsPlaying then track:Play(0);rate=nil end
            track.TimePosition=math.min(elapsed*.001,track.Length-.0001)
            active=true
        end
        if track.Looped~=loop then track.Looped=loop end
        local nextRate=if playing then speed else 0
        if rate~=nextRate then track:AdjustSpeed(nextRate);rate=nextRate end
        if not track.IsPlaying then return false end
        table.clear(current)
        current[0]=CFrame.identity
        for i in rig.bones do
            local c=pose(i)*rest[i]:Inverse()
            local x,y,z,xx,xy,xz,yx,yy,yz,zx,zy,zz=c:GetComponents()
            local j=(i-1)*12
            palette[j+1],palette[j+2],palette[j+3],palette[j+4]=xx,xy,xz,x
            palette[j+5],palette[j+6],palette[j+7],palette[j+8]=yx,yy,yz,y
            palette[j+9],palette[j+10],palette[j+11],palette[j+12]=zx,zy,zz,z
        end
        return true
    end
end

-- Palettes are joint transforms in the normalised bind space. Every point keeps
-- its original position, so poses can be sought or looped without drift.
local function animateRig(world,p,mesh,points,edit,ids)
    local rig=mesh.rig
    local clip=rig.clips[(p.clip or 0)+1]
    local bound=clip
    local driver
    if p.animationId and p.animationId~="" then
        local ok,result=pcall(trackDriver,world,rig,p.animationId)
        if ok then driver=result else world:SetAttribute("AnimationError",tostring(result):sub(1,160)) end
    end
    world:SetAttribute("Driver","Embedded")
    world:SetAttribute("Clip",clip.name)
    world:SetAttribute("Bones",#rig.bones)
    world:SetAttribute("DurationMs",clip.duration)
    world:SetAttribute("Playing",p.playing~=false)
    world:SetAttribute("Loop",p.loop~=false)
    world:SetAttribute("Speed",p.speed or 1)
    world:SetAttribute("StartMs",p.startMs or 0)
    local elapsed,previous,seek=p.startMs or 0,nil,p.startMs or 0
    local palette=table.create(#rig.bones*12)
    local last=-math.huge
    local interval=if #mesh.points>5000 then 1000/20 else 1000/30
    return function(ms)
        local target=world:GetAttribute("Clip")
        if target~=clip.name then
            for _,candidate in rig.clips do
                if candidate.name==target then
                    clip=candidate
                    world:SetAttribute("DurationMs",clip.duration)
                    previous=nil
                    break
                end
            end
        end
        local requested=tonumber(world:GetAttribute("StartMs")) or 0
        local playing=world:GetAttribute("Playing")==true
        local reset=not previous or ms<previous or requested~=seek
        if reset then
            seek=requested
            elapsed=math.clamp(seek,0,clip.duration)
            last=-math.huge
        elseif playing then
            elapsed+=(ms-previous)*math.clamp(tonumber(world:GetAttribute("Speed")) or 1,.05,4)
            if world:GetAttribute("Loop") then elapsed%=clip.duration else elapsed=math.min(elapsed,clip.duration) end
        end
        previous=ms
        local t=elapsed
        if (t==last and not driver) or (playing and t>last and t-last<interval-.1 and t<clip.duration) then return end
        last=t
        local f=t/clip.duration*(#clip.frames-1)
        local k=math.min(#clip.frames-1,math.floor(f)+1)
        local a,b,r=clip.frames[k],clip.frames[k+1],f-k+1
        local native=driver and driver(palette,t,playing,math.clamp(tonumber(world:GetAttribute("Speed")) or 1,.05,4),
            world:GetAttribute("Loop"),reset,clip==bound)
        local mode=if native then "Animator" else "Embedded"
        if world:GetAttribute("Driver")~=mode then world:SetAttribute("Driver",mode) end
        if not native then
            for i,v in a do palette[i]=v+(b[i]-v)*r end
        end
        for i,row in rig.weights do
            if #row==0 then continue end
            local point=points[i-1]
            local x,y,z=point.X,point.Y,point.Z
            local X,Y,Z=0,0,0
            for j=1,#row,2 do
                local base=(row[j]-1)*12
                local w=row[j+1]
                X+=w*(palette[base+1]*x+palette[base+2]*y+palette[base+3]*z+palette[base+4])
                Y+=w*(palette[base+5]*x+palette[base+6]*y+palette[base+7]*z+palette[base+8])
                Z+=w*(palette[base+9]*x+palette[base+10]*y+palette[base+11]*z+palette[base+12])
            end
            edit:SetPosition(ids[i-1],Vector3.new(X,Y,Z))
        end
    end
end

local function pixels(tex)
    return game:GetService("EncodingService"):Base64Decode(buffer.fromstring(tex.rgba))
end

local function imageContent(tex,own,ao,base)
    local size=Vector2.new(tex.width,tex.height)
    local raw=if tex.rgba then pixels(tex) else buffer.create(tex.width*tex.height*4)
    if not tex.rgba then
        local packed=math.round(base.R*255)+math.round(base.G*255)*256+math.round(base.B*255)*65536+4278190080
        for i=0,buffer.len(raw)-1,4 do buffer.writeu32(raw,i,packed) end
    end
    if ao then
        -- SurfaceAppearance has no AO input. Bake occlusion into the colour pixels.
        local mask=pixels(ao)
        for y=0,tex.height-1 do
            local row=math.floor(y*ao.height/tex.height)*ao.width
            for x=0,tex.width-1 do
                local a=buffer.readu8(mask,4*(row+math.floor(x*ao.width/tex.width)))/255
                local i=4*(y*tex.width+x)
                for j=i,i+2 do buffer.writeu8(raw,j,math.round(buffer.readu8(raw,j)*a)) end
            end
        end
    end
    local image=AssetService:CreateEditableImage({Size=size})
    assert(image,"Image memory budget")
    own(image)
    image:WritePixelsBuffer(Vector2.zero,size,raw)
    return Content.fromObject(image)
end

local function applyTexture(obj,tex,own)
    obj.TextureContent=imageContent(tex,own)
    obj.Color=white
end

local function applySurface(obj,mesh,own,base)
    local maps=mesh.pbr
    local tex=mesh.texture or {width=if maps.ao then maps.ao.width else 1,height=if maps.ao then maps.ao.height else 1}
    local inputs={ColorMap=imageContent(tex,own,maps.ao,base)}
    for k,key in {normal="NormalMap",roughness="RoughnessMap",metalness="MetalnessMap",emissive="EmissiveMask"} do
        if maps[k] then inputs[key]=imageContent(maps[k],own) end
    end
    local surface=AssetService:CreateSurfaceAppearanceAsync(inputs)
    assert(surface,"SurfaceAppearance unavailable")
    if maps.emissive then
        surface.EmissiveStrength=1.5
        surface.EmissiveTint=white
    end
    surface.AlphaMode=Enum.AlphaMode.Transparency
    surface.Parent=obj
    obj.Color=white
end

local function geometry(world,p,own,alive)
    local base,accent=color(p.color),color(p.accent)
    local ink,glass=color("#172135"),color("#375574")
    local function part(x,y,z,sx,sy,sz,c,shape,rotation)
        return new("Part",world,"Detail",{Anchored=true,CanCollide=false,Color=c,Material=Enum.Material.SmoothPlastic,
            Shape=shape or Enum.PartType.Block,Size=Vector3.new(sx,sy,sz),CFrame=CFrame.new(x,y,z)*(rotation or CFrame.identity)})
    end
    if p.model=="avatar" then
        part(0,1.25,0,1.04,1,.98,accent)
        part(0,.1,0,1.42,1.25,.8,base)
        part(0,1.76,0,1.14,.25,1.08,base)
        part(0,1.63,.55,1.16,.1,.6,base)
        for _,k in {-1,1} do
            part(k*.36,-1.13,0,.66,1.2,.72,ink)
            part(k*.36,-1.68,.07,.68,.25,.92,accent)
            part(k*1,.18,0,.55,1.05,.77,base)
            part(k*1,-.48,0,.5,.36,.7,accent)
            part(k*.18,1.23,.501,.08,.15,.03,ink)
        end
    elseif p.model=="vehicle" then
        part(0,-.15,0,4.4,.74,1.9,base)
        part(-.25,.5,0,2.15,.6,1.74,glass)
        part(-.25,.83,0,2.26,.12,1.81,base)
        part(0,-.57,0,4.36,.15,1.94,ink)
        part(2.2,-.26,0,.05,.2,.94,ink)
        for _,k in {-1,1} do
            part(2.2,.01,k*.66,.06,.18,.46,accent)
            part(-2.2,.01,k*.63,.06,.17,.54,color("#FF3333"))
            part(-.4,.5,k*.88,.12,.6,.06,base)
            part(.5,.34,k*.99,.31,.13,.23,base)
            part(1.53,.229,k*.15,1.26,.025,.19,accent)
            part(0,-.32,k*.96,2,.08,.02,accent)
            for _,x in {-1.42,1.42} do
                local function wheel(radius,z,width,fill)
                    part(x,-.52,z*k,width,radius*2,radius*2,fill,Enum.PartType.Cylinder,CFrame.Angles(0,math.pi/2,0))
                end
                wheel(.49,.91,.37,ink);wheel(.31,1.10,.03,color("#CFD8EF"));wheel(.16,1.12,.02,ink);wheel(.08,1.14,.02,accent)
            end
        end
    elseif p.model=="item" then
        local function ring(i,r,y) return Vector3.new(r*math.cos(tau*i/8),y,r*math.sin(tau*i/8)) end
        for i=0,7 do
            local a,b=ring(i,1.42,.45),ring(i+1,1.42,.45)
            local c,d=ring(i+1,.88,1.13),ring(i,.88,1.13)
            local face=if i%2==0 then accent else base
            wedge(world,a,b,c,face);wedge(world,a,d,c,face)
            wedge(world,a,b,Vector3.new(0,-1.52,0),base)
            wedge(world,c,d,Vector3.new(0,1.13,0),accent)
        end
    else
        local mesh=p.mesh
        local animate
        local points={}
        for i,v in mesh.points do points[i-1]=Vector3.new(v[1],v[2],v[3]) end
        local ok,err=pcall(function()
            local edit=AssetService:CreateEditableMesh()
            assert(edit,"Mesh memory budget")
            own(edit)
            local ids,colors,uvs={},{},{}
            for i,v in points do
                ids[i]=edit:AddVertex(v)
                if mesh.texture or mesh.pbr then
                    local uv=mesh.uv[i+1]
                    uvs[i]=edit:AddUV(Vector2.new(uv[1],uv[2]))
                end
            end
            for i,indices in mesh.faces do
                local a,b,c=ids[indices[1]],ids[indices[2]],ids[indices[3]]
                local face=edit:AddTriangle(a,b,c)
                local normal=edit:AddNormal()
                edit:SetFaceNormals(face,{normal,normal,normal})
                if mesh.texture or mesh.pbr then
                    edit:SetFaceUVs(face,{uvs[indices[1]],uvs[indices[2]],uvs[indices[3]]})
                elseif mesh.colors then
                    local key=mesh.colors[i]
                    colors[key]=colors[key] or edit:AddColor(color(key),1)
                    local id=colors[key]
                    edit:SetFaceColors(face,{id,id,id})
                end
            end
            local obj=AssetService:CreateMeshPartAsync(Content.fromObject(edit))
            if not alive() or not world.Parent then obj:Destroy();return end
            obj.Anchored=true;obj.CanCollide=false;obj.Color=if mesh.colors then white else base
            obj.Name="ImportedMesh";obj.Material=Enum.Material.SmoothPlastic
            pcall(function() obj.DoubleSided=true end)
            local pbr=false
            if mesh.pbr then
                local okPbr,problem=pcall(applySurface,obj,mesh,own,base)
                if not alive() or not world.Parent then obj:Destroy();return end
                pbr=okPbr
                world:SetAttribute("PBR",pbr)
                if pbr then
                    new("Sky",world.Parent,"Reflections")
                    if mesh.texture then world:SetAttribute("Texture",table.concat(mesh.texture.names,", ")) end
                else
                    world:SetAttribute("PBRError",tostring(problem):sub(1,180))
                    warn("SwissUI PBR: "..tostring(problem))
                end
            end
            if not pbr and mesh.texture then
                local applied,problem=pcall(applyTexture,obj,mesh.texture,own)
                if applied then
                    world:SetAttribute("Texture",table.concat(mesh.texture.names,", "))
                else
                    world:SetAttribute("TextureError",tostring(problem):sub(1,180))
                    warn("SwissUI Textur: "..tostring(problem))
                end
            end
            if mesh.rig then animate=animateRig(world,p,mesh,points,edit,ids) end
            obj.Parent=world
            world:SetAttribute("Mode","EditableMesh")
        end)
        if not ok and alive() then
            world:SetAttribute("Fallback",tostring(err):sub(1,180))
            if mesh.fallback then
                mesh=mesh.fallback
                points={}
                for i,v in mesh.points do points[i-1]=Vector3.new(v[1],v[2],v[3]) end
            end
            if #mesh.faces>1000 then error("Mesh-API nicht verfügbar. Für das Ersatzmodell auf maximal 1000 Dreiecke reduzieren.") end
            for i,v in mesh.faces do
                wedge(world,points[v[1]],points[v[2]],points[v[3]],if mesh.colors then color(mesh.colors[i]) else base)
            end
            world:SetAttribute("Mode","WedgePart")
        end
        world:SetAttribute("Faces",#mesh.faces)
        return animate
    end
end
local function model(layer,p,connect,own,alive)
    local input=game:GetService("UserInputService")
    local viewport=new("ViewportFrame",layer,"Orbit",{Size=UDim2.fromScale(1,1),BackgroundTransparency=1,
        Ambient=Color3.fromRGB(175,179,200),LightColor=Color3.fromRGB(255,243,222),
        LightDirection=Vector3.new(.5,-.85,-.5),Active=p.drag})
    local world=new("WorldModel",viewport,"Preview")
    local camera=new("Camera",viewport,"Camera")
    viewport.CurrentCamera=camera
    local yaw,pitch=0,0
    local last,drag
    if p.drag then
        connect(viewport.InputBegan,function(e)
            if e.UserInputType==Enum.UserInputType.MouseButton1 or e.UserInputType==Enum.UserInputType.Touch then
                last=e.Position;drag=e
            end
        end)
        connect(input.InputEnded,function(e)
            if drag==e or e.UserInputType==Enum.UserInputType.MouseButton1 then drag=nil end
        end)
        connect(input.InputChanged,function(e)
            if drag and (e==drag or (drag.UserInputType==Enum.UserInputType.MouseButton1 and e.UserInputType==Enum.UserInputType.MouseMovement)) then
                local d=e.Position-last
                yaw+=d.X*.7;pitch=math.clamp(pitch+d.Y*.5,-85-p.pitch,85-p.pitch)
                last=e.Position
            end
        end)
    end
    local animate
    local function pose(ms)
        if animate then animate(ms) end
        local size=viewport.AbsoluteSize
        local aspect=math.max(1,size.X)/math.max(1,size.Y)
        local span=if p.model=="vehicle" then math.max(3.75,5.7/aspect) else (if p.model=="item" then 3.55 else 4.55)*math.max(1,1/aspect)
        local angle=math.rad(p.yaw+yaw+p.spin*.001*ms)
        local tilt=math.rad(p.pitch+pitch)
        camera.FieldOfView=math.clamp(math.deg(2*math.atan(span/(26*p.zoom))),1,115)
        camera.CFrame=CFrame.Angles(0,-angle,0)*CFrame.Angles(-tilt,0,0)*CFrame.new(0,0,13)
    end
    pose(0)
    task.spawn(function()
        local ok,err=pcall(geometry,world,p,own,alive)
        if ok then animate=err end
        if not ok and alive() then
            warn("SwissUI 3D: "..tostring(err))
            layer:SetAttribute("Error",tostring(err):sub(1,200))
            new("TextLabel",viewport,"ModelError",{Size=UDim2.fromScale(1,1),BackgroundTransparency=1,
                TextColor3=white,TextWrapped=true,TextSize=13,Text="3D-Modell konnte nicht geladen werden"})
        end
    end)
    return pose
end

-- The same settings are used for mouse, touch activation and gamepad selection.
local function audio(root,p,connect,own,settings)
    local pool={}
    local pitch=({soft=1,wood=.72,bell=1.45,arcade=1.82})[p.preset]
    local function emit(kind)
        if not p[kind] or p.volume<=0 then return end
        local s=pool[kind]
        if not s then
            s=new("Sound",root,"SwissUI_"..kind,{SoundId="rbxasset://sounds/volume_slider.ogg",
                Volume=p.volume,PlaybackSpeed=pitch*({hover=1.32,click=1,menu=.76})[kind]})
            pool[kind]=s;own(s)
        end
        s:Stop();s:Play()
    end
    local last=-1
    local function menu()
        if os.clock()-last<.075 then return end
        last=os.clock()
        emit("menu")
    end
    local function visit(obj)
        local nested=settings[obj:GetAttribute("rui_id")]
        if obj~=root and nested and nested.sound then return end
        if obj:IsA("GuiButton") then
            connect(obj.MouseEnter,function()emit("hover")end)
            connect(obj.SelectionGained,function()emit("hover")end)
            connect(obj.Activated,function()emit("click")end)
        elseif obj:IsA("ScreenGui") then
            connect(obj:GetPropertyChangedSignal("Enabled"),menu)
        elseif obj:IsA("GuiObject") and obj:FindFirstChildWhichIsA("GuiButton",true) then
            connect(obj:GetPropertyChangedSignal("Visible"),menu)
        end
        for _,child in obj:GetChildren() do visit(child) end
    end
    visit(root)
end

local function mount(root,settings)
    local alive=true
    local connections,objects,jobs,cleanup={},{},{},{}
    local function own(it) if alive then table.insert(objects,it) else it:Destroy() end end
    local function connect(signal,fn) table.insert(connections,signal:Connect(fn)) end
    local function onCleanup(fn) table.insert(cleanup,fn) end
    local function stop()
        if not alive then return end
        alive=false
        for _,c in connections do c:Disconnect() end
        for _,fn in cleanup do pcall(fn) end
        for i=#objects,1,-1 do objects[i]:Destroy() end
        table.clear(objects);table.clear(jobs)
    end
    local function add(node,fn)
        if fn then table.insert(jobs,{target=node,draw=fn}) end
    end
    local nodes=root:GetDescendants()
    table.insert(nodes,1,root)
    local function attach(node,p)
        if p.sound then audio(node,p.sound,connect,own,settings) end
        for i,kind in {"material","texture","particles","model","chart"} do
            local options=p[kind]
            if not options then continue end
            local layer=box(node,"SwissUI_"..kind,nil,i-6)
            own(layer)
            local corner=node:FindFirstChildWhichIsA("UICorner")
            if corner then round(layer,corner.CornerRadius) end
            if kind=="material" then material(layer,options,own)
            elseif kind=="texture" then pattern(layer,options,own)
            elseif kind=="particles" then add(node,particles(layer,options))
            elseif kind=="model" then add(node,model(layer,options,connect,own,function()return alive end))
            elseif kind=="chart" then add(node,chart(layer,options,connect)) end
        end
    end
    local function begin()
        if not alive then return end
        for _,node in nodes do
            local fx=settings[node:GetAttribute("rui_id")]
            if fx and node.Parent then
                local ok,err=pcall(attach,node,fx)
                if not ok then warn("SwissUI FX "..node.Name..": "..tostring(err)) end
            end
        end
        for _,node in nodes do
            local fx=settings[node:GetAttribute("rui_id")]
            if fx and fx.timeline and node.Parent then add(node,timeline(node,fx.timeline,own,onCleanup)) end
        end
        local function tick()
            local now=os.clock()
            for _,job in jobs do
                if not visible(job.target) then
                    job.start=nil;job.done=false
                elseif not job.done then
                    job.start=job.start or now
                    job.done=job.draw(1000*(now-job.start))
                end
            end
        end
        if #jobs>0 then tick();connect(RunService.RenderStepped,tick) end
    end
    connect(root.Destroying,stop)
    task.defer(begin)
    return stop
end
return mount
