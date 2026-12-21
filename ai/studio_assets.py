"""Signed-in Studio uploads. Keep the creator ledger outside the canvas and exported files."""
from contextlib import contextmanager, nullcontext
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import queue
import re
import secrets
import subprocess
from threading import Thread

from PIL import Image
import rui_core as core
import rui_assets

URI = re.compile(r"rbxassetid://([1-9]\d{0,19})")
ACCOUNT = 'return tostring(game:GetService("StudioService"):GetUserId())'


def require(condition, message):
    if not condition:
        raise core.RuiError(message)


def executable():
    root = Path(os.environ.get("LOCALAPPDATA", "")) / "Roblox" / "Versions"
    require(os.name == "nt" and root.is_absolute(), "Die Studio-Anmeldung benötigt Roblox Studio unter Windows.")
    choices = [p for p in root.glob("version-*/StudioMCP.exe") if (p.parent / "RobloxStudioBeta.exe").is_file()]
    require(choices, "StudioMCP.exe fehlt. Roblox Studio aktualisieren.")
    return max(choices, key=lambda p: p.stat().st_mtime)


@contextmanager
def connection():
    proc = subprocess.Popen([str(executable())], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    replies = queue.Queue()
    def reader():
        try:
            for line in proc.stdout:
                try:
                    replies.put(json.loads(line))
                except ValueError:
                    continue
        finally:
            replies.put(None)
    thread = Thread(target=reader, daemon=True)
    thread.start()
    sequence = 0
    def request(method, params, notify=False):
        nonlocal sequence
        sequence += 1
        body = {"jsonrpc":"2.0", "method":method, "params":params}
        if not notify:
            body["id"] = sequence
        proc.stdin.write((json.dumps(body)+"\n").encode())
        proc.stdin.flush()
        if notify:
            return
        while True:
            try:
                msg = replies.get(timeout=85 if method == "tools/call" else 15)
            except queue.Empty:
                raise core.RuiError("Studio antwortet nicht. Uploadstatus vor einem weiteren Versuch prüfen.") from None
            require(msg is not None, "Studio-Verbindung beendet.")
            if msg.get("id") == sequence:
                require("result" in msg, "Anfrage an Studio fehlgeschlagen.")
                return msg["result"]

    def call(name, **params):
        reply = request("tools/call", {"name":name, "arguments":params})
        text = "\n".join(item.get("text", "") for item in reply.get("content", []))
        require(not reply.get("isError"), "Studio meldet einen Fehler bei "+name+". "+text[:240])
        return text.strip()

    try:
        request("initialize", {"protocolVersion":"2025-06-18","capabilities":{},
                               "clientInfo":{"name":"SwissUI","version":"0.2.2"}})
        request("notifications/initialized", {}, True)
        yield call
    finally:
        proc.stdin.close()
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=5)
        thread.join(1)
        proc.stdout.close()


def target(call, session):
    status = core.studio_status()
    p = status.get("plugin") or {}
    require(session and status["online"] and session == p.get("session") and p.get("placeId")==0
            and p.get("playing") is False and p.get("aiAllowed") is True,
            "Leere lokale Test-Place und aktuelle Plugin-Sitzung erforderlich.")
    places = json.loads(call("list_roblox_studios"))["studios"]
    matches = [s for s in places if s.get("mode")=="Edit" and not s.get("placeId")
               and not s.get("persistedToCloud") and p.get("placeName")
               and p["placeName"] in (s.get("file"),s.get("name"))]
    require(len(matches)==1, "Test-Place nicht eindeutig. Eine einzelne lokale Test-Place öffnen.")
    sid = matches[0]["id"]
    owner = call("execute_luau", studio_id=sid, datamodel_type="Edit", code=ACCOUNT).strip('"')
    require(re.fullmatch(r"[1-9][0-9]{0,19}", owner), "Bitte in Studio anmelden.")
    return sid, owner


