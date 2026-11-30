# Änderungen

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
