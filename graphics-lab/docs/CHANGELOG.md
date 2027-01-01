# Changelog

## 0.3.0 – Remastered & Performance Lab

- Profil remastered: 2x, 720p, PGXP, True Color, BilinearBinAlpha, 1x MSAA.
- Kurznamen für gespeicherte lokale Spielpfade; play.sh nutzt das neue Profil.
- Explizites --set-shader für RetroArch; separate, vorsichtige Shader-Diagnose.
- Aktuelle Vulkan-GPU-Markierung, tatsächliche Ausgabe, Swapchain-Bilder und
  explizite MSAA-Rückfälle erkannt.
- Isoliertes System-/BIOS-Verzeichnis; lokale BIOS-Dateien werden kopiert,
  keine originalen Shader-Caches verändert oder übernommen.
- Optionale Performance-Snapshots, Sysfs-Daten und vergleichbare Berichte.
- A/B-Optionen für Audio-Latenz, Video-Threading, Swapchain-Bilder.
- Fix für zukünftige Frontend-Builds: --disable-opengl1.
- Bestehende geprüfte Lab-Builds werden nicht überschrieben; keine Neukompilierung nötig.

## 0.2.0 – Vulkan-Frontend

- Offizieller RetroArch-Fix für V3DV/KHR_display, gepinnt an
  1f0e70884690d4f92e28249d290ea6e51e65e4a7.
- Separater ARM64-Frontend-Build, keine PAL/NTSC- oder Core-Änderung.
- Unveränderte System-RetroArch- und Mesa-Installation.
- Auto-Auswahl des gepinnten Frontends für Vulkan, Stock-GL bleibt erhalten.
- Build-Manifest, ausführbarer Pfad, SHA-256 und Feature-Prüfung.
- Neue Diagnosefelder für Swapchain-Retry, -Erstellung, tatsächliche GPU-
  Evidenz, nominale Core-FPS und Core-Geometrien.
- Bestehende Lab-Daten/-Core und vorherige /opt-Version wiederverwendbar.
- 29 lokale Unit-Tests; Zielhardware-Test noch ausstehend.

## 0.1.0

- Isolierter SwanStation-Build, Grafikprofile, Diagnose, optionaler Shader,
  temporärer TV-Testdienst und Rückkehr zu NOVApsx.
