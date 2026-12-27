# NovaPSX

Dedizierte PlayStation-1-Oberfläche für Raspberry Pi 5 (primär 4 GB RAM), Fernseher und Controller. Keine Multi-System-Plattform.

Die öffentliche Version 0.22.2 enthält weder BIOS noch Spiele oder private Medien. Für neue Installationen ist ein eigenständiges öffentliches NOVApsx-Design mit Logo, Boot- und Spielstart-Intro sowie Menümusik enthalten. Persönliche Medien behalten Vorrang. Eigene BIOS-Dumps und Spieldateien werden separat eingerichtet. Bestehende Nutzerdaten bleiben bei einem Update erhalten.

Die vollständige englische Anleitung mit Installationsbefehlen steht in [README.md](README.md). Deutsch und Englisch lassen sich im Menü unter Start → System → Sprache wählen.

Lizenz: GPL-3.0-only; diese erlaubt auch kommerzielle Weitergabe. Diese Fassung ist eine öffentliche Quellcode-Vorschau, keine bestätigte 1.0 RC1.

Neue Installationen öffnen einen Einrichtungsmanager. Er erklärt Sprache, Controller, BIOS, Spielelaufwerk und Sicherungen. Bestehende Installationen werden nicht erneut zur Einrichtung gezwungen; unter Start → System → Nova-Zentrale → Einrichtung lässt er sich erneut öffnen.

Ein Image-Bauablauf liegt bei, ein fertiges IMG noch nicht. Siehe [PI_IMAGE.md](docs/PI_IMAGE.md). Der Manager enthält noch keine WLAN- oder Administrator-Einrichtung.
