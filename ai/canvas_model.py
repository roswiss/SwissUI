"""Local rig and texture conversion. Keep the normalised mesh inside the design document."""
import base64
import json
from pathlib import Path
import re
import subprocess

import rui_core as core
from rui_canvas import num, require

FORMATS = {"obj", "stl", "gltf", "glb", "fbx", "ply", "dae", "3ds", "off", "x", "3mf", "blend", "ase", "lwo"}
LIMIT = 8 * 1024 * 1024
MAX_FACES = 12000


PBR_KEYS={"normal","roughness","metalness","emissive","ao","orm"}
PBR_SUFFIX={"normal":"normal","normalgl":"normal","nrm":"normal","roughness":"roughness",
            "rough":"roughness","metalness":"metalness","metallic":"metalness","metal":"metalness",
            "emissive":"emissive","emission":"emissive","ao":"ao","occlusion":"ao","orm":"orm"}


def read_image(data, limit):
    from io import BytesIO
    from PIL import Image
    try:
        with Image.open(BytesIO(data),formats=["PNG","JPEG","WEBP"]) as pic:
            require(pic.width*pic.height<=16777216,"Textur auf maximal 16 Megapixel verkleinern.")
            pic.thumbnail((limit,limit),Image.Resampling.LANCZOS)
            return pic.convert("RGBA")
    except (OSError,ValueError,Image.DecompressionBombError) as exc:
        raise core.RuiError("Textur als gültiges PNG, JPEG oder WebP angeben.") from exc


def pbr_files(images, mapping, override):
    require(isinstance(mapping,dict) and mapping.keys()<=PBR_KEYS, "Ungültige PBR-Karte")
    require(all(isinstance(f,str) and f in images and f!=override for f in mapping.values()),"PBR-Datei fehlt oder ist zugleich Farbtextur")
    roles=dict(mapping)
    for n in images:
        if n==override or n in mapping.values():continue
        suffix=re.split(r"[ ._-]",Path(n).stem.lower())[-1]
        key=PBR_SUFFIX.get(suffix)
        if key:
            require(key not in roles, "Mehrere PBR-Dateien für "+key)
            roles[key]=n
    require("orm" not in roles or not {"ao","roughness","metalness"}.intersection(roles),
            "ORM oder getrennte AO-, Rauheits- und Metallkarten wählen")
    return roles


def pack_pbr(mesh,images,roles):
    if not roles:return
    require(mesh.get("uv"),"PBR benötigt UV-Koordinaten")
    require(len(mesh.get("texture",{}).get("names",[]))<=1,"PBR benötigt ein gemeinsames UV-Layout mit höchstens einer Farbtextur")
    mesh["pbr"]=decode_maps(images,roles)


def decode_maps(images,roles):
    from PIL import Image
    result={}
    for role,n in roles.items():
        img=read_image(images[n],384)
        channels=[("ao",0),("roughness",1),("metalness",2)] if role=="orm" else [(role,None)]
        for key,index in channels:
            if key=="normal":
                pic=img
            else:
                gray=img.convert("L") if index is None else img.getchannel(index)
                pic=Image.merge("RGBA",(gray,gray,gray,Image.new("L",gray.size,255)))
            result[key]={"width":pic.width,"height":pic.height,"rgba":base64.b64encode(pic.tobytes()).decode("ascii"),"names":[n]}
    return result


def map_patch(role, name=None, data=None):
    require(role in PBR_KEYS,"Unbekannte Materialkarte")
    if name is None:
        return {key:None for key in (("ao","roughness","metalness") if role=="orm" else (role,))}
    require(isinstance(name,str) and 0<len(name)<=255 and Path(name).suffix.lower() in (".png",".jpg",".jpeg",".webp")
            and not any(c in name for c in "/\\:\0") and data and len(data)<=LIMIT, "Bild als PNG, JPEG oder WebP bis 8 MiB wählen")
    return decode_maps({name:data},{role:name})


def change_maps(args,thread):
    import rui_canvas
    file=args.get("file")
    require((args.get("remove",False) is True and file is None) or
            (args.get("remove",False) is False and isinstance(file,str)),"file oder remove:true angeben")
    if file is not None:
        path=Path(core.resolve(file))
        require(path.is_file() and path.stat().st_size<=LIMIT,"Karte auf maximal 8 MiB verkleinern")
        patch=map_patch(args["role"],path.name,path.read_bytes())
    else:
        patch=map_patch(args["role"])
    return rui_canvas.dispatch("rui_fx",{**args,"kind":"model","value":{"materialMaps":patch}},thread)


