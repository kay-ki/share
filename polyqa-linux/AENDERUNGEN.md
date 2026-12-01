# Änderungen

## 2026-12-01: NoData per Klick

| Datei | was |
|---|---|
| `client/gui.py` | Leiste „NoData per Klick“ in den Reitern Graustufen und Maske: Klick ins Bild, Wert für diesen Raster oder den ganzen Ordner übernehmen, „Klick-Wert löschen“ |
| `server/polyqa_server.py` | Befehle `pixel` (liest den Wert an einer Stelle aus der Originaldatei) und `nodata` (speichert ihn in `nodata.json`, macht die betroffenen Raster ab Graustufen offen) |
| `server/steps.py` | Graustufen nimmt den Klick-Wert vor dem Datei-Wert und dem NoData-Ersatz; die Prüfzahlen zeigen „per Klick“ |
| `README.md` | Absatz zu NoData per Klick, `nodata.json` unter „Wo was liegt“ |
| `AENDERUNGEN.md` | dieser Abschnitt |

Nach dem Aktualisieren: Bisherige Ergebnisse bleiben. Neu gerechnet wird erst, wenn du einen Wert per Klick setzt.

## 2026-11-30: schneller, Glättung prüfen, Dateigröße

Geänderte Dateien (alles andere ist gleich geblieben, auch `pakete/`, `polyqa`,
`starter-einrichten`):

| Datei | was |
|---|---|
| `client/gui.py` | Dateigröße in der Dateileiste, Rechenzeit und Restzeit, Stellen ◀ ▶, Doppelklick-Zoom, Probe im Ausschnitt, Kurzhinweis beim Glätten, weniger Neuaufbau beim Klicken |
| `server/polyqa_server.py` | liest nur den gewählten Ordner statt des ganzen Datenordners, Rechenzeit je Raster, Restzeit, Befehl `trial`, Fehler-Raster werden beim Weitermachen neu versucht, Neurechnen macht spätere Schritte sofort offen |
| `server/render.py` | Vorschau-Cache prüft, ob das Ergebnis noch aktuell ist; Umrisse auf Bildschirmauflösung ausgedünnt |
| `server/steps.py` | Glätten merkt sich Stellen und eckigste Stelle, Kurzhinweis, Probe im Ausschnitt; Abstandsmessung zählt jeden Punkt nur einmal |
| `README.md` | neue Funktionen, Aktualisieren ohne `/opt` und ohne sudo |
| `AENDERUNGEN.md` | diese Datei |

Behoben:
- Masken- oder andere Vorschaubilder, die nicht zum Ergebnis passten (Rechteck oder leer):
  Die Vorschau stammte aus einem Zwischenspeicher eines früheren Laufs.
  Jetzt wird neu gezeichnet, sobald das Ergebnis neuer ist.
- Langsame Klicks bei großen Datenordnern oder Netzlaufwerken.

Nach dem Aktualisieren:
- Ergebnisse, Markierungen und `~/.polyqa.json` bleiben.
- „Stellen“ und Rechenzeiten gibt es erst für Raster, die neu gerechnet werden.
  Für Stellen reicht „nur diesen Schritt“ im Reiter Glätten, danach „Ordner rechnen“ für den Merge.
