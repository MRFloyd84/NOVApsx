# NovaPSX v0.21.22 — Spielstart-Intro: Ausgabemodus

## Nachgewiesener Befund vom Benutzer-Pi

mpv meldete für das Intro 3840x2160@60, während die erzeugte RetroArch-Konfiguration
1920x1080@60 verwendete. mpv zeigte normales EOF nach etwa 4,4 Sekunden Wiedergabe;
Nova protokollierte played mit etwa 5,4 Sekunden Gesamtablauf. Kein Beleg für
Kürzung oder X-Abbruch. ALSA öffnete vc4-hdmi-0. Ob die fehlende Ausgabe am TV
vollständig durch Neusynchronisierung erklärt wird, ist noch nicht bewiesen.

## Änderung

Das Intro erhält jetzt `--drm-mode=BREITExHÖHE@HZ` aus den effektiven Einstellungen
des jeweiligen Spielstarts. So wird mpvs bevorzugter EDID-Modus (hier 4K) nicht
ungefragt ausgewählt. PAL/NTSC-Ausgabe folgt weiterhin den bestehenden Nova-Profilen;
keine pauschale Änderung von Auflösung oder Bildfrequenz. Auf Desktop-Backends hat
die DRM-spezifische Einstellung keine Auswirkung. Fehlende/ungültige Werte erzeugen
keinen ungültigen Parameter.

Das native Intro-Log bleibt unter data_root/logs/game-intro.log für die Diagnose
verfügbar. Die bislang manuell eingefügte Logging-Korrektur wird damit durch eine
reguläre Implementierung ersetzt. Ein Fehler beim Erstellen des Log-Verzeichnisses
verhindert die Wiedergabe nicht. Der Videoinhalt und die Audio-Gerätewahl werden
nicht geändert. Bestehende media/game_intro.mp4 bleibt beim Update erhalten.

## Tests und Grenzen

424 Tests erfolgreich, 0 fehlgeschlagen, 0 übersprungen (420 vorher, 4 neue).
Neue Abdeckung: 1080p60, 720p50 und 59,94 Hz, unkonfigurierte/ungültige Modi,
persistenter Diagnosepfad und Fehler beim Log-Verzeichnis. Bestehende Intro-,
Skip-, Speicher- und Lifecycle-Tests weiterhin erfolgreich. Public-source-Prüfung
und Python-Kompilierung erfolgreich.
Kein echter Pi-/TV-/Audio-Test dieser Korrektur durchgeführt. Vollständiges Bild
und Ton müssen nach Installation vom Benutzer bestätigt werden. TV/AVR kann auch
beim erneuten Öffnen desselben Modus/Audio-Geräts neu synchronisieren; diese Änderung
behauptet keine nahtlose Übergabe von DRM/HDMI zwischen getrennten Prozessen.

## Dateien

- novapsx/game_intro.py
- tests/test_game_intro.py
- config/novapsx.json
- novapsx/__init__.py
- scripts/prepare-pi-image.py
- README.md
- docs/PI_IMAGE.md
- docs/GAME_START_INTRO.md
- docs/RELEASE-v0.21.22.md

## Referenz

[mpv-Referenz: DRM-Ausgabe](https://mpv.io/manual/stable/): `--drm-mode=WxH[@R]`;
Standard `preferred` verwendet den bevorzugten EDID-Modus.
