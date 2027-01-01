# Architektur

## v0.2.0

NOVApsx-Konsole (unverändert) pausiert nur für den temporären TV-Test.
Der Lab-Launcher generiert Konfigurationen in einem eigenen Sitzungsordner,
verwendet denselben separat gebauten SwanStation-Core wie v0.1.0 und wählt:

- Vulkan: separat gebautes RetroArch aus genau dem offiziellen Upstream-
  Commit 1f0e70884690d4f92e28249d290ea6e51e65e4a7 mit V3DV-Fix.
- OpenGL/Software: vorhandenes System-RetroArch (auch beim optionalen
  einmaligen Rückfall nach frühem Vulkan-Fehler).
- Manueller CLI-Modus: explizite Auswahl mit --frontend oder --retroarch.

Das Manifest hält Commit, Features, Build-Pfad und SHA-256 fest; automatisches
Vulkan verweigert fehlenden/unpassenden Build. Der Build-Benutzer ist
novapsx, der Build-Ordner und die Binärdatei sind ausschließlich im Lab-Bereich.
Kein System-Paket wird durch das Skript installiert oder ersetzt.

Die eigentliche PS1-Emulation bleibt vollständig in SwanStation;
NOVA Graphics Lab ist Launcher, Grafiksteuerungs- und Postprocess-Schicht.
Der Renderer basiert auf den externen, unveränderten Upstream-Quellen.

## Nächste Schritte (nicht geliefert)

1. ARM64-Frontend bauen, Vulkan-KMS-Verhandlung in echten Logs bestätigen.
2. Gleichen Spielablauf mit 1x, 2x, 3x, später Geometriekorrektur vergleichen.
3. Systematisch messen: echte Emulationsgeschwindigkeit, Frameintervalle,
   Audio-Unterläufe, Controllerlatenz. GPU-Werte nur bei verfügbaren Messquellen.
4. Geräteprofile und native NOVApsx-Integration nach erfolgter Hardware-Freigabe.
5. Texturersetzung nur wenn ein Core die Schnittstelle nachweislich unterstützt.

## v0.3.0 – Weiterentwicklung

Vorhandene gepinnte Binaries werden unverändert wiederverwendet. Remastered
ist ein Profil, kein neuer Renderer. Die CLI startet bei Bedarf den
Postprocess per --set-shader; Ausgabeauflösung, interne Skala und
beobachtete FPS bleiben getrennte Größen. Der Lab-Datenordner enthält
Kurzname-Dateien und einen eigenen BIOS-/Shader-Cache je BIOS-Quellpfad.
Nur erkannte lokale BIOS-Dateien werden kopiert; Originaldateien bleiben
unangetastet. Performance-Snapshots lesen Sysfs und vcgencmd optional;
sie ändern weder Takte, Governor, Firmware noch Treiber.
