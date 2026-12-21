"""Native Roblox RichText from plain Unicode text and declarative style ranges."""
import re
from itertools import groupby

import rui_core as core


FLAGS = {"b": "bold", "i": "italic", "u": "underline", "s": "strike"}
ENTITIES = {"amp": "&", "lt": "<", "gt": ">", "apos": "'", "quot": '"'}
ATTR = re.compile(r"""\s+(color|size)\s*=\s*(["'])([^"'<>]*)\2""")
MAX_TEXT = 10_000
MAX_MARKUP = 131_072


def require(condition, message):
    if not condition:
        raise core.RuiError(message)


def color(value):
    require(isinstance(value, str), "Schriftfarbe als #RRGGBB erwartet")
    if re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return value.upper()
    match = re.fullmatch(r"rgb\(\s*([0-9]{1,3})\s*,\s*([0-9]{1,3})\s*,\s*([0-9]{1,3})\s*\)", value)
    require(match and all(int(x) <= 255 for x in match.groups()), "Schriftfarbe als #RRGGBB erwartet")
    return "#" + "".join(f"{int(v):02X}" for v in match.groups())


def size(value):
    require(type(value) is int and 1 <= value <= 500, "Schriftgrösse als ganze Zahl von 1 bis 500 erwartet")
    return value


def parse(raw):
    """Reject unsupported tags instead of losing a native style on round-trip."""
    require(len(raw) <= MAX_MARKUP, "RichText ist zu lang")
    parts, styles, stack = [], [], []
    style = {}
    for token in re.findall(r"<[^<>]*>|[^<]+|<", raw):
        if token.startswith("<") and token not in ("<br/>", "<br />"):
            if token.startswith("</"):
                require(stack and token == "</" + stack[-1][0] + ">", "Nicht geschlossene RichText-Tags")
                _, style = stack.pop()
                continue
            require(len(stack) < 32, "Zu tief verschachtelter RichText")
            if token[1:-1] in FLAGS and token.endswith(">"):
                tag = token[1:-1]
                stack.append((tag, style))
                style = {**style, FLAGS[tag]: True}
                continue
            require(token.startswith("<font ") and token.endswith(">"), "Nicht unterstützter oder ungültiger RichText-Tag")
            attrs, rest = {}, token[5:-1].rstrip()
            while rest:
                match = ATTR.match(rest)
                require(match and match[1] not in attrs, "Nicht unterstütztes RichText-Attribut")
                key, value = match[1], match[3]
                if key == "size":
                    require(re.fullmatch("[0-9]{1,3}", value), "Ungültige RichText-Schriftgrösse")
                    attrs[key] = size(int(value))
                else:
                    attrs[key] = color(value)
                rest = rest[match.end():]
            require(attrs, "Leerer font-Tag")
            stack.append(("font", style))
            style = {**style, **attrs}
        else:
            text = "\n" if token.startswith("<") else re.sub(
                r"&(amp|lt|gt|apos|quot);", lambda m: ENTITIES[m[1]], token)
            parts.append(text)
            styles.extend([style] * len(text))
    require(not stack, "Nicht geschlossene RichText-Tags")
    return "".join(parts), styles


def encode(text, styles):
    if not any(styles):
        return text, False
    chunks = []
    for i, (style, group) in enumerate(groupby(zip(text, styles), key=lambda pair: pair[1])):
        require(i < 1024, "Höchstens 1024 formatierte Textabschnitte")
        segment = "".join(char for char, _ in group)
        segment = segment.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        attrs = "".join(f' {key}="{style[key]}"' for key in ("color", "size") if key in style)
        if attrs:
            segment = f"<font{attrs}>{segment}</font>"
        for tag, key in reversed(tuple(FLAGS.items())):
            if style.get(key):
                segment = f"<{tag}>{segment}</{tag}>"
        chunks.append(segment)
    encoded = "".join(chunks)
    require(len(encoded) <= MAX_MARKUP, "RichText ist zu lang")
    return encoded, True


def replace_text(before, after, styles):
    # Keep both unchanged edges. A homogeneous replacement inherits its style.
    left, right = 0, 0
    limit = min(len(before), len(after))
    while left < limit and before[left] == after[left]:
        left += 1
    while right < limit-left and before[-1-right] == after[-1-right]:
        right += 1
    old = styles[left:len(before)-right]
    shared = old[0] if old and all(s == old[0] for s in old) else {}
    if not old and styles:
        shared = styles[max(0, left-1)]
    return styles[:left] + [shared]*(len(after)-left-right) + styles[len(before)-right:]


def apply(doc, op):
    from rui_canvas import locate
    require(not set(op) - {"op", "id", "ranges", "text"}, "Unbekanntes richText-Feld")
    node, _ = locate(doc, op["id"])
    require(node["className"] in ("TextLabel", "TextButton", "TextBox") and "component" not in node,
            "Eine editierbare Textebene auswählen")
    props = node.get("properties", {})
    raw, rich = props.get("Text", ""), props.get("RichText", False)
    require(isinstance(raw, str) and type(rich) is bool, "Gebundener Text bleibt unverändert")
    require(len(raw) <= (MAX_MARKUP if rich else MAX_TEXT), "Text ist zu lang")
    before, styles = parse(raw) if rich else (raw, [{}]*len(raw))
    text = op.get("text", before)
    require(isinstance(text, str) and len(text) <= MAX_TEXT and not re.search(r"[\x00\ud800-\udfff]", text),
            "Klartext mit höchstens 10000 Unicode-Zeichen erwartet")
    if before != text:
        styles = replace_text(before, text, styles)
    ranges = op.get("ranges", [])
    require(isinstance(ranges, list) and len(ranges) <= 256 and ("text" in op or ranges),
            "Text oder 1 bis 256 Zeichenbereiche angeben")
    for item in ranges:
        require(isinstance(item, dict) and len(item) >= 3 and
                not set(item) - {"start", "end", "clear", "color", "size", *FLAGS.values()},
                "Ungültige Zeichenformatierung")
        start, end = item.get("start"), item.get("end")
        require(type(start) is int and type(end) is int and 0 <= start < end <= len(text),
                "Zeichenbereich ausserhalb des Klartexts (start inklusive, end exklusiv)")
        for key in ("clear", *FLAGS.values()):
            require(key not in item or type(item[key]) is bool, f"{key} muss true oder false sein")
        attrs = {key: item[key] for key in FLAGS.values() if key in item}
        for key, check in (("color", color), ("size", size)):
            if key in item:
                attrs[key] = check(item[key]) if item[key] is not None else None
        for i in range(start, end):
            current = {} if item.get("clear") else styles[i].copy()
            for key, value in attrs.items():
                if value:
                    current[key] = value
                else:
                    current.pop(key, None)
            styles[i] = current
    value, enabled = encode(text, styles)
    node.setdefault("properties", {}).update(Text=value, RichText=enabled)