def validate_bind(rig,count):
    if "parents" not in rig and "bind" not in rig:return
    parents=rig.get("parents")
    bind=rig.get("bind")
    require(isinstance(parents,list) and len(parents)==count and all(type(p) is int and 0<=p<=count for p in parents),
            "Ungültige Gelenkhierarchie")
    require(isinstance(bind,list) and len(bind)==count and all(isinstance(m,list) and len(m)==12 and
            all(abs(num(v))<=10000 for v in m) for m in bind),"Ungültige Bindepose")
    for index in range(1,count+1):
        seen=set()
        while index:
            require(index not in seen,"Zyklus in der Gelenkhierarchie")
            seen.add(index)
            index=parents[index-1]


def validate(mesh, *, fallback=False):
    allowed = {"points", "faces", "colors"}
    if not fallback:
        allowed.update({"fallback","rig","uv","texture","pbr"})
    require(isinstance(mesh, dict) and set(mesh) <= allowed, "Ungültige Meshdaten")
    if "fallback" in mesh:
        small = validate(mesh["fallback"], fallback=True)
        require(len(small["faces"]) <= 1000, "Ersatzmodell zu gross")
    points, faces, colors = (mesh.get(k) for k in ("points", "faces", "colors"))
    require(isinstance(points, list) and 3 <= len(points) <= MAX_FACES*3, "Ungültige Punktzahl")
    require(isinstance(faces, list) and 1 <= len(faces) <= MAX_FACES, "Ungültige Flächenzahl")
    for p in points:
        require(isinstance(p, list) and len(p) == 3 and all(abs(num(k)) <= 2 for k in p), "3D-Punkt ausserhalb des Modellraums")
    for f in faces:
        require(isinstance(f, list) and len(f) == 3 and all(type(i) is int and 0 <= i < len(points) for i in f)
                and len(set(f)) == 3, "Dreieck mit ungültigen Indizes")
    if colors is not None:
        require(isinstance(colors, list) and len(colors) == len(faces)
                and all(isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c) for c in colors), "Ungültige Flächenfarben")
    validate_media(mesh)
    return mesh


