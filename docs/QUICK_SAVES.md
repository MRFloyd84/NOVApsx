# Schnellspeichern / Quick saves — v0.21.19

## Deutsch

Diese Funktion gilt zunächst ausschließlich für **RetroArch mit PCSX-ReARMed**.
DuckStation und andere PS1-Cores erhalten dadurch keine neuen Hotkeys oder
veränderten Speicherpfade. Vorhandene Controller-Zuordnungen bleiben erhalten.
Im Spielprofil kann **Schnellspeichern (PCSX)** pro Spiel deaktiviert werden.
Bei vorhandenen Konfigurationen ist die Funktion nach dem Update standardmäßig an.

| Controller-Kombination | Funktion |
| --- | --- |
| Select + Quadrat | Manuellen Schnellspeicherstand setzen, fester eigener Speicherplatz |
| Select + Kreis | Manuellen Schnellspeicherstand laden; der aktuelle Spielfortschritt wird zurückgesetzt |
| Select + Start | Regulär beenden; RetroArch schreibt vorher seinen automatischen Savestate |
| Select + L1 / R1 | Bestehende Disc-Auswahl, unverändert |
| Select + Dreieck | Bestehendes virtuelles Laufwerk öffnen/schließen, unverändert |

Die Kombinationen verwenden die **bestehende übersetzte Controllerbelegung**.
Select steht für den konfigurierten Hotkey-Modifikator. Bei fehlender oder
kollidierender Quadrat-/Kreis-Belegung wird die betreffende neue Kombination
zur Sicherheit nicht gesetzt. Bestehende Exit-/Disc-Hotkeys haben Vorrang.

Beim nächsten regulären Start bietet NovaPSX die verfügbaren geprüften Optionen:
letzte Sitzung fortsetzen, manuellen Schnellspeicherstand laden, vorige Sitzung
laden, normal starten oder zurück. Die Auswahl erfolgt mit Steuerkreuz und X;
Kreis bricht ab. Beim ersten Start ohne passende Stände erscheint keine Abfrage.
Eine **direkte Disc-Auswahl** startet weiterhin die ausdrücklich ausgewählte Disc
normal, ohne einen alten Zustand darüberzuladen. Die Playlist bleibt die
Speicheridentität für das gesamte Disc-Set.

Automatischer und manueller Speicherplatz sind getrennt. Ein neuer automatischer
Stand erhält den zuvor geprüften automatischen Stand als Rückfallsicherung.
Bei PCSX-ReARMed ist die Disc-Zuordnung im aktuellen Core Bestandteil seiner
Serialisierung (`CdromFrontendId`). Das Verhalten des tatsächlich installierten
Core-Builds muss auf dem Pi geprüft werden, insbesondere das Laden eines
Disc-1-States nach einem Wechsel zu Disc 2 und umgekehrt.

### Speicherung und Fehlerfälle

- Native RetroArch-`.cfg`-Overrides werden für diese Sitzungen deaktiviert, damit
  sie den geschützten State-Pfad nicht auf alte Dateien umleiten können. NovaPSX-
  Spielprofile und Controller-Mappings bleiben wirksam. Wer eigene native `.cfg`-
  Overrides benötigt, muss Schnellspeichern im betreffenden Nova-Spielprofil
  deaktivieren. Diese Override-Dateien werden nicht verändert.
- Memory Cards, bisherige Savestates und Controllerprofile werden weder verschoben
  noch überschrieben. Auch **Memory Card 1 und 2** bleiben an ihren bisherigen Orten.
- Neue States liegen unter `data_root/states/NovaPSX-Quick/<Spielkennung>/`.
  Die Kennung basiert auf dem vollständigen Content-/Playlist-Pfad; gleichnamige
  Spiele auf unterschiedlichen Laufwerken erhalten getrennte Ordner.
- Während des Spiels schreibt RetroArch in einen eigenen versteckten Sitzungsordner.
  Nach Prozessende und Cleanup prüft NovaPSX Format, Blocklängen und Vollständigkeit
  des unkomprimierten RetroArch-Containers. Das prüft **nicht** die innere
  semantische Korrektheit des emulierten Zustands.
