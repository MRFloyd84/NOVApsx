# NOVA Graphics Lab – v0.3.0

Experimenteller Grafik-Testbetrieb für Raspberry Pi 5 und NOVApsx. Lokale
PS1-Spiele werden durch SwanStation emuliert. Das Lab ist keine eigenständige
PS1-Engine, kein neu programmiertes Spiel und enthält keine Spiele, BIOS,
Musik, Texturen, Emulator-Binaries oder Spielstände.

## 1. Installation auf dem Pi

Die Quellen für das Lab liegen in diesem Unterordner des öffentlichen
NOVApsx-Repositories. Siehe auch [NOVA Graphics](../docs/NOVA_GRAPHICS.md).
Bei beendeten Spielen aus dem Repository-Verzeichnis:

```bash
sudo bash graphics-lab/scripts/install-pi.sh
```

Für neue Installationen müssen die zwei separaten Builds einmalig eingerichtet
werden; die notwendigen Pakete und Befehle stehen in der verlinkten Anleitung.
Wenn der Lab-Installationspfad bereits existiert, wird er nicht überschrieben.

**Nicht erneut kompilieren, wenn die v0.2.0-Builds vorhanden sind.**
Der Installer kopiert nur Lab-Code nach /opt/nova-graphics-lab-0.3.0.
Vorherige Versionsordner, der Lab-Core, das korrigierte Vulkan-Frontend und
die Lab-Speicherstände werden weiter benutzt. NOVApsx wird bei Installation
nicht gestoppt oder verändert. Nur ein TV-Test pausiert es vorübergehend.

## 2. Spielpfad einmal speichern

Mit dem eigenen lokalen Dateipfad (Platzhalter durch den tatsächlichen Pfad ersetzen):

```bash
sudo -u novapsx -H python3 /opt/nova-graphics-lab-0.3.0/nova_graphics.py register meinspiel "/media/PFAD/Spiel.chd"
```

Kurzname kann auch für beliebige andere lokale PS1-Spiele registriert werden.
Die Spieldatei wird nicht kopiert und nicht verändert.

## 3. Basistest am TV

Vorher jedes laufende reguläre NOVApsx-Spiel beenden.

```bash
sudo /opt/nova-graphics-lab-0.3.0/scripts/play.sh meinspiel
```

Standardprofil **remastered**:
Vulkan (vorhandener korrigierter Build), 720p HDMI-Ausgabe angefordert,
interne Skala 2x, PGXP inkl. Texturkorrektur, True Color,
BilinearBinAlpha, MSAA 1 (kein MSAA), 4:3, keine zusätzlichen Shader,
kein Threaded Video, keine veränderte Audio-Latenz.
Diese Kombination basiert auf Nutzerbeobachtungen mit v0.2.0; die neue
Version muss noch am Pi überprüft werden.

SwanStation ermittelt tatsächliche Hardwarefähigkeiten selbst. Die Ausgabe-
und Core-Auflösung sind getrennte Größen; 720p ist nicht die interne Auflösung.
Die tatsächlich ausgegebene Vulkan-Auflösung wird im Log erfasst, wenn vorhanden.

## 4. Schärfefilter separat testen

Nach einem stabilen Basistest das identische Spiel (gleiche Stage, mindestens
60 Sekunden, vorzugsweise zwei längere Kämpfe) starten:

```bash
sudo /opt/nova-graphics-lab-0.3.0/scripts/play.sh meinspiel --sharpen
```

Der Shader wird nun zusätzlich durch das dokumentierte RetroArch-Argument
`--set-shader` angefordert. Nur "Loading stock shader" ist kein Nachweis,
dass der NovaSharp-Filter aktiv ist. Logs werden differenziert:
not_requested, unconfirmed, preset_seen_unconfirmed, confirmed, failed.
"confirmed" setzt eine explizite Erfolgsmeldung mit dem Presetnamen voraus.
Da manche RetroArch-Versionen keine solche Meldung ausgeben, ist ein
visueller A/B-Test auf derselben Szene weiterhin nötig. Keine garantierte
Leistungs- oder Bildverbesserung. Bei Fehler oder Ruckeln einfach ohne
--sharpen starten. Quelle: https://github.com/libretro/docs/blob/master/docs/guides/shaders.md

## 5. Bericht und Performance Lab

```bash
sudo -u novapsx -H python3 /opt/nova-graphics-lab-0.3.0/nova_graphics.py report
sudo -u novapsx -H python3 /opt/nova-graphics-lab-0.3.0/nova_graphics.py compare --limit 5
sudo -u novapsx -H python3 /opt/nova-graphics-lab-0.3.0/nova_graphics.py performance
```

