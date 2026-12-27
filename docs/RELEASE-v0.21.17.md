# NovaPSX v0.21.17 — PS1 game information

This iteration focuses only on the library. First-run networking/SSH work and all
real Raspberry Pi tests are deferred. Intro/logo image requirements are retained.

- Automatic processing of the full discovered PS1 library, with batch catalogue
  commits on the UI thread. Stable selection during updates and year sorting.
- Local gamelist fields/covers, regional/serial-aware Libretro metadata matching and
  Redump title aliases. No fuzzy guesses, no ROM reads, no date invented from year.
- Publisher, developer, genre, date, description, player count and game serial.
- Chronological/default or alphabetical sorting using SELECT/Tab or Settings.
- Sequential cover queue for the whole visible library; existing local images first.
- Separate read-only game-details/description views; existing editor retained.
- Manual/local/legacy nonempty values protected; failed batch saves restore memory.
- Index/cache fallback offline, ambiguity reporting and gameplay work gating.

## Validation

Baseline: 318 tests passed. Final suite: 348 tests passed, zero failures and skips.
Six DE/EN views rendered with synthetic data; details and progress visually checked.
Real public upstream files were downloaded and parsed during development: the PS1
details file contained 9,947 records (not 9,947 unique titles). Sample title/serial
matching including German Metal Gear Solid and The X-Files was exercised against
those files. This is not evidence of matching the user's SSD or of actual gameplay.
The upstream datasets/descriptions are not redistributed in this source ZIP.

No Pi hardware test, image build, on-device library scan or download-speed/latency
measurement was performed. Public RC readiness is not claimed. Details and known
limits are in GAME_INFORMATION.md; existing image/core release gates still apply.

## Changed/new files relative to v0.21.16

- `README.md`
- `config/novapsx.json`
- `docs/GAME_INFORMATION.md`
- `docs/PI_IMAGE.md`
- `novapsx/__init__.py`
- `novapsx/artwork.py`
- `novapsx/catalog.py`
- `novapsx/library_info_ui.py`
- `novapsx/metadata.py`
- `novapsx/ps1_metadata.py`
- `novapsx/translations/en.json`
- `novapsx/ui.py`
- `scripts/prepare-pi-image.py`
- `tests/test_library_metadata.py`
- `docs/RELEASE-v0.21.17.md`
