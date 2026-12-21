import { backdrop, detect, matches, suggest, type Settings } from "./detect";
import { palette, type Pixels } from "./pixels";
import type { Box } from "./layout";

self.onmessage = ({ data }: MessageEvent<{ pixels: Pixels; options: Settings; template?: Box; auto: boolean }>) => {
  try {
    const { pixels, options, template } = data;
    const bg = backdrop(pixels);
    if (data.auto) options.mode = suggest(pixels, bg);
    let boxes = template ? matches(pixels, template, options.threshold) : detect(pixels, options, bg);
    if (data.auto && !boxes.length && options.mode === "edges") {
      options.mode = "objects";
      boxes = detect(pixels, options, bg);
    }
    const colors = palette(pixels, { x: 0, y: 0, w: pixels.width, h: pixels.height });
    self.postMessage({ boxes, bg, colors, mode: options.mode });
  } catch (error) {
    self.postMessage({ error: (error as Error).message });
  }
};
