# Prüfstatus v0.3.0 – 1. Januar 2027

## Ausgangslage am Ziel-Pi 5

Nutzerbeobachtungen und Logauszüge von v0.2.0:
- Gepinntes RetroArch erfolgreich ARM64-kompiliert (nach --disable-opengl1).
- Vulkan mit V3D und Swapchain-Retry erfolgreich; 3840x2160-Ausgabe zunächst
  45–60 FPS und Tonaussetzer, 720p-Ausgabe bei 2x anschließend flüssig.
- 3x bei 720p: 30–50 FPS, massive Audio-Unterbrechungen.
- 2x mit PGXP, True Color, BilinearBinAlpha nacheinander ohne beobachtete
  Probleme. PGXP war sichtbar. Das sind keine automatisierten Benchmarks.
- Letzter Test mit 2x MSAA: explizite Meldung "2x MSAA is not supported,
  using 1x instead." MSAA daher im Standardprofil aus.
- Schärfefilter war angefordert; nur Stock-Shader im Log, nicht bestätigt.
- Temperatur, CPU-Auslastung und RAM stammen aus bisherigen Sitzungslogs,
  nicht aus vergleichbaren Benchmark-Läufen.

## Lokal geprüft

37 Python-Tests: Profil und Overrides, Core-/Frontend-Integrität,
isolierte Konfigurationen und Prozesse, aktuelles Pi-Log als Testfixture,
MSAA-Rückfall, wirkliche GPU-Auswahl vs. bloße Geräteliste, Shader-CLI/
Evidenz, BIOS-Kopie ohne Cache-Mitnahme, Kurzname, Laufvergleich sowie
fehlende und verfügbare optionale Leistungsdaten. Bash- und Python-Syntax,
ZIP-Integrität und Inhalt geprüft. Tests verwenden synthetische Dateien,
keine Spiele oder BIOS-Dumps.

## Offen auf der Zielhardware

- Neuer Launcher, BIOS-Isolation, TV-/Controller-Rückkehr und Shader müssen
  auf dem echten Pi geprüft werden. Der vorhandene Core und Renderer sind
  unverändert. Kein neuer ARM64-Build ist notwendig.
- Kein garantierter FPS-Zuwachs und keine echte automatische FPS-, Audio-
  Underflow-, Frametime- oder Latenzmessung. GPU-Last/Takt nur bei
  zugänglichem Kernel-/Firmware-Messwert.
- Shader-Aktivierung jetzt explizit angefordert, tatsächliche Verarbeitung
  auf dem Zielrenderer erst nach Logs bzw. visuellem A/B-Test bestätigt.
- Kein Spiel- oder eigener Low-Level-Renderer-Rewrite, keine HD-Texturen,
  keine dynamische Qualitätsumschaltung, keine native NOVApsx-UI-Integration.

## Freigabekriterien

Zunächst Basisprofil und normaler Rückweg zu NOVApsx; dann gleicher Kampf,
gleiche Stage, mindestens 60 Sekunden, nach Möglichkeit mehrere längere
Kämpfe jeweils ohne und mit Shader. Auf FPS, Ton, Grafikfehler und
Controllerreaktion achten. Bei Problemen nur eine Änderung zurücknehmen.