GPU-Auswahl (auch "Using GPU #0"), Vulkan-Swapchain, Auflösung,
MSAA-Rückfall, Shader-Evidenz, Prozess-CPU/RAM und Temperatur werden
festgehalten. CPU-Frequenzen und GPU-Busy-Prozent werden nur aus vorhandenen
Sysfs-Daten gelesen; V3D-Takt und Throttling werden vor/nach der Sitzung
über vcgencmd gelesen, falls verfügbar und zugänglich. Fehlende Werte
bleiben null bzw. leer. Eine hohe GPU-Taktfrequenz ist keine Lastmessung.
Der Wert nominal_fps_from_core bezeichnet die Soll-Frequenz des Spiels,
keine gemessenen FPS. Echte Frametime, Audio-Underruns und Latenz werden nicht
automatisch gemessen. Die FPS-Anzeige am TV und direkte Beobachtung zählen.

Ein manueller Eintrag lässt sich optional speichern (Pfad des tatsächlichen
result.json aus report übernehmen; FPS-Werte selbst beobachten):

```bash
sudo -u novapsx -H python3 /opt/nova-graphics-lab-0.3.0/nova_graphics.py review /PFAD/result.json --observed good --fps-min 59 --fps-max 60 --audio clean
```

## 6. Weitere Einzeltests – nur bei Bedarf nach Baseline und Shader

Nicht gleichzeitig mehrere Parameter ändern:
- `--output 1080p`: Bildschirmauflösung erhöhen; nicht intern.
- `--audio-latency 80`: mehr Puffer (ms), kann Latenz erhöhen,
  behebt jedoch keine zu langsame Emulation.
- `--swapchain-images 2`: weniger angeforderte Swapchain-Bilder; echter Wert
  wird vom Treiber gemeldet; kann zu Startfehler oder Ruckeln führen.
- `--threaded-video`: experimentell, Hardware-Kontext kann die Option
  ignorieren, mögliche zusätzliche Latenz.
- `--scale 3`: bisher auf diesem Pi nicht stabil; nur als späterer Vergleich.

```bash
sudo /opt/nova-graphics-lab-0.3.0/scripts/play.sh meinspiel --output 1080p
```

Der originale Startbefehl bleibt verfügbar:
```bash
sudo /opt/nova-graphics-lab-0.3.0/scripts/pi-test.sh "/media/PFAD/Spiel.chd" --profile remastered
```
Weitere Profile: reference, enhanced, hd, hd-plus, full-hd, experimental,
geometry, color, filtered, smooth. Die älteren Profile behalten ihre bisherigen
Standardwerte (native Ausgabe); remastered verwendet 720p. Keine automatische
Qualitätsumschaltung oder Frameskip. 3x+ und MSAA sind ausdrücklich keine
freigegebenen Pi-Profile.

## 7. Datentrennung und Rückkehr

Die lokale BIOS-Quelle wird nicht als RetroArch-Systemverzeichnis übergeben.
Nur Dateien mit PS1-BIOS-Größe 512 KiB und Endungen .bin/.rom/.bios/.dat werden
aus dem Wurzelverzeichnis in den Lab-Bereich kopiert (auch lokale Symlinks auf
solche Dateien können gelesen werden). Keine bestehenden BIOS-Dateien oder
Caches werden überschrieben. Fehlt eine passende Datei, wird dies im Bericht
vermerkt; der Core kann ggf. nicht booten. In dem Fall Quelle/Pfad prüfen.
Dadurch schreibt SwanStation seinen Shader-Cache nicht mehr im ursprünglichen
NOVApsx-BIOS-Ordner. Lab-Spielstände bleiben getrennt von NOVApsx.

Normales Spielende oder Ctrl+C im SSH-Terminal beendet den TV-Test.
Falls nötig, über SSH:
```bash
sudo systemctl list-units 'nova-graphics-lab-test-*'
sudo systemctl stop 'nova-graphics-lab-test-*.service'
sudo systemctl start novapsx.service
```

Die vorherige Lab-Version bleibt jederzeit nutzbar.

## 8. Nur bei fehlenden Builds

`doctor` prüft die vorhandenen Binaries und das gepinnte Frontend-Manifest.
Die Build-Skripte bleiben verfügbar; nur bei fehlendem Core/Frontend neu
bauen. Der bekannte OpenGL1-Linkfehler wurde für zukünftige Builds durch
--disable-opengl1 korrigiert. Der funktionierende vorhandene Build bleibt
unverändert.

```bash
sudo -u novapsx -H python3 /opt/nova-graphics-lab-0.3.0/nova_graphics.py doctor
```

Siehe docs/PRUEFSTATUS.md, docs/ARCHITEKTUR.md und docs/CHANGELOG.md.
