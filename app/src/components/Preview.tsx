import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { baseId, matchesId, type Device, type RenderResult, type RuiDoc } from "../lib/rui";

interface Props {
  doc: RuiDoc | null;
  device: Device;
  theme: string | null;
  play: boolean;
  zones: boolean;
  selected: string | null;
  hovered: string | null;
  flash: number;
  onSelect(id: string | null): void;
  onResult(r: RenderResult | null): void;
}

// Schriften, die der Renderer braucht (wie renderer/index.html): erst danach stimmen die Textbreiten
let fontsReady: Promise<unknown> | null = null;
function loadFonts() {
  if (!fontsReady) {
    const weights = new Set([400, 500, 600, 800]);
    Object.values((window as unknown as { RUI_RENDER_CAL?: Record<string, { weight?: number }> }).RUI_RENDER_CAL ?? {}).forEach((c) => c.weight && weights.add(c.weight));
    fontsReady = Promise.all([...weights].flatMap((w) => [document.fonts.load(`${w} 36px Montserrat`), document.fonts.load(`${Math.min(w, 700)} 36px Fredoka`)])).catch(() => null);
  }
  return fontsReady;
}

export function Preview({ doc, device, theme, play, zones, selected, hovered, flash, onSelect, onResult }: Props) {
  const stageRef = useRef<HTMLDivElement>(null);
  const hostRef = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(1);
  const [boxes, setBoxes] = useState<{ sel: DOMRect[]; hov: DOMRect[] }>({ sel: [], hov: [] });
  const [error, setError] = useState<string | null>(null);
  const [rendered, setRendered] = useState(0);

  // Geraet in die Buehne einpassen
  useLayoutEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    const fit = () => {
      const pad = 40;
      setScale(Math.min((el.clientWidth - pad) / device.w, (el.clientHeight - pad) / device.h, 1));
    };
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, [device.w, device.h]);

  // Zeichnen
  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    if (!doc) { host.innerHTML = ""; onResult(null); return; }
    let cancelled = false;
    const draw = () => {
      if (cancelled) return;
      const R = window.RobloxUIRenderer;
      if (!R) { setError("Renderer nicht geladen (renderer/renderer.js)"); return; }
      try {
        host.style.display = "";
        const res = R.render(structuredClone(doc), host, {
          width: device.w, height: device.h, useFontMetrics: true, theme,
          preferredInput: device.touch ? "Touch" : "KeyboardAndMouse", touch: device.touch,
          play, zones, notch: 0, assetBase: "/rui/asset?file=",
        });
        setError(null);
        onResult(res);
        setRendered((n) => n + 1);
      } catch (e) {
        setError("Renderer-Fehler: " + (e as Error).message);
        console.error(e);
      }
    };
    draw();
    loadFonts().then(draw);
    window.addEventListener("swissui-renderer",draw);
    return () => { cancelled = true;window.removeEventListener("swissui-renderer",draw); };
  }, [doc, device, theme, play, zones, onResult]);

  // Hervorhebung fuer Auswahl und Hover im Baum; nach jedem internen Neuzeichnen (Hover/Press) nachziehen
  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const measure = () => {
      const origin = host.getBoundingClientRect();
      const rects = (id: string | null) => {
        if (!id) return [];
        const out: DOMRect[] = [];
        host.querySelectorAll<HTMLElement>("[data-rui-id]").forEach((el) => {
          if (el.classList.contains("stroke") || !matchesId(el.dataset.ruiId ?? "", id)) return;
          const r = el.getBoundingClientRect();
          out.push(new DOMRect((r.x - origin.x) / scale, (r.y - origin.y) / scale, r.width / scale, r.height / scale));
        });
        return out;
      };
      setBoxes({ sel: rects(selected), hov: hovered && hovered !== selected ? rects(hovered) : [] });
    };
    measure();
    const mo = new MutationObserver(measure);
    mo.observe(host, { childList: true });
    return () => mo.disconnect();
  }, [selected, hovered, scale, rendered]);

  const pick = (e: React.MouseEvent) => {
    const el = (e.target as HTMLElement).closest<HTMLElement>("[data-rui-id]");
    if (!el || el.classList.contains("zone")) { onSelect(null); return; }
    onSelect(baseId(el.dataset.ruiId ?? ""));
  };

  return (
    <div className="stage" data-playing={play} ref={stageRef}>
      <div className="device-wrap" style={{ width: device.w * scale, height: device.h * scale }}>
        <div className="device" style={{ width: device.w, height: device.h, transform: `scale(${scale})` }}>
          <div className="rui-viewport" ref={hostRef} onClick={pick} style={{ width: device.w, height: device.h }} />
          <div className="overlay">
            {flash > 0 && <div key={flash} className="flash-ring" />}
            {boxes.hov.map((r, i) => <div key={"h" + i} className="hl hov" style={{ left: r.x, top: r.y, width: r.width, height: r.height }} />)}
            {boxes.sel.map((r, i) => <div key={"s" + i} className="hl sel" style={{ left: r.x, top: r.y, width: r.width, height: r.height, borderWidth: 2 / scale }} />)}
          </div>
        </div>
      </div>
      <div className="scale-label">{Math.round(scale * 100)} %</div>
      {!doc && !error && <div className="empty">No document loaded</div>}
      {error && <div className="banner err">{error}</div>}
    </div>
  );
}
