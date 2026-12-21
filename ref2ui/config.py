"""Feste Stufen, Schwellen und Seeds der Referenz-Pipeline.

Alles, was das Ergebnis beeinflusst, steht hier im Code und nicht in einem Prompt.
Gleiche Eingabe (Bild + Szene) ergibt so immer dasselbe Dokument.
"""

VERSION = "0.1.0"

# Normalisierung: das Referenzbild wird auf diese Breite skaliert (Seitenverhältnis bleibt).
# 1920 ist die Design-Auflösung der bestehenden Beispiele und der Studio-Messungen.
TARGET_WIDTH = 1920

# Feste Stufen in dieser Reihenfolge. Die CLI und das MCP-Tool kennen keine andere.
STAGES = ("normalize", "vision", "measure", "build", "fit", "effects", "slots", "hybrid", "score", "critic", "report")

# Diff-Schleife
FIT_MAX_ROUNDS = 8           # Runden über alle Parameter
FIT_MIN_GAIN = 0.0005        # Abbruch, wenn eine Runde den Gesamtfehler um weniger verbessert
FIT_SEED = 7                 # Reihenfolge der Parameter (deterministisch gemischt)

# Fehlerfunktion: Farbabstand in CIE-Lab (Delta E 76), auf 0..1 normiert mit DE_CAP
DE_CAP = 40.0
DE_OK = 8.0                  # Pixel mit dE < 8 gelten als "gleich" (Video-Kompression im Referenzbild)

# Qualitäts-Gate: unter diesen Werten gibt das Tool das Ergebnis nur als "nicht bestanden" aus
GATE = {
    "ui_fidelity": 0.90,     # Anteil gleicher Pixel in den nativ gebauten UI-Bereichen
    "geometry_px": 2.0,      # mittlere Kantenabweichung der Boxen in px
}

# Hybrid (nur eigene Grafik): Bausteine unter dieser Treue im Export werden zum Bild-Stück
HYBRID_MIN = 0.90

# Glow/Unschärfe: ab diesem Radius wird ein gebackenes Sprite statt UIShadow benutzt,
# weil UIShadow-Unschärfe im Browser noch nicht gegen Studio kalibriert ist.
BAKE_GLOW_MIN_RADIUS = 6

# Bild-Slots
SLOT_KINDS = ("background", "figure", "portrait", "icon", "effect", "decor")

# Schriften, die das Font-Matching prüft (Roblox-Familien mit frei verfügbarer Vorschau-Schrift)
FONT_CANDIDATES = (
    "FredokaOne", "BuilderSans", "Montserrat", "LuckiestGuy", "Bangers", "Nunito", "Oswald", "Ubuntu",
    "TitilliumWeb", "Roboto", "Arimo", "SourceSansPro", "DenkOne", "Sarpanch",
)
# Roblox-Enum FontWeight: Regular, Medium, SemiBold, Bold, ExtraBold, Heavy (900 heisst "Heavy", nicht "Black").
# Der Render-Server nutzt die lokalen Roblox-Schriftdateien der Studio-Installation (exakte Glyphen), sonst Google Fonts.
FONT_WEIGHTS = {"FredokaOne": ["Regular"], "BuilderSans": ["Bold", "ExtraBold"], "GothamSSm": ["Bold", "Heavy"],
                "Montserrat": ["Bold", "ExtraBold", "Heavy"], "LuckiestGuy": ["Regular"], "Bangers": ["Regular"],
                "Nunito": ["Bold", "ExtraBold", "Heavy"], "Oswald": ["Bold"], "Ubuntu": ["Bold"],
                "TitilliumWeb": ["Bold", "Heavy"], "Roboto": ["Bold"], "Arimo": ["Bold"], "SourceSansPro": ["Bold"],
                "DenkOne": ["Regular"], "Sarpanch": ["Bold"]}
