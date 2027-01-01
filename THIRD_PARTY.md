# External components and sources

NovaPSX launches external programs and uses installed system libraries. It does
not incorporate emulator source or distribute emulator binaries in this source
archive. Each external component retains its own license; consult the upstream
project and the specific installed/downloaded version before redistributing it.

| Component | Use | Upstream |
| --- | --- | --- |
| Python | Runtime | https://www.python.org/ |
| pygame / SDL | UI, controller input, rendering | https://www.pygame.org/ and https://www.libsdl.org/ |
| RetroArch | External libretro frontend | https://github.com/libretro/RetroArch |
| PCSX-ReARMed | Downloaded separately by the ARM64 installer | https://github.com/libretro/pcsx_rearmed |
| DuckStation | Optional external emulator | https://github.com/stenzek/duckstation |
| mpv | Optional intro/menu music | https://mpv.io/ |
| BlueZ | Bluetooth via restricted system helper | https://www.bluez.org/ |
| UDisks / util-linux | Drive discovery and mounting | https://www.freedesktop.org/wiki/Software/udisks/ and https://github.com/util-linux/util-linux |
| smartmontools | Optional drive health | https://www.smartmontools.org/ |
| Poppler | Optional PDF manual rendering | https://poppler.freedesktop.org/ |
| Libretro thumbnails | Optional cover retrieval | https://github.com/libretro-thumbnails/Sony_-_PlayStation |

Fonts are selected from the host system; no font files are bundled. No cover
images, game manuals, private logos, menu music or intro video are bundled.
Optional cover downloads do not establish redistribution rights in the artwork.

The installer fetches PCSX-ReARMed from Libretro's buildbot. Its nightly build is
not pinned to a single core revision. Test the downloaded core on hardware; the
unit-test result does not guarantee a particular buildbot binary's behaviour.

Format/interface references used by the project:
- PS1 Memory Card format: https://psx-spx.consoledev.net/memorycarddataformat/
- RetroArch disk index and extended disk control:
  https://github.com/libretro/RetroArch/blob/master/disk_index_file.c and
  https://github.com/libretro/RetroArch/blob/master/disk_control_interface.c

These references describe formats/interfaces; they are not additional binary
components bundled with NovaPSX. This inventory does not claim a complete legal
provenance audit of every historic development change.

Optional NOVA Graphics uses separate, pinned upstream SwanStation and RetroArch
builds. Source-only build tooling and provenance are documented in
[graphics-lab/THIRD_PARTY.md](graphics-lab/THIRD_PARTY.md). No emulator binaries
are distributed by the runtime release.