def image_type(digest, data):
    require(sha256(data).hexdigest() == digest, "Geänderte Bilddatei. Erneut prüfen.")
    try:
        with Image.open(BytesIO(data)) as im:
            require(im.format in ("PNG", "JPEG") and not getattr(im, "is_animated", False)
                    and im.width * im.height <= 24_000_000, "Statisches PNG oder JPEG erwartet.")
            ext = "png" if im.format == "PNG" else "jpg"
            im.verify()
            return ext
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
        raise core.RuiError("Ungültige Bilddatei im Upload.") from error


@contextmanager
def serve(images):
    """Expose only the bytes pinned by the plan, briefly and on IPv4 loopback only."""
    resources = {}
    for digest, data in images.items():
        ext = image_type(digest, data)
        resources["/"+secrets.token_hex(16)+"/swissui-"+digest[:16]+"."+ext] = (digest,data)
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            pair = resources.get(self.path)
            if not pair:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", "image/png" if self.path.endswith(".png") else "image/jpeg")
            self.send_header("Content-Length", str(len(pair[1])))
            self.end_headers()
            self.wfile.write(pair[1])
        def log_message(self, *_):
            pass
    with ThreadingHTTPServer(("127.0.0.1",0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval":0.05}, daemon=True)
        thread.start()
        try:
            yield {digest:f"http://127.0.0.1:{server.server_port}{url}" for url,(digest,_) in resources.items()}
        finally:
            server.shutdown()
            thread.join()


def ledger(owner):
    require(re.fullmatch("[1-9][0-9]{0,19}", owner), "Ungültiger Ersteller.")
    return str(Path(core.STUDIO_DIR) / "creators" / owner)


def binding(page):
    require(re.fullmatch("[a-f0-9]{24}",page),"Ungültige Seite.")
    return Path(core.STUDIO_DIR) / "bindings" / (page+".json")


def usable(row, owner):
    return (row.get("creator") in ("user:"+owner,"user "+owner)
            and (row.get("moderation") == "Approved" or row.get("studioVerified") is True
                 and row.get("moderation") in (None,"Unknown"))
            and bool(URI.fullmatch(row.get("uri") or "")))


def saved(page):
    link = binding(page)
    if not link.exists():
        return {}
    owner = json.loads(link.read_bytes())["owner"]
    assets = rui_assets.load_lock(ledger(owner))["assets"]
    return {h:row["uri"] for h,row in assets.items() if usable(row,owner)}


def existing(owner, hashes):
    entries = rui_assets.load_lock(ledger(owner))["assets"].copy()
    for root in core.approved_projects():
        path = Path(root) / rui_assets.LOCK_FILE
        if not path.is_file() or path.is_symlink():
            continue
        rows = rui_assets.load_lock(root)["assets"]
        for h in hashes.intersection(rows):
            if (h not in entries or not usable(entries[h], owner) and usable(rows[h], owner)) and rows[h].get("creator") in ("user:"+owner,"user "+owner):
                entries[h] = rows[h]
    return {h:row for h,row in entries.items() if h in hashes}


def upload_one(call, sid, owner, source, digest, data):
    """Reserve a hash before submission, so a timeout cannot cause a duplicate."""
    root = ledger(owner)
    with serve({digest:data}) as urls:
        url = urls[digest]
        lock = rui_assets.load_lock(root)
        require(digest not in lock["assets"], "Bild ist bereits vorgemerkt.")
        row = {"creator":"user:"+owner,"name":source["id"],"file":source["file"],
               "moderation":"Unknown","submission":"unconfirmed"}
        lock["assets"][digest] = row
        rui_assets.save_lock(root,lock)
        reply = call("upload_image",studio_id=sid,imagePaths=[url])
        try:
            result = json.loads(reply)
        except ValueError:
            raise core.RuiError("Unklare Uploadantwort. Keine automatische Wiederholung. "+reply[:220]) from None
        uri = result.get(url) if isinstance(result,dict) else None
        require(isinstance(uri,str) and URI.fullmatch(uri), "Keine eindeutige Bild-ID erhalten. "+reply[:220])
        row.update(assetId=uri.split("/")[-1], uri=uri, submission="returned")
        rui_assets.save_lock(root,lock)
        return row


def verify(call, sid, row):
    uri = row.get("uri","")
    require(URI.fullmatch(uri),"Keine Roblox-URI.")
    # Detached labels can report IsLoaded=false even after a successful preload.
    code = '''local item=Instance.new("ImageLabel")
item.Image="%s"
local state="unavailable"
local ok=pcall(function()
 game:GetService("ContentProvider"):PreloadAsync({item},function(_,result) state=result.Name end)
end)
item:Destroy()
local info,meta=pcall(function()
 return game:GetService("MarketplaceService"):GetProductInfoAsync(%s,Enum.InfoType.Asset)
end)
return {ok=ok,status=state,creator=if info then meta.Creator.CreatorType else nil,
 owner=if info then tostring(meta.Creator.CreatorTargetId) else nil,
 kind=if info then meta.AssetTypeId else nil}''' % (uri, URI.fullmatch(uri).group(1))
    reply = json.loads(call("execute_luau",studio_id=sid,datamodel_type="Edit",code=code))
    return (reply.get("ok") is True and reply.get("status")=="Success"
            and reply.get("kind")==1 and reply.get("creator")=="User"
            and row["creator"] in ("user:"+str(reply.get("owner")), "user "+str(reply.get("owner"))))


@contextmanager
def writer(owner):
    folder = Path(ledger(owner))
    folder.mkdir(parents=True,exist_ok=True)
    path = folder / "upload.lock"
    try:
        stream = path.open("x")
    except FileExistsError:
        raise core.RuiError("Ein Upload für dieses Konto läuft bereits. Nach einem Abbruch die lokale Uploadsperre prüfen.") from None
    try:
        stream.write(str(os.getpid()))
        stream.close()
        yield
    finally:
        stream.close()
        path.unlink(missing_ok=True)


def process(args, revision, page, items, safe_image):
    """Read-only plan first. Upload only unbound unique files from exactly that plan."""
    committing = args["action"] == "upload"
    session = args.get("session")
    files = {}
    for item in items:
        if item["uri"]:
            continue
        require(item["exists"], "Bilddatei fehlt für "+item["id"])
        files.setdefault(item["sha256"], item)
    require(len(files) <= 64, "Höchstens 64 unterschiedliche Bilddateien pro Upload.")
    with connection() as call:
        sid, owner = target(call,session)
        with writer(owner) if committing else nullcontext():
            rows = existing(owner,set(files))
            new = [h for h in files if h not in rows]
            known = [h for h in files if h in rows]
            binding_data = [sid, owner, session, revision, page, args.get("mode","native"),
                            args.get("scale",1), [(a["id"],a["sha256"],a["uri"]) for a in items],
                            [(h,rows[h].get("uri"),rows[h].get("moderation")) for h in known]]
            token = sha256(json.dumps(binding_data,sort_keys=True).encode()).hexdigest()
            report = {"owner":owner, "plan":token, "new":[files[h]["id"] for h in new],
                      "known":[files[h]["id"] for h in known], "uploaded":[],"reused":[],"pending":[]}
            if not committing:
                return report
            require(args.get("confirmUpload") is True and args.get("plan")==token,
                    "Upload nicht bestätigt oder Planung geändert. Bildliste und Konto erneut prüfen.")
            data = {}
            for h in new:
                raw = safe_image(files[h]["file"]).read_bytes()
                image_type(h, raw)
                data[h] = raw
            for h in known+new:
                item = files[h]
                if h in data:
                    require(target(call, session)==(sid,owner),"Studio-Konto oder Sitzung gewechselt.")
                    rows[h] = upload_one(call,sid,owner,item,h,data[h])
                    report["uploaded"].append(item["id"])
                row = rows[h]
                if row.get("moderation","Unknown")=="Unknown":
                    row["studioVerified"] = bool(row.get("uri")) and verify(call,sid,row)
                if not usable(row,owner):
                    report["pending"].append(item["id"])
                root = ledger(owner)
                lock = rui_assets.load_lock(root)
                lock["assets"][h] = row
                rui_assets.save_lock(root,lock)
                if h in known and usable(row,owner):
                    report["reused"].append(item["id"])
            require(target(call, session)==(sid,owner),"Studio-Konto oder Sitzung gewechselt.")
            core._write_atomic(str(binding(page)), json.dumps({"owner":owner}))
            return report