- Neue Dateien werden mit `fsync` kopiert und anschließend über einen atomar
  geschriebenen Index übernommen. Der bisherige Index bleibt bei fehlgeschlagenem
  Kopieren/Commit erhalten. Prüfsummen sichern spätere Ladevorgänge ab.
- Es gibt keine zusätzlichen NovaPSX-Abfragen während des Gameplays. Ein temporäres
  natives RetroArch-Log unterstützt die Fehlererkennung; keine eigene Frame-Abfrage.
- Bei Crash/Signal wird kein neuer automatischer Stand als regulärer Sitzungsabschluss
  übernommen. Ein vollständig geschriebener manueller Stand kann nach beendetem
  Prozess übernommen werden. Bei SIGKILL/Stromausfall des gesamten Systems ist kein
  Abschluss garantiert; der letzte bereits übernommene Stand bleibt maßgeblich.
- Fehlende/abgebrochene Schreibvorgänge, ein volles oder schreibgeschütztes Dateisystem
  führen zu einer sichtbaren Warnung nach Rückkehr ins Menü. RetroArch kann trotz
  fehlgeschlagenem Autosave beendet sein; es gibt **keine** Garantie, dann im Spiel
  verbleiben zu können. Bereits gesicherte Stände werden nicht ersetzt.
- Fehlerhafte Sitzungsordner bleiben zur möglichen manuellen Wiederherstellung
  erhalten. Sie werden nicht als fertige Spielstände angeboten. Nach wiederholten
  Fehlern können sie Platz belegen; nicht automatisch als nutzbare Sicherung behandeln.
- Übernommene States erscheinen unter dem Spielnamen im vorhandenen Speicherbrowser
  und können mit ihm gesichert werden. Für eine vollständige Wiederherstellung der
  Fortsetzen-Funktion müssen **der gesamte Spielordner einschließlich index.json**
  zurückgesichert werden. Eine einzelne State-Datei ohne Index ist kein importierter
  Nova-Schnellspeicherstand.
- Der Core wird per SHA-256 identifiziert. Content-Pfade, Größen und Änderungszeiten
  einschließlich referenzierter Discs/CUE-Spuren werden verglichen. Bei Unterschieden
  wird kein State automatisch angeboten. Alte Dateien bleiben erhalten. Umbenennen
  oder Verschieben eines Spiels führt zu einer neuen Identität, ohne automatische
  Übernahme. Das vollständige Disc-Abbild wird nicht gehasht.
- Savestates ergänzen Memory Cards. Nach einem Core-Update können States unbrauchbar
  sein. Immer auch im Spiel regulär auf Memory Card speichern.

### Kurzer Pi-Test (noch nicht hier durchgeführt)

1. Bestehendes Memory-Card-Backup erstellen. Ein Einzel-Disc-Spiel starten, eine
   erkennbare Stelle wählen, Select+Quadrat drücken und die Speicherbestätigung abwarten.
   Weiterspielen, Select+Kreis drücken: der gespeicherte Stand muss zurückkehren.
2. An anderer Stelle Select+Start drücken. Menü, Controller und Musik prüfen.
   Spiel erneut starten → letzte Sitzung fortsetzen. Danach auch manuellen Stand,
   vorige Sitzung und normalen Start prüfen. Bei normalem Start nichts automatisch laden.
3. Pi regulär neu starten, erneut fortsetzen. Einen normalen Memory-Card-Spielstand
   separat laden und prüfen, dass er unverändert ist.
4. Metal Gear Solid als M3U starten. Auf Disc 1 manuell speichern, Disc wechseln,
   manuell laden; Disc muss zum geladenen Stand passen. Auf Disc 2 beenden und
   automatisch fortsetzen. Bei Problemen nicht weiter überschreiben; Core-Version
   und Nova-Warnung sichern.
