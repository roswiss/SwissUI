"""Bounded, data-only reader for the self-describing Kiwi message in Figma Design."""
import io
import math
import struct
import subprocess
import zipfile
import zlib

import rui_core as core

MB = 1024 * 1024
MAX_FILE = 8 * MB
MAX_NODES = 12000
MAGIC = b"fig-kiwi"
# Keep only the fields used by the importer. Everything else is consumed without
# materializing it (in particular glyphs, vector networks, blobs and history).
FIELDS = frozenset("""
nodeChanges guid parentIndex position sessionID localID phase type name size x y
transform m00 m01 m02 m10 m11 m12 visible locked opacity internalOnly mask
cornerRadius rectangleCornerRadiiIndependent frameMaskDisabled effects blendMode
offset radius spread blurType
fillPaints strokePaints strokeWeight backgroundPaints backgroundColor backgroundEnabled
color r g b a stops textData characters fontSize fontName family style textAlignHorizontal
stackMode stackSpacing stackPadding stackHorizontalPadding stackVerticalPadding
stackPaddingRight stackPaddingBottom stackWrap
""".split())


def check(ok, message="Beschädigte oder nicht unterstützte Kiwi-Daten."):
    if not ok:
        raise core.RuiError(message)


def unpack(data, limit):
    if data.startswith(b"\x28\xb5\x2f\xfd"):
        # No paths or source code from the input. Node bounds output and window.
        script = """
const z = require('node:zlib');
if (!z.zstdDecompressSync) process.exit(12);
const opts = {maxOutputLength: +process.argv[1], params: {[z.constants.ZSTD_d_windowLogMax]:25}};
process.stdout.write(z.zstdDecompressSync(require('node:fs').readFileSync(0), opts));
"""
        try:
            proc = subprocess.run([core._node(), "-e", script, str(limit)], input=data,
                                  capture_output=True, timeout=12)
        except subprocess.TimeoutExpired as exc:
            raise core.RuiError("Zeitlimit beim Entpacken der Figma-Datei.") from exc
        check(proc.returncode != 12, "Für Zstandard-komprimierte .fig-Dateien wird Node.js 24 empfohlen.")
        check(proc.returncode == 0 and len(proc.stdout) <= limit, "Ungültiger oder zu grosser Zstandard-Block.")
        return proc.stdout
    for mode in (-15, 15):
        try:
            dec = zlib.decompressobj(mode)
            out = dec.decompress(data, limit + 1)
        except zlib.error:
            continue
        check(len(out) <= limit, "Entpackter Figma-Block zu gross.")
        if dec.eof and not dec.unused_data:
            return out
    raise core.RuiError("Nicht unterstützte Kompression im Figma-Archiv.")


def canvas_bytes(data):
    check(0 < len(data) <= MAX_FILE, "Die Datei ist leer oder grösser als 8 MiB.")
    if data.startswith(b"PK"):
        check(data.count(b"PK\x01\x02") <= 4096, "Zu viele ZIP-Einträge.")
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                matches = [f for f in archive.infolist() if f.filename == "canvas.fig"]
                check(len(matches) == 1, "Im ZIP muss genau eine canvas.fig enthalten sein.")
                file = matches[0]
                check(file.file_size <= 16 * MB and not file.flag_bits & 1
                      and file.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
                      "canvas.fig ist zu gross, verschlüsselt oder anders komprimiert.")
                # Deliberately never extract archive paths or read previews as designs.
                with archive.open(file) as stream:
                    data = stream.read(16 * MB + 1)
        except (zipfile.BadZipFile, NotImplementedError, OSError, EOFError, zlib.error, ValueError) as exc:
            raise core.RuiError("Figma-Archiv beschädigt.") from exc
    check(data.startswith(MAGIC) and 20 <= len(data) <= 16 * MB,
          "Figma-Design-Datei mit fig-kiwi-Kennung oder REST-JSON erwartet.")
    return data


class Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0
        self.remaining = 2_000_000

    def byte(self):
        check(self.pos < len(self.data))
        v = self.data[self.pos]
        self.pos += 1
        return v

    def uint(self, wide=False):
        value = 0
        for shift in range(0, 57 if wide else 29, 7):
            v = self.byte()
            if shift == 56 or v < 128:
                return value | (v << shift)
            value |= (v & 127) << shift
        raise core.RuiError("Ungültige Ganzzahl im Figma-Archiv.")

    def string(self, keep=True, limit=MB):
        end = self.data.find(b"\0", self.pos)
        check(0 <= end - self.pos <= limit, "Unvollständige oder zu lange Kiwi-Zeichenfolge.")
        start, self.pos = self.pos, end + 1
        return self.data[start:end].decode("utf8") if keep else None

    def schema(self):
        count = self.uint()
        check(1 <= count <= 4096, "Unzulässige Anzahl Kiwi-Datentypen.")
        names = {}
        definitions = []
        field_budget = 65536
        for i in range(count):
            name, kind, size = self.string(limit=512), self.byte(), self.uint()
            field_budget -= size
            check(kind <= 2 and name not in names and field_budget >= 0)
            names[name] = i
            fields = {}
            for _ in range(size):
                key, platform = self.string(limit=512), self.uint()
                type_id = (platform >> 1) ^ -(platform & 1)
                array, index = self.byte() & 1, self.uint()
                check(index not in fields and (kind == 0 or -8 <= type_id < count))
                fields[index] = (key, type_id, array)
            definitions.append((kind, fields))
        check(self.pos == len(self.data) and "Message" in names, "Unbekanntes Figma-Schema.")
        return definitions, names["Message"]

    def read(self, defs, index, depth=0, keep=True):
        self.remaining -= 1
        check(self.remaining >= 0 and depth < 96, "Kiwi-Daten sind zu umfangreich oder zu tief verschachtelt.")
        if index == -1:
            return bool(self.byte())
        if index == -2:
            return self.byte()
        if index in (-3, -4, -7, -8):
            v = self.uint(index < -4)
            return (v >> 1) ^ -(v & 1) if index in (-3, -7) else v
        if index == -5:
            if not self.byte():
                return 0.0
            check(self.pos + 3 <= len(self.data))
            bits = struct.unpack_from("<I", self.data, self.pos - 1)[0]
            self.pos += 3
            if keep:
                bits = ((bits & 511) << 23) | (bits >> 9)
                v = struct.unpack("<f", struct.pack("<I", bits))[0]
                check(math.isfinite(v), "Ungültige Koordinate in der .fig-Datei.")
                return v
            return None
        if index == -6:
            return self.string(keep)
        kind, fields = defs[index]
        if kind == 0:
            return fields.get(self.uint(), ("UNKNOWN",))[0]
        out = {} if keep else None
        # Structs have fixed field order. Messages carry numeric field tags and a zero terminator.
        for tag in (fields if kind == 1 else iter(self.uint, 0)):
            check(tag in fields, "Feld fehlt im eingebetteten Kiwi-Schema.")
            name, child, array = fields[tag]
            save = keep and name in FIELDS
            if array:
                size = self.uint()
                if child == -2:
                    check(self.pos + size <= len(self.data))
                    self.pos += size
                    continue
                check(size <= self.remaining and (name != "nodeChanges" or size <= MAX_NODES),
                      "Zu viele Einträge in der Figma-Datei.")
                values = [] if save else None
                for _ in range(size):
                    entry = self.read(defs, child, depth + 1, save)
                    if save:
                        values.append(entry)
            else:
                values = self.read(defs, child, depth + 1, save)
            if save:
                out[name] = values
        return out


def decode(data):
    data = canvas_bytes(data)
    version, pos = struct.unpack_from("<I", data, 8)[0], 12
    chunks = []
    for limit in (2 * MB, 32 * MB):
        check(pos + 4 <= len(data), "Kiwi-Block fehlt.")
        size = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        check(0 < size <= len(data) - pos, "Ungültige Kiwi-Blockgrösse.")
        chunks.append(unpack(data[pos:pos + size], limit))
        pos += size
    defs, root = Reader(chunks[0]).schema()
    message = Reader(chunks[1])
    result = message.read(defs, root)
    check(message.pos == len(message.data) and isinstance(result, dict)
          and isinstance(result.get("nodeChanges"), list), "Keine lesbaren Figma-Ebenen im Archiv.")
    return result["nodeChanges"], version
