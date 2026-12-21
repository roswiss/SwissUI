"""OpenAI-Bild-API (offiziell), gemeinsamer Baustein für assets/tools/generate.py und ref2ui.

Nur Standardbibliothek. Kein Fernsteuern der ChatGPT-Webseite: das verbieten die
Nutzungsbedingungen von OpenAI. ChatGPT Plus enthält kein API-Guthaben; die API wird
separat auf platform.openai.com aufgeladen und pro Bild abgerechnet.

Schlüssel, in dieser Reihenfolge:
  1. Umgebungsvariable OPENAI_API_KEY
  2. Datei .env.local im Repo-Wurzelordner, Zeile OPENAI_API_KEY=sk-...  (steht in .gitignore)
Der Schlüssel wird nie ausgegeben, nie in Metadaten geschrieben und aus Fehlermeldungen entfernt.

Kosten: Die API rechnet nach Tokens ab. Vor einem Bild wird mit einer vorsichtigen Schätzung
(openai_prices.json) gegen das Limit geprüft, danach wird mit den echten Tokens aus `usage` gezählt.
"""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ENV_FILE = REPO / ".env.local"
PRICES_FILE = Path(__file__).with_name("openai_prices.json")
API = "https://api.openai.com/v1/images"
DEFAULT_MODEL = "gpt-image-2.5-sunburst"

STYLE_REF_NOTE = (
    "The attached images are style references from the same game UI set. Match their outline weight, "
    "cel shading, palette, lighting and level of detail exactly. Draw only the new subject described below; "
    "do not copy the subjects of the reference images."
)


class CostLimitReached(Exception):
    pass


# ---------------------------------------------------------------- Schlüssel
def load_key() -> str | None:
    return read_setting("OPENAI_API_KEY")


def read_setting(name: str) -> str | None:
    """Wert aus Umgebung oder .env.local (z. B. SWISSUI_IMAGE_BACKEND)."""
    if os.environ.get(name, "").strip():
        return os.environ[name].strip()
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            m = re.match(rf"\s*(?:export\s+)?{name}\s*=\s*['\"]?([^'\"\s]+)", line)
            if m:
                return m.group(1)
    return None


def write_setting(name: str, value: str) -> Path:
    lines = []
    if ENV_FILE.exists():
        lines = [l for l in ENV_FILE.read_text(encoding="utf-8").splitlines()
                 if not re.match(rf"\s*(?:export\s+)?{name}\s*=", l)]
    lines.append(f"{name}={value}")
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        os.chmod(ENV_FILE, 0o600)
    except OSError:
        pass
    return ENV_FILE


def save_key(key: str) -> Path:
    """Schreibt/ersetzt OPENAI_API_KEY in .env.local (lokal, nicht eingecheckt)."""
    key = key.strip()
    if not key.startswith("sk-"):
        raise SystemExit("Das sieht nicht nach einem OpenAI-Schlüssel aus (beginnt mit sk-).")
    return write_setting("OPENAI_API_KEY", key)


def redact(text: str, key: str | None = None) -> str:
    if key:
        text = text.replace(key, "sk-***")
    return re.sub(r"sk-[A-Za-z0-9_\-]{8,}", "sk-***", text)


# ---------------------------------------------------------------- Kosten
def prices() -> dict:
    return json.loads(PRICES_FILE.read_text(encoding="utf-8"))


def _rates(model: str) -> dict:
    p = prices()
    for prefix, rates in p["models"].items():
        if model == prefix or model.startswith(prefix + "-"):
            return rates
    return p["models"][p["fallback"]]


def _area_factor(size: str) -> float:
    try:
        w, h = (int(v) for v in size.lower().split("x"))
    except ValueError:
        return 1.0
    return max(1.0, (w * h) / (1024 * 1024))


def estimate_usd(model: str, quality: str, size: str, n_refs: int = 0, prompt_chars: int = 1200) -> float:
    """Vorsichtige Obergrenze für ein Bild (lieber zu hoch als zu tief)."""
    p = prices()
    r = _rates(model)
    out_tokens = p["estimated_output_tokens"].get(quality, p["estimated_output_tokens"]["high"]) * _area_factor(size)
    in_img = n_refs * p["estimated_tokens_per_reference_image"]
    in_txt = prompt_chars / 3
    return (out_tokens * r["image_output"] + in_img * r["image_input"] + in_txt * r["text_input"]) / 1e6


