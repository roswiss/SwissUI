// Darstellungs-Kalibrierung je Font (aus Screenshot-Vergleich Browser vs. Studio, nicht aus TextService):
// glyphScale = Glyphhoehe relativ zur breitengleichen Groesse, weight = Web-Gewicht (variable Font),
// baselineShift = vertikale Verschiebung in Anteilen der TextSize. Breite bleibt exakt (letter-spacing).
window.RUI_RENDER_CAL = {
  "Montserrat|ExtraBold": { glyphScale: 1.028, weight: 800 },
  "GothamSSm|Medium": { glyphScale: 0.86, weight: 460, baselineShift: 0.1 },
  "FredokaOne|Regular": { glyphScale: 1, weight: 600 }, // vorlaeufig, wird gegen Studio kalibriert
};
