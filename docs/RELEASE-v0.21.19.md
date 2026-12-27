# NovaPSX v0.21.19 — Schnellspeichern

## Verhalten

- RetroArch / PCSX-ReARMed: eigener manueller Schnellspeicher und automatischer
  Savestate beim regulären Beenden. DuckStation/andere Cores unverändert.
- Select+Quadrat speichert manuell; Select+Kreis lädt manuell. Select+Start
  beendet wie bisher und RetroArch speichert davor blockierend den Auto-State.
- Startauswahl für kompatible letzte Sitzung, manuellen Stand, vorige Sitzung
  und normalen Start; vollständig per Controller, Deutsch und Englisch.
- Disc-Hotkeys bleiben Select+L1/R1 und Select+Dreieck. Direkte Disc-Auswahl
  startet ausdrücklich ohne automatisches Laden eines alten Zustands.
- Getrennte Pfade unter states/NovaPSX-Quick: unveränderliche geprüfte State-Dateien,
  SHA-256 und atomarer Index. Voriger Auto-State als Rückfallsicherung.
- Veröffentlichung erst nach Prozessende und erfolgreichem Prozessgruppen-Cleanup.
  Schreibfehler/fehlende States werden im Menü gemeldet; kein vorgetäuschter Erfolg.
- Bestehende Memory Cards, Savestates und Mappings bleiben erhalten. Native
  RetroArch .cfg-Overrides werden nur bei aktivem Schnellspeichern unterdrückt,
  damit sie die neuen State-Pfade nicht umleiten. Nova-Profile bleiben aktiv.
  Schnellspeichern lässt sich pro Spiel abschalten.
- Speicherbrowser zeigt neue State-Dateien unter dem Spielnamen.

## Validierung

392 Tests bestanden, 0 Fehler, 0 übersprungen. Ausgangsbasis 355 Tests; 37 neue
Tests zu Zustandsformat, Prüfsummen, unabhängigen Slots, automatischer Rückfallsicherung,
Schreibschutz/voller Platte, atomarem Index-Fehler, Core-/Contentwechsel, CUE-Tracks,
M3U-Discs, Symlinks, Mappingkonflikten, Menü-Rückkehr, Auswahl/Abbruch und einem
real gestarteten **synthetischen** Kindprozess. Kein echter Emulator und keine
Raspberry-Pi-Hardware getestet. DE/EN-Fortsetzen-Menü intern gerendert; DE visuell geprüft.
Public-source-Prüfung und Python-Kompilierung erfolgreich.

## Grenzen / Hardwaretest

Siehe [QUICK_SAVES.md](QUICK_SAVES.md): fünf kurze Schritte auf dem Pi.
Insbesondere echte Hotkeys, natives Speichern/Laden, Menü-Rückkehr, Neustart und
Multi-Disc-Zuordnung des installierten Core-Builds sind noch zu prüfen. Stromausfall
und SIGKILL des gesamten Systems können keinen abschließenden Stand erzeugen.
Strukturprüfung ist kein Beweis für semantisch korrekte Emulation. Native Speicherfehler
können RetroArch trotzdem beenden; Nova erhält den bisherigen Stand und warnt.
Alte States nach Core-/Contentänderung werden nicht automatisch geladen.
Vollständige Rücksicherung der Fortsetzen-Funktion erfordert den Spielordner samt Index.

## Geänderte/neue Dateien

- `README.md`
- `config/novapsx.json`
- `docs/HARDWARE_TESTS.md`
- `docs/PI_IMAGE.md`
- `docs/QUICK_SAVES.md`
- `novapsx/__init__.py`
- `novapsx/launcher.py`
- `novapsx/quickstates.py`
- `novapsx/savegames.py`
- `novapsx/translations/en.json`
- `novapsx/ui.py`
- `scripts/prepare-pi-image.py`
- `tests/test_quickstates.py`
- `docs/RELEASE-v0.21.19.md`
