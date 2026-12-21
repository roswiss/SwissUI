/** Transparent SwissUI artwork from documents/swissui-logo.json. */
export function BrandMark({ size = 28, alt = "" }: { size?: number; alt?: string }) {
  return <img className="brand-mark" src="/brand/swissui-64.png"
    srcSet="/brand/swissui-32.png 32w, /brand/swissui-64.png 64w, /brand/swissui-512.png 512w"
    sizes={size + "px"} width={size} height={size} alt={alt} draggable={false} />;
}
