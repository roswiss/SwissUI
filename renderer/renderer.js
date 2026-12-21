// Minimaler Web-Renderer fuer Roblox UI Documents (Prototyp v0.1, E2E-Test)
// Nach Entwurf "Web-Renderer v0.1", Option B: eigene Layout-Engine nach Roblox-Regeln,
// DOM nur zum Zeichnen (jedes Objekt position:absolute mit berechneten Pixeln).
// Unterstuetzt nur, was das Shop-Beispiel braucht. Alles andere wird in LOG gemeldet.
(function () {
  "use strict";
  const LOG = [];
  const METRIC_CACHE = {};
  const TEXT_BOUNDS = new Map();
  // ---------- Studio-Fontmetriken ----------
  const fontKey = (ff) => ff.family.split("/").pop().replace(".json", "") + "|" + (ff.weight || "Regular");
  function fontMetricsFor(ff) {
    const M = window.RUI_FONT_METRICS;
    return M && M.fonts[fontKey(ff)] ? M.fonts[fontKey(ff)] : null;
  }
  // Breite wie TextService:GetTextBoundsAsync (Modell, gemessen in Studio)
  function robloxTextWidth(fm, s, text) {
    const size = Math.round(s);
    const hi = Math.min(Math.max(size - fm.hintFrom, 0), fm.hint.length - 1);
    let sum = 0, prev = null;
    for (const ch of Array.from(text)) {
      const a = fm.a100[ch] !== undefined ? fm.a100[ch] : (log(`Zeichen '${ch}' fehlt in den Fontmetriken`), fm.a100["?"]);
      sum += ch === " " && fm.space && s === size && size >= fm.hintFrom && size < fm.hintFrom + fm.space.length
        ? fm.space[hi] : (a * s) / 100 + fm.hint[hi];
      if (prev !== null && fm.kern100[prev + ch] !== undefined) sum += (fm.kern100[prev + ch] * s) / 100;
      prev = ch;
    }
    return Math.round(sum);
  }
  const SAMPLE = "Hamburgefonstiv HAMBURGEFONSTIV 0123456789";
  function canvasWidth(css, weight, px, text, italic = false) {
    const c = (canvasWidth.ctx = canvasWidth.ctx || document.createElement("canvas").getContext("2d"));
    c.font = `${italic ? "italic " : ""}${weight} ${px}px ${css}`;
    return c.measureText(text).width;
  }
  // Glyphgroesse: Browser-Schrift so skalieren, dass ihre mittlere Breite der Roblox-Breite bei 100 entspricht
  function cssScaleFor(fm, css, weight) {
    const k = css + "|" + weight;
    if (!METRIC_CACHE[k]) METRIC_CACHE[k] = robloxTextWidth(fm, 100, SAMPLE) / canvasWidth(css, weight, 100, SAMPLE);
    return METRIC_CACHE[k];
  }
  let OPTS = {};
  const IMAGE_SIZE = new Map(); // Bild-URL -> [Breite, Hoehe] aus doc.assets[].size (fuer ScaleType Slice)
  const log = (m) => { if (!LOG.includes(m)) LOG.push(m); };

  // ---------- Roblox-Defaults (Studio 0.749, nur was wir brauchen) ----------
  const GUI_CLASSES = new Set(["Frame", "TextLabel", "TextButton", "ImageLabel", "ImageButton", "ScrollingFrame", "TextBox", "CanvasGroup", "ViewportFrame"]);
  const TEXT_CLASSES = new Set(["TextLabel", "TextButton", "TextBox"]);
  const DEFAULTS = {
    _gui: {
      Size: [0, 100, 0, 100], Position: [0, 0, 0, 0], AnchorPoint: [0, 0],
      BackgroundColor3: "#A3A2A5", BackgroundTransparency: 0, BorderSizePixel: 1, BorderColor3: "#1B2A35",
      Visible: true, ZIndex: 1, LayoutOrder: 0, AutomaticSize: "None", ClipsDescendants: false, Rotation: 0,
    },
    _text: {
      Text: "Label", TextSize: 8, TextColor3: "#1B2A35", TextTransparency: 0,
      FontFace: { family: "rbxasset://fonts/families/LegacyArial.json", weight: "Regular" },
      TextXAlignment: "Center", TextYAlignment: "Center", TextWrapped: false, TextScaled: false,
    },
    TextButton: { Text: "Button" },
    TextBox: { Text: "TextBox", PlaceholderText: "", PlaceholderColor3: "#B3B3B3" },
    ScrollingFrame: { ClipsDescendants: true, ScrollBarThickness: 12, CanvasSize: [0, 0, 2, 0], AutomaticCanvasSize: "None", ScrollBarImageColor3: "#FFFFFF", ScrollBarImageTransparency: 0 },
    UIListLayout: { FillDirection: "Vertical", Padding: [0, 0], SortOrder: "Name", HorizontalAlignment: "Left", VerticalAlignment: "Top" },
    UIGridLayout: { CellSize: [0, 100, 0, 100], CellPadding: [0, 5, 0, 5], FillDirection: "Horizontal", SortOrder: "Name", // Instance.new-Default in Studio 0.749 gemessen
      StartCorner: "TopLeft", HorizontalAlignment: "Left", VerticalAlignment: "Top", FillDirectionMaxCells: 0 },
    UIPadding: { PaddingTop: [0, 0], PaddingBottom: [0, 0], PaddingLeft: [0, 0], PaddingRight: [0, 0] },
    UICorner: { CornerRadius: [0, 8] },
    UIStroke: { Thickness: 1, Color: "#000000", Transparency: 0, ApplyStrokeMode: "Contextual", BorderStrokePosition: "Outer", Enabled: true },
    UIGradient: { Rotation: 0, Offset: [0, 0], Enabled: true, Type: "Linear", Color: [{ t: 0, c: "#FFFFFF" }, { t: 1, c: "#FFFFFF" }], Transparency: [{ t: 0, v: 0 }, { t: 1, v: 0 }] },
    UIShadow: { Enabled: true, Color: "#000000", Transparency: 0, BlurRadius: [0, 0], Offset: [0, 0, 0, 0], Spread: [0, 0, 0, 0], Mode: "Shape" },
    UISizeConstraint: { MinSize: [0, 0], MaxSize: [Infinity, Infinity] },
    UITextSizeConstraint: { MinTextSize: 1, MaxTextSize: 100 },
    UIScale: { Scale: 1 },
    UIAspectRatioConstraint: { AspectRatio: 1, AspectType: "FitWithinMaxSize", DominantAxis: "Width" },
    _image: { Image: "", ImageColor3: "#FFFFFF", ImageTransparency: 0, ScaleType: "Stretch", SliceCenter: [0, 0, 0, 0], SliceScale: 1, TileSize: [1, 0, 1, 0] },
  };
  function defaultsFor(cls) {
    let d = {};
    if (GUI_CLASSES.has(cls)) Object.assign(d, DEFAULTS._gui);
    if (TEXT_CLASSES.has(cls)) Object.assign(d, DEFAULTS._text);
    if (cls === "ImageLabel" || cls === "ImageButton") Object.assign(d, DEFAULTS._image);
    Object.assign(d, DEFAULTS[cls] || {});
    return d;
  }

  // ---------- Wert-Dekodierung ----------
  function makeCtx(doc) {
    const sheets = {}; (doc.stylesheets || []).forEach((s) => (sheets[s.id] = s));
    const assets = {}; (doc.assets || []).forEach((a) => (assets[a.id] = a));
    return { doc, sheets, assets, theme: (OPTS.theme && sheets[OPTS.theme] ? OPTS.theme : (doc.themes && doc.themes.default)) || null };
  }
  // Token-Aufloesung entlang StyleDerive-Kette (wie Roblox: Sheet -> abgeleitete Sheets)
  function tokenLookup(ctx, sheetId, name, seen = new Set()) {
    if (seen.has(sheetId)) return undefined; seen.add(sheetId);
    const s = ctx.sheets[sheetId]; if (!s) return undefined;
    if (s.tokens && name in s.tokens) return s.tokens[name];
    for (const d of s.derives || []) {
      const target = d.activeTheme ? ctx.theme : d.stylesheet;
      const v = tokenLookup(ctx, target, name, seen); if (v !== undefined) return v;
    }
    return undefined;
  }
  function resolveToken(ctx, name, depth = 0) {
    if (depth > 8) { log(`Token-Zyklus bei ${name}`); return undefined; }
    const v = tokenLookup(ctx, ctx.linkedSheet, name);
    if (v === undefined) { log(`Token ${name} nicht gefunden`); return undefined; }
    if (v && v["$token"]) return resolveToken(ctx, v["$token"], depth + 1);
    return v;
  }
  function readState(ctx, scope, path) {
    const parts = path.split(".");
    let cur = scope[parts[0]];
    if (cur === undefined) {
      const v = ctx.doc.state && ctx.doc.state.variables && ctx.doc.state.variables[parts[0]];
      if (v) cur = v.mock !== undefined ? v.mock : v.default;
    }
    for (let i = 1; i < parts.length; i++) cur = cur == null ? undefined : cur[parts[i]];
    return cur;
  }
  function decode(ctx, v, scope) {
    if (v === null || typeof v !== "object" || Array.isArray(v)) return v;
    if (v["$token"]) { const t = resolveToken(ctx, v["$token"]); return t === undefined ? undefined : decode(ctx, t, scope); }
    if (v["$state"]) {
      let val = readState(ctx, scope || {}, v["$state"]);
      if (v.map) { const c = (v.map.cases || []).find((c) => c.when === val); val = c ? c.value : v.map.default; }
      // Zustandsbindungen koennen dieselben typisierten Werte wie direkte Properties liefern.
      if (val && typeof val === "object" && (val.$type || val.$state || val.$token)) val = decode(ctx, val, scope);
      if (v.format && val !== undefined) return v.format.replace("{value}", String(val));
      return typeof val === "number" ? String(val) : val;
    }
    switch (v["$type"]) {
      case "UDim2": case "UDim": case "Vector2": case "NumberRange": case "Rect": return v.value.slice();
      case "Color3": return v.value;
      case "Enum": return v.value;
      case "Font": return { family: v.family, weight: v.weight || "Regular", style: v.style || "Normal" };
      case "Content": {
        if (v.uri) return v.uri;
        const a = v.asset && ctx.assets[v.asset];
        if (!a || !a.source) return "";
        // Nur Browser-Vorschau (ref2ui): asset.source.preview = Pfad, file:-URL oder data:-URI; Exporter ignorieren es
        if (a.source.preview) { if (a.size && a.size.value) IMAGE_SIZE.set(a.source.preview, a.size.value); return a.source.preview; }
        if (a.source.uri) { if (a.size && a.size.value) IMAGE_SIZE.set(a.source.uri, a.size.value); return a.source.uri; }
        // lokale Datei: nur wenn der Host einen Asset-Pfad anbietet (Web-App); sonst leer wie in Studio ohne Upload
        if (a.source.file && OPTS.assetBase) {
          const url = OPTS.assetBase + encodeURIComponent(a.source.file);
          if (a.size && a.size.value) IMAGE_SIZE.set(url, a.size.value);
          return url;
        }
        return "";
      }
      case "Rect": return v.value.slice();
      case "LocalizedString": return v.source;
      case "ColorSequence": return v.keypoints.map((k) => ({ t: k.time, c: k.color }));
      case "NumberSequence": return v.keypoints.map((k) => ({ t: k.time, v: k.value }));
      case "TweenInfo": return { time: v.time, easingStyle: v.easingStyle, easingDirection: v.easingDirection };
    }
    log(`Unbekannter Typ ${v["$type"]}`);
    return undefined;
  }

  // ---------- Baum aufbauen (repeat expandieren) ----------
  function buildTree(ctx, nd, parent, scope, suffix, out) {
    if (nd.repeat) {
      const list = readState(ctx, scope, nd.repeat["$state"]) || [];
      list.forEach((item, i) => {
        const sub = Object.assign({}, scope, { [nd.repeat.as]: item });
        const key = nd.repeat.key ? item[nd.repeat.key] : String(i + 1);
        // Reihenfolge der Daten = LayoutOrder, wenn der Knoten keine setzt (wie der Studio-Export)
        const props = Object.assign({}, nd.properties);
        if (props.LayoutOrder === undefined) props.LayoutOrder = i + 1;
        buildTree(ctx, Object.assign({}, nd, { repeat: undefined, properties: props }), parent, sub, `${suffix}[${key}]`, out);
      });
      return;
    }
    const node = {
      id: nd.id + suffix, className: nd.className, name: nd.name || nd.className,
      paint: ctx.doc.extensions?.["swissui.canvas"]?.paints?.[nd.id],
      stack: ctx.doc.extensions?.["swissui.canvas"]?.stacks?.[nd.id],
      tags: [], parent, children: [], explicit: {}, scope, src: nd, conditions: nd.conditions,
    };
    // Tags: Strings oder {"$state": ...} (String oder Liste aus den Daten, z. B. Seltenheit eines Items)
    for (const t of nd.tags || []) {
      const v = typeof t === "string" ? t : decode(ctx, t, scope);
      for (const x of Array.isArray(v) ? v : [v]) if (x) node.tags.push(String(x));
    }
    for (const [k, v] of Object.entries(nd.properties || {})) node.explicit[k] = decode(ctx, v, scope);
    if (parent) parent.children.push(node);
    out.push(node);
    (nd.children || []).forEach((c) => buildTree(ctx, c, node, scope, suffix, out));
    return node;
  }

  // ---------- Styles ----------
  // Regeln flach machen; verschachtelte ':'/'::'-Selektoren haengen am Eltern-Selektor
  function collectRules(ctx, sheetId, out, seen = new Set()) {
    if (seen.has(sheetId)) return; seen.add(sheetId);
    const s = ctx.sheets[sheetId]; if (!s) return;
    for (const d of s.derives || []) collectRules(ctx, d.activeTheme ? ctx.theme : d.stylesheet, out, seen);
    const walk = (r, prefix) => {
      const cs = r.selector.trim();
      const sel = prefix ? (cs.startsWith(":") ? prefix + cs : cs.startsWith(">") ? `${prefix} ${cs}` : `${prefix} >> ${cs}`) : cs;
      out.push({ id: r.id, sheet: sheetId, selector: sel, priority: r.priority || 0, order: out.length, properties: r.properties || {}, transitions: r.transitions });
      (r.rules || []).forEach((c) => walk(c, sel));
    };
    (s.rules || []).forEach((r) => walk(r, ""));
  }
  // Selektor -> Liste von {combinator, compound}
  function parseSelector(sel) {
    const toks = sel.trim().split(/\s+/);
    const parts = []; let comb = null;
    for (const t of toks) {
      if (t === ">" || t === ">>") { comb = t; continue; }
      parts.push({ comb, c: parseCompound(t) }); comb = null;
    }
    return parts;
  }
  function parseCompound(s) {
    const c = { cls: null, tags: [], name: null, queries: [], states: [], pseudo: null };
    const re = /(::[A-Za-z0-9_]+)|(:[A-Za-z0-9_]+)|(\.[A-Za-z0-9_]+)|(#[A-Za-z0-9_]+)|(@[A-Za-z0-9_]+)|([A-Za-z0-9_]+)/g;
    let m;
    while ((m = re.exec(s))) {
      if (m[1]) c.pseudo = m[1].slice(2);
      else if (m[2]) c.states.push(m[2].slice(1));
      else if (m[3]) c.tags.push(m[3].slice(1));
      else if (m[4]) c.name = m[4].slice(1);
      else if (m[5]) c.queries.push(m[5].slice(1));
      else if (m[6]) c.cls = m[6];
    }
    return c;
  }
  function matchCompound(node, c, env) {
    if (c.cls && node.className !== c.cls) return false;
    if (c.name && node.name !== c.name) return false;
    for (const t of c.tags) if (!node.tags.includes(t)) return false;
    for (const q of c.queries) {
      const sq = node.children.find((ch) => ch.className === "StyleQuery" && ch.name === q);
      if (!sq) { env.missingQueries.add(q); return false; }
      if (!env.activeQueries.has(sq.id)) return false;
    }
    for (const st of c.states) {
      if (st === "Hover" && !env.hover.has(node.id)) return false;
      if (st === "Press" && !env.press.has(node.id)) return false;
      if (st !== "Hover" && st !== "Press") return false;
    }
    return true;
  }
  function matchSelector(node, parts, env) {
    // von rechts nach links
    let i = parts.length - 1, cur = node;
    if (!matchCompound(cur, parts[i].c, env)) return false;
    while (i > 0) {
      const comb = parts[i].comb || ">>"; i--;
      if (comb === ">") { cur = cur.parent; if (!cur || !matchCompound(cur, parts[i].c, env)) return false; }
      else { let p = cur.parent; while (p && !matchCompound(p, parts[i].c, env)) p = p.parent; if (!p) return false; cur = p; }
    }
    return true;
  }
  function applyStyles(ctx, nodes, rules, env) {
    const sorted = rules.slice().sort((a, b) => a.priority - b.priority || a.order - b.order);
    for (const n of nodes) { n.styled = {}; n.pseudo = {}; n.transitions = {}; n.uiScale = 1; if (OPTS.editSources) n.sources = {}; }
    for (const r of sorted) {
      const parts = parseSelector(r.selector);
      const last = parts[parts.length - 1].c;
      const pseudo = last.pseudo;
      const probe = pseudo ? Object.assign({}, last, { pseudo: null }) : last;
      const partsNoPseudo = parts.slice(0, -1).concat([{ comb: parts[parts.length - 1].comb, c: probe }]);
      for (const n of nodes) {
        if (!matchSelector(n, partsNoPseudo, env)) continue;
        const target = pseudo ? (n.pseudo[pseudo] = n.pseudo[pseudo] || {}) : n.styled;
        for (const [k, v] of Object.entries(r.properties)) {
          target[k] = decode(ctx, v, n.scope);
          if (OPTS.editSources && !pseudo && ["Position","Size","TextSize","Visible","ZIndex"].includes(k))
            n.sources[k] = {sheet:r.sheet, id:r.id, value:target[k]};
        }
        if (r.transitions && !pseudo) Object.assign(n.transitions, r.transitions);
        (n.appliedRules = n.appliedRules || new Set()).add(r.id);
      }
    }
    // Endwerte: Default < Style < explizit gesetzt
    for (const n of nodes) n.props = Object.assign(defaultsFor(n.className), n.styled, n.explicit);
  }

  // ---------- Layout ----------
  const udim = (u, base) => u[0] * base + u[1];
  // TextBounds ohne Zeichnen (fuer AutomaticSize): Studio-Metrik, sonst Browser-Messung
  // Strict Roblox subset shared by preview and editor. Never parse HTML.
  function parseRichText(raw) {
    if (typeof raw !== "string" || raw.length > 262144) return null;
    const runs = [], stack = [];
    const flags = { b: "bold", i: "italic", u: "underline", s: "strike" };
    const entities = { lt:"<", gt:">", amp:"&", apos:"'", quot:'"' };
    let style = {};
    for (const [token] of raw.matchAll(/<[^<>]*>|[^<]+|</g)) {
      if (!token.startsWith("<") || token === "<br/>" || token === "<br />") {
        const text = token.startsWith("<") ? "\n" : token.replace(/&(amp|lt|gt|quot|apos);/g, (_, name) => entities[name]);
        runs.push({ ...style, text });
        if (runs.length > 12000) return null;
      } else if (token.startsWith("</")) {
        const prev = stack.pop();
        if (!prev || token !== "</" + prev.tag + ">") return null;
        style = prev.style;
      } else {
        if (stack.length >= 32) return null;
        if (/^<[bius]>$/.test(token)) {
          stack.push({ tag:token[1], style });
          style = { ...style, [flags[token[1]]]:true };
          continue;
        }
        if (!token.startsWith("<font ") || !token.endsWith(">")) return null;
        let rest = token.slice(5,-1).trimEnd();
        const attrs = {};
        if (!rest) return null;
        while (rest) {
          const attr = /^\s+(color|size)\s*=\s*(["'])([^"'<>]*)\2/.exec(rest);
          if (!attr || Object.hasOwn(attrs,attr[1])) return null;
          const value = attr[3];
          if (attr[1] === "size") {
            if (!/^\d{1,3}$/.test(value) || +value < 1 || +value > 500) return null;
            attrs.size = +value;
          } else if (/^#[0-9a-f]{6}$/i.test(value)) attrs.color = value.toUpperCase();
          else {
            const rgb = /^rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)$/.exec(value);
            if (!rgb || rgb.slice(1).some(v => +v > 255)) return null;
            attrs.color = "#" + rgb.slice(1).map(v => (+v).toString(16).padStart(2,"0")).join("").toUpperCase();
          }
          rest = rest.slice(attr[0].length);
        }
        stack.push({ tag:"font", style });
        style = { ...style, ...attrs };
      }
    }
    return stack.length ? null : { text:runs.map(r => r.text).join(""), runs };
  }
  function richOf(n) {
    if (n.props.RichText !== true || !n.props.Text) return null;
    if (n.richRaw !== n.props.Text) {
      n.richRaw = n.props.Text;
      n.rich = parseRichText(n.richRaw);
      if (!n.rich) log(`${n.id}: Nicht unterstützter RichText als Klartext dargestellt`);
    }
    return n.rich;
  }
  function textOf(p, cls) { return cls === "TextBox" && !p.Text ? "" : p.Text; }
  function textBoundsOf(n) {
    const p = n.props; const txt = textOf(p, n.className);
    if (!txt) return { w: 0, h: p.TextSize };
    const rich = richOf(n);
    if (rich) {
      const font = fontFor(p.FontFace, { css:"sans-serif" });
      let width = 0, total = 0, line = 0, height = p.TextSize;
      for (const run of rich.runs) {
        const size = run.size || p.TextSize;
        const weight = run.bold ? 700 : WEIGHTS[p.FontFace.weight] || 400;
        run.text.split("\n").forEach((text, i) => {
          if (i) { total += height; height = p.TextSize; line = 0; }
          height = Math.max(height, size);
          line += canvasWidth(font.css, weight, size, text, run.italic);
          width = Math.max(width, line);
        });
      }
      return { w:Math.ceil(width), h:Math.ceil(total+height) };
    }
    const fm = OPTS.useFontMetrics !== false ? fontMetricsFor(p.FontFace) : null;
    if (fm) return { w: robloxTextWidth(fm, p.TextSize, txt), h: p.TextSize };
    const f = fontFor(p.FontFace, { css: "sans-serif" });
    return { w: Math.ceil(canvasWidth(f.css, WEIGHTS[p.FontFace.weight] || 400, p.TextSize, txt)), h: p.TextSize };
  }
  function padOf(n, w, h) {
    const p = childrenOf(n, "UIPadding");
    if (!p) return { l: 0, r: 0, t: 0, b: 0 };
    return { l: udim(p.PaddingLeft, w), r: udim(p.PaddingRight, w), t: udim(p.PaddingTop, h), b: udim(p.PaddingBottom, h) };
  }
  // AutomaticSize: Size ist das Minimum, Inhalt (TextBounds bzw. Kinder) + Padding vergroessert
  function autoSize(k) {
    const as = k.props.AutomaticSize; if (!as || as === "None") return;
    const ax = as === "X" || as === "XY", ay = as === "Y" || as === "XY";
    let cw = 0, ch = 0;
    if (TEXT_CLASSES.has(k.className)) { const tb = textBoundsOf(k); cw = tb.w; ch = tb.h; }
    else {
      layoutNode(k);
      const base = contentRect(k);
      if (k.contentSize) { cw = k.contentSize.w; ch = k.contentSize.h; }
      for (const c of guiKids(k)) { cw = Math.max(cw, c.abs.x + c.abs.w - base.x); ch = Math.max(ch, c.abs.y + c.abs.h - base.y); }
    }
    const pd = padOf(k, k.abs.w, k.abs.h);
    if (ax) k.abs.w = Math.max(k.abs.w, cw + pd.l + pd.r);
    if (ay) k.abs.h = Math.max(k.abs.h, ch + pd.t + pd.b);
  }
  function childrenOf(n, cls) {
    const real = n.children.filter((c) => c.className === cls)[0];
    if (real) return real.props;
    if (n.pseudo && n.pseudo[cls]) return Object.assign(defaultsFor(cls), n.pseudo[cls]);
    return null;
  }
  function contentRect(n) {
    const p = childrenOf(n, "UIPadding");
    const r = { x: n.abs.x, y: n.abs.y, w: n.abs.w, h: n.abs.h };
    if (n.className === "ScrollingFrame") { r.y -= n.scroll || 0; r.w = n.canvas.w; r.h = n.canvas.h; }
    if (!p) return r;
    const l = udim(p.PaddingLeft, n.abs.w), rt = udim(p.PaddingRight, n.abs.w);
    const t = udim(p.PaddingTop, n.abs.h), b = udim(p.PaddingBottom, n.abs.h);
    return { x: r.x + l, y: r.y + t, w: r.w - l - rt, h: r.h - t - b };
  }
  function constrainRatio(n) {
    const ar=childrenOf(n,"UIAspectRatioConstraint");
    if (!ar || !Number.isFinite(ar.AspectRatio) || ar.AspectRatio<=0) return;
    const size=n.abs, r=ar.AspectRatio;
    const byHeight=ar.AspectType==="ScaleWithParentSize" ? ar.DominantAxis==="Height" : size.w>size.h*r;
    if (byHeight) size.w=Math.max(0,size.h*r);
    else size.h=Math.max(0,size.w/r);
  }
  function sizeOf(n, base) {
    const s = n.props.Size;
    // SizeConstraint: RelativeXX / RelativeYY beziehen beide Achsen auf Breite bzw. Hoehe des Parents
    const sc = n.props.SizeConstraint;
    const bx = sc === "RelativeYY" ? base.h : base.w, by = sc === "RelativeXX" ? base.w : base.h;
    let w = s[0] * bx + s[1], h = s[2] * by + s[3];
    const c = n.children.find((ch) => ch.className === "UISizeConstraint");
    if (c) {
      const mn = c.props.MinSize, mx = c.props.MaxSize;
      w = Math.min(Math.max(w, mn[0]), mx[0]); h = Math.min(Math.max(h, mn[1]), mx[1]);
    }
    return { w, h };
  }
  const isGui = (n) => GUI_CLASSES.has(n.className);
  function guiKids(n) {
    return n.children.filter((c) => isGui(c) && c.props.Visible !== false);
  }
  function sortLayout(kids, order) {
    const k = kids.slice();
    // Gleichstand: Roblox legt die Reihenfolge nicht fest (in Studio je nach Erzeugungsreihenfolge verschieden gemessen)
    const key = (c) => (order === "LayoutOrder" ? c.props.LayoutOrder + "|" : "") + c.name;
    const seen = new Map();
    for (const c of k) { const kk = key(c); if (seen.has(kk)) log(`${seen.get(kk)} und ${c.id}: gleicher Sortierschluessel (SortOrder ${order}), Reihenfolge in Roblox nicht festgelegt`); else seen.set(kk, c.id); }
    if (order === "LayoutOrder") k.sort((a, b) => a.props.LayoutOrder - b.props.LayoutOrder || a.name.localeCompare(b.name));
    else k.sort((a, b) => a.name.localeCompare(b.name));
    return k;
  }
  function flexSpacing(mode, align, free, count) {
    if (free > 0 && count) {
      if (mode === "SpaceAround") return { start: free / (2 * count), extra: free / count };
      if (mode === "SpaceEvenly") return { start: free / (count + 1), extra: free / (count + 1) };
      if (mode === "SpaceBetween" && count > 1) return { start: 0, extra: free / (count - 1) };
    }
    const end = align === "Right" || align === "Bottom" || align === "End";
    return { start: align === "Center" ? free / 2 : end ? free : 0, extra: 0 };
  }
  function flexSize(k, axis, size) {
    const constraint = childrenOf(k, "UISizeConstraint");
    const i = axis === "w" ? 0 : 1;
    return constraint ? Math.min(constraint.MaxSize[i], Math.max(constraint.MinSize[i], size)) : Math.max(0, size);
  }
  function fillLine(items, axis, free) {
    // Wer eine Groessengrenze erreicht, gibt den Rest an die anderen weiter.
    let active = items;
    while (active.length && Math.abs(free) > 1e-6) {
      const delta = free / active.length;
      const next = [];
      for (const k of active) {
        const requested = k.abs[axis] + delta;
        const size = flexSize(k, axis, requested);
        if (size === requested) next.push(k);
        free -= size - k.abs[axis];
        k.abs[axis] = size;
      }
      if (next.length === active.length) break;
      active = next;
    }
    return free;
  }
  function flexLayout(base, kids, l) {
    const vertical = l.FillDirection === "Vertical";
    const [main, cross, x, y] = vertical ? ["h", "w", "y", "x"] : ["w", "h", "x", "y"];
    const [along, across] = vertical ? [l.VerticalAlignment, l.HorizontalAlignment] : [l.HorizontalAlignment, l.VerticalAlignment];
    const [mode, lineMode] = vertical ? [l.VerticalFlex, l.HorizontalFlex] : [l.HorizontalFlex, l.VerticalFlex];
    const gap = udim(l.Padding, base[main]), lineGap = udim(l.Padding, base[cross]);
    const lines = [];
    let line;
    // Erst mit den gemessenen Groessen umbrechen, dann pro Zeile verteilen.
    for (const k of kids) {
      if (!line || (l.Wraps && line.length + gap + k.abs[main] > base[main] + 1e-6)) {
        line = { items: [], length: 0, breadth: 0 };
        lines.push(line);
      }
      line.length += (line.items.length ? gap : 0) + k.abs[main];
      line.breadth = Math.max(line.breadth, k.abs[cross]);
      line.items.push(k);
    }
    if (!lines.length) return { w: 0, h: 0 };
    const total = lines.reduce((s, row) => s + row.breadth, (lines.length - 1) * lineGap);
    const spare = base[cross] - total;
    const grow = lineMode === "Fill" ? Math.max(0, spare) / lines.length : 0;
    const rows = flexSpacing(lineMode, across, spare - grow * lines.length, lines.length);
    const align = !l.ItemLineAlignment || l.ItemLineAlignment === "Automatic" ? across : l.ItemLineAlignment;
    let cursor = base[y] + rows.start, longest = 0;
    for (const row of lines) {
      const breadth = row.breadth + grow;
      let free = base[main] - row.length;
      if (mode === "Fill") free = fillLine(row.items, main, free);
      const slots = flexSpacing(mode, along, free, row.items.length);
      let pos = base[x] + slots.start;
      for (const k of row.items) {
        if (lineMode === "Fill" || align === "Stretch") k.abs[cross] = flexSize(k, cross, breadth);
        constrainRatio(k);
        k.abs[x] = pos;
        k.abs[y] = cursor + flexSpacing(null, align, breadth - k.abs[cross], 1).start;
        pos += k.abs[main] + gap + slots.extra;
      }
      longest = Math.max(longest, pos - base[x] - slots.start - gap - slots.extra);
      cursor += breadth + lineGap + rows.extra;
    }
    return { [main]: longest, [cross]: cursor - base[y] - rows.start - lineGap - rows.extra };
  }
  function layoutNode(n) {
    const base = contentRect(n);
    const kids = guiKids(n);
    // Unsichtbare Objekte haben in Roblox trotzdem AbsolutePosition/-Size (Layouts ueberspringen sie)
    const allKids = n.children.filter(isGui);
    const hiddenKids = allKids.filter((k) => !kids.includes(k));
    const list = n.children.find((c) => c.className === "UIListLayout");
    const grid = n.children.find((c) => c.className === "UIGridLayout");
    // 1. Groessen
    for (const k of allKids) {
      const s = sizeOf(k, base);
      k.abs = { x: 0, y: 0, w: s.w, h: s.h };
      autoSize(k);
      constrainRatio(k);
    }
    // 2. Positionen
    if (grid) {
      const g = grid.props;
      let cw = udim([g.CellSize[0], g.CellSize[1]], base.w), ch = udim([g.CellSize[2], g.CellSize[3]], base.h);
      // UIAspectRatioConstraint unter dem UIGridLayout: Zellen auf Seitenverhaeltnis begrenzen (FitWithinMaxSize)
      const ar = grid.children.find((c) => c.className === "UIAspectRatioConstraint");
      if (ar) { const r = ar.props.AspectRatio; if (cw / ch > r) cw = ch * r; else ch = cw / r; }
      const px = udim([g.CellPadding[0], g.CellPadding[1]], base.w), py = udim([g.CellPadding[2], g.CellPadding[3]], base.h);
      let perRow = Math.max(1, Math.floor((base.w + px) / (cw + px)));
      if (g.FillDirectionMaxCells > 0) perRow = Math.min(perRow, g.FillDirectionMaxCells);
      sortLayout(kids, g.SortOrder).forEach((k, i) => {
        const col = i % perRow, row = Math.floor(i / perRow);
        k.abs = { x: base.x + col * (cw + px), y: base.y + row * (ch + py), w: cw, h: ch };
        constrainRatio(k);
      });
      const rows = Math.ceil(kids.length / perRow);
      n.contentSize = { w: base.w, h: rows ? rows * ch + (rows - 1) * py : 0 };
      grid.meta = { cellW: cw, cellH: ch, perRow };
    } else if (list && (list.props.Wraps || [list.props.HorizontalFlex, list.props.VerticalFlex].some((v) => v && v !== "None")
      || (list.props.ItemLineAlignment && list.props.ItemLineAlignment !== "Automatic"))) {
      n.contentSize = flexLayout(base, sortLayout(kids, list.props.SortOrder), list.props);
    } else if (list) {
      const l = list.props; const vertical = l.FillDirection === "Vertical";
      const pad = udim(l.Padding, vertical ? base.h : base.w);
      const sorted = sortLayout(kids, l.SortOrder);
      // Ausrichtung entlang der Fuellrichtung: ganzer Lauf wird verschoben
      const run = sorted.reduce((s, k) => s + (vertical ? k.abs.h : k.abs.w), 0) + pad * Math.max(0, sorted.length - 1);
      const along = vertical ? l.VerticalAlignment : l.HorizontalAlignment;
      const free = (vertical ? base.h : base.w) - run;
      let cur = along === "Center" ? free / 2 : along === "Bottom" || along === "Right" ? free : 0;
      const start = cur;
      sorted.forEach((k) => {
        if (vertical) {
          const off = l.HorizontalAlignment === "Center" ? (base.w - k.abs.w) / 2 : l.HorizontalAlignment === "Right" ? base.w - k.abs.w : 0;
          k.abs.x = base.x + off; k.abs.y = base.y + cur; cur += k.abs.h + pad;
        } else {
          const off = l.VerticalAlignment === "Center" ? (base.h - k.abs.h) / 2 : l.VerticalAlignment === "Bottom" ? base.h - k.abs.h : 0;
          k.abs.y = base.y + off; k.abs.x = base.x + cur; cur += k.abs.w + pad;
        }
      });
      n.contentSize = { w: vertical ? base.w : Math.max(0, cur - start - pad), h: vertical ? Math.max(0, cur - start - pad) : base.h };
    }
    for (const k of grid || list ? hiddenKids : allKids) {
      {
        const p = k.props.Position, a = k.props.AnchorPoint;
        k.abs.x = base.x + p[0] * base.w + p[1] - a[0] * k.abs.w;
        k.abs.y = base.y + p[2] * base.h + p[3] - a[1] * k.abs.h;
      }
    }
    // 3. Rekursion (ScrollingFrame: Canvas bestimmen)
    for (const k of allKids) {
      if (k.className === "ScrollingFrame") {
        const cs = k.props.CanvasSize;
        // Canvas ist mindestens so gross wie das Fenster (AbsoluteCanvasSize in Studio gemessen)
        k.canvas = { w: Math.max(udim([cs[0], cs[1]], k.abs.w), k.abs.w), h: Math.max(udim([cs[2], cs[3]], k.abs.h), k.abs.h) };
        k.scroll = 0;
      }
      layoutNode(k);
      if (k.className === "ScrollingFrame" && k.props.AutomaticCanvasSize !== "None") {
        // Inhaltsausdehnung der Kinder relativ zum Canvas-Ursprung
        let maxY = 0, maxX = 0;
        for (const c of guiKids(k)) { maxY = Math.max(maxY, c.abs.y + c.abs.h - k.abs.y); maxX = Math.max(maxX, c.abs.x + c.abs.w - k.abs.x); }
        if (k.props.AutomaticCanvasSize.includes("Y")) k.canvas.h = Math.max(k.canvas.h, maxY);
        if (k.props.AutomaticCanvasSize.includes("X")) k.canvas.w = Math.max(k.canvas.w, maxX);
      }
      if (k.className === "ScrollingFrame") { k.canvas.w = Math.max(k.canvas.w, k.abs.w); k.canvas.h = Math.max(k.canvas.h, k.abs.h); }
      // UIScale (echte Instance oder Pseudo-Instance): Teilbaum um den AnchorPoint skalieren (in Studio gemessen)
      const sc = childrenOf(k, "UIScale");
      if (sc && sc.Scale !== 1) scaleSubtree(k, sc.Scale);
    }
  }
  function scaleSubtree(k, f) {
    const a = k.props.AnchorPoint || [0, 0];
    const ox = k.abs.x + a[0] * k.abs.w, oy = k.abs.y + a[1] * k.abs.h;
    const walk = (n) => {
      if (n.abs) { n.abs = { x: ox + (n.abs.x - ox) * f, y: oy + (n.abs.y - oy) * f, w: n.abs.w * f, h: n.abs.h * f }; }
      if (n.canvas) n.canvas = { w: n.canvas.w * f, h: n.canvas.h * f };
      n.uiScale = (n.uiScale || 1) * f;
      n.children.forEach(walk);
    };
    walk(k);
  }
  function evalQueries(nodes, env) {
    const mine = nodes.filter((n) => n.className === "StyleQuery").map((n) => n.id);
    const before = mine.filter((id) => env.activeQueries.has(id)).sort().join(",");
    mine.forEach((id) => env.activeQueries.delete(id));
    for (const n of nodes) {
      if (n.className !== "StyleQuery" || !n.parent || !n.parent.abs) continue;
      const c = {}; for (const [k, v] of Object.entries(n.conditions || {})) c[k] = v.value || v;
      const s = n.parent.abs; let ok = true;
      if (c.MaxSize) ok = ok && s.w < c.MaxSize[0] && s.h < c.MaxSize[1];
      if (c.MinSize) ok = ok && s.w >= c.MinSize[0] && s.h >= c.MinSize[1];
      if (c.AspectRatioRange) { const r = s.w / s.h; ok = ok && r >= c.AspectRatioRange[0] && r < c.AspectRatioRange[1]; }
      if (c.PreferredInput) ok = ok && c.PreferredInput === (env.preferredInput || "KeyboardAndMouse");
      if (ok) env.activeQueries.add(n.id);
    }
    return before !== mine.filter((id) => env.activeQueries.has(id)).sort().join(",");
  }

  // ---------- Zeichnen ----------
  const FONT_MAP = {
    "rbxasset://fonts/families/Montserrat.json": { css: "'Montserrat', sans-serif", substitute: false },
    "rbxasset://fonts/families/GothamSSm.json": { css: "'Montserrat', sans-serif", substitute: true }, // Gotham nicht frei verfuegbar
    "rbxasset://fonts/families/LegacyArial.json": { css: "Arial, sans-serif", substitute: true },
    "rbxasset://fonts/families/FredokaOne.json": { css: "'Fredoka', sans-serif", substitute: true }, // Fredoka (variabel) statt Fredoka One
    // Roblox-Fonts mit identischer Google-Fonts-Quelle (fuer Font-Matching im Referenz-Nachbau)
    "rbxasset://fonts/families/LuckiestGuy.json": { css: "'Luckiest Guy', sans-serif", substitute: false },
    "rbxasset://fonts/families/Bangers.json": { css: "'Bangers', sans-serif", substitute: false },
    "rbxasset://fonts/families/Nunito.json": { css: "'Nunito', sans-serif", substitute: false },
    "rbxasset://fonts/families/Oswald.json": { css: "'Oswald', sans-serif", substitute: false },
    "rbxasset://fonts/families/Ubuntu.json": { css: "'Ubuntu', sans-serif", substitute: false },
    "rbxasset://fonts/families/TitilliumWeb.json": { css: "'Titillium Web', sans-serif", substitute: false },
    "rbxasset://fonts/families/SourceSansPro.json": { css: "'Source Sans 3', sans-serif", substitute: true },
  };
  // Lokale Roblox-Schriften (aus der Studio-Installation, vom Render-Server registriert): exakte Glyphen.
  // Schlüssel "<family json>|<weight>" -> CSS-Familie. Fehlt eine Schnitt-Datei lokal, gilt FONT_MAP.
  function fontFor(ff, dflt) {
    const loc = window.RUI_LOCAL_FONTS || {};
    const w = WEIGHTS[ff.weight] || 400;
    const css = loc[ff.family + "|" + w];
    const base = FONT_MAP[ff.family] || dflt;
    if (css) return { css: `'${css}', ${base ? base.css : "sans-serif"}`, substitute: false, local: true };
    return base;
  }
  const WEIGHTS = { Thin: 100, ExtraLight: 200, Light: 300, Regular: 400, Medium: 500, SemiBold: 600, Bold: 700, ExtraBold: 800, Heavy: 900 };
  const hexToRgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const rgba = (h, transp) => { const [r, g, b] = hexToRgb(h); return `rgba(${r},${g},${b},${1 - (transp || 0)})`; };
  const mulHex = (a, b) => { const x = hexToRgb(a), y = hexToRgb(b); return "#" + x.map((v, i) => Math.round((v * y[i]) / 255).toString(16).padStart(2, "0")).join(""); };

  // UIGradient -> CSS: ColorSequence * Grundfarbe, Transparenz = Grund * NumberSequence.
  // In Studio 0.749 gemessen: Farben werden in Gamma-2-Raum interpoliert (c = sqrt(lerp(a^2, b^2))),
  // Transparenz linear; Radial = Kreis mit Radius (Breite + Hoehe) / 4 um die Mitte.
  const lerpHex = (a, b, f) => { const x = hexToRgb(a), y = hexToRgb(b); return "#" + x.map((v, i) => Math.round(Math.sqrt(v * v + (y[i] * y[i] - v * v) * f)).toString(16).padStart(2, "0")).join(""); };
  function seqAt(seq, t, key, lerp) {
    if (t <= seq[0].t) return seq[0][key];
    for (let i = 1; i < seq.length; i++) if (t <= seq[i].t) { const a = seq[i - 1], b = seq[i]; const f = b.t > a.t ? (t - a.t) / (b.t - a.t) : 0; return lerp(a[key], b[key], f); }
    return seq[seq.length - 1][key];
  }
  function gradientCss(g, baseHex, baseT, w, h) {
    const cs = g.Color, ts = g.Transparency;
    const keyTimes = [...new Set([...cs.map((k) => k.t), ...ts.map((k) => k.t)])].sort((a, b) => a - b);
    // Zwischenstopps, damit der Browser (sRGB-linear zwischen Stopps) der Gamma-2-Kurve folgt
    const times = [];
    keyTimes.forEach((t, i) => { times.push(t); const n = keyTimes[i + 1]; if (n !== undefined) for (let j = 1; j < 8; j++) times.push(t + ((n - t) * j) / 8); });
    const samples = times.map((t) => {
      const c = mulHex(baseHex, seqAt(cs, t, "c", lerpHex));
      const tr = seqAt(ts, t, "v", (a, b, f) => a + (b - a) * f);
      return { at: t, color: c, alpha: (1 - (baseT || 0)) * (1 - tr) };
    });
    const scale = Math.max(.001, g.Scale ?? 1);
    const center = (g.Offset || [0, 0]).map((v) => v + .5);
    if (g.TileMode && g.TileMode !== "Clamp") log(`UIGradient.TileMode ${g.TileMode} als Clamp dargestellt`);
    if (g.Type === "Radial") {
      const stops = samples.map((s) => `${rgba(s.color, 1 - s.alpha)} ${s.at * 100}%`).join(", ");
      return `radial-gradient(circle ${((w || 0) + (h || 0)) * scale / 4}px at ${center[0]*100}% ${center[1]*100}%, ${stops})`;
    }
    const type = { Elliptical: "radial", Conical: "angular" }[g.Type] || "linear";
    if (type === "angular" && scale < 1) samples.forEach((s) => { s.at *= scale; });
    return paintStopsCss({ type, angle: g.Rotation || 0, center, scale: [scale, scale] }, w, h, samples);
  }
  const gradOf = (n) => { const g = n.children.find((c) => c.className === "UIGradient"); return g && g.props.Enabled !== false ? g.props : null; };
  // Canvas-Farbstopps sind unabhaengig von den vereinfachten nativen Keypoints.
  // Die gleiche Funktion liefert den Hintergrund fuer Inspector und Zeichenflaeche.
  function paintCss(g, width = 100, height = 100, opacity = 1, tint = "#ffffff") {
    const finite = (x, fallback) => Number.isFinite(x) ? x : fallback;
    const clamp = (x) => Math.min(1, Math.max(0, x));
    const legacy = !g?.stops && Array.isArray(g?.colors);
    const source = legacy ? g.colors.map((color) => ({ color })) : g?.stops;
    if (!Array.isArray(source) || source.length < 2 || source.length > 20) return "none";
    const stops = source.map((s, i) => ({
      at: clamp(finite(s?.at, i / (source.length - 1))),
      color: mulHex(tint, /^#[0-9a-f]{6}$/i.test(s?.color) ? s.color : "#000000"),
      alpha: clamp(finite(s?.opacity, 1)) * clamp(opacity),
    })).sort((a, b) => a.at - b.at);
    return paintStopsCss({ ...g, angle: finite(g.angle, legacy ? 90 : 0) }, width, height, stops);
  }
  function paintStopsCss(g, width, height, stops) {
    const finite = (x, fallback) => Number.isFinite(x) ? x : fallback;
    const w = Math.max(.001, finite(width, 100)), h = Math.max(.001, finite(height, 100));
    const cx = finite(g.center?.[0], .5), cy = finite(g.center?.[1], .5);
    const sx = Math.max(1e-9, finite(g.scale?.[0], 1)), sy = Math.max(1e-9, finite(g.scale?.[1], 1));
    const angle = g.angle % 360;
    const theta = angle * Math.PI / 180;
    const pct = (t) => +(t * 100).toFixed(8) + "%";
    const at = `at ${pct(cx)} ${pct(cy)}`;
    const css = (s, t = s.at) => `${rgba(s.color, 1 - s.alpha)} ${pct(t)}`;
    if (g.type === "angular") {
      // Elliptische Winkelachse. Zwischenwerte halten die Winkelinterpolation
      // bei ungleichen Radien auch zwischen weit entfernten Stopps stabil.
      const values = [];
      const map = (t) => {
        if (t === 0 || t === 1 || sx === sy) return t;
        const rad = t * 2 * Math.PI;
        const phi = Math.atan2(sy * Math.sin(rad), sx * Math.cos(rad));
        return phi / (2 * Math.PI) + (phi < 0 ? 1 : 0);
      };
      stops.forEach((s, i) => {
        values.push(css(s, map(s.at)));
        const next = stops[i + 1];
        if (!next || sx === sy || next.at === s.at) return;
        const steps = Math.ceil((next.at - s.at) * 96);
        const a = hexToRgb(s.color), b = hexToRgb(next.color);
        for (let j = 1; j < steps; ++j) {
          const f = j / steps;
          const alpha = s.alpha * (1 - f) + next.alpha * f;
          const rgb = a.map((v, k) => alpha ? Math.round((v * s.alpha * (1 - f) + b[k] * next.alpha * f) / alpha) : 0);
          values.push(`rgba(${rgb.join(",")},${alpha}) ${pct(map(s.at + f * (next.at - s.at)))}`);
        }
      });
      return `conic-gradient(from ${angle + 90}deg ${at}, ${values.join(", ")})`;
    }
    if (g.type === "radial" && angle % 180 === 0) {
      return `radial-gradient(ellipse ${pct(sx / 2)} ${pct(sy / 2)} ${at}, ${stops.map((s) => css(s)).join(", ")})`;
    }
    if (g.type === "diamond" || g.type === "radial") {
      // CSS kennt weder gedrehte Ellipsen noch Rauten. SVG skaliert ohne
      // Rasterdatei. Vier gespiegelte lineare Gradienten bilden |x| + |y|.
      const tags = stops.map((s) => `<stop offset="${s.at}" stop-color="${s.color}" stop-opacity="${s.alpha}"/>`).join("");
      const rx = w * sx / 2, ry = h * sy / 2;
      const transform = `translate(${cx * w} ${cy * h}) rotate(${angle}) scale(${rx} ${ry})`;
      const extent = Math.ceil(((1 + Math.abs(cx)) * w + (1 + Math.abs(cy)) * h) / Math.min(rx, ry)) + 1;
      const diamond = g.type === "diamond";
      const tag = diamond ? "linearGradient" : "radialGradient";
      const def = diamond ? 'x1="0" y1="0" x2=".5" y2=".5"' : 'cx="0" cy="0" r="1"';
      // Avoid hairline seams between antialiased quadrants of opaque, rotated diamonds.
      const seam = stops.every(s => s.alpha === 1) ? 0.9 / Math.min(rx, ry) : 0;
      const body = diamond ? ["1 1", "-1 1", "-1 -1", "1 -1"].map((signs) =>
        `<rect transform="scale(${signs})" x="-${seam}" y="-${seam}" width="${extent + seam}" height="${extent + seam}" shape-rendering="crispEdges"/>`).join("")
        : `<rect x="-${extent}" y="-${extent}" width="${2 * extent}" height="${2 * extent}"/>`;
      const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><defs><${tag} id="g" gradientUnits="userSpaceOnUse" ${def}>${tags}</${tag}></defs><g transform="${transform}" fill="url(#g)">${body}</g></svg>`;
      return `url("data:image/svg+xml,${encodeURIComponent(svg)}")`;
    }
    // CSS misst Laengen entlang der Projektion des gesamten Rechtecks.
    const dx = w * Math.cos(theta), dy = h * Math.sin(theta);
    const offset = ((cx - .5) * dx + (cy - .5) * dy) / (Math.abs(dx) + Math.abs(dy));
    const values = stops.map((s) => css(s, .5 + offset + (s.at - .5) * sx));
    return `linear-gradient(${angle + 90}deg, ${values.join(", ")})`;
  }
  function strokeShadow(th, color) {
    // runde Ecken wie LineJoinMode Round: Ring aus Schatten-Kopien
    const out = []; const steps = Math.max(12, Math.ceil(th * 8));
    for (let i = 0; i < steps; i++) { const a = (2 * Math.PI * i) / steps; out.push(`${(Math.cos(a) * th).toFixed(2)}px ${(Math.sin(a) * th).toFixed(2)}px 0 ${color}`); }
    return out.join(", ");
  }

  // Bildebene fuer ImageLabel/ImageButton: liegt ueber dem Hintergrund, unter Text und Kindern
  function imageLayer(n, p, radius) {
    const img = document.createElement("div");
    img.className = "img"; img.dataset.layer = "image";
    const url = `url("${p.Image.replace(/"/g, '\\"')}")`;
    Object.assign(img.style, { position: "absolute", inset: "0", pointerEvents: "none", opacity: String(1 - p.ImageTransparency), boxSizing: "border-box" });
    if (radius) { img.style.borderRadius = radius + "px"; img.style.overflow = "hidden"; }
    if (/^#[0-9a-f]{6}$/i.test(p.ImageColor3) && p.ImageColor3.toUpperCase() !== "#FFFFFF") {
      // Multiply RGB in sRGB, retaining the icon's own alpha and ImageTransparency.
      const id = "rui-tint-" + (++adjustmentId);
      const svg = svgChild(img, "svg", {width:0, height:0, "aria-hidden":true});
      svg.style.position = "absolute";
      const filter = svgChild(svgChild(svg, "defs", {}), "filter", {id,"color-interpolation-filters":"sRGB"});
      const transfer = svgChild(filter, "feComponentTransfer", {});
      hexToRgb(p.ImageColor3).forEach((v,i)=>svgChild(transfer, "feFunc"+"RGB"[i], {type:"linear",slope:v/255}));
      img.style.filter = "url(#"+id+")";
    }
    const st = p.ScaleType || "Stretch";
    const [rw,rh] = p.ImageRectSize || [0,0];
    if (rw || rh) {
      const [ox,oy] = p.ImageRectOffset || [0,0], source = IMAGE_SIZE.get(p.Image);
      if (source && rw>0 && rh>0 && (st==="Crop" || st==="Stretch" || st==="Fit")) {
        const {w,h} = n.abs;
        const scale = st==="Fit" ? Math.min(w/rw,h/rh) : Math.max(w/rw,h/rh);
        const sx = st==="Stretch" ? w/rw : scale, sy = st==="Stretch" ? h/rh : scale;
        const left=(w-rw*sx)/2, top=(h-rh*sy)/2;
        img.style.background = `${url} ${left-ox*sx}px ${top-oy*sy}px / ${source[0]*sx}px ${source[1]*sy}px no-repeat`;
        if (st==="Fit") img.style.clipPath = `inset(${Math.max(0,top)}px ${Math.max(0,left)}px)`;
        return img;
      }
      log(`ImageRect auf ${n.id}: Bildgrösse fehlt oder Ausschnitt nicht unterstützt`);
    }
    if (st === "Slice") {
      const size = IMAGE_SIZE.get(p.Image);
      const c = p.SliceCenter || [0, 0, 0, 0];
      if (!size) { log(`ScaleType Slice auf ${n.id}: Bildgroesse unbekannt (assets[].size fehlt), gestreckt`); img.style.background = `${url} center / 100% 100% no-repeat`; return img; }
      const sl = [c[1], size[0] - c[2], size[1] - c[3], c[0]].map((v) => Math.max(0, v)); // oben, rechts, unten, links
      const k = (p.SliceScale || 1) * (n.uiScale || 1);
      Object.assign(img.style, { borderStyle: "solid", borderColor: "transparent", borderWidth: sl.map((v) => v * k + "px").join(" "), borderImage: `${url} ${sl.join(" ")} fill / ${sl.map((v) => v * k + "px").join(" ")} / 0 stretch` });
    } else if (st === "Fit") img.style.background = `${url} center / contain no-repeat`;
    else if (st === "Crop") img.style.background = `${url} center / cover no-repeat`;
    else if (st === "Tile") { const t = p.TileSize || [1, 0, 1, 0]; img.style.background = `${url} 0 0 / ${t[0] * 100}% ${t[2] * 100}% repeat`; if (t[1] || t[3]) log(`TileSize-Offset auf ${n.id} nicht dargestellt`); }
    else img.style.background = `${url} center / 100% 100% no-repeat`;
    return img;
  }

  // Additional SwissUI paints. Keep native objects and their geometry intact.
  const stackBlends = new Set(["normal", "multiply", "screen", "overlay", "darken", "lighten", "color-dodge", "color-burn",
    "hard-light", "soft-light", "difference", "exclusion", "hue", "saturation", "color", "luminosity"]);
  const stackNum = (v, fallback, min = 0, max = 1) => Number.isFinite(v) ? Math.min(max, Math.max(min, v)) : fallback;
  const stackBlend = (v) => stackBlends.has(v) ? v : "normal";
  const stackColor = (v) => /^#[\da-f]{6}$/i.test(v) ? v : "#000000";
  const stackItems = (items, limit) => Array.isArray(items) ? items.slice(0, limit).filter((v) => v && v.visible !== false) : [];
  function paintAsset(ctx, item, el, id) {
    const a = ctx.assets[item.asset];
    if (!a || !["image", "spritesheet", "animatedImage"].includes(a.kind)) return null;
    const raw = decode(ctx, { $type: "Content", asset: item.asset }, {});
    if (!raw || typeof raw !== "string") return null;
    let url;
    try { url = new URL(raw, document.baseURI); } catch { return null; }
    // Only the editor's own assets and embedded raster previews. Stack data
    // cannot provide raw CSS, a remote image URL or an arbitrary local path.
    const local = url.protocol === "file:" && location.protocol === "file:" && /\.(png|jpe?g|webp|gif|avif)$/i.test(url.pathname);
    const sameOrigin = /^https?:$/.test(url.protocol) && url.origin === location.origin;
    if (!(local || sameOrigin || /^data:image\/(png|jpe?g|webp|gif|avif);base64,/i.test(url.href))) return null;
    const preload = new Image();
    preload.hidden = true;
    preload.style.display = "none";
    preload.alt = "";
    preload.onerror = () => log(`${id}: Bild-Asset ${item.asset} konnte nicht geladen werden`);
    preload.src = url.href;
    el.appendChild(preload); // ai/render.js waits on document.images before exporting.
    const x = stackNum(item.position?.[0], .5), y = stackNum(item.position?.[1], .5);
    const tw = stackNum(item.tileSize?.[0], 64, 1, 8192), th = stackNum(item.tileSize?.[1], 64, 1, 8192);
    return { image: `url(${JSON.stringify(url.href)})`, position: `${100*x}% ${100*y}%`,
      size: item.fit === "contain" ? "contain" : item.fit === "stretch" ? "100% 100%" : item.fit === "tile" ? `${tw}px ${th}px` : "cover",
      repeat: item.fit === "tile" ? "repeat" : "no-repeat" };
  }
  function stackMask(ctx, n, mask, el) {
    const { w, h } = n.abs;
    if (w <= 0 || h <= 0) return;
    let source;
    if (mask.type === "image") source = paintAsset(ctx, mask, el, n.id);
    else if (mask.type === "gradient") source = { image: paintCss(mask.gradient, w, h) };
    else {
      const x = stackNum(mask.center?.[0], .5, -1, 2) * w, y = stackNum(mask.center?.[1], .5, -1, 2) * h;
      const rx = stackNum(mask.scale?.[0], 1, .001, 5) * w / 2, ry = stackNum(mask.scale?.[1], 1, .001, 5) * h / 2;
      let shape;
      if (mask.type === "ellipse") shape = `<ellipse cx="${x}" cy="${y}" rx="${rx}" ry="${ry}"/>`;
      if (mask.type === "rectangle") shape = `<rect x="${x-rx}" y="${y-ry}" width="${2*rx}" height="${2*ry}" rx="${stackNum(mask.radius, 0, 0, 8192)}"/>`;
      if (mask.type === "polygon" && Array.isArray(mask.points) && mask.points.length >= 3) {
        const points = mask.points.slice(0, 64).map((p) => [stackNum(p?.[0], 0, -1, 2)*w, stackNum(p?.[1], 0, -1, 2)*h].join(",")).join(" ");
        shape = `<polygon points="${points}"/>`;
      }
      if (shape) {
        const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" fill="white" preserveAspectRatio="none">${shape}</svg>`;
        source = { image: `url("data:image/svg+xml,${encodeURIComponent(svg)}")` };
      }
    }
    if (!source?.image || source.image === "none") { log(`${n.id}: Keine nutzbare Maskenquelle`); return; }
    const invert = mask.invert === true;
    const mode = mask.mode === "luminance" ? "luminance" : "alpha";
    const pair = (first, second) => invert ? first + ", " + second : second;
    Object.assign(el.style, {
      maskImage: pair("linear-gradient(white, white)", source.image),
      maskSize: pair("100% 100%", source.size || "100% 100%"),
      maskPosition: pair("center", source.position || "center"),
      maskRepeat: pair("no-repeat", source.repeat || "no-repeat"),
      maskMode: pair("alpha", mode), maskComposite: invert ? "exclude" : "add",
    });
  }
  // One SVG filter per group. Keep all stages in sRGB, including opacity and selection edges.
  let adjustmentId = 0;
  function svgChild(parent, tag, props) {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k,v] of Object.entries(props)) el.setAttribute(k, String(v));
    parent.appendChild(el);
    return el;
  }
  function adjustmentFilter(host, stack, w, h) {
    const layers = stackItems(stack.adjustments, 12).filter(v => stackNum(v.opacity, 1) > 0);
    if (!layers.length || !(w > 0 && h > 0)) return "";
    const ns = "http://www.w3.org/2000/svg", add = svgChild;
    const svg = add(host, "svg", {width:0, height:0, "aria-hidden":true});
    Object.assign(svg.style, {position:"absolute", pointerEvents:"none"});
    const id = "rui-corrections-" + (++adjustmentId);
    const filter = add(add(svg, "defs", {}), "filter", {id, "color-interpolation-filters":"sRGB",
      x:"-50%", y:"-50%", width:"200%", height:"200%"});
    let base = "SourceGraphic";
    const table = fn => Array.from({length:256}, (_,i) => stackNum(fn(i/255), i/255).toFixed(6)).join(" ");
    for (const [index,a] of layers.entries()) {
      const effect = "effect"+index;
      const step = (name, attrs, result = effect) => add(filter, name, {in:base,result,...attrs});
      const t = stackNum(a.amount, 0, -180, 255);
      const linear = (slope,intercept=0) => ({type:"linear",slope,intercept});
      const transfer = (fn,channel) => {
        const element = step("feComponentTransfer", {});
        for (const c of ["red","green","blue"]) if (!channel || channel==="rgb" || channel===c)
          add(element, "feFunc"+c[0].toUpperCase(), typeof fn==="function" ? fn(c) : fn);
      };
      switch (a.type) {
        case "exposure": transfer(linear(Math.pow(2, stackNum(t,0,-4,4)))); break;
        case "brightness": transfer(linear(1,t/100)); break;
        case "contrast": transfer(linear(1+t/100,-t/200)); break;
        case "temperature": transfer(c => linear(1, c==="red" ? t/400 : c==="blue" ? -t/400 : 0)); break;
        case "invert": transfer(linear(-1,1)); break;
        case "hue": step("feColorMatrix", {type:"hueRotate",values:t}); break;
        case "grayscale":
        case "saturation": step("feColorMatrix", {type:"saturate",values:a.type==="grayscale" ? 0 : 1+t/100}); break;
        case "threshold":
          step("feColorMatrix", {type:"saturate",values:0},effect+"g");
          {
            const f = step("feComponentTransfer", {in:effect+"g"});
            const values = table(v => v*255>=t ? 1 : 0);
            for (const c of "RGB") add(f, "feFunc"+c, {type:"discrete",tableValues:values});
          }
          break;
        case "levels": {
          const lo=stackNum(a.black,0,0,254), hi=stackNum(a.white,255,lo+0.0001,255);
          transfer({type:"table",tableValues:table(x => Math.pow(stackNum((255*x-lo)/(hi-lo),0),
            1/stackNum(a.gamma,1,.1,4)))},a.channel);
          break;
        }
        case "curves": {
          if (!Array.isArray(a.points)) continue;
          const pts=a.points.slice(0,32).filter(Array.isArray);
          if (pts.length<2) continue;
          let j=1;
          transfer({type:"table",tableValues:table(x => {
            while (j+1<pts.length && x>pts[j][0]) j++;
            const [x0,y0]=pts[j-1], [x1,y1]=pts[j];
            return +y0 + (y1-y0)*(x-x0)/(x1-x0);
          })},a.channel);
          break;
        }
        case "blur": step("feGaussianBlur",{stdDeviation:stackNum(t,0,0,64)}); break;
        case "sharpen":
          step("feGaussianBlur",{stdDeviation:1.25},effect+"b");
          step("feComposite",{operator:"arithmetic",in2:effect+"b",k2:1+t/50,k3:-t/50});
          break;
        default: continue;
      }
      const opacity = stackNum(a.opacity,1);
      let current=effect;
      if (opacity<1) {
        current=effect+"mix";
        step("feComposite",{in:effect,in2:base,operator:"arithmetic",k2:opacity,k3:1-opacity},current);
      }
      const mask=a.selection;
      if (mask && typeof mask==="object") {
        // Build a self-contained mask. Only computed numbers reach the SVG data URL.
        let shape="";
        if (Array.isArray(mask.bounds) && mask.bounds.length===4) {
          const [x,y,b,d]=mask.bounds.map((v,i)=>stackNum(v,0)*(i%2?h:w));
          shape=mask.type==="ellipse" ? `<ellipse cx="${x+b/2}" cy="${y+d/2}" rx="${b/2}" ry="${d/2}"/>`
            : `<rect x="${x}" y="${y}" width="${b}" height="${d}"/>`;
        } else if (Array.isArray(mask.points)) {
          const pts=mask.points.slice(0,512).filter(Array.isArray).map(p=>[stackNum(p[0],0)*w,stackNum(p[1],0)*h]);
          const size=stackNum(mask.size,.15,.001,2)*Math.min(w,h);
          if (pts.length) shape=mask.type!=="brush" ? `<polygon points="${pts.join(" ")}"/>` :
            pts.length===1 ? `<circle cx="${pts[0][0]}" cy="${pts[0][1]}" r="${size/2}"/>` :
            `<polyline points="${pts.join(" ")}" fill="none" stroke="black" stroke-width="${size}" stroke-linecap="round" stroke-linejoin="round"/>`;
        }
        if (!shape) continue;
        const data=`<svg xmlns="${ns}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">${shape}</svg>`;
        let sel=effect+"sel";
        add(filter,"feImage",{result:sel,x:0,y:0,width:w,height:h,preserveAspectRatio:"none",
          href:"data:image/svg+xml,"+encodeURIComponent(data)});
        if (mask.feather>0) {
          step("feGaussianBlur",{in:sel,stdDeviation:stackNum(mask.feather,0,0,128)},sel+"soft");
          sel+="soft";
        }
        step("feComposite",{in:current,in2:sel,operator:mask.invert?"out":"in"},effect+"inside");
        step("feComposite",{in2:sel,operator:mask.invert?"in":"out"},effect+"outside");
        current=effect+"masked";
        step("feComposite",{in:effect+"inside",in2:effect+"outside",operator:"arithmetic",k2:1,k3:1},current);
      }
      base=current;
    }
    if (base==="SourceGraphic") { svg.remove(); return ""; }
    return "url(#"+id+")";
  }
  function stackPaint(ctx, n, el, parent) {
    const stack = n.stack, a = n.abs;
    const overlay = (kind) => {
      const layer = document.createElement("div");
      layer.dataset.layer = kind;
      layer.setAttribute("aria-hidden", "true");
      Object.assign(layer.style, { position: "absolute", inset: "0", borderRadius: "inherit", pointerEvents: "none" });
      el.appendChild(layer);
      return layer;
    };
    const fills = stackItems(stack.fills, 16);
    if (fills.length) el.style.isolation = "isolate";
    for (const fill of fills) {
      const layer = overlay("stack-fill");
      layer.style.mixBlendMode = stackBlend(fill.blend);
      layer.style.opacity = String(stackNum(fill.opacity, 1));
      if (fill.type === "solid") layer.style.backgroundColor = stackColor(fill.color);
      if (fill.type === "gradient") layer.style.backgroundImage = paintCss(fill.gradient, a.w, a.h);
      if (fill.type === "image") {
        const source = paintAsset(ctx, fill, layer, n.id);
        if (source) Object.assign(layer.style, { backgroundImage: source.image, backgroundRepeat: source.repeat,
          backgroundSize: source.size, backgroundPosition: source.position });
        else log(`${n.id}: Bild-Asset ${fill.asset} für Stapelfüllung nicht verfügbar`);
      }
    }
    const filters = [], backdrops = [], shadows = [], inset = [];
    for (const effect of stackItems(stack.effects, 12)) {
      const type = effect.type;
      if (type === "shadow" || type === "innerShadow") {
        const x = stackNum(effect.x, 0, -2048, 2048), y = stackNum(effect.y, 4, -2048, 2048);
        const blur = stackNum(effect.blur, 12, 0, 256), spread = stackNum(effect.spread, 0, -512, 512);
        const color = rgba(stackColor(effect.color), 1 - stackNum(effect.opacity, .25));
        const value = `${x}px ${y}px ${blur}px ${spread}px ${color}`;
        if (type === "shadow") shadows.unshift(value);
        else inset.unshift("inset " + value);
      } else if (type === "blur" || type === "backdropBlur") {
        (type === "blur" ? filters : backdrops).push(`blur(${stackNum(effect.radius, 8, 0, 128)}px)`);
      } else if (["brightness", "contrast", "saturate"].includes(type)) {
        filters.push(`${type}(${stackNum(effect.amount, 1, 0, 5)})`);
      }
    }
    if (shadows.length) el.style.boxShadow = [...shadows, el.style.boxShadow].filter(Boolean).join(", ");
    if (inset.length) overlay("stack-inset").style.boxShadow = inset.join(", ");
    if (backdrops.length) el.style.backdropFilter = backdrops.join(" ");
    const mask = stack.mask?.visible !== false && stack.mask;
    const corrections = adjustmentFilter(parent, stack, a.w, a.h);
    if (corrections) filters.push(corrections);
    const opacity = stackNum(stack.opacity, 1), blend = stackBlend(stack.blend);
    if (!mask && !filters.length && opacity === 1 && blend === "normal") return parent;
    // Children, borders and scrollbars use absolute renderer coordinates.
    // A local group lets the mask and filters act on all of them together.
    const group = document.createElement("div"), origin = document.createElement("div");
    group.dataset.paintGroup = n.id;
    Object.assign(group.style, { position: "absolute", left: a.x+"px", top: a.y+"px", width: a.w+"px", height: a.h+"px",
      opacity: String(opacity), mixBlendMode: blend, filter: filters.join(" ") });
    Object.assign(origin.style, { position: "absolute", left: -a.x+"px", top: -a.y+"px", width: "100%", height: "100%" });
    if (mask || corrections) {
      if (mask) stackMask(ctx, n, mask, group);
      if (n.props.Rotation) { group.style.transform = el.style.transform; el.style.transform = ""; }
    }
    group.appendChild(origin);
    parent.appendChild(group);
    return origin;
  }

  // Fill the outer and inner outlines as one vector. Subtracting two CSS masks
  // multiplies their antialiased edge coverage, losing ink on fractional pixels.
  function strokeShape(ring, w, h, radius, thickness, sp, gradient) {
    const box = (d) => {
      const x=w-d,y=h-d;
      if (x<=d || y<=d) return "";
      const r=Math.max(0,Math.min(radius-d,w/2-d,h/2-d));
      if (!r) return `M${d} ${d}H${x}V${y}H${d}Z`;
      const arc=`A${r} ${r} 0 0 1 `;
      return `M${d+r} ${d}H${x-r}${arc}${x} ${d+r}V${y-r}${arc}${x-r} ${y}H${d+r}${arc}${d} ${y-r}V${d+r}${arc}${d+r} ${d}Z`;
    };
    const path=box(0)+box(thickness);
    if (gradient) {
      const surface=document.createElement("div");
      Object.assign(surface.style,{position:"absolute",inset:"0",clipPath:`path(evenodd, "${path}")`,
        background:gradientCss(gradient, sp.Color, sp.Transparency, w, h)});
      ring.appendChild(surface);
    } else {
      const ns="http://www.w3.org/2000/svg";
      const centerline=Math.min(w,h)>2*thickness && (!radius || radius>=thickness);
      const svg=document.createElementNS(ns,"svg"),ink=document.createElementNS(ns,centerline?"rect":"path");
      Object.assign(svg.style,{position:"absolute",left:"0",top:"0",width:"100%",height:"100%",overflow:"visible"});
      svg.setAttribute("aria-hidden","true");
      const color=rgba(sp.Color,sp.Transparency);
      if(centerline){
        const half=thickness/2;
        const attrs={x:half,y:half,width:w-thickness,height:h-thickness,rx:Math.max(0,radius-half),
          stroke:color,"stroke-width":thickness,fill:"none"};
        for(const [k,v] of Object.entries(attrs))ink.setAttribute(k,String(v));
      }else{
        ink.setAttribute("d",path);
        ink.setAttribute("fill-rule","evenodd");
        ink.setAttribute("fill",color);
      }
      svg.appendChild(ink);
      ring.appendChild(svg);
    }
  }

  function draw(root, nodes, host, env, ctx) {
    const paint = (n, clip, parent = host) => {
      if (!isGui(n) || n.props.Visible === false) return;
      const p = n.props, a = n.abs;
      const el = document.createElement("div");
      el.dataset.ruiId = n.id; el.className = "rui " + n.className;
      Object.assign(el.style, { left: a.x + "px", top: a.y + "px", width: a.w + "px", height: a.h + "px" });
      if (clip) el.style.clipPath = `inset(${clip.y - a.y}px ${a.x + a.w - (clip.x + clip.w)}px ${a.y + a.h - (clip.y + clip.h)}px ${clip.x - a.x}px)`;
      const corner = childrenOf(n, "UICorner");
      let radius = 0;
      if (corner) radius = Math.min(udim(corner.CornerRadius, Math.min(a.w, a.h)), Math.min(a.w, a.h) / 2);
      const grad = gradOf(n);
      const custom = n.paint && !n.children.some((c) => c.className === "UIGradient" && c.props.Enabled === false);
      const gradient = (color, transparency) => custom
        ? paintCss(n.paint, a.w, a.h, 1 - transparency, color)
        : gradientCss(grad, color, transparency, a.w, a.h);
      if (p.BackgroundTransparency < 1) {
        el.style.background = custom || grad ? gradient(custom ? "#ffffff" : p.BackgroundColor3, p.BackgroundTransparency) : rgba(p.BackgroundColor3, p.BackgroundTransparency);
        if (p.BorderSizePixel > 0 && !corner) el.style.boxShadow = `0 0 0 ${p.BorderSizePixel}px ${rgba(p.BorderColor3, p.BackgroundTransparency)}`;
      }
      if (radius) el.style.borderRadius = radius + "px";
      if (p.Rotation) el.style.transform = `rotate(${p.Rotation}deg)`;
      for (const sh of n.children.filter((c) => c.className === "UIShadow" && c.props.Enabled !== false)) {
        const s = sh.props; const m = Math.min(a.w, a.h);
        if (s.Mode === "Text") { log("UIShadow Mode=Text nicht implementiert"); continue; }
        const ox = udim([s.Offset[0], s.Offset[1]], a.w), oy = udim([s.Offset[2], s.Offset[3]], a.h);
        const sp = (udim([s.Spread[0], s.Spread[1]], a.w) + udim([s.Spread[2], s.Spread[3]], a.h)) / 2;
        el.style.boxShadow = `${ox}px ${oy}px ${udim(s.BlurRadius, m)}px ${sp}px ${rgba(s.Color, s.Transparency)}`;
        log("UIShadow als CSS box-shadow angenaehert (Unschaerfe nicht kalibriert)");
      }
      if (ctx.doc.extensions?.["swissui.canvas"]?.fx?.[n.id]?.timeline && window.SwissUIFx)
        parent = window.SwissUIFx.group(parent, n.id, a);
      const container = n.stack ? stackPaint(ctx, n, el, parent) : parent;
      if (n.transitions && n.transitions.BackgroundColor3) el.style.transition = `background-color ${n.transitions.BackgroundColor3.time}s ease-out`;
      const shownText = n.className === "TextBox" && !p.Text ? p.PlaceholderText : p.Text;
      if (TEXT_CLASSES.has(n.className) && shownText) {
        const rich = richOf(n);
        let ts = p.TextSize;
        const tc = n.children.find((c) => c.className === "UITextSizeConstraint");
        if (tc) ts = Math.min(Math.max(ts, tc.props.MinTextSize), tc.props.MaxTextSize);
        const uis = n.uiScale || 1; ts = ts * uis;
        const f = fontFor(p.FontFace, { css: "sans-serif", substitute: true });
        if (f.substitute) log(`Font ${p.FontFace.family.split("/").pop()} durch Web-Ersatz dargestellt`);
        // Textbreite aus Studio-Metriken (font-metrics.js), falls vorhanden: Breite wie Roblox,
        // Browser-Glyphen werden per font-size (Glyphgroesse) und letter-spacing (Restbreite) angepasst.
        let weight = WEIGHTS[p.FontFace.weight] || 400;
        const fm = !rich && OPTS.useFontMetrics !== false ? fontMetricsFor(p.FontFace) : null;
        // Fit plain, single-line TextScaled labels with the same font metrics as drawing.
        if (p.TextScaled && !p.TextWrapped && !rich && !shownText.includes("\n")) {
          const pad=padOf(n,a.w,a.h);
          const width=(a.w-pad.l-pad.r)/uis;
          let lo=tc?.props.MinTextSize??1, hi=Math.min(tc?.props.MaxTextSize??100,Math.floor((a.h-pad.t-pad.b)/uis));
          while(lo<hi){
            const mid=Math.ceil((lo+hi)/2);
            const measured=fm?robloxTextWidth(fm,mid,shownText):canvasWidth(f.css,weight,mid,shownText);
            if(measured<=width)lo=mid;else hi=mid-1;
          }
          ts=lo*uis;
          n.scaledTextSize=lo;
        }
        let cssSize = ts, letterSpacing = 0;
        if (fm) {
          // UIScale: Studio misst TextBounds wie ungeskaliert * Scale, abgerundet (gemessen: 78x24 -> 75x23 bei 0.97)
          const target = uis === 1 ? robloxTextWidth(fm, ts, shownText) : Math.floor(robloxTextWidth(fm, ts / uis, shownText) * uis);
          const cal = (window.RUI_RENDER_CAL || {})[fontKey(p.FontFace)] || {};
          if (cal.weight) weight = cal.weight;
          cssSize = ts * cssScaleFor(fm, f.css, weight) * (cal.glyphScale || 1);
          const natural = canvasWidth(f.css, weight, cssSize, shownText);
          const len = Array.from(shownText).length;
          letterSpacing = len ? (target - natural) / len : 0;
          if (p.Text) TEXT_BOUNDS.set(n.id, [target, uis === 1 ? ts : Math.floor(ts)]);
        } else if (!rich && window.RUI_FONT_METRICS && OPTS.useFontMetrics !== false) {
          log(`Keine Studio-Metriken fuer ${fontKey(p.FontFace)}, Textbreite nur geschaetzt`);
        }
        const isPh = shownText !== p.Text;
        const textColor = isPh ? p.PlaceholderColor3 : p.TextColor3;
        const mk = (stroke = false) => {
          const t = document.createElement("span");
          if (!rich) t.textContent = shownText;
          else for (const run of rich.runs) {
            const part = document.createElement("span");
            part.textContent = run.text;
            if (run.bold) part.style.fontWeight = "700";
            if (run.italic) part.style.fontStyle = "italic";
            if (run.size) part.style.fontSize = part.style.lineHeight = run.size * uis + "px";
            if (run.color && !stroke && !grad) part.style.color = rgba(run.color, p.TextTransparency);
            if (run.underline || run.strike) part.style.textDecoration = [run.underline && "underline", run.strike && "line-through"].filter(Boolean).join(" ");
            t.appendChild(part);
          }
          Object.assign(t.style, {
            fontFamily: f.css, fontWeight: weight, fontSize: cssSize + "px", letterSpacing: letterSpacing + "px",
            lineHeight: ts + "px", color: rgba(textColor, p.TextTransparency), whiteSpace: p.TextWrapped ? "normal" : "pre", gridArea: "1 / 1",
          });
          if (rich && p.TextWrapped) t.style.whiteSpace = "pre-wrap";
          if (fm) { const cal = (window.RUI_RENDER_CAL || {})[fontKey(p.FontFace)] || {}; if (cal.baselineShift) t.style.transform = `translateY(${cal.baselineShift * ts}px)`; }
          return t;
        };
        el.classList.add("tx" + p.TextXAlignment, "ty" + p.TextYAlignment);
        // UIPadding verschiebt den Text innerhalb des Objekts
        const tp = childrenOf(n, "UIPadding");
        if (tp) { const pd = padOf(n, a.w, a.h); el.style.padding = `${pd.t}px ${pd.r}px ${pd.b}px ${pd.l}px`; }
        // Ebenen in einer Grid-Zelle: Kontur (UIStroke Contextual) unten, Fuellung (ggf. UIGradient) oben
        const wrap = document.createElement("span"); wrap.className = "txt";
        const tStroke = n.children.find((c) => c.className === "UIStroke" && c.props.ApplyStrokeMode !== "Border" && c.props.Enabled !== false);
        if (tStroke) {
          const sp = tStroke.props; const s = mk(true); const th = sp.Thickness * (n.uiScale || 1);
          const sg = gradOf(tStroke);
          const col = rgba(sp.Color, sp.Transparency);
          if (sg) log("UIGradient auf Text-Kontur als Einzelfarbe dargestellt");
          Object.assign(s.style, { color: col, textShadow: strokeShadow(th, col) });
          s.setAttribute("aria-hidden", "true"); s.dataset.layer = "stroke";
          wrap.appendChild(s);
        }
        const fill = mk();
        if (grad) {
          Object.assign(fill.style, { backgroundImage: gradient(textColor, p.TextTransparency), color: "transparent" });
          fill.style.webkitBackgroundClip = "text"; fill.style.backgroundClip = "text";
        }
        if (n.stack) wrap.style.position = "relative";
        wrap.appendChild(fill);
        el.appendChild(wrap);
      }
      if ((n.className === "ImageLabel" || n.className === "ImageButton") && p.Image) {
        const loadable = !/^rbxasset/.test(p.Image); // http(s), /pfad, data:, file: oder relativer Vorschau-Pfad
        if (!loadable) log(`Bild ${p.Image} kann im Browser nicht geladen werden (kein Asset-Proxy)`);
        else if (p.ImageTransparency < 1) el.insertBefore(imageLayer(n, p, radius), el.firstChild);
      } else if ((n.className === "ImageLabel" || n.className === "ImageButton") && n.src.properties && n.src.properties.Image && n.src.properties.Image.asset) {
        log(`Bild-Asset ${n.src.properties.Image.asset} ist nur lokal (kein Upload, keine URI): leer wie in Studio`);
      }
      if (n.className === "ViewportFrame") log("ViewportFrame: 3D-Inhalt (WorldModel/Camera) im Preview nicht dargestellt");
      // Hover/Press fuer GuiState-Selektoren
      if (!OPTS.manualInput && (n.className === "TextButton" || n.className === "ImageButton")) {
        el.addEventListener("pointerenter", () => { env.hover.add(n.id); env.rerender(); });
        el.addEventListener("pointerleave", () => { env.hover.delete(n.id); env.press.delete(n.id); env.rerender(); });
        el.addEventListener("pointerdown", () => { env.press.add(n.id); env.rerender(); });
        el.addEventListener("pointerup", () => { env.press.delete(n.id); env.rerender(); });
      }
      container.appendChild(el);
      // UIStroke (Border): a single continuous band with concentric corner arcs.
      for (const s of n.children.filter((c) => c.className === "UIStroke" && c.props.Enabled !== false)) {
        const sp = s.props; const th = sp.Thickness * (n.uiScale || 1);
        if (sp.ApplyStrokeMode !== "Border" && TEXT_CLASSES.has(n.className)) continue; // Text-Kontur oben
        const out = sp.BorderStrokePosition === "Inner" ? 0 : sp.BorderStrokePosition === "Center" ? th / 2 : th;
        const ring = document.createElement("div");
        ring.className = "rui stroke"; ring.dataset.ruiId = s.id; ring.dataset.strokeOwner = n.id;
        if (!(th>0) || a.w<=0 || a.h<=0) continue;
        Object.assign(ring.style, { left: a.x - out + "px", top: a.y - out + "px", width: a.w + 2 * out + "px", height: a.h + 2 * out + "px",mask:"none",pointerEvents:"none"});
        if (p.Rotation) ring.style.transform = el.style.transform;
        if (clip) { const rx = a.x - out, ry = a.y - out, rw = a.w + 2 * out, rh = a.h + 2 * out; ring.style.clipPath = `inset(${clip.y - ry}px ${rx + rw - (clip.x + clip.w)}px ${ry + rh - (clip.y + clip.h)}px ${clip.x - rx}px)`; }
        strokeShape(ring,a.w+2*out,a.h+2*out,radius?radius+out:0,th,sp,gradOf(s));
        container.appendChild(ring);
      }
      if (n.children.some((c) => c.className === "ParticleEmitter2D")) log("ParticleEmitter2D (Beta) im Preview nicht dargestellt");
      let childClip = clip;
      if (p.ClipsDescendants) {
        const r = { x: a.x, y: a.y, w: a.w, h: a.h };
        childClip = clip ? intersect(clip, r) : r;
      }
      const kids = paintOrder(n);
      let childHost = container;
      if (kids.length && p.ClipsDescendants) {
        // Clip in parent coordinates, before rotating descendants. A child-local
        // inset would rotate the crop together with the artwork.
        childClip = null;
        // Keep the frame's own outer shadow and border outside the rounded
        // descendant clip. Full-size image and shading layers otherwise square
        // off its corners. Nodes still use absolute document coordinates.
        const crop = document.createElement("div");
        crop.dataset.canvasClip = n.id;
        Object.assign(crop.style, { position: "absolute", left: a.x + "px", top: a.y + "px",
          width: a.w + "px", height: a.h + "px", borderRadius: radius + "px", overflow: "hidden", pointerEvents: "none" });
        childHost = document.createElement("div");
        Object.assign(childHost.style, { position: "absolute", left: -a.x + "px", top: -a.y + "px",
          width: "0", height: "0", pointerEvents: "auto" });
        crop.appendChild(childHost);
        container.appendChild(crop);
      }
      kids.forEach((k) => paint(k, childClip, childHost));
      if (n.className === "ScrollingFrame" && n.canvas.h > a.h + 0.5) {
        const bar = document.createElement("div");
        bar.className = "rui scrollbar";
        const t = p.ScrollBarThickness;
        Object.assign(bar.style, { left: a.x + a.w - t + "px", top: a.y + "px", width: t + "px", height: (a.h * a.h) / n.canvas.h + "px", background: rgba(p.ScrollBarImageColor3, p.ScrollBarImageTransparency), borderRadius: t / 2 + "px", opacity: 0.55 });
        log("Scrollbar nur angenaehert (Roblox zeichnet scroll-top/middle/bottom.png-Texturen)");
        container.appendChild(bar);
      }
    };
    // Equal depths use the original sibling order, also directly below ScreenGui.
    function paintOrder(parent) {
      return parent.children.filter(isGui).sort((x, y) => x.props.ZIndex - y.props.ZIndex);
    }
    paintOrder(root).forEach((c) => paint(c, null));
  }
  const intersect = (a, b) => { const x = Math.max(a.x, b.x), y = Math.max(a.y, b.y); return { x, y, w: Math.min(a.x + a.w, b.x + b.w) - x, h: Math.min(a.y + a.h, b.y + b.h) - y }; };

  // ---------- CoreGui (Play-Modus), in Studio 0.749 gemessen (e2e/studio/measure-coregui.luau) ----------
  // Koordinaten im sicheren Viewport (W x H, ohne Notch). Topbar-Inset 58 px auf allen Geraeten.
  const TOPBAR_H = 58;
  function screenInsetsRect(kind, W, H, notch) {
    switch (kind) {
      case "None": return { x: -notch, y: 0, w: W + 2 * notch, h: H };
      case "DeviceSafeInsets": return { x: 0, y: 0, w: W, h: H };
      case "TopbarSafeInsets": return { x: 164, y: 0, w: W - 164, h: TOPBAR_H };
      default: return { x: 0, y: TOPBAR_H, w: W, h: H - TOPBAR_H }; // CoreUISafeInsets (Default einer ScreenGui)
    }
  }
  function coreGuiZones(W, H, touch) {
    const z = [
      { id: "topbar-reserved", kind: "reserved", label: "Roblox-Menue + Unibar", x: 0, y: 0, w: 164, h: TOPBAR_H },
      { id: "topbar-menu", kind: "button", label: "Menue", x: 16, y: 12, w: 44, h: 44, round: true },
      { id: "topbar-unibar", kind: "button", label: "Chat / Unibar", x: 68, y: 12, w: 96, h: 44, round: true },
      { id: "topbar-healthbar", kind: "optional", label: "Lebensleiste (nur bei Schaden)", x: W - 141, y: 12, w: 125, h: 44 },
      { id: "chat-window", kind: "optional", label: "Chatfenster", x: 8, y: TOPBAR_H + 4, w: Math.min(0.4 * W, 475), h: 0.25 * (H - TOPBAR_H) },
    ];
    if (touch) {
      const ty = TOPBAR_H + (H - TOPBAR_H) / 3;
      z.push({ id: "touch-thumbstick", kind: "reserved", label: "Thumbstick-Bereich", x: 0, y: ty, w: 0.4 * W, h: H - ty });
      const small = Math.min(W, H) <= 500, s = small ? 70 : 120;
      z.push({ id: "touch-jump", kind: "reserved", label: "Sprung-Button", x: W - (1.5 * s - 10), y: small ? H - s - 20 : H - 1.75 * s, w: s, h: s, round: true });
    }
    return z;
  }
  const overlaps = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
  function drawZones(host, zones, dx) {
    for (const z of zones) {
      const el = document.createElement("div");
      el.className = "rui zone zone-" + z.kind; el.dataset.zone = z.id; el.title = z.label;
      Object.assign(el.style, { left: z.x + dx + "px", top: z.y + "px", width: z.w + "px", height: z.h + "px", borderRadius: z.round ? z.h / 2 + "px" : "0" });
      const t = document.createElement("span"); t.textContent = z.label; el.appendChild(t);
      host.appendChild(el);
    }
  }


  // ---------- Pipeline ----------
  // Ein Dokument hat entweder root (eine ScreenGui) oder screens[] (mehrere ScreenGuis, Schema v2.0.2).
  // Jede ScreenGui wird fuer sich gestylt und gelayoutet (eigener StyleLink, eigene ScreenInsets),
  // gezeichnet wird nach DisplayOrder (bei Gleichstand in Dokumentreihenfolge).
  const SUPPORTED = ["StyleQuery", "UISizeConstraint", "UIListLayout", "UIGridLayout", "UIPadding", "UICorner", "UIStroke", "UIGradient", "UITextSizeConstraint", "UIScale", "ParticleEmitter2D", "ScreenGui", "UIShadow", "LocalScript", "UIAspectRatioConstraint"];
  function render(doc, host, opts) {
    // Chromium Auto Dark must not recolour authored content. Keep the editor theme independent.
    if (host?.style) host.style.colorScheme = "only light";
    OPTS = opts; LOG.length = 0; TEXT_BOUNDS.clear();
    const ctx = makeCtx(doc);
    const screenDocs = doc.screens || (doc.root ? [doc.root] : []);
    if (!screenDocs.length) log("Dokument hat weder root noch screens");
    // services: nur GuiService.TouchControlsEnabled wirkt auf die Vorschau (blendet die Touch-Zonen aus)
    const gs = (doc.services && doc.services.GuiService) || {};
    const touchControls = gs.TouchControlsEnabled === undefined ? true : decode(ctx, gs.TouchControlsEnabled, {}) !== false;
    for (const [svc, props] of Object.entries(doc.services || {})) for (const k of Object.keys(props)) {
      if (!(svc === "GuiService" && k === "TouchControlsEnabled")) log(`services.${svc}.${k} wird in der Vorschau nicht nachgebildet`);
    }
    const env = opts.env || { hover: new Set(), press: new Set(), activeQueries: new Set(), missingQueries: new Set(), preferredInput: opts.preferredInput || "KeyboardAndMouse" };
    if (opts.pressIds) opts.pressIds.forEach((id) => env.press.add(id));
    if (opts.hoverIds) opts.hoverIds.forEach((id) => env.hover.add(id));
    env.missingQueries = new Set();
    // Play-Vorschau: ScreenInsets je ScreenGui wie in Studio; Edit-Vorschau: ganzer Viewport
    const notch = opts.play ? opts.notch || 0 : 0;
    const W = opts.width - 2 * notch, H = opts.height;
    const screens = []; const nodes = []; let rounds = 0;
    screenDocs.forEach((sd, index) => {
      const sNodes = [];
      ctx.linkedSheet = sd.styleLink;
      const root = buildTree(ctx, sd, null, {}, "", sNodes);
      const rules = []; collectRules(ctx, ctx.linkedSheet, rules);
      const sgInsets = root.explicit.ScreenInsets || "CoreUISafeInsets";
      const rootRect = opts.play ? screenInsetsRect(sgInsets, W, H, notch) : { x: 0, y: opts.insetTop || 0, w: opts.width, h: opts.height - (opts.insetTop || 0) };
      if (notch) rootRect.x += notch;
      // Style <-> Layout im Wechsel bis stabil, max. 3 Runden (StyleQuery)
      let r = 0;
      do {
        applyStyles(ctx, sNodes, rules, env);
        sNodes.forEach((n) => { if (isGui(n) && n.props.Visible === undefined) n.props.Visible = true; });
        root.abs = rootRect;
        layoutNode(root);
        r++;
      } while (evalQueries(sNodes, env) && r < 3);
      if (r >= 3) log(`StyleQuery schwingt (${sd.name || sd.id})`);
      rounds = Math.max(rounds, r);
      const enabled = root.explicit.Enabled !== false;
      screens.push({ root, nodes: sNodes, index, enabled, displayOrder: root.explicit.DisplayOrder || 0, insets: sgInsets, linkedSheet: ctx.linkedSheet });
      nodes.push(...sNodes);
    });
    const allQ = new Set(nodes.filter((n) => n.className === "StyleQuery").map((n) => n.name));
    env.missingQueries.forEach((q) => !allQ.has(q) && log(`Selektor verweist auf StyleQuery @${q}, die im Baum fehlt (Regel greift nie)`));
    for (const n of nodes) if (!SUPPORTED.includes(n.className) && !isGui(n)) log(`Klasse ${n.className} nicht unterstuetzt`);
    const seenIds = new Set();
    for (const n of nodes) { if (seenIds.has(n.id)) log(`id ${n.id} kommt mehrfach vor`); seenIds.add(n.id); }
    env.rerender = () => render(doc, host, Object.assign({}, opts, { env }));
    host.innerHTML = "";
    const order = screens.slice().sort((a, b) => a.displayOrder - b.displayOrder || a.index - b.index);
    for (const s of order) if (s.enabled) draw(s.root, s.nodes, host, env, ctx);
    window.SwissUIFx?.mount(host, doc.extensions?.["swissui.canvas"]?.fx, opts);
    let zones = [];
    const visibleNodes = screens.filter((s) => s.enabled).flatMap((s) => s.nodes);
    if (opts.play) {
      const touch = opts.touch || env.preferredInput === "Touch";
      if (touch && !touchControls) log("Touch-Steuerung per GuiService.TouchControlsEnabled = false ausgeblendet, keine Thumbstick-/Sprung-Zonen");
      zones = coreGuiZones(W, H, touch && touchControls);
      // Vollbild-Menue: Erweiterung rui.coregui blendet Chat / Touch-Steuerung aus, solange die UI offen ist
      const cg = (doc.extensions && doc.extensions["rui.coregui"]) || {};
      const off = new Set(cg.disableCoreGui || []);
      const hidden = (z) => (off.has("Chat") && z.id === "chat-window") || (off.has("Health") && z.id === "topbar-healthbar") || (cg.touchControls === false && z.id.startsWith("touch-"));
      zones.filter(hidden).forEach((z) => log(`CoreGui-Zone ${z.id} ausgeblendet (rui.coregui)`));
      zones = zones.filter((z) => !hidden(z));
      if (opts.zones) drawZones(host, zones, notch);
      // Interaktive Elemente in Sperrzonen melden
      for (const n of visibleNodes) {
        if (!["TextButton", "ImageButton", "TextBox"].includes(n.className) || !n.abs || n.props.Visible === false) continue;
        // sichtbarer Teil: mit allen clippenden Vorfahren schneiden (z. B. ScrollingFrame)
        let vis = { x: n.abs.x, y: n.abs.y, w: n.abs.w, h: n.abs.h };
        for (let p = n.parent; p; p = p.parent) if (p.abs && p.props && p.props.ClipsDescendants) vis = intersect(vis, p.abs);
        if (vis.w <= 0 || vis.h <= 0) continue;
        const r = { x: vis.x - notch, y: vis.y, w: vis.w, h: vis.h };
        for (const z of zones) if (z.kind !== "button" && overlaps(r, z)) log(`${n.id} liegt in CoreGui-Zone ${z.id} (${z.label})` + (z.kind === "optional" ? " [nur Hinweis]" : ""));
      }
    }
    // Layout-JSON fuer die Verification Engine (gleiche Felder wie Studio-Messung)
    const layout = [];
    for (const s of screens) for (const n of s.nodes.filter(isGui)) {
      const p = n.props;
      const e = { id: n.id, class: n.className, screen: s.root.id, x: n.abs.x - notch, y: n.abs.y, w: n.abs.w, h: n.abs.h, bg: p.BackgroundColor3.slice(1).toLowerCase(), bgT: p.BackgroundTransparency };
      e.zIndex = p.ZIndex;
      if (n.className === "ImageLabel" || n.className === "ImageButton") {
        e.imageColor = p.ImageColor3.slice(1).toLowerCase();
        e.imageT = p.ImageTransparency;
      }
      if (opts.editSources) { e.sources = n.sources; e.scale = n.uiScale || 1; }
      if (!s.enabled) e.screenEnabled = false;
      if (TEXT_CLASSES.has(n.className)) {
        const span = host.querySelector(`[data-rui-id="${CSS.escape(n.id)}"] span`);
        e.text = p.Text; e.textSize = n.scaledTextSize ?? p.TextSize; e.textColor = p.TextColor3.slice(1).toLowerCase(); e.font = p.FontFace.family; e.weight = p.FontFace.weight;
        if (p.RichText === true) e.plainText = richOf(n)?.text ?? p.Text;
        if (TEXT_BOUNDS.has(n.id)) { [e.tbW, e.tbH] = TEXT_BOUNDS.get(n.id); e.tbSource = "studio-metrics"; }
        else if (span) { const r = span.getBoundingClientRect(); e.tbW = Math.round(r.width); e.tbH = Math.round(r.height); e.tbSource = "browser"; }
        else if (p.Text) { const tb = textBoundsOf(n); e.tbW = tb.w; e.tbH = tb.h; e.tbSource = "layout (nicht gezeichnet)"; } else { e.tbW = 0; e.tbH = 0; }
      }
      if (n.className === "ScrollingFrame") e.canvasH = n.canvas.h;
      const corner = childrenOf(n, "UICorner"); if (corner) e.corner = corner.CornerRadius.join(", ");
      layout.push(e);
    }
    const activeQ = [...env.activeQueries];
    window.__rui = {
      layout, log: LOG.slice(), activeQueries: activeQ, rounds, zones, touchControls,
      screens: screens.map((s) => ({ id: s.root.id, name: s.root.name, displayOrder: s.displayOrder, screenInsets: s.insets, enabled: s.enabled, styleLink: s.linkedSheet })),
      screenInsets: opts.play ? Object.fromEntries(["None", "DeviceSafeInsets", "CoreUISafeInsets", "TopbarSafeInsets"].map((k) => [k, screenInsetsRect(k, W, H, notch)])) : null,
    };
    return window.__rui;
  }
  window.RobloxUIRenderer = { render, paintCss, parseRichText };
})();
