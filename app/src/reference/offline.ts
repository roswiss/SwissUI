import { validateMenus, type Design } from "./layout.ts";

// Auch Texte wie </script> aus einem Screenshot bleiben reine Nutzdaten.
export function offlineHTML(design: Design, images: Record<string,string>, js: string, css: string) {
  validateMenus(design);
  const data=JSON.stringify({design,images}).replaceAll("<","\\u003c");
  const html=[
    '<!doctype html><html lang="de"><head><meta charset="utf-8">',
    '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">',
    '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; script-src \'unsafe-inline\'">',
    '<title>SwissUI · Spieltest</title><style>body{margin:0}main{height:100vh;height:100dvh}',
    css,'</style></head><body><main></main>',
    '<script type="application/json" id="data">',data,'</script>',
    '<script>',js.replace(/<\/script/gi,"<\\/script"),'</script></body></html>',
  ];
  return new Blob(html,{type:"text/html;charset=utf-8"});
}
