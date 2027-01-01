# NOVA Graphics – individuelle Spieleinstellungen (v0.24.1)

Die Version ergänzt das bestehende Spielprofil, nicht die Emulation aller
Spiele. Das separat installierbare NOVA Graphics Lab v0.3.0 liefert
SwanStation und RetroArch mit dem Vulkan/KHR_display-Fix. Das Lab muss zuvor
auf dem Pi installiert und erfolgreich gebaut sein. Die Integration liest und
prüft die vorhandenen Builds; es wird kein Build erneut ausgeführt und kein
System-RetroArch ersetzt. Ohne passende Builds wird ein angeforderter NOVA
Graphics-Start mit einer verständlichen Fehlermeldung abgebrochen.

## Bedienung

1. Spiel auswählen, Game Room öffnen, Spielprofil öffnen.
2. **NOVA GRAPHICS** auf **EIN** stellen. Die übrigen NOVA-Zeilen sind individuell:
   - HDMI-Ausgabe: 720p / 1080p (Standard: 1080p)
   - Interne Auflösung: 1x / 2x (Standard: 2x)
   - PGXP Geometrie inkl. Texturkorrektur: ein / aus (Standard: ein)
   - True Color: ein / aus (Standard: ein)
   - Texturfilter: nearest / bilinear (Standard: bilinear bin alpha)
   - Schärfefilter: ein / aus (Standard: ein)
3. Mit Kreis zurück, normal spielen. Werte werden sofort im Katalog dieses
   Spiels gespeichert. Andere Spiele bleiben unverändert.

NOVA Graphics aktiviert den verifizierten Lab-Vulkan-/SwanStation-Pfad
und überschreibt für die laufende Sitzung die älteren Grafikoptionen (Core,
Renderer, Auflösung, Shader, Widescreen, Run-ahead/Frameskip, VSync). Die alten
Werte bleiben gespeichert. Safe Mode sowie die bisherigen Kompatibilitäts-
Presets deaktivieren NOVA Graphics. 3x+, MSAA, Widescreen-Hack, Frameskip,
automatische Qualitätssenkung und neue Shaderverfahren wurden absichtlich
nicht aufgenommen. Keine Übertaktung oder Änderung der Systemdienste.

## Speicherstände

Der neue Core verwendet eigene **Libretro (.srm)** Memory Card 1 und eigene
States unter den gewöhnlichen NovaPSX-Datenordnern, jeweils im Unterordner
NOVA-Graphics/<Spielpfad-ID>. Memory Card 2 ist in diesem Modus aus;
PCSX-ReARMed-Schnellspeichern wird nicht angeboten. Beim ersten geeigneten
NOVA-Graphics-Start wird eine bestehende eindeutig zuordenbare gültige,
belegte 128-KiB-PS1-Memory-Card aus `saves/PCSX-ReARMed` oder dem alten
flachen `saves`-Ordner in die separate NOVA-Karte kopiert, sofern diese
fehlt oder leer ist. Eine vorhandene leere Karte wird ebenfalls gesichert.
Ist die Zielkarte bereits belegt und abweichend, bleibt sie unverändert.
Im Spielprofil unter **MEMORY CARD ÜBERNEHMEN** kann ein Nutzer die
Übernahme explizit bestätigen; dabei wird die bisherige NOVA-Karte unter
`~/.local/share/novapsx/nova-graphics-card-import-backups/` vollständig
gesichert. Die Quellkarte bleibt unverändert. Kein Zusammenführen und keine
Rück-Synchronisierung der Karten. Memory Card 2, nicht eindeutig zuordenbare
DuckStation-/Lab-Spielstände und coreübergreifende Schnellspeicherstände
werden nicht automatisch importiert. Durch Abschalten des Modus kehrt das
Spiel zum bisherigen Core und Speicherpfad zurück.
Disc-Direktstart bleibt auf
PCSX-ReARMed beschränkt, Multitap und weitere Spiele bedürfen Praxistests.
Die bekannten lokalen BIOS-Dateien werden in den vorhandenen getrennten
Lab-BIOS-/Shader-Cache kopiert bzw. wiederverwendet.

Die Diagnose schreibt bei NOVA Graphics immer das übliche letzte
Spielstart-Log. Der Bericht kann die verwendete V3D-GPU, tatsächliche
Vulkan-Ausgabe und Kompilierung des NOVA-Shaders erkennen. Nominale Core-FPS
werden nicht als gemessene Leistung gezählt.

## Installation und Updates

Bestehende NOVApsx-Installationen: im Menü nach Updates suchen, das
Runtime-Update v0.24.1 installieren und zum Menü zurückkehren. Die
Erweiterung ist pro Spiel standardmäßig aus. Der bisherige Emulator
funktioniert ohne die optionalen Builds. Bei bereits erfolgreich
installierten Graphics-Lab-v0.3.0-Builds ist kein erneuter Build nötig.

### Optional: Grafik-Erweiterung erstmals einrichten

Voraussetzung ist ein installiertes NOVApsx auf Raspberry Pi 5 mit
64-Bit Raspberry Pi OS/Debian. Alle Spiele vorher beenden. Im offiziellen
Repository (z. B. aus einem neuen Verzeichnis unter dem eigenen Home):

```bash
git clone --branch v0.24.1 --depth 1 https://github.com/MRFloyd84/NOVApsx.git
cd NOVApsx
sudo bash graphics-lab/scripts/install-pi.sh
```

Der Lab-Installer kopiert nur die separaten Werkzeuge nach
`/opt/nova-graphics-lab-0.3.0` und ersetzt nichts am System-Emulator. Wenn
dieser Pfad bereits existiert, nicht überschreiben. Für die einmaligen
lokalen Builds (freier Speicher: mindestens 3 GiB; keine Spiele laufen
lassen) zunächst fehlende Werkzeuge installieren:

```bash
sudo apt update
sudo apt install --no-install-recommends git build-essential pkg-config libdrm-dev libgbm-dev libegl-dev libgles-dev libvulkan-dev libudev-dev libasound2-dev libfreetype-dev
sudo -u novapsx -H bash /opt/nova-graphics-lab-0.3.0/scripts/build-core.sh
sudo -u novapsx -H bash /opt/nova-graphics-lab-0.3.0/scripts/build-frontend.sh
```

Die Builds beziehen festgelegte Upstream-Commits, laufen ohne Root-Rechte
und bleiben im Home des Dienstbenutzers. Keine Spiele, BIOS-Dateien oder
Emulator-Binaries werden in diesem Release verteilt. Bei Buildfehlern
NOVA Graphics ausgeschaltet lassen und die Fehlermeldung prüfen. Spiel
wählen und die Option erst nach erfolgreichem Build einschalten.

## Prüfstand

Der Entwickler-Praxistest auf einem Raspberry Pi 5 bestätigte flüssige
Wiedergabe mit 2x, PGXP, True Color und NOVA Sharp sowie die Übernahme der
vorhandenen Memory Card. Dies ist keine Garantie für alle Spiele, Controller,
HDMI-Modi oder eine frische Installation. Für andere Spiele zunächst
Standardprofil (ggf. 720p), Bild/Ton/Steuerung/Speichern und normale Rückkehr
ins Menü prüfen. Bei Problemen NOVA Graphics wieder ausschalten.
