# NovaPSX v0.21.18

Unter Einstellungen → Spieleinfos & Jahre → Alle Spiele abgleichen kann die komplette Bibliothek erneut durchsucht werden. Danach lädt NovaPSX die PS1-Datenbank neu und gleicht alle gefundenen Spiele ab. Fehlende Cover werden erneut versucht. Vorhandene Cover und manuelle Metadaten werden erhalten.

Der ausdrückliche Abgleich funktioniert auch bei deaktivierten automatischen Downloads, ohne die gespeicherten Einstellungen umzuschalten. Wiederholtes Bestätigen während der Laufwerkssuche erzeugt keine weiteren Suchaufträge. Bei Fehlern bleiben die bisherigen Daten erhalten. Während des Spiels pausiert die Hintergrundarbeit weiterhin.

Keine Vollständigkeitsgarantie: unbekannte oder uneindeutige Namen und fehlende Datenbank-/Covereinträge können offen bleiben. Bei fehlender Internetverbindung kann die bisherige Datenbank als Rückfall verwendet werden. Eine breite unsichere Websuche wurde nicht ergänzt.

Geändert: novapsx/library_info_ui.py, novapsx/ui.py, novapsx/translations/en.json, novapsx/__init__.py, scripts/prepare-pi-image.py, README.md, docs/PI_IMAGE.md, docs/GAME_INFORMATION.md, tests/test_library_metadata.py sowie diese Release-Notiz.

Validierung: 355 automatisierte Tests erfolgreich, 0 fehlgeschlagen, 0 übersprungen (348 vorher, 7 neue Regressionstests). Kein Test auf Raspberry-Pi-Hardware durchgeführt.