def usd_from_usage(model: str, usage: dict | None) -> float | None:
    if not usage:
        return None
    r = _rates(model)
    det = usage.get("input_tokens_details") or {}
    img_in = det.get("image_tokens", 0) or 0
    txt_in = det.get("text_tokens", (usage.get("input_tokens", 0) or 0) - img_in) or 0
    out = usage.get("output_tokens", 0) or 0
    return (out * r["image_output"] + img_in * r["image_input"] + txt_in * r["text_input"]) / 1e6


class Budget:
    """Kostenlimit pro Lauf in USD."""

    def __init__(self, limit_usd: float):
        self.limit = float(limit_usd)
        self.spent = 0.0

    def check(self, estimate: float, label: str = ""):
        if self.spent + estimate > self.limit:
            raise CostLimitReached(
                f"Kostenlimit {self.limit:.2f} USD erreicht (bisher {self.spent:.3f} USD, "
                f"nächstes Bild {label} geschätzt {estimate:.3f} USD). Mit --max-usd erhöhen.")

    def add(self, usd: float):
        self.spent += usd


# ---------------------------------------------------------------- Anfrage
def _multipart(fields: dict, files: list[tuple[str, Path]]):
    b = uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    for field, path in files:
        ctype = mimetypes.guess_type(str(path))[0] or "image/png"
        parts.append(f"--{b}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{path.name}\"\r\n"
                     f"Content-Type: {ctype}\r\n\r\n".encode() + Path(path).read_bytes() + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={b}"


def _post(url: str, data: bytes, ctype: str, key: str, retries: int = 3) -> dict:
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(url, data=data,
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": ctype})
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as err:
            detail = redact(err.read().decode(errors="replace")[:500], key)
            if err.code == 401:
                raise SystemExit("OpenAI lehnt den Schlüssel ab (401). Schlüssel prüfen oder neu erstellen.")
            if err.code == 429 and "insufficient_quota" in detail:
                raise SystemExit("Kein API-Guthaben (insufficient_quota). Auf platform.openai.com unter "
                                 "Billing Guthaben aufladen. ChatGPT Plus zählt dafür nicht.")
            if err.code != 429 and err.code < 500:
                raise SystemExit(f"API-Fehler {err.code}: {detail}")
            print(f"  Versuch {attempt}: HTTP {err.code}, warte ...", file=sys.stderr)
        except (urllib.error.URLError, TimeoutError) as err:
            print(f"  Versuch {attempt}: {redact(str(err), key)}, warte ...", file=sys.stderr)
        time.sleep(5 * attempt)
    raise SystemExit("OpenAI-API nach mehreren Versuchen nicht erreichbar")


def generate_image(prompt: str, *, model: str = DEFAULT_MODEL, size: str = "1024x1024",
                   quality: str = "high", background: str = "transparent",
                   refs: list[Path] | None = None, key: str | None = None,
                   budget: Budget | None = None, label: str = "") -> tuple[bytes, dict]:
    """Ein Bild erzeugen. Mit refs (Stilvorlagen) über /images/edits, sonst /images/generations.

    Rückgabe: (PNG-Bytes, meta) – meta enthält Modell, Grösse, Qualität, Referenzen, Tokens und Kosten,
    aber nie den Schlüssel.
    """
    key = key or load_key()
    if not key:
        raise SystemExit("Kein OpenAI-Schlüssel gefunden. Einmalig: python assets/tools/generate.py --set-key")
    refs = [Path(r) for r in (refs or [])]
    if refs:
        prompt = f"{STYLE_REF_NOTE}\n\n{prompt}"
    est = estimate_usd(model, quality, size, len(refs), len(prompt))
    if budget:
        budget.check(est, label)
    fields = {"model": model, "prompt": prompt, "size": size, "quality": quality,
              "background": background, "output_format": "png", "n": 1}
    if refs:
        data, ctype = _multipart({k: str(v) for k, v in fields.items()}, [("image[]", r) for r in refs])
        payload = _post(f"{API}/edits", data, ctype, key)
    else:
        payload = _post(f"{API}/generations", json.dumps(fields).encode(), "application/json", key)
    raw = base64.b64decode(payload["data"][0]["b64_json"])
    usage = payload.get("usage")
    usd = usd_from_usage(model, usage)
    if usd is None:
        usd = est
    if budget:
        budget.add(usd)
    meta = {k: v for k, v in fields.items() if k != "prompt"}
    meta.update({"prompt": prompt, "references": [r.name for r in refs], "usage": usage,
                 "usd": round(usd, 4), "usd_is_estimate": usage is None})
    return raw, meta
