# Herkunft und Lizenzen

NOVA Graphics Lab ist ein separater Launcher, Profil- und Messwerkzeug. Es enthält
keinen eigenen PS1-Emulationskern, keinen neuen Low-Level-Renderer und keine
Spieldaten oder BIOS-Dateien. Der Lab-Code steht unter GPL-3.0-only.

- SwanStation: https://github.com/libretro/swanstation – GPL-3.0, verwendet
  wird der unveränderte Commit `b3ba8349cb284da25ee05404818bfc533711fa47`.
  Der Build lädt den öffentlichen Upstream-Quellcode separat herunter; der
  Core ist in diesem Archiv nicht enthalten. Die Upstream-Lizenzdateien und
  Quellen bleiben im lokalen Source-Verzeichnis erhalten.
- RetroArch: https://github.com/libretro/RetroArch – extern installierter
  Libretro-Frontend-Prozess. Nicht enthalten oder verändert.
- NVIDIA/AMD/Intel/Mesa/V3DV u. a.: vorhandene Betriebssystemtreiber.
- Das Lab verwendet ausschließlich lokal bereitgestellte Spiele. Es enthält keine
  Grafik-, Audio-, Spiel-, BIOS-, Textur- oder Markendateien kommerzieller Spiele.

Die Veröffentlichung eines künftig modifizierten SwanStation-Binaries muss
dessen Lizenzbedingungen und vollständige korrespondierende Quellen beachten.

## v0.2.0 – separates RetroArch-Frontend

Der Build bezieht unveränderte RetroArch-Quellen (GPL-3.0) vom
offiziellen Commit [1f0e70884690d4f92e28249d290ea6e51e65e4a7](https://github.com/libretro/RetroArch/commit/1f0e70884690d4f92e28249d290ea6e51e65e4a7).
Das Archiv enthält weder diese vollständigen Upstream-Quellen noch die
kompilierte Binärdatei. Der lokale Build bewahrt den Upstream-Checkout,
Lizenzdateien und das Build-Manifest bei; eine spätere Binärdistribution
müsste die entsprechenden GPL-Quellen und Lizenzpflichten erfüllen.
