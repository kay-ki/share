# polyqa

Verarbeitet Sidescan-Mosaike ordnerweise zu geglätteten Polygonen und zeigt nach
jedem Schritt vorher/nachher plus drei Prüfzahlen.

Die Oberfläche läuft auf dem Windows-Rechner, gerechnet wird auf dem Linux-Server.
Beide Seiten haben **getrennte Abhängigkeiten**: Windows braucht nur PySide6,
der Server nur die GDAL-Pakete der Distribution. Kein gemeinsames Environment.

    client/   Windows: PySide6
    server/   Debian 12: python3-gdal, python3-shapely, python3-numpy, python3-pil

## Was wo liegt

    polyqa               Starter für Linux: sucht das Python mit PySide6, startet client/main.py
    starter-einrichten   legt polyqa ins Startmenü und auf den Schreibtisch
    client/              Oberfläche (Python-Quellen)
    server/              Verarbeitung, server/vendor/ = Shapely 2.0.7 entpackt,
                         server/python3-polyqa = python3 mit den entpackten Paketen
    pakete/debian12/     alles für den Server, offline
        ohne-installation/  die Server-Pakete entpackt, für server/python3-polyqa
        server/          .deb: python3-gdal, -shapely, -numpy, -pil samt Abhängigkeiten
        gui/             .deb: Qt-Bibliotheken, xauth, python3-venv (nur für Lokal-Modus)
        wheels/          PySide6 für Python 3.11 (nur für Lokal-Modus)
    pakete/windows/      polyqa/ (.exe), polyqa-py/ (Python mitgeliefert), wheels/
    build/               Windows-Build (läuft auf GitHub Actions), Startdateien

## Server einrichten (Debian 12, ohne Internet)

Zwei Wege. Beide brauchen nur das `python3`, das Debian ohnehin hat.

**A: ohne Installation (empfohlen, ändert nichts am System, kein sudo).**
`pakete/debian12/ohne-installation/` sind die Server-Pakete, nur entpackt.
`server/python3-polyqa` startet python3 mit diesen Bibliotheken; alles andere auf
dem Server sieht davon nichts.

    tar -czf - server | ssh benutzer@server "mkdir -p /opt/polyqa && tar -xzf - -C /opt/polyqa"
    tar -C pakete -czf - debian12/ohne-installation | ssh benutzer@server "tar -xzf - -C /opt/polyqa"
    ssh benutzer@server /opt/polyqa/server/python3-polyqa /opt/polyqa/server/polyqa_server.py discover --data /data/mosaike

In „Verbindung“ dann als Python auf dem Server `/opt/polyqa/server/python3-polyqa`
eintragen. `tar` statt `scp`, weil `scp` die Bibliotheksverknüpfungen nicht
mitnimmt. Wieder weg: `rm -rf /opt/polyqa`.

