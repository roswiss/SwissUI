import { useMemo, useState } from "react";
import { download } from "../lib/zip";
import { drawMock } from "./export";
import type { Design } from "./layout";
import { canvas, png, type Slice, type Source } from "./model";
import { diff } from "./pixels";
import { Board } from "./Stage";

export function Comparison({ source, parts, design, zoom }: {
  source: Source; parts: Slice[]; design: Design; zoom: number;
}) {
  const [mode, set] = useState("diff");
  const { width: w, height: h } = source;
  const result = useMemo(() => {
    const drawn = drawMock(source, parts, design, { w, h });
    const pixels = drawn.getContext("2d")!.getImageData(0, 0, w, h);
    const delta = diff(source.data, pixels.data, design.background);
    const heat = canvas(w, h);
    heat.getContext("2d")!.putImageData(new ImageData(delta.map, w, h), 0, 0);
    return { count: delta.count, heat, map: heat.toDataURL(), mock: drawn.toDataURL() };
  }, [source, parts, design, w, h]);
  return <>
    <Board w={w} h={h} zoom={zoom}>
      <img width={w} height={h} alt="Pixel comparison" style={{ display: "block", background: design.background }}
        src={mode === "diff" ? result.map : mode === "mock" ? result.mock : source.url} />
    </Board>
    <div className="rs-bar rs-foot">
      <button onClick={() => set("source")} aria-pressed={mode === "source"}>Reference</button>
      <button onClick={() => set("mock")} aria-pressed={mode === "mock"}>Mockup</button>
      <button onClick={() => set("diff")} aria-pressed={mode === "diff"}>Difference</button>
      <small>{result.count.toLocaleString("de-CH")} von {(w * h).toLocaleString("de-CH")} Pixeln abweichend</small>
      <button aria-label="Difference as PNG" onClick={async () => download("Differenz.png", await png(result.heat))}>↓</button>
    </div>
  </>;
}
