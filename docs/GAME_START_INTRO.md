# Separates Spielstart-Intro — v0.21.21

## Bedienung

Das Nova-Video wird vor jedem Spielstart abgespielt, auch beim Fortsetzen und
bei direkter Disc-Auswahl. Es ersetzt weder das Boot-Intro noch das Menü-Logo.
Die Menü-Musik stoppt vor dem Video und wird nach Rückkehr ins Nova-Menü wie
bisher gestartet. Menü-Grafik → Spielstart-Intro schaltet nur dieses Video um.

Während des Videos **X / Kreuz loslassen und erneut drücken**, um es zu
überspringen. Die gehaltene Bestätigungstaste vom vorherigen Menü überspringt
das Video absichtlich nicht. Es wird der tatsächlich für Spieler 1 ausgewählte
SDL-Controller mit dessen roher X-Belegung verwendet; RetroArchs udev-Index ist
kein SDL-Index. GUID/Name/Pfad müssen eindeutig passen. Bei fehlender oder nicht
eindeutiger Zuordnung sowie beim Disconnect läuft das kurze Video normal weiter.
Keine Controllerbelegung wird deshalb gespeichert oder verändert.

Die Voreinstellung verwendet `media/game_intro.mp4` relativ zum Projektordner.
Standardlautstärke 70 Prozent, zusätzlich mit der Spiel-Lautstärke multipliziert.
Bei stummgeschaltetem Spiel ist auch das Spielstart-Intro stumm. Auf dem Pi wird
das eingestellte ALSA-Gerät genutzt.

## Ablauf / Fehlerfälle

Nova prüft Spieldateien, BIOS-Warnungen, Controllerzuordnung und Playlist, fragt
gegebenenfalls die Fortsetzen-Auswahl ab und pausiert Hintergrundarbeit. Danach
werden Menü-Musik, SDL-Controller und Bildschirm freigegeben. Erst dann spielt
mpv das Video ab; vor dem Emulatorstart muss mpv vollständig beendet sein.
Emulatorinterne Vorbereitungen können anschließend weiterhin Startfehler melden.

Für X zum Überspringen wird während des Videos kurz ein SDL-Dummy-Display ohne
TV/DRM-Ausgabe geöffnet. Dessen Joystick-/Display-Ressourcen und temporäre
Umgebungsvariablen werden danach wieder freigegeben. Es läuft weder ein zweiter
Player noch eine Intro-Abfrage während des Spiels. Der Performance Manager
startet nach dem Video. Die gemessene Intro-Dauer wird von der in ganzen Sekunden
geführten Spielzeit abgezogen.

Fehlende Datei, fehlendes mpv oder Decoderfehler blockieren den Spielstart nicht.
Ein Watchdog bricht Wiedergabe nach zehn Sekunden ab. Stoppen: SIGTERM, höchstens
eine Sekunde warten, dann SIGKILL und höchstens eine weitere Sekunde warten.
Falls ein Intro-Prozess trotzdem nicht beendet werden kann, wird sicherheitshalber
ins Nova-Menü zurückgekehrt, statt einen Emulator über einen lebenden Player zu
starten. Controller- und DRM-Verhalten sind noch auf dem echten Pi zu testen.

## Medienpaket

Die Update-ZIP enthält zwei getrennte Ordner:

- `NovaPSX-v0.21.21-public`: Code ohne private Medien.
- `NovaPSX-Game-Intro`: die aus dem Benutzer-Upload erzeugte 720p-Fassung mit
  SHA-256-Datei. Installationsziel `/opt/novapsx/media/game_intro.mp4`.

Das hochgeladene Original bleibt unverändert. Ausgangsmaterial: Hailuo-Video,
2560×1440, H.264, 24 fps, AAC 32 kHz, 4,458344 Sekunden laut Container. Die neue
Datei: 1280×720, H.264/yuv420p, unverändert 24 fps, AAC 48 kHz, 4,48 Sekunden
Containerdauer nach Neukodierung einschließlich Audiopadding. Keine Beschleunigung,
kein inhaltlicher Neuschnitt, kein neuer Ton. Vorhandene Herkunftsmetadaten werden
beim Export übernommen. Die Code-Lizenz erteilt keine zusätzlichen Rechte am Video.

Beim künftigen Image-Bau das normale verpflichtende Boot-/Logo-Paket weiter
angeben und das neue Paket zusätzlich explizit auswählen:

```
python3 NovaPSX-v0.21.21-public/scripts/prepare-pi-image.py --pi-gen pi-gen --media-pack NovaPSX-Design-Restore --game-intro-pack NovaPSX-Game-Intro
```

Ohne `--game-intro-pack` bleibt das Spielstart-Video im Image optional; die
bestehende Pflichtprüfung für Boot-Intro und Menü-Logo bleibt bestehen.

## Kurzer Pi-Test

1. Spiel starten: Video mit Ton, anschließend Spielbild und normale Steuerung.
2. Zweites Spiel starten: X erst loslassen, dann während des Videos drücken;
   Video endet und das Spiel startet. Start+Select muss weiter funktionieren.
3. Schnellspeichern, beenden, fortsetzen: Intro einmal, danach korrekter Zustand.
4. Menü-Grafik → Spielstart-Intro ausschalten: sofortiger Start ohne dieses Video.
   Danach wieder einschalten. Boot-Intro und Menü-Logo müssen unverändert sein.
5. Menü-Musik, Controllerbedienung und erneuten Spielstart nach Rückkehr prüfen.

## English

A separate optional video plays before game launches, including resume. It does
not replace boot media. Menu graphics → Game start intro toggles it. Release and
press the mapped Cross/X button during playback to skip. Selection is matched
by SDL identity, independently of RetroArch udev indices. Ambiguous/disconnected
controllers fall back to watching the short clip. Missing or broken media do not
prevent gameplay. A ten-second watchdog bounds playback; an unkillable player
returns to Nova instead of overlapping the emulator. Intro time is excluded
from integer-second play statistics. Actual Raspberry Pi DRM/audio/skip behavior
still requires the brief hardware check above.


## v0.21.22 Ausgabemodus und Diagnose

Das Intro übernimmt die effektive Breite, Höhe und Bildfrequenz des Spielstarts
über mpvs drm-mode-Option. Es folgt nicht mehr ungefragt dem bevorzugten 4K-Modus
eines Fernsehers. Ein fester nativer Diagnosepfad liegt unter
`data_root/logs/game-intro.log` (abschaltbar über `game_intro.diagnostic_log`).
Das vorhandene Video wird nicht verändert. Nach Installation ein Spiel starten
und anschließend Bild/Ton sowie `Selected mode` im Intro-Log prüfen.
Ein verschwundener 4K-Moduswechsel ist noch kein Beweis für eine vollständig
unterbrechungsfreie HDMI-/Audio-Übergabe.