**B: installieren.** Legt GDAL & Co. ins System, kann vorhandene Bibliotheken auf
den Stand der Pakete heben.

    sudo apt install /opt/polyqa/debian12/server/*.deb

Python auf dem Server ist dann `python3`.

Beide Male muss die letzte Zeile JSON mit den gefundenen Ordnern ausgeben. Kein
pip, kein venv, kein GRASS. Debian 12 liefert Shapely 1.8, der Code braucht 2.x:
deshalb liegt Shapely 2.0.7 entpackt in `server/vendor/` und wird von dort
geladen. Getestet offline in einem frischen Debian 12 (GDAL 3.6.2, numpy 1.24,
Python 3.11): A in einem System, das nur python3 hat, B mit apt.

## Windows einrichten

`pakete/windows/` hat drei Wege, der erste, der läuft, gewinnt:

1. `polyqa\polyqa.exe` – nichts zu installieren, Python steckt drin.
2. `polyqa-py\polyqa.bat` – Python 3.12 liegt im Ordner. Startet nichts,
   `polyqa-mit-konsole.bat` nehmen, dort steht der Fehler.
3. Eigenes Python ab 3.10: `pip install --no-index --find-links wheels PySide6_Essentials`,
   dann `python client\main.py`.

Beide Ordner bringen ein `openssh\ssh.exe` mit. Es wird nur benutzt, wenn Windows
selbst kein `ssh` hat, oder wenn unter „Verbindung → ssh-Programm“ der Pfad steht.

## Debian ohne Windows: Lokal-Modus

Bleibt „Server“ in „Verbindung“ leer, rechnet polyqa ohne ssh auf dem Rechner, auf
dem es läuft. So lässt sich die Oberfläche direkt auf dem Server starten und per
`ssh -X` auf Windows anzeigen. Das braucht auf Windows einen X-Server
(z. B. MobaXterm portabel) und auf dem Server:

    sudo apt install /opt/polyqa/debian12/gui/*.deb
    python3 -m venv ~/polyqa-venv
    ~/polyqa-venv/bin/pip install --no-index --find-links /opt/polyqa/debian12/wheels "PySide6_Essentials==6.11.0"
    scp -r client benutzer@server:/opt/polyqa/      # vom eigenen Rechner aus

Nicht PySide6 6.12 unter Python 3.11: Diese Version zählt bei jedem Qt-Aufruf die
Referenzen auf `None` falsch herunter, nach ein paar tausend Klicks stürzt die
Oberfläche ab („Fatal Python error: none_dealloc“). Der Befehl oben stuft ein
bestehendes venv auch auf 6.11.0 zurück.

Dann von Windows: `ssh -X benutzer@server /opt/polyqa/polyqa`.
Über die Leitung gehen dabei Bildschirminhalte statt PNGs, das ist spürbar zäher.

### Aktualisieren ohne git

Holt nur den Ordner `polyqa-linux` aus dem share-Repo und legt ihn über den
bestehenden polyqa-Ordner (Symlinks und Ausführrechte bleiben, `~/.polyqa.json`
und Ergebnisse bleiben). Im polyqa-Ordner, also dort, wo `client/` und `server/` liegen:

    curl -L https://codeload.github.com/kay-ki/share/tar.gz/main \
      | tar -xz --strip-components=2 share-main/polyqa-linux

Ohne Internet auf dem Server: dieselbe Adresse im Browser laden, die Datei
`share-main.tar.gz` hinüberkopieren und im polyqa-Ordner `tar -xzf share-main.tar.gz
--strip-components=2 share-main/polyqa-linux`. Danach polyqa neu starten. Was sich
geändert hat, steht in `AENDERUNGEN.md`.

### Starten mit Doppelklick (Desktop auf dem Server, z. B. XFCE)

`polyqa` und `starter-einrichten` liegen neben `client/` und `server/` im
polyqa-Ordner. Dort einmal im Terminal:

    ./starter-einrichten

Danach steht polyqa im Startmenü und auf dem Schreibtisch. Der Starter nimmt das
erste Python, das PySide6 hat: `$POLYQA_PYTHON`, `~/polyqa-venv`,
`venv/` im polyqa-Ordner, `python3`. Kein venv aktivieren, nichts kompilieren: Änderungen
an `client/*.py` und `server/*.py` gelten beim nächsten Start. Findet er kein
passendes Python, sagt er das in einem Fenster und in `~/polyqa.log`.

Beim allerersten Start ohne `~/.polyqa.json` füllt polyqa „Python auf dem Server“
und „polyqa_server.py“ selbst aus: `python3`, wenn das GDAL hat (Weg B), sonst
`server/python3-polyqa` (Weg A). Offen bleibt nur der Datenordner, dafür gibt es
„wählen …“. Der Starter läuft auch direkt aus einer Kopie dieses Ordners;
`server/python3-polyqa` findet die Pakete dann unter `pakete/debian12/`.

Beim ersten Start über „Verbindung" eintragen:

| Feld | Beispiel |
|---|---|
| Server | `benutzer@server` |
| Port | leer für 22 |
| Schlüsseldatei | leer für `~/.ssh/id_*` |
| Python auf dem Server | `python3` |
| Pfad zu polyqa_server.py | `/opt/polyqa/polyqa_server.py` |
| Datenordner auf dem Server | `/data/mosaike` |
| Ausgabeordner auf dem Server | leer für `polyqa_out` im Datenordner |

„Verbindung testen" meldet, wie viele Ordner gefunden wurden. Die Einstellungen
liegen in `%USERPROFILE%\.polyqa.json`.

Die Anmeldung läuft über einen SSH-Schlüssel ohne Passphrase-Abfrage, weil die
Oberfläche nicht nachfragen kann (`BatchMode=yes`). Den Schlüssel also vorher mit
`ssh-keygen` anlegen, mit `ssh-copy-id` auf den Server bringen und einmal von Hand
`ssh benutzer@server` ausführen. Der Hostschlüssel wird beim ersten Mal
automatisch übernommen (`StrictHostKeyChecking=accept-new`), ein **geänderter**
Hostschlüssel führt weiter zum Abbruch.

## Ablauf

Links die Ordner, daneben die Dateien des aktiven Ordners, oben die sieben
Schritte als Reiter. Hinter jedem Ordner steht, wie viele Raster alle sechs
Rasterschritte hinter sich haben (`3/12`), dazu in Rot die Zahl der Raster mit
Prüfung oder Fehler (`2 !`) und der als falsch markierten (`1 ✗`). Hinter jeder
Datei steht ihr Stand: `offen`, `2/6`, `fertig`, `Prüfung` oder `Fehler`, dahinter
die Markierung. Die Reiter zeigen den Stand der gewählten Datei: grau erledigt,
rot Prüfung. Die Grenzen zwischen Ordner-Leiste, Datei-Leiste und Bildern lassen
sich ziehen, die Breiten merkt sich `~/.polyqa.json`.

Vorher und nachher zeigen immer denselben Ausschnitt im selben Maßstab. Zoomen
(Mausrad) und Ziehen in einem Bild bewegt das andere mit. Wer weiter hineinzoomt,
als das Übersichtsbild Pixel hat, bekommt nach einer knappen halben Sekunde den
sichtbaren Ausschnitt in voller Schärfe nachgeladen, für beide Seiten gleich.
Umrisse sind Linien, keine Pixel, und bleiben bei jedem Zoom gleich dünn; bei
„Löcher schließen“ und „Glätten“ steht im Nachher-Bild der vorherige Umriss
gestrichelt darunter. In der Übersicht sind die Linien auf Bildschirmauflösung
ausgedünnt; beim Hineinzoomen kommen sie für den Ausschnitt in voller Genauigkeit.
Doppelklick ins Bild zoomt an diese Stelle.

Neben jeder Datei steht ihre Größe, über der Liste Anzahl und Summe. Unter den
Prüfzahlen steht die Rechenzeit des Schritts für diesen Raster und für den ganzen
Ordner, während eines Laufs in der Statuszeile die geschätzte Restzeit des Schritts.

Mit „✓ passt“ und „✗ passt nicht“ über den Bildern lässt sich jede Datei von Hand
abhaken; noch einmal klicken nimmt die Markierung zurück. Die Markierungen liegen
auf dem Server in `polyqa_work/<gruppe>/review.json` und verfallen, wenn ein
Rasterschritt für den Ordner neu gerechnet wird.

„Ordner rechnen" läuft alle offenen Schritte nacheinander durch und bleibt stehen, sobald
eine Prüfung anschlägt; die Ansicht springt dabei auf den jeweils fertigen
Schritt. Danach heißt der Knopf „trotzdem weiterrechnen". „nur diesen Schritt"
rechnet einen Schritt für alle Raster neu; alle Schritte danach gelten ab dem Start
als offen, weil sie auf dem alten Stand beruhen. „Ordner rechnen“ holt sie nach.

„alle Ordner rechnen“ oben rechnet die Ordner nacheinander durch und bleibt bei
Prüfungen nicht stehen; Fehler in einem Ordner werden am Ende genannt, der Rest
läuft weiter. Ohne Haken bei „neu rechnen“ nur offene Schritte, fertige Ordner
werden übersprungen; mit Haken alles neu.

Gerechnet wird als eigener Prozess auf dem Server, nicht in der ssh-Sitzung. Die
Oberfläche startet ihn und fragt alle drei Sekunden den Stand ab. Bricht die
Verbindung ab oder wird die Oberfläche geschlossen, rechnet der Server weiter;
beim nächsten Öffnen des Ordners hängt sich die Oberfläche wieder an. Während
des Laufs heißt der Knopf „anhalten“. Nach Anhalten oder Absturz macht „Ordner
rechnen“ beim ersten Raster weiter, das im laufenden Schritt noch fehlt. Raster,
die mit Fehler endeten, werden dabei neu versucht, etwa nach einem Update. Je
Ordner läuft höchstens eine Rechnung.

Gefunden werden `.tif`, `.tiff` und `.png` in allen Unterordnern einer Gruppe.
Georeferenz kommt aus der Datei selbst oder den Begleitdateien (`.tfw`, `.pgw`,
`.wld`, `.aux.xml`), das erledigt GDAL. Fehlt das Koordinatensystem (PNG nur mit
World-Datei), greift der Parameter „CRS-Ersatz“; ohne ihn bricht der Downscale mit
Hinweis ab. Paletten-PNGs werden über ihre Farbtabelle in Grau umgerechnet.
Liegen gleichnamige Dateien in Unterordnern, heißen sie intern `unterordner__name`.
Was unter „Ausschließen“ passt, bleibt liegen, voreingestellt `processed/`.

| Schritt | was passiert | Prüfzahlen |
|---|---|---|
| Downscale | gdalwarp, nearest neighbour, am Zielgitter ausgerichtet, nur als VRT, also ohne Kopie | Pixelgröße, kein Upscale, CRS |
| Graustufen | Luminanz aus RGB oder Palette, aus dem verkleinerten Raster | Bänder, woher NoData kommt, verschobene Pixel |
| Maske | gültige Pixel gegen NoData, blockweise | gültiger Anteil, NoData-Wert, Werte mit über 5 % Anteil |
| Polygonisieren | GDALPolygonize, blockweise, ein Feature je Raster | Fläche ÷ Pixelfläche, Fläche außerhalb des Rasters, Mitte in WGS 84 |
| Löcher schließen | Innenringe unter der Mindestfläche fallen weg | kleinstes Loch danach, geschlossene Löcher, Flächenzuwachs |
| Glätten | Douglas-Peucker mit Bisektion im Abweichungsbudget, dann Chaikin | Abweichung 99 % und Spitze, Ecken mit 90 Grad, Ringe mit Douglas-Wert unter 1 m, Geometrie gültig |
| Merge und GPKG | Raster des Ordners vereinigt, danach Löcher erneut geschlossen, Attribute aus dem Ordnernamen | Raster im Ordner, CRS, Attribute, Überlappung, Löcher nach dem Vereinigen |

Downscale steht vor Graustufen, weil nearest neighbour nur Pixel auswählt und
Graustufen je Pixel rechnet: Das Ergebnis ist dasselbe, aber es entsteht keine
Graustufen-Kopie in voller Auflösung. Vorhandene Übersichten (`.ovr`) nutzt nur
die Vorschau, nie die Rechnung, weil gemittelte Übersichten NoData in die Ränder
mischen. Die Vorschau mittelt beim Verkleinern (Masken nicht), damit das Bild ruhig
bleibt.

NoData kommt aus der Datei, aus dem Alphakanal oder, wenn beides fehlt, aus
„NoData-Ersatz“. Ein RGB-Pixel ist nur dann NoData, wenn alle drei Bänder den
Wert haben. Ergibt ein gültiges Pixel zufällig genau den NoData-Grauwert, etwa
(255, 255, 254) bei NoData 255, wird es um eins verschoben, statt zum Loch zu
werden; wie viele das waren, zeigt „Grau = NoData, verschoben“. Echte
NoData-Flecken mitten im Bild werden zu Löchern, die kleinen schließt der
nächste Schritt.

Ist die Maske ein volles Rechteck oder leer, stimmt der NoData-Wert nicht. Dann im
Reiter „Graustufen“ oder „Maske“ auf „NoData per Klick“ und ins Bild auf eine leere
Stelle klicken. Der Wert kommt aus der Originaldatei, nicht aus dem Vorschaubild.
Danach „diesen Raster“ oder „ganzen Ordner“ wählen; polyqa rechnet ab Graustufen neu,
nur die betroffenen Raster. Der Klick-Wert gewinnt vor dem Wert in der Datei und vor
„NoData-Ersatz“, die Datei selbst bleibt unverändert. „Klick-Wert löschen“ nimmt ihn
wieder weg. Gilt der Wert für den ganzen Ordner, löscht das alle Klick-Werte des Ordners.

Glätten sucht je Ring den größten Douglas-Wert zwischen Pixelgröße und
„Größte Abweichung“, bei dem das Ergebnis nach Chaikin noch im Budget liegt:
99 % der Linie höchstens „Größte Abweichung“ vom Pixelumriss entfernt, keine Stelle
weiter als „Ausreißer-Grenze“. So hält eine einzelne Nadel oder Kerbe nicht mehr den
ganzen Ring treppig. Lange gerade Kanten werden vorher in Stücke von
„Stützpunktabstand“ geteilt, sonst schneidet Chaikin spitze Ecken über das Budget
hinaus ab. Passt ein Ring auch so nicht, wird es mit weniger Chaikin-Durchläufen
versucht, erst danach bleibt er ungeglättet und zählt unter „Geometrie gültig“ als
„ungeglättet“. „Ringe mit Douglas-Wert unter 1 m“ zeigt, wie viele Ringe kaum
vereinfacht werden konnten; in der Zeile über dem Nachher-Bild steht der Ring mit
den meisten 90-Grad-Ecken. Der Schritt schlägt an, wenn das Budget gerissen ist,
die Geometrie ungültig ist oder nach dem Glätten noch über 20 % der Ecken bei
90 Grad liegen. Dann steht darunter ein kurzer Hinweis, in welche Richtung der
Parameter muss.

Zum Prüfen springt „Stellen ◀ ▶“ im Reiter „Glätten“ zu den zehn Stellen mit der
größten Abweichung, „eckigste Stelle“ in den Ring mit den meisten 90-Grad-Ecken;
beide Bilder zoomen hin, ein Kreis markiert den Punkt. Mit „Probe“ lassen sich an
der sichtbaren Stelle andere Werte für Abweichung und Chaikin-Durchläufe ausprobieren:
Der Server glättet nur den Ausschnitt (unter einer Sekunde) und zeichnet das
Ergebnis orange gestrichelt dazu, mit 99-%-Wert und Spitze für den Ausschnitt.
Nichts wird gespeichert. „übernehmen“ schreibt die Werte in die Parameter und rechnet
Glätten und Merge für den Ordner neu. Stellen gibt es für Raster, die mit dieser
Version geglättet wurden.

Die wichtigste Zahl ist **Fläche ÷ Pixelfläche**: Sie muss bei 1,00 liegen. Ein
Wert wie 0,38 heißt, dass die Maske invertiert ist oder das falsche Band
polygonisiert wurde. **Ecken mit 90 Grad** ist die Glätte als Zahl: roh liegt der
Anteil nahe 100 %, nach dem Glätten muss er gegen null gehen.

## Wo was liegt, alles auf dem Server

    <datenordner>/polyqa_work/<gruppe>/1_down … 6_smooth      Zwischenstände (1_down nur .vrt)
    <datenordner>/polyqa_work/<gruppe>/metrics/<raster>.json  alle Prüfzahlen
    <datenordner>/polyqa_work/<gruppe>/preview/               die Bilder
    <datenordner>/polyqa_work/<gruppe>/job.json, job.log      laufende Rechnung
    <datenordner>/polyqa_work/<gruppe>/review.json            Markierungen passt / passt nicht
    <datenordner>/polyqa_work/<gruppe>/nodata.json            NoData per Klick
    <ausgabeordner>/<gruppe>.gpkg                             Ergebnis

Gerendert wird dort, wo die Daten liegen: Über die Leitung gehen ein PNG von rund
70 KB und etwas JSON, nie ein Mosaik. Auf dem Windows-Rechner landen die Bilder im
temporären Ordner und werden beim Neurechnen eines Schritts verworfen.

`metrics` ist die Wahrheit darüber, was gelaufen ist: Datei löschen heißt Raster
neu rechnen.

## Fehler und Logs

Schlägt ein Schritt fehl, steht die Meldung unten rechts, sie lässt sich markieren.
„Fehler kopieren“ legt Ordner, Raster, Schritt und den ganzen Python-Traceback in
die Zwischenablage. Mitgeschrieben wird an zwei Stellen:

    ~/polyqa.log                                     auf dem Rechner mit der Oberfläche
                                                     (Windows: C:\Users\<name>\polyqa.log),
                                                     alle Fehler samt aufgerufenem Befehl
    <datenordner>/polyqa_work/<gruppe>/job.log       auf dem Server, Tracebacks der Rechnung

## Last und Speicher auf dem Server

Die Rechnung läuft mit `nice 19` und `ionice` niedrigster Stufe, also nur mit
dem, was andere Prozesse übrig lassen, auf einem Kern. „RAM-Grenze in GB“
(voreingestellt 6) begrenzt den Speicher des Prozesses; wird sie erreicht, endet
das Raster mit „Arbeitsspeicher-Grenze erreicht“, statt dass der Kernel einen
anderen Prozess beendet. GDAL bekommt höchstens 256 MB Cache.

Polygonisiert wird mit GDALPolygonize direkt auf der Maske, blockweise. Im
Arbeitsspeicher landen nur die entstehenden Polygone, nicht das Raster. Alle
anderen Schritte lesen und schreiben in Streifen von 256 Zeilen.

## Verbindung

Jeder Aufruf ist eine eigene SSH-Sitzung; der Windows-OpenSSH-Client kann keine
Verbindungen bündeln. Eine Vorschau (beide Seiten in einem Aufruf) kostet etwa eine halbe Sekunde, die
Standabfrage während des Rechnens ebenso.
