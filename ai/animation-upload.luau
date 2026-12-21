local ok,status,id=pcall(function()
    return game:GetService("AssetService"):CreateAssetAsync(sequence,Enum.AssetType.Animation,{
        CreatorId=creator,CreatorType=Enum.AssetCreatorType.User,Name=sequence.Name,
        Description="SwissUI Studio"})
end)
sequence:Destroy()
local http=game:GetService("HttpService")
if ok and status==Enum.CreateAssetResult.Success then
    return http:JSONEncode({ok=true,id=tostring(id)})
end
return http:JSONEncode({ok=false,uncertain=not ok,error=tostring(status).." "..tostring(id)})
