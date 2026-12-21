--!strict
-- Session-only image objects for a local, unpublished test place.
local LocalImages = {}
local BLOCK = 384 * 1024

function LocalImages.load(images: any, http: any): any
    local encoding = game:GetService("EncodingService")
    local service = game:GetService("AssetService")
    local left, count = 48 * 1024 * 1024, 0
    local cache: {[string]: any} = {}
    local result: {[string]: any} = {}
    local ok, message = pcall(function()
        for key, info in images do
            count += 1
            assert(count <= 64, "Too many local images")
            local hash, w, h = info.hash, info.width, info.height
            assert(#hash == 64 and string.match(hash,"^[a-f0-9]+$"), "Invalid image hash")
            assert(w >= 1 and w <= 1024 and h >= 1 and h <= 1024 and w%1 == 0 and h%1 == 0, "Invalid image size")
            local id = hash .. ":" .. tostring(w) .. "x" .. tostring(h)
            if not cache[id] then
                local size = w*h*4
                left -= size
                assert(left >= 0, "Image data exceeds limit")
                local data = buffer.create(size)
                for offset = 0, size-1, BLOCK do
                    local received, packet = http.post("/api/studio/pixels", nil, {hash=hash, offset=offset})
                    assert(received, "Missing local image data for " .. key .. " · " .. tostring(packet))
                    local raw = encoding:Base64Decode(buffer.fromstring(packet.data))
                    assert(buffer.len(raw)==math.min(BLOCK,size-offset), "Incomplete image data")
                    buffer.copy(data,offset,raw)
                end
                local dimensions = Vector2.new(w,h)
                local image = service:CreateEditableImage({Size=dimensions})
                assert(image,"No image memory available")
                cache[id] = image
                image:WritePixelsBuffer(Vector2.zero,dimensions,data)
            end
            result[key] = Content.fromObject(cache[id])
        end
    end)
    if not ok then
        for _, image in cache do image:Destroy() end
        error(tostring(message),0)
    end
    return result
end

return LocalImages