5. Optional per SSH **nur den Emulator** mit SIGKILL beenden. Nova muss ins Menü
   zurückkehren; der zuvor übernommene automatische Stand muss weiter angeboten werden.
   Für diesen Test den Pi nicht vom Strom trennen.

## English

Quick saves initially support **RetroArch / PCSX-ReARMed only**. Existing mappings,
Memory Cards, legacy states and disc hotkeys are preserved. Disable the feature
per game with **Quick saves (PCSX)** if needed.

- Select + Square: save the independent manual quick slot.
- Select + Circle: load that manual slot, replacing current gameplay progress.
- Select + Start: normal exit with RetroArch's blocking automatic state save.
- At launch choose last session, manual state, previous session, normal boot or back.
  Only available, compatible, structurally verified states are offered.
- Direct disc selection deliberately boots that disc normally; an old state is not
  loaded over the explicit selection. Multi-disc runtime playlist identity is retained.
- New files are staged, verified and atomically committed after process-group cleanup.
  Failed saves retain previously committed files. A save failure may still exit the
  emulator; Nova warns in the menu. Crash/power loss cannot guarantee a final save.
- Core changes and content path/size/mtime changes prevent automatic state reuse.
  Prior incompatible files are retained. Native RetroArch `.cfg` overrides are disabled
  in quick-save sessions to protect the managed paths; NovaPSX game profiles remain
  active. Disable quick saves per game if native `.cfg` overrides are required.
  Verification cannot prove core-level state
  correctness. Keep using in-game Memory Card saves.
- Full backup/restore must include each quick-state directory's `index.json` and
  referenced state files. Unfinished hidden session directories may require manual
  recovery and are not presented as completed saves.
- Pi/controller/core tests remain required. Automated process tests use synthetic
  data and do not run actual PS1 gameplay.

## Upstream implementation references

Inspected sources (not included in the package):

- [RetroArch v1.20.0 task_save.c](https://github.com/libretro/RetroArch/blob/v1.20.0/tasks/task_save.c):
  `content_auto_save_state()` is blocking; uncompressed `RASTATE` v1 block format.
- [RetroArch v1.20.0 retroarch.c](https://github.com/libretro/RetroArch/blob/v1.20.0/retroarch.c):
  automatic save before deinit and waiting for manual save-state tasks on normal exit.
- [PCSX-ReARMed frontend](https://github.com/libretro/pcsx_rearmed/blob/master/frontend/libretro.c):
  `retro_serialize()`/`retro_unserialize()` and `CdromFrontendId` disk restoration.

These references establish software behavior, not the version or behavior of the
user's installed Raspberry Pi binaries.


## Korrektur v0.21.20: fehlende Core-Infos

Der Minimal-Installer lädt PCSX-ReARMed als `.so`, installiert aber keine
zugehörige `.info`-Datei. RetroArch v1.20.0 prüft in
`core_info_current_supports_savestate()` zuerst die gespeicherte Fähigkeitsstufe;
bei unvollständigen Informationen kann dies einen fähigen Core blockieren.
Für den ausschließlich von Nova gestarteten PCSX-ReARMed-Schnellspeicherpfad
wird daher `core_info_savestate_bypass = true` gesetzt. Das überspringt nur diese
Metadatenprüfung. Der Core muss weiterhin eine nichtleere Serialisierung liefern;
Nova prüft und veröffentlicht weiterhin nur vollständige State-Container.
Andere Backends oder Sitzungen ohne Nova-Schnellspeichern erhalten das Flag nicht.
Die Core-Datei wird nicht aktualisiert oder ausgetauscht.

This bypass is limited to Nova-managed PCSX-ReARMed quick-save sessions. It skips
RetroArch's metadata capability gate, not the core's actual serialization or
Nova's state-file validation. It does not prove the reported installation's cause;
verify the correction on the Raspberry Pi.

Reference: [RetroArch v1.20.0 core_info.c](https://github.com/libretro/RetroArch/blob/v1.20.0/core_info.c),
`core_info_current_supports_savestate()`.
