# NovaPSX v0.21.20 — PCSX-ReARMed Savestate-Erkennung

Bei unvollständigen Core-Infos kann RetroArch Savestates schon vor dem Aufruf der
Serialize-Funktion ablehnen. Der Nova-Installer installiert bisher die Core-Binärdatei,
jedoch keine eigene Core-Info-Datei. Diese mögliche Ursache wurde anhand von Installer
und RetroArch-v1.20.0-Quellcode identifiziert; der Zustand des Benutzer-Pi wurde nicht
ausgelesen und die tatsächliche Ursache ist dort noch zu bestätigen.

Nur für Nova-Schnellspeichersitzungen mit PCSX-ReARMed wird jetzt
`core_info_savestate_bypass = true` gesetzt. Damit wird die Metadaten-Fähigkeitsprüfung
übersprungen. Die reale Core-Serialisierung, Strukturprüfung, Prüfsummen, getrennten
Speicherplätze und atomare Veröffentlichung bleiben unverändert. Andere Backends und
Sitzungen ohne Nova-Schnellspeichern erhalten das Flag nicht. Kein Austausch des Cores,
keine Änderung von Memory Cards oder Controllerprofilen.

## Tests

393 Tests bestanden, 0 fehlgeschlagen, 0 übersprungen. Ausgangsbasis 392; neuer
Regressionstest prüft, dass das Flag kein globaler Override ist. Der bestehende
Mapping-/Session-Konfigurationstest prüft zusätzlich das gesetzte Flag im geschützten
Sitzungspfad. Public-source-Prüfung und compileall erfolgreich.
Keine echten RetroArch-/Pi-Hardwaretests durchgeführt.

## Auf dem Pi bestätigen

Spiel neu starten → Select+Quadrat → Speicherbestätigung → weiterspielen →
Select+Kreis. Danach Select+Start, erneut starten und letzte Sitzung fortsetzen.
Bei erneuter Ablehnung müssen tatsächlicher RetroArch-/Core-Build und Log geprüft
werden. Keine Garantie eines erfolgreichen Saves aus der Metadatenkorrektur ableiten.

## Geänderte Dateien gegenüber v0.21.19

- novapsx/launcher.py
- tests/test_quickstates.py
- docs/QUICK_SAVES.md
- docs/RELEASE-v0.21.20.md
- novapsx/__init__.py
- scripts/prepare-pi-image.py
- README.md
- docs/PI_IMAGE.md
