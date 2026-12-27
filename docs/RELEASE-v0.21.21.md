# NovaPSX v0.21.21 — separates Spielstart-Intro

## Änderungen

Eigener optionaler Intro-Player vor Spielstart/Fortsetzen, X zum Überspringen,
unabhängiger Schalter unter Menü-Grafik, gewünschtes ALSA-Ausgabegerät, begrenzte
Wiedergabe, vollständiges Prozessende vor Emulatorstart, isolierte SDL-Controller-
Erkennung ohne Wiederverwendung von udev-Indizes. Boot-Intro, Menü-Logo und
Musikfunktion erhalten. Intro-Zeit wird aus Spielzeitstatistik herausgerechnet.
Image-Vorbereitung erhält ein separates optionales, prüfsummenverifiziertes
Spielstart-Medienpaket. Verpflichtendes Boot-/Logo-Paket bleibt unverändert.

## Validierung

420 Tests bestanden; 0 Fehler, 0 übersprungen. Ausgangsbasis 393, 27 neue Tests.
Getestet: fehlende/deaktivierte/defekte Medien, fehlender Player, Prozessstartfehler,
Watchdog, Skip und Kill/Cleanup, gehaltenes X, Disconnect, eindeutige SDL-Identität,
Treiber-Wiederherstellung auch bei Fehlern, echter SDL-Dummy-Zyklus, synthetischer
Playerprozess, Launcher-Reihenfolge und Menü-Rückkehr, Statistik sowie optionale
Image-Medien mit Erhalt von Boot-Intro/Logo und Prüfsummenfehlern. Kein echter mpv-
TV-/DRM-/Audio-Test und kein Controller-/Raspberry-Pi-Hardwaretest durchgeführt.
Public-source-Guard und Python-Kompilierung bestanden. Video vollständig mit
ffmpeg kodiert und mit ffprobe technisch geprüft.

Kurzer Hardwaretest und technische Grenzen: [GAME_START_INTRO.md](GAME_START_INTRO.md).
Das Update enthält einen getrennten Codeordner und das Benutzer-Medienpaket.

## Geänderte/neue Quelldateien

- `README.md`
- `config/novapsx.json`
- `docs/GAME_START_INTRO.md`
- `docs/HARDWARE_TESTS.md`
- `docs/PI_IMAGE.md`
- `novapsx/__init__.py`
- `novapsx/catalog.py`
- `novapsx/game_intro.py`
- `novapsx/translations/en.json`
- `novapsx/ui.py`
- `scripts/prepare-pi-image.py`
- `tests/test_game_intro.py`
- `tests/test_pi_image.py`
- `docs/RELEASE-v0.21.21.md`
