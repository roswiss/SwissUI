local sequence=Instance.new("KeyframeSequence")
sequence.Name=data.name
sequence.Loop=data.loop
sequence.Priority=Enum.AnimationPriority.Action
for i,frame in data.frames do
    local key=Instance.new("Keyframe")
    key.Time=data.duration*(i-1)/(#data.frames-1)
    local root=Instance.new("Pose")
    root.Name=data.root
    root.Parent=key
    local poses={[0]=root}
    for j,transform in frame do
        local pose=Instance.new("Pose")
        pose.Name=data.bones[j]
        pose.Weight=1
        pose.CFrame=CFrame.new(table.unpack(transform))
        poses[j]=pose
    end
    for j,parent in data.parents do poses[j].Parent=poses[parent] end
    key.Parent=sequence
end
