// Erzeugt die Eingaben der Browser-Seite (nicht eingecheckt):
//   renderer/doc.js           window.RUI_DOC aus einem Dokument
//   renderer/font-metrics.js  window.RUI_FONT_METRICS aus e2e/calibration/font-metrics.json
const fs = require("fs"); const path = require("path");
module.exports = function prepare(docPath) {
  const doc = JSON.parse(fs.readFileSync(docPath, "utf8"));
  const fm = JSON.parse(fs.readFileSync(path.join(__dirname, "calibration/font-metrics.json"), "utf8"));
  fs.writeFileSync(path.resolve(__dirname, "../renderer/doc.js"), "window.RUI_DOC = " + JSON.stringify(doc) + ";" + String.fromCharCode(10));
  fs.writeFileSync(path.resolve(__dirname, "../renderer/font-metrics.js"), "window.RUI_FONT_METRICS = " + JSON.stringify(fm) + ";" + String.fromCharCode(10));
};