def validate_media(mesh):
    points=mesh["points"]
    uv=mesh.get("uv")
    if uv is not None:
        require(isinstance(uv,list) and len(uv)==len(points) and
                all(isinstance(pair,list) and len(pair)==2 and all(abs(num(n))<=100000 for n in pair) for pair in uv),
                "Ungültige UV-Koordinaten")
    maps=mesh.get("pbr",{})
    require(isinstance(maps,dict) and maps.keys()<=PBR_KEYS-{"orm"}, "Ungültige PBR-Karten")
    if "pbr" in mesh:
        require(maps and uv,"PBR benötigt UV-Koordinaten und mindestens eine Karte")
    for key,tex in [*maps.items(),*([("texture",mesh["texture"])] if "texture" in mesh else [])]:
        require(uv and isinstance(tex,dict) and set(tex)=={"width","height","rgba","names"}, "Ungültige Textur")
        w,h=tex["width"],tex["height"]
        require(all(type(n) is int and 1<=n<=(512 if key=="texture" else 384) for n in (w,h)) and isinstance(tex["rgba"],str)
                and len(tex["rgba"])==4*((4*w*h+2)//3), "Ungültige Texturgrösse")
        try:
            require(len(base64.b64decode(tex["rgba"],validate=True))==4*w*h, "Ungültige RGBA-Daten")
        except ValueError as exc:
            raise core.RuiError("Keine gültigen Texturdaten") from exc
        require(isinstance(tex["names"],list) and 1<=len(tex["names"])<=16 and
                all(isinstance(n,str) and 0<len(n)<=255 for n in tex["names"]), "Texturdateien prüfen")
    if maps:
        require(len(mesh.get("texture",{}).get("names",[]))<=1,"PBR unterstützt eine gemeinsame Farbtextur")
    if "rig" not in mesh:
        return
    rig=mesh["rig"]
    require(isinstance(rig,dict) and set(rig)-{"parents","bind"}=={"bones","weights","clips"}, "Ungültiges Rig")
    bones,weights,clips=rig["bones"],rig["weights"],rig["clips"]
    require(isinstance(bones,list) and 1<=len(bones)<=160 and
            all(isinstance(n,str) and 0<len(n)<=120 for n in bones), "Ungültige Gelenke")
    validate_bind(rig,len(bones))
    require(isinstance(weights,list) and len(weights)==len(points),"Ungültige Hautgewichte")
    for row in weights:
        require(isinstance(row,list) and len(row) in (0,2,4,6,8)
                and all(type(i) is int and 1<=i<=len(bones) for i in row[::2])
                and all(0<=num(w)<=1 for w in row[1::2])
                and (not row or abs(sum(row[1::2])-1)<.00001), "Ungültige Gelenkzuordnung")
    require(isinstance(clips,list) and 1<=len(clips)<=32, "1 bis 32 Clips erwartet")
    budget=15000
    for clip in clips:
        require(isinstance(clip,dict) and set(clip)=={"name","duration","frames"} and
                isinstance(clip["name"],str) and 1<=len(clip["name"])<=100 and type(clip["duration"]) is int
                and 1<=clip["duration"]<=120000, "Ungültiger Clip")
        frames=clip["frames"]
        require(isinstance(frames,list) and 2<=len(frames)<=601,"Ungültige Anzahl Posen")
        budget-=len(frames)*len(bones)
        require(budget>=0 and all(isinstance(f,list) and len(f)==12*len(bones) and
                all(abs(num(n))<=10000 for n in f) for f in frames), "Ungültige Gelenkmatrizen")


def media_info(mesh):
    rig=mesh.get("rig",{})
    return {"bones":len(rig.get("bones",[])),"canExportAnimation":bool(rig.get("bind")),
            "pbr":{k:t["names"][0] for k,t in mesh.get("pbr",{}).items()},
            "clips":[{"name":c["name"],"durationMs":c["duration"]} for c in rig.get("clips",[])],
            "textures":mesh.get("texture",{}).get("names",[])}


def pack_texture(mesh, images, override):
    """Resolve only supplied bytes. Material references are never opened as paths or URLs."""
    from urllib.parse import unquote
    refs=mesh.pop("maps",[])
    if not images:
        return sorted({str(r) for r in refs if r})
    from PIL import Image
    from math import ceil, sqrt
    require(refs and mesh.get("uv"),"Modell enthält keine UV-Koordinaten für Texturen.")
    lookup={name.casefold():name for name in images}
    def match(ref):
        if ref is None:return None
        if override:return override
        key=unquote(ref).replace(chr(92),"/").split("/")[-1].casefold()
        if key in lookup:return lookup[key]
        if len(images)==1 and not ref:return next(iter(images))
        require(not ref,"Externe Farbtextur fehlt. Alle referenzierten Bilder auswählen oder eine Ersatztextur angeben.")
    names=[match(r) for r in refs]
    used=list(dict.fromkeys(names))
    require(any(used) and all(n in used for n in images), "Texturzuordnung nicht eindeutig. Für einen Ersatz texture angeben.")
    count=ceil(sqrt(len(used)))
    tile=512//count
    def decode(name):
        if name is None:return Image.new("RGBA",(2,2),"white")
        return read_image(images[name],tile)
    if len(used)==1:
        atlas=decode(used[0])
    else:
        atlas=Image.new("RGBA",(tile*count,tile*count),"white")
        for i,n in enumerate(used):
            atlas.paste(decode(n).resize((tile,tile)),(i%count*tile,i//count*tile))
        for pos,name in zip(mesh["uv"],names):
            i=used.index(name)
            require(all(-.00001<=x<=1.00001 for x in pos), "Mehrere Texturen benötigen UV-Koordinaten im Bereich 0 bis 1.")
            pos[:]=[round((cell*tile+.5+x*(tile-1))/atlas.width,6) for x,cell in zip(pos,(i%count,i//count))]
    mesh["texture"]={"width":atlas.width,"height":atlas.height,"names":[n for n in used if n],
                     "rgba":base64.b64encode(atlas.tobytes()).decode("ascii")}
    return []


def convert(name, raw, limit=6000, *, files=(), texture=None, animation=None, pbr=None):
    ext = Path(name).suffix.lower()[1:]
    require(ext in FORMATS, "Modellformat nicht unterstützt. GLB, OBJ, FBX oder STL verwenden.")
    require(0 < len(raw) <= LIMIT, "Einzeldatei mit höchstens 8 MiB erwartet")
    require(type(limit) is int and 4 <= limit <= MAX_FACES, "maxFaces muss zwischen 4 und 12000 liegen")
    files=list(files)
    require(len(files)<=16 and len(raw)+sum(len(b) for _,b in files)<=LIMIT,"Modell und Begleitdateien zusammen maximal 8 MiB")
    inputs=[]
    images={}
    seen=set()
    for n,data in [(name,raw),*files]:
        require(isinstance(n,str) and 1<=len(n)<=255 and not any(c in n for c in "/\\:\0") and
                n.casefold() not in seen and data,"Eindeutige lokale Dateinamen ohne Verzeichnisse angeben")
        seen.add(n.casefold())
        suffix=Path(n).suffix.lower()
        if suffix in {".png",".jpg",".jpeg",".webp"}:
            images[n]=data
        else:
            require(n==name or suffix in {".bin",".mtl"},"Nur ein Modell mit BIN, MTL und Bilddateien auswählen")
            inputs.append({"name":n,"data":base64.b64encode(data).decode("ascii")})
    require(texture is None or texture in images, "Ersatztextur fehlt")
    payload=json.dumps({"files":inputs}).encode("ascii")
    try:
        proc = subprocess.run(["node", "--max-old-space-size=512", str(Path(__file__).with_name("model-convert.cjs")),
                               ext, str(limit)], input=payload, capture_output=True, timeout=20,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as err:
        raise core.RuiError("Modellkonverter nicht verfügbar oder Zeitlimit erreicht") from err
    require(proc.returncode == 0, "Modellimport fehlgeschlagen. " + proc.stderr.decode("utf8","replace")[-280:])
    result = json.loads(proc.stdout)
    mesh=result["mesh"]
    roles=pbr_files(images,pbr if pbr is not None else {},texture)
    base={k:v for k,v in images.items() if k not in roles.values()}
    missing=pack_texture(mesh,base,texture)
    pack_pbr(mesh,images,roles)
    validate(mesh)
    info=media_info(mesh)
    clips=info["clips"]
    index=0
    if animation is not None:
        found=[i for i,c in enumerate(clips) if c["name"]==animation]
        require(len(found)==1,"Clipname fehlt oder ist nicht eindeutig")
        index=found[0]
    value={"model":"custom","mesh":mesh,"clip":index,"playing":True,"startMs":0}
    return value,{**info,"missingTextures":missing,"format":ext,"points":len(mesh["points"]),"faces":len(mesh["faces"]),
                  "sourceFaces":result["sourceFaces"],"simplified":result["sourceFaces"]>len(mesh["faces"])}


def import_model(args, thread):
    import rui_canvas
    file = Path(core.resolve(args["file"]))
    require(file.is_file() and file.stat().st_size <= LIMIT, "Modell als Datei bis 8 MiB angeben")
    paths=args.get("files",[])
    require(isinstance(paths,list) and len(paths)<=16 and all(isinstance(p,str) for p in paths),"Begleitdateien als Liste angeben")
    texture=args.get("texture")
    extras=[Path(core.resolve(p)) for p in paths]
    override=Path(core.resolve(texture)) if texture is not None else None
    pbr=args.get("pbr",{})
    require(isinstance(pbr,dict) and pbr.keys()<=PBR_KEYS and all(isinstance(n,str) for n in pbr.values()),"PBR als Zuordnung von Karten zu Dateipfaden angeben")
    maps={k:Path(core.resolve(n)) for k,n in pbr.items()}
    for p in [override,*maps.values()]:
        if p and p not in extras:extras.append(p)
    require(all(p.is_file() for p in extras) and file.stat().st_size+sum(p.stat().st_size for p in extras)<=LIMIT,
            "Modell und Begleitdateien zusammen maximal 8 MiB")
    value, stats = convert(file.name, file.read_bytes(), args.get("maxFaces", 6000),
                           files=[(p.name,p.read_bytes()) for p in extras],texture=override.name if override else None,
                           animation=args.get("animation"),pbr={k:p.name for k,p in maps.items()})
    request = {k:v for k,v in args.items() if k not in ("file","maxFaces","texture","files","animation","pbr")}
    result, media = rui_canvas.dispatch("rui_fx", {**request, "kind":"model", "value":value}, thread)
    return {**result, "modelInfo":stats}, media
