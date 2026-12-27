# NovaPSX 0.21.14 public-source preparation

## Changed files

- `config/novapsx.json`: bundled BIOS staging disabled in public defaults.
- `novapsx/__init__.py`: version 0.21.14.
- `novapsx/ui.py`, `novapsx/diagnostics.py`, `novapsx/translations/en.json`: regional checksum-based BIOS reporting, actual runtime directory, five-second UI cache, compact seven-row layout.
- `tests/bios_fixture.py`, `tests/test_ps1.py`, `tests/test_launcher.py`: generated synthetic bytes replace real BIOS dependencies; checksum, region and overwrite checks retained.
- `tests/test_public_build.py`, `tests/test_bios_information.py`, `tests/test_public_source_check.py`: eleven new public-build/BIOS/distribution regression tests.
- `tests/test_drives.py`: neutral fake home path.
- `scripts/check-public-source.py`: bounded distribution guard.
- `LICENSE`, `NOTICE.md`, `THIRD_PARTY.md`, `CONTRIBUTING.md`, `README.md`, `README.de.md`, `CHANGELOG.md`, `docs/*`: GPL-3.0-only and public English documentation.
- `.gitignore`, `.github/workflows/tests.yml`, `.github/ISSUE_TEMPLATE/bug_report.md`, `.github/pull_request_template.md`: release hygiene, CI preparation and templates.
- SPDX license headers added across NovaPSX Python files/tests, scripts and system/service helpers. Full standard GPL text reproduced unchanged.
- Public copy omits private BIOS, media, preview screenshots and historical private reports. No games or user saves included.

## Validation

Linux, Python 3.12.14, pygame 2.6.1: **272 passed, 0 failed, 0 skipped**. Original suite: 261 tests. Firmware-dependent tests retain actual hashing and copying checks using scoped synthetic fixture recognition.

Python compilation, JSON parsing, shell syntax and public-source checks passed. English BIOS screen rendered headlessly without optional assets and visually inspected. The final ZIP is extracted separately and tested before delivery; archive contents match source bytes.

No new Raspberry Pi measurements or GitHub Actions runs performed. Prepared CI is not proof of an executed matrix. Distribution checks are not a complete secret scanner or legal provenance review.

## Before and after

| Area | Private release | Public 0.21.14 |
|---|---|---|
| Firmware/media | Private assets included | Excluded |
| BIOS tests | Real firmware dependency | Generated non-firmware bytes |
| BIOS information | Previous private SCPH-1001 check | Regional recognised hashes, cached UI |
| Documentation/license | Private material | English public docs, GPL-3.0-only |
| Controller/save/disc lifecycle | Existing 0.21.13 implementation | Retained, tests pass |

Existing installations retain personal config, BIOS and saves. Installer does not purge old private files under `/opt/novapsx`. Publish this clean source copy, not a populated installed directory. UI file backups exist; the user's custom scheduled backup service is not installed by the public installer.

## Remaining priorities

1. Fresh ARM64 installation with user BIOS and hardware validation; installer core download remains an unpinned nightly.
2. Load a real MGS Disc-2-section Memory Card save; menu boot and live switching do not prove that case.
3. Separate DuckStation validation.
4. Multiplayer/Multitap, Rumble, storage failure and real display timing remain hardware gates.
5. Review external asset/component provenance before redistribution.

Public source preview, not proof of 1.0 RC1 readiness. Next step: fresh-install hardware verification and execution of prepared GitHub tests.
